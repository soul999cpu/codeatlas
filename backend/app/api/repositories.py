from hmac import compare_digest
from threading import BoundedSemaphore
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints

from backend.app.models.repository import IndexedRepository
from backend.app.models.search import SearchMode, SearchResult
from backend.app.services.code_index import CodeIndex
from backend.app.services.explanations import CodeExplanation, explain_code
from backend.app.services.github_repository import (
    RepositoryDownloadError,
    RepositoryLimitError,
    RepositoryNotFoundError,
    download_repository,
    repository_slug,
)

router = APIRouter(prefix="/api", tags=["Code search"])
bearer_token = HTTPBearer(auto_error=False)
import_slot = BoundedSemaphore(1)


class ImportRequest(BaseModel):
    repository: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class SearchRequest(BaseModel):
    repository: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    mode: SearchMode = "hybrid"
    limit: int = Field(default=5, ge=1, le=10)


class AppConfig(BaseModel):
    database_configured: bool
    imports_enabled: bool
    import_token_required: bool
    explanations_enabled: bool


def get_index(request: Request) -> CodeIndex:
    index = request.app.state.index
    if index is None:
        raise HTTPException(503, "Set DATABASE_URL to enable repository search.")
    return index


def parse_slug(value: str) -> str:
    try:
        return repository_slug(value)
    except ValueError as error:
        raise HTTPException(422, "Enter a public GitHub URL or owner/repository.") from error


@router.get("/config")
def app_config(request: Request) -> AppConfig:
    settings = request.app.state.settings
    return AppConfig(
        database_configured=bool(settings.database_url),
        imports_enabled=settings.allow_imports,
        import_token_required=bool(settings.import_token),
        explanations_enabled=bool(settings.gemini_api_key and settings.gemini_model),
    )


@router.get("/repositories")
def list_repositories(index: Annotated[CodeIndex, Depends(get_index)]) -> list[IndexedRepository]:
    return index.store.list_repositories()


@router.post("/repositories")
def import_repository(
    body: ImportRequest, request: Request, index: Annotated[CodeIndex, Depends(get_index)],
    token: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_token)],
) -> IndexedRepository:
    settings = request.app.state.settings
    if not settings.allow_imports:
        raise HTTPException(403, "Repository imports are disabled on this instance.")
    if settings.import_token and (
        token is None or not compare_digest(token.credentials.encode(), settings.import_token.encode())
    ):
        raise HTTPException(401, "A valid import token is required.", headers={"WWW-Authenticate": "Bearer"})

    slug = parse_slug(body.repository)
    if not import_slot.acquire(blocking=False):
        raise HTTPException(429, "A repository import is already running. Try again shortly.")
    try:
        with httpx.Client() as client:
            snapshot = download_repository(slug, client)
        return index.index(snapshot)
    except RepositoryNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except RepositoryLimitError as error:
        raise HTTPException(413, str(error)) from error
    except RepositoryDownloadError as error:
        raise HTTPException(502, str(error)) from error
    finally:
        import_slot.release()


@router.post("/search")
def search(body: SearchRequest, index: Annotated[CodeIndex, Depends(get_index)]) -> SearchResult:
    slug = parse_slug(body.repository)
    result = index.search(slug, body.query, body.mode, body.limit)
    if result is None:
        raise HTTPException(404, "Import this repository before searching it.")
    return result


@router.post("/explain")
def explain(
    body: SearchRequest, request: Request, index: Annotated[CodeIndex, Depends(get_index)]
) -> CodeExplanation:
    result = search(body, index)
    settings = request.app.state.settings
    return explain_code(body.query, result, api_key=settings.gemini_api_key, model=settings.gemini_model)
