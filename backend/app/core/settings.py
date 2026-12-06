import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str | None = None
    allow_imports: bool = False
    import_token: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv("DATABASE_URL"),
            allow_imports=os.getenv("CODEATLAS_ENABLE_IMPORT", "").lower() in {"1", "true"},
            import_token=os.getenv("CODEATLAS_IMPORT_TOKEN"),
            gemini_api_key=os.getenv("GEMINI_API_KEY"),
            gemini_model=os.getenv("CODEATLAS_GEMINI_MODEL"),
        )
