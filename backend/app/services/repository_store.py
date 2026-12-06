import psycopg
from psycopg.rows import dict_row

from backend.app.models.repository import IndexedRepository
from backend.app.models.source_file import SourceFile
from backend.app.services.github_repository import RepositorySnapshot


class RepositoryStore:
    """Persist one complete source snapshot per repository."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def connect(self):
        return psycopg.connect(self.database_url, connect_timeout=5, row_factory=dict_row)

    def initialize(self) -> None:
        with self.connect() as connection:
            # Serialize schema changes when more than one app instance starts up.
            connection.execute("SELECT pg_advisory_xact_lock(780423641)")
            connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
            connection.execute("CREATE SCHEMA IF NOT EXISTS codeatlas")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS codeatlas.repositories (
                    slug text PRIMARY KEY,
                    commit_sha text NOT NULL,
                    file_count integer NOT NULL CHECK (file_count >= 0),
                    indexed_at timestamptz NOT NULL DEFAULT clock_timestamp()
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS codeatlas.source_files (
                    repo_slug text NOT NULL REFERENCES codeatlas.repositories (slug) ON DELETE CASCADE,
                    path text NOT NULL,
                    language text NOT NULL,
                    content text NOT NULL,
                    size_bytes integer NOT NULL,
                    line_count integer NOT NULL,
                    PRIMARY KEY (repo_slug, path)
                )
            """)

    def save_snapshot(self, snapshot: RepositorySnapshot) -> IndexedRepository:
        with self.connect() as connection, connection.cursor() as cursor:
            # The upsert locks this repository row until all file changes commit.
            cursor.execute("""
                INSERT INTO codeatlas.repositories (slug, commit_sha, file_count)
                VALUES (%s, %s, %s)
                ON CONFLICT (slug) DO UPDATE SET
                    commit_sha = EXCLUDED.commit_sha,
                    file_count = EXCLUDED.file_count,
                    indexed_at = clock_timestamp()
                RETURNING slug, commit_sha, file_count, indexed_at
            """, (snapshot.slug, snapshot.commit_sha, len(snapshot.files)))
            saved = IndexedRepository.model_validate(cursor.fetchone())

            cursor.execute("DELETE FROM codeatlas.source_files WHERE repo_slug = %s", (snapshot.slug,))
            cursor.executemany("""
                INSERT INTO codeatlas.source_files (repo_slug, path, language, content, size_bytes, line_count)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, [
                (snapshot.slug, file.path, file.language, file.content, file.size_bytes, file.line_count)
                for file in snapshot.files
            ])
            return saved

    def list_repositories(self) -> list[IndexedRepository]:
        with self.connect() as connection:
            rows = connection.execute("""
                SELECT slug, commit_sha, file_count, indexed_at
                FROM codeatlas.repositories
                ORDER BY slug
            """)
            return [IndexedRepository.model_validate(row) for row in rows]

    def source_file(self, slug: str, path: str) -> SourceFile | None:
        with self.connect() as connection:
            row = connection.execute("""
                SELECT path, language, content, size_bytes, line_count
                FROM codeatlas.source_files
                WHERE repo_slug = %s AND path = %s
            """, (slug, path)).fetchone()
            return SourceFile.model_validate(row) if row else None
