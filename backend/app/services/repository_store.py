import json
from collections.abc import Sequence
from urllib.parse import quote

import psycopg
from psycopg.rows import dict_row

from backend.app.models.repository import IndexedRepository
from backend.app.models.search import IndexedChunk, SearchHit, SearchMode, SearchResult
from backend.app.models.source_file import SourceFile
from backend.app.services.github_repository import RepositorySnapshot


_SEARCH_COLUMNS = "path, language, start_line, end_line, content"
_RANK_OFFSET = 60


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
            connection.execute("""
                ALTER TABLE codeatlas.repositories
                ADD COLUMN IF NOT EXISTS chunk_count integer NOT NULL DEFAULT 0
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS codeatlas.code_chunks (
                    repo_slug text NOT NULL,
                    path text NOT NULL,
                    language text NOT NULL,
                    start_line integer NOT NULL CHECK (start_line > 0),
                    end_line integer NOT NULL CHECK (end_line >= start_line),
                    content text NOT NULL,
                    search_text text NOT NULL,
                    document tsvector GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED,
                    embedding vector(384) NOT NULL,
                    PRIMARY KEY (repo_slug, path, start_line),
                    FOREIGN KEY (repo_slug, path) REFERENCES codeatlas.source_files (repo_slug, path)
                        ON DELETE CASCADE
                )
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS code_chunks_document_idx
                ON codeatlas.code_chunks USING gin (document)
            """)
            connection.execute("""
                ALTER TABLE codeatlas.code_chunks
                ADD COLUMN IF NOT EXISTS symbol_text text NOT NULL DEFAULT ''
            """)

    def save_snapshot(
        self, snapshot: RepositorySnapshot, chunks: Sequence[IndexedChunk] = ()
    ) -> IndexedRepository:
        with self.connect() as connection, connection.cursor() as cursor:
            # The upsert locks this repository row until all file changes commit.
            cursor.execute("""
                INSERT INTO codeatlas.repositories (slug, commit_sha, file_count, chunk_count)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (slug) DO UPDATE SET
                    commit_sha = EXCLUDED.commit_sha,
                    file_count = EXCLUDED.file_count,
                    chunk_count = EXCLUDED.chunk_count,
                    indexed_at = clock_timestamp()
                RETURNING slug, commit_sha, file_count, chunk_count, indexed_at
            """, (snapshot.slug, snapshot.commit_sha, len(snapshot.files), len(chunks)))
            saved = IndexedRepository.model_validate(cursor.fetchone())

            cursor.execute("DELETE FROM codeatlas.source_files WHERE repo_slug = %s", (snapshot.slug,))
            cursor.executemany("""
                INSERT INTO codeatlas.source_files (repo_slug, path, language, content, size_bytes, line_count)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, [
                (snapshot.slug, file.path, file.language, file.content, file.size_bytes, file.line_count)
                for file in snapshot.files
            ])
            languages = {file.path: file.language for file in snapshot.files}
            cursor.executemany("""
                INSERT INTO codeatlas.code_chunks
                    (repo_slug, path, language, start_line, end_line, content, search_text, symbol_text, embedding)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
            """, [
                (snapshot.slug, item.chunk.path, languages[item.chunk.path], item.chunk.start_line,
                 item.chunk.end_line, item.chunk.content, item.search_text, item.symbol_text, _vector(item.embedding))
                for item in chunks
            ])
            return saved

    def list_repositories(self) -> list[IndexedRepository]:
        with self.connect() as connection:
            rows = connection.execute("""
                SELECT slug, commit_sha, file_count, chunk_count, indexed_at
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

    def search(
        self, slug: str, lexical_query: str, query_vector: list[float] | None, mode: SearchMode, limit: int,
        *, exact_symbol: str | None,
    ) -> SearchResult | None:
        with self.connect() as connection:
            # A concurrent re-index cannot mix excerpts from one commit with links to another.
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            repository = connection.execute(
                "SELECT commit_sha FROM codeatlas.repositories WHERE slug = %s", (slug,)
            ).fetchone()
            if repository is None:
                return None
            candidates = limit * 4
            rankings = {}
            if lexical_query:
                rankings["keyword"] = connection.execute(f"""
                    SELECT {_SEARCH_COLUMNS}, %s = ANY(string_to_array(symbol_text, ' ')) AS declares_symbol
                    FROM codeatlas.code_chunks,
                        to_tsquery('simple', %s) AS query
                    WHERE repo_slug = %s AND document @@ query
                    ORDER BY declares_symbol DESC, (ts_rank_cd(document, query)
                        + 2 * ts_rank_cd(to_tsvector('simple', symbol_text), query)) DESC, path, start_line
                    LIMIT %s
                """, (exact_symbol or "", lexical_query, slug, candidates)).fetchall()
            if query_vector is not None:
                rankings["semantic"] = connection.execute(f"""
                    SELECT {_SEARCH_COLUMNS} FROM codeatlas.code_chunks
                    WHERE repo_slug = %s
                    ORDER BY embedding <=> %s::vector, path, start_line
                    LIMIT %s
                """, (slug, _vector(query_vector), candidates)).fetchall()

        commit = repository["commit_sha"]
        hits = _fuse_rankings(rankings, slug, commit, limit, exact_symbol is not None)
        return SearchResult(repository=slug, commit_sha=commit, mode=mode, results=hits)


def _vector(values: list[float]) -> str:
    return json.dumps(values, separators=(",", ":"), allow_nan=False)


def _fuse_rankings(rankings, slug: str, commit: str, limit: int, exact_identifier: bool) -> list[SearchHit]:
    scores = {}
    hits = {}
    declarations = set()
    preferred = "keyword" if exact_identifier else "semantic"
    for mode, rows in rankings.items():
        weight = 2 if mode == preferred else 1
        for rank, row in enumerate(rows, start=1):
            key = (row["path"], row["start_line"])
            if row.get("declares_symbol"):
                declarations.add(key)
            if key not in hits:
                url = f"https://github.com/{slug}/blob/{commit}/{quote(row['path'], safe='/')}"
                url += f"#L{row['start_line']}-L{row['end_line']}"
                hits[key] = SearchHit(**row, source_url=url, matched_by=[])
            hits[key].matched_by.append(mode)
            scores[key] = scores.get(key, 0.0) + weight / (_RANK_OFFSET + rank)

    unique_files = {}
    additional_hits = []
    for key in sorted(scores, key=lambda key: (key not in declarations, -scores[key], key)):
        path = key[0]
        if path in unique_files:
            additional_hits.append(hits[key])
        else:
            unique_files[path] = hits[key]
    return [*unique_files.values(), *additional_hits][:limit]
