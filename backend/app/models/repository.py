from datetime import datetime

from pydantic import BaseModel


class IndexedRepository(BaseModel):
    slug: str
    commit_sha: str
    file_count: int
    chunk_count: int
    indexed_at: datetime
