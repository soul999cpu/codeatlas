from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api.repositories import router
from backend.app.core.settings import Settings
from backend.app.services.code_index import CodeIndex, Embedder
from backend.app.services.repository_store import RepositoryStore


def create_app(settings: Settings | None = None, *, embedder: Embedder | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings.from_env()
    store = RepositoryStore(settings.database_url) if settings.database_url else None

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if store:
            store.initialize()
        yield

    application = FastAPI(
        title="CodeAtlas API",
        description="AI-powered codebase search and debugging platform.",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = settings
    application.state.index = CodeIndex(store, embedder or Embedder()) if store else None
    application.include_router(router)

    @application.exception_handler(psycopg.OperationalError)
    async def database_unavailable(request: Request, error: psycopg.OperationalError):
        return JSONResponse(status_code=503, content={"detail": "The code index database is unavailable."})

    @application.get("/")
    def root():
        return {"message": "Welcome to CodeAtlas", "version": "0.1.0"}

    @application.get("/health")
    def health_check():
        return {"status": "healthy", "service": "codeatlas-api"}

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if (frontend / "index.html").is_file():
        @application.get("/workspace", include_in_schema=False)
        def workspace():
            return RedirectResponse("/app/")

        application.mount("/app", StaticFiles(directory=frontend, html=True), name="workspace")

    return application


app = create_app()
