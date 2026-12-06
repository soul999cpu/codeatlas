import psycopg
import pytest

from backend.app.models.source_file import SourceFile
from backend.app.services.github_repository import RepositorySnapshot


def python_file(path):
    return SourceFile(path=path, language="Python", content="pass\n", size_bytes=5, line_count=1)


def test_store_replaces_snapshot_atomically(postgres_store, repository_id):
    first = RepositorySnapshot(repository_id, "a" * 40, [python_file("old.py")])
    second = RepositorySnapshot(repository_id, "b" * 40, [python_file("new.py")])

    assert postgres_store.save_snapshot(first).file_count == 1
    assert postgres_store.source_file(repository_id, "old.py") == first.files[0]

    updated = postgres_store.save_snapshot(second)
    assert updated.commit_sha == second.commit_sha
    assert postgres_store.source_file(repository_id, "old.py") is None
    assert postgres_store.source_file(repository_id, "new.py") == second.files[0]
    assert updated in postgres_store.list_repositories()


def test_failed_write_preserves_previous_snapshot(postgres_store, repository_id):
    first = RepositorySnapshot(repository_id, "a" * 40, [python_file("old.py")])
    saved = postgres_store.save_snapshot(first)
    duplicate_file = python_file("duplicate.py")
    invalid = RepositorySnapshot(repository_id, "b" * 40, [duplicate_file, duplicate_file])

    with pytest.raises(psycopg.errors.UniqueViolation):
        postgres_store.save_snapshot(invalid)

    assert saved in postgres_store.list_repositories()
    assert postgres_store.source_file(repository_id, "old.py") == first.files[0]
    assert postgres_store.source_file(repository_id, "duplicate.py") is None
