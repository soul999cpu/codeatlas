import stat
from io import BytesIO
from zipfile import ZipFile, ZipInfo

import httpx
import pytest

from backend.app.services.github_repository import (
    RepositoryDownloadError,
    RepositoryLimitError,
    RepositoryNotFoundError,
    download_repository,
    repository_slug,
)


class ArchiveStream(httpx.SyncByteStream):
    def __init__(self, content):
        self.content = content

    def __iter__(self):
        yield self.content


def make_archive(files, *, commit=b"a" * 40):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.comment = commit
        for path, content in files.items():
            archive.writestr(path, content)
    return buffer.getvalue()


@pytest.mark.parametrize("value", ["Example/Project", "https://github.com/Example/Project.git/"])
def test_repository_slug_normalizes_github_input(value):
    assert repository_slug(value) == "example/project"


@pytest.mark.parametrize(
    "value",
    ["https://example.com/a/b", "https://github.com:443/a/b", "http://github.com/a/b",
     "https://github.com/a/b/tree/main", "https://github.com/a/b?ref=main", "a/.."],
)
def test_repository_slug_rejects_other_inputs(value):
    with pytest.raises(ValueError):
        repository_slug(value)


def test_download_scans_snapshot_without_extracting_files():
    link = ZipInfo("project-HEAD/link.py")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    content = make_archive({
        "project-HEAD/src/main.py": "print('hello')\n",
        "project-HEAD/node_modules/lib.js": "export {}",
        "project-HEAD/binary.py": b"\0",
        link: "../outside.py",
    })

    def github(request):
        assert str(request.url) == "https://codeload.github.com/example/project/zip/HEAD"
        return httpx.Response(200, stream=ArchiveStream(content))

    with httpx.Client(transport=httpx.MockTransport(github)) as client:
        snapshot = download_repository("example/project", client)

    assert snapshot.commit_sha == "a" * 40
    assert [(file.path, file.line_count) for file in snapshot.files] == [("src/main.py", 1)]


@pytest.mark.parametrize("status, exception", [(404, RepositoryNotFoundError), (302, RepositoryDownloadError)])
def test_download_maps_github_errors(status, exception):
    def github(request):
        return httpx.Response(status, headers={"location": "https://example.com/"})

    with httpx.Client(transport=httpx.MockTransport(github)) as client:
        with pytest.raises(exception):
            download_repository("example/project", client)


def test_download_rejects_invalid_path_and_enforces_download_budget(monkeypatch):
    content = make_archive({"project-HEAD/../outside.py": "print(1)"})
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=ArchiveStream(content)))
    with httpx.Client(transport=transport) as client:
        with pytest.raises(RepositoryDownloadError, match="path"):
            download_repository("example/project", client)
        monkeypatch.setattr("backend.app.services.github_repository.MAX_ARCHIVE_BYTES", len(content) - 1)
        with pytest.raises(RepositoryLimitError):
            download_repository("example/project", client)
