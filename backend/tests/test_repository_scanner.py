import pytest

from backend.app.models.source_file import SourceFile
from backend.app.services.repository_scanner import (
    MAX_SOURCE_FILE_BYTES,
    scan_repository,
)


def test_scan_returns_sorted_relative_paths_and_source_metadata(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    python_source = 'name = "café"\r\nprint(name)'
    python_bytes = python_source.encode("utf-8")
    (source / "main.py").write_bytes(python_bytes)
    javascript_source = "export const count = 1;\n"
    (tmp_path / "app.JSX").write_bytes(javascript_source.encode("utf-8"))

    assert scan_repository(str(tmp_path)) == [
        SourceFile(
            path="app.JSX",
            language="JavaScript",
            content=javascript_source,
            size_bytes=len(javascript_source),
            line_count=1,
        ),
        SourceFile(
            path="src/main.py",
            language="Python",
            content=python_source,
            size_bytes=len(python_bytes),
            line_count=2,
        ),
    ]


def test_scan_ignores_dependencies_metadata_and_non_source_files(tmp_path):
    for name in (".git", "node_modules", ".venv", "dist"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "ignored.py").write_bytes(b"print(1)")
    (tmp_path / "README.md").write_bytes(b"# Example repository")
    (tmp_path / "binary.py").write_bytes(b"code\x00here")
    (tmp_path / "non_utf8.py").write_bytes(b"\xff")
    (tmp_path / "oversized.py").write_bytes(b"x" * (MAX_SOURCE_FILE_BYTES + 1))
    (tmp_path / "empty.py").touch()

    assert scan_repository(tmp_path) == [
        SourceFile(path="empty.py", language="Python", content="", size_bytes=0, line_count=0)
    ]


def test_scan_accepts_file_at_size_limit(tmp_path):
    (tmp_path / "at_limit.py").write_bytes(b"x" * MAX_SOURCE_FILE_BYTES)

    [source_file] = scan_repository(tmp_path)
    assert source_file.size_bytes == MAX_SOURCE_FILE_BYTES
    assert source_file.line_count == 1


def test_scan_skips_file_and_directory_symlinks(tmp_path):
    repository = tmp_path / "repo"
    repository.mkdir()
    (tmp_path / "outside.py").write_bytes(b"print(1)")
    try:
        (repository / "linked.py").symlink_to(tmp_path / "outside.py")
        (repository / "linked_dir").symlink_to(tmp_path, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"Could not create symlinks: {error}")

    assert scan_repository(repository) == []


@pytest.mark.parametrize("existing_file", [False, True], ids=["missing", "file"])
def test_scan_requires_a_directory(tmp_path, existing_file):
    path = tmp_path / "not_a_directory"
    if existing_file:
        path.touch()

    with pytest.raises(NotADirectoryError):
        scan_repository(path)
