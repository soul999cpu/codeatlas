import os
import re
from collections.abc import Iterable, Iterator
from threading import Lock

from fastembed import TextEmbedding

from backend.app.models.search import CodeChunk, IndexedChunk, SearchMode, SearchResult
from backend.app.models.source_file import SourceFile
from backend.app.services.github_repository import RepositoryLimitError, RepositorySnapshot
from backend.app.services.repository_store import RepositoryStore

MODEL_NAME = "BAAI/bge-small-en-v1.5"
_CHUNK_LINES = 16
_OVERLAP_LINES = 4
_LINE_PREVIEW_CHARS = 200
_MAX_CHUNKS = 1500

_IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_]*")
_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+")
_DECLARATION = re.compile(
    r"^\s*(?:(?:async|export|default|pub)\s+)*"
    r"(?:def|class|function|fn|func|interface|struct|enum)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    re.MULTILINE,
)
_COMMON_QUERY_WORDS = set("a an and are be can could does for from how i in is it of on or that the this to used was we what when where which who with would you".split())


def code_chunks(file: SourceFile) -> Iterator[CodeChunk]:
    lines = file.content.splitlines()
    for start in range(0, len(lines), _CHUNK_LINES - _OVERLAP_LINES):
        end = min(start + _CHUNK_LINES, len(lines))
        content = "\n".join(line[:_LINE_PREVIEW_CHARS] for line in lines[start:end])
        if content.strip():
            yield CodeChunk(file.path, start + 1, end, content)
        if end == len(lines):
            break


def search_tokens(text: str) -> list[str]:
    terms = {}
    for identifier in _IDENTIFIER.findall(text):
        terms[identifier.lower()] = None
        for word in _WORD.findall(identifier):
            terms[word.lower()] = None
    return [term for term in terms if len(term) <= 80]


class Embedder:
    def __init__(self) -> None:
        self._model = None
        self._lock = Lock()

    def load(self) -> TextEmbedding:
        with self._lock:
            if self._model is None:
                self._model = TextEmbedding(
                    MODEL_NAME,
                    cache_dir=os.getenv("CODEATLAS_MODEL_CACHE"),
                    threads=2,
                )
            return self._model

    def passages(self, texts: Iterable[str]) -> Iterator[list[float]]:
        return (vector.tolist() for vector in self.load().passage_embed(texts, batch_size=32))

    def query(self, text: str) -> list[float]:
        return next(self.load().query_embed(text)).tolist()


class CodeIndex:
    def __init__(self, store: RepositoryStore, embedder: Embedder) -> None:
        self.store = store
        self.embedder = embedder

    def index(self, snapshot: RepositorySnapshot):
        chunks = []
        for file in snapshot.files:
            for chunk in code_chunks(file):
                chunks.append(chunk)
                if len(chunks) > _MAX_CHUNKS:
                    raise RepositoryLimitError("The repository exceeds 1,500 searchable code chunks.")

        documents = [f"{chunk.path}\n{chunk.content}" for chunk in chunks]
        indexed = [
            IndexedChunk(
                chunk, " ".join(search_tokens(document)),
                " ".join(symbol.lower() for symbol in _DECLARATION.findall(chunk.content)), vector,
            )
            for chunk, document, vector in zip(chunks, documents, self.embedder.passages(documents), strict=True)
        ] if documents else []
        return self.store.save_snapshot(snapshot, indexed)

    def search(self, slug: str, query: str, mode: SearchMode, limit: int) -> SearchResult | None:
        terms = search_tokens(query)
        keywords = [term for term in terms if term not in _COMMON_QUERY_WORDS] or terms
        lexical_query = " | ".join(keywords[:32]) if mode != "semantic" else ""
        vector = self.embedder.query(query) if mode != "keyword" else None
        exact_symbol = query.lower() if _IDENTIFIER.fullmatch(query) else None
        return self.store.search(slug, lexical_query, vector, mode, limit, exact_symbol=exact_symbol)
