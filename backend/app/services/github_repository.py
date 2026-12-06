import re
import stat
from dataclasses import dataclass
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from time import monotonic
from urllib.parse import urlsplit
from zipfile import BadZipFile, LargeZipFile, ZipFile

import httpx

from backend.app.models.source_file import SourceFile
from backend.app.services.repository_scanner import (
    MAX_SOURCE_FILE_BYTES,
    detect_language,
    read_source_file,
    skip_directory,
)

_OWNER = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?", re.IGNORECASE | re.ASCII)
_REPO = re.compile(r"[a-z0-9_.-]{1,100}", re.IGNORECASE | re.ASCII)
_SHA = re.compile(rb"[0-9a-f]{40}")
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10_000
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_SOURCE_FILES = 1_000
DOWNLOAD_TIMEOUT_SECONDS = 25


class RepositoryDownloadError(Exception):
    """GitHub could not supply a usable source snapshot."""


class RepositoryLimitError(Exception):
    """A repository exceeds a resource limit."""


class RepositoryNotFoundError(RepositoryDownloadError):
    """GitHub could not find a public repository at this URL."""


@dataclass(frozen=True)
class RepositorySnapshot:
    slug: str
    commit_sha: str
    files: list[SourceFile]


def repository_slug(value: str) -> str:
    """Accept only an owner/name pair or an HTTPS GitHub repository URL."""
    value = value.strip()
    parts = urlsplit(value)
    path = value
    if parts.scheme or parts.netloc:
        if (
            parts.scheme != "https"
            or parts.netloc.lower() != "github.com"
            or parts.query
            or parts.fragment
        ):
            raise ValueError("Enter a public GitHub URL or owner/repository.")
        path = parts.path.strip("/").removesuffix(".git")

    owner, separator, name = path.partition("/")
    if not separator or not _OWNER.fullmatch(owner) or not _REPO.fullmatch(name) or name in {".", ".."}:
        raise ValueError("Enter a public GitHub URL or owner/repository.")
    return f"{owner.lower()}/{name.lower()}"


def download_repository(value: str, client: httpx.Client) -> RepositorySnapshot:
    slug = repository_slug(value)
    started = monotonic()
    try:
        with TemporaryFile() as archive, client.stream(
            "GET",
            f"https://codeload.github.com/{slug}/zip/HEAD",
            follow_redirects=False,
            timeout=10,
            headers={"Accept-Encoding": "identity"},
        ) as response:
            if response.status_code == 404:
                raise RepositoryNotFoundError("Public GitHub repository not found.")
            response.raise_for_status()

            downloaded_bytes = 0
            for block in response.iter_raw(chunk_size=64 * 1024):
                downloaded_bytes += len(block)
                if downloaded_bytes > MAX_ARCHIVE_BYTES:
                    raise RepositoryLimitError("The GitHub archive exceeds 20 MiB.")
                if monotonic() - started > DOWNLOAD_TIMEOUT_SECONDS:
                    raise RepositoryDownloadError("GitHub archive download timed out.")
                archive.write(block)
            archive.seek(0)
            with ZipFile(archive) as snapshot:
                return _read_snapshot(slug, snapshot)
    except (httpx.HTTPError, BadZipFile, LargeZipFile, NotImplementedError) as error:
        raise RepositoryDownloadError("Could not read the repository archive from GitHub.") from error


def _read_snapshot(slug: str, archive: ZipFile) -> RepositorySnapshot:
    if not _SHA.fullmatch(archive.comment):
        raise RepositoryDownloadError("GitHub did not provide a source commit for the archive.")

    entries = archive.infolist()
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        raise RepositoryLimitError("The GitHub archive contains too many entries.")

    files = []
    bytes_read = 0
    seen_paths = set()
    archive_root = entries[0].filename.split("/")[0] if entries else ""
    for entry in entries:
        if entry.is_dir() or stat.S_IFMT(entry.external_attr >> 16) not in {0, stat.S_IFREG}:
            continue
        root, _, path = entry.filename.partition("/")
        components = path.split("/")
        if (
            root != archive_root
            or not root
            or any(part in {"", ".", ".."} for part in components)
            or "\\" in path
            or any(ord(char) < 32 for char in path)
        ):
            raise RepositoryDownloadError("GitHub returned an invalid source archive path.")
        if any(skip_directory(part) for part in components[:-1]):
            continue

        language = detect_language(PurePosixPath(path).suffix)
        if language is None or entry.file_size > MAX_SOURCE_FILE_BYTES:
            continue
        if path in seen_paths or entry.flag_bits & 1:
            raise RepositoryDownloadError("GitHub returned an invalid source archive entry.")
        seen_paths.add(path)
        bytes_read += entry.file_size
        # Apply the budget before decompression, even for files that fail UTF-8 decoding.
        if len(seen_paths) > MAX_SOURCE_FILES or bytes_read > MAX_SOURCE_BYTES:
            raise RepositoryLimitError("The repository exceeds 1,000 source files or 2 MiB of source.")

        with archive.open(entry) as source:
            file = read_source_file(source, path, language)
        if file is not None:
            files.append(file)

    return RepositorySnapshot(slug, archive.comment.decode("ascii"), sorted(files, key=lambda file: file.path))
