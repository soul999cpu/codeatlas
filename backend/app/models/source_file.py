from pydantic import BaseModel


class SourceFile(BaseModel):
    path: str
    language: str
    content: str
    size_bytes: int
    line_count: int
