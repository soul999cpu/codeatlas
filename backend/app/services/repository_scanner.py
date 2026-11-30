from pathlib import Path

from backend.app.models.source_file import SourceFile


LANGUAGES_BY_EXTENSION = {
    ".c": "C",
    ".cpp": "C++",
    ".cs": "C#",
    ".go": "Go",
    ".java": "Java",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".php": "PHP",
    ".py": "Python",
    ".rb": "Ruby",
    ".rs": "Rust",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
}
SKIPPED_DIRECTORIES = {
    ".git",
    ".pytest_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}
MAX_SOURCE_FILE_BYTES = 1024 * 1024


def scan_repository(repository_path: str | Path) -> list[SourceFile]:
    """Read supported UTF-8 source files from a local repository directory."""
    root = Path(repository_path)
    if not root.is_dir():
        raise NotADirectoryError(f"Expected a repository directory: {root}")

    source_files = []
    for directory, subdirectories, filenames in root.walk(on_error=_raise_walk_error):
        # Prune the directory list before walking into dependencies or build output.
        subdirectories[:] = [
            name
            for name in subdirectories
            if name.lower() not in SKIPPED_DIRECTORIES
            and not (directory / name).is_junction()
        ]
        for filename in filenames:
            path = directory / filename
            language = LANGUAGES_BY_EXTENSION.get(path.suffix.lower())
            if language is None or path.is_symlink() or not path.is_file():
                continue

            source_file = _read_source_file(path, root, language)
            if source_file is not None:
                source_files.append(source_file)

    return sorted(source_files, key=lambda source_file: source_file.path)


def _raise_walk_error(error: OSError) -> None:
    raise error


def _read_source_file(path: Path, root: Path, language: str) -> SourceFile | None:
    with path.open("rb") as source:
        data = source.read(MAX_SOURCE_FILE_BYTES + 1)

    if len(data) > MAX_SOURCE_FILE_BYTES or b"\x00" in data:
        return None

    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        return None

    return SourceFile(
        path=path.relative_to(root).as_posix(),
        language=language,
        content=content,
        size_bytes=len(data),
        line_count=len(content.splitlines()),
    )
