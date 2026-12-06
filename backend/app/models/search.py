from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

SearchMode = Literal["hybrid", "keyword", "semantic"]


@dataclass(frozen=True)
class CodeChunk:
    path: str
    start_line: int
    end_line: int
    content: str


@dataclass(frozen=True)
class IndexedChunk:
    chunk: CodeChunk
    search_text: str
    symbol_text: str
    embedding: list[float]


class SearchHit(BaseModel):
    path: str
    language: str
    start_line: int
    end_line: int
    content: str
    source_url: str
    matched_by: list[Literal["keyword", "semantic"]]


class SearchResult(BaseModel):
    repository: str
    commit_sha: str
    mode: SearchMode
    results: list[SearchHit]
