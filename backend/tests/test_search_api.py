import json

import httpx
from fastapi.testclient import TestClient

from backend.app.core.settings import Settings
from backend.app.main import create_app
from backend.app.services.github_repository import RepositorySnapshot
from backend.tests.test_code_index import TestEmbedder, make_file


def test_api_keeps_health_and_reports_unconfigured_database():
    with TestClient(create_app(Settings())) as client:
        assert client.get("/health").is_success
        assert client.get("/api/config").json()["database_configured"] is False
        assert client.get("/api/repositories").status_code == 503


def test_import_search_and_explain(postgres_store, repository_id, monkeypatch):
    commit = "a" * 40
    snapshot = RepositorySnapshot(repository_id, commit, [make_file("main.py", "def verify_user():\n    return True\n")])
    monkeypatch.setattr("backend.app.api.repositories.download_repository", lambda slug, client: snapshot)
    settings = Settings(postgres_store.database_url, allow_imports=True, import_token="test-token")
    with TestClient(create_app(settings, embedder=TestEmbedder())) as client:
        assert client.get("/api/config").json()["import_token_required"] is True
        assert client.post("/api/repositories", json={"repository": repository_id}).status_code == 401

        headers = {"Authorization": "Bearer test-token"}
        assert client.post("/api/repositories", headers=headers, json={"repository": "https://example.com/a/b"}).status_code == 422
        imported = client.post("/api/repositories", headers=headers, json={"repository": repository_id})
        assert imported.status_code == 200
        assert imported.json()["chunk_count"] == 1
        assert repository_id in {item["slug"] for item in client.get("/api/repositories").json()}

        body = {"repository": repository_id, "query": "verify_user", "mode": "keyword"}
        hit = client.post("/api/search", json=body).json()["results"][0]
        assert hit["source_url"].endswith(f"/blob/{commit}/main.py#L1-L2")

        explanation = client.post("/api/explain", json=body).json()
        assert explanation["kind"] == "evidence"
        assert explanation["claims"][0]["sources"] == [1]
        assert client.post("/api/search", json=body | {"query": "   "}).status_code == 422


def test_read_only_instance_blocks_import(postgres_store):
    with TestClient(create_app(Settings(postgres_store.database_url))) as client:
        assert client.post("/api/repositories", json={"repository": "owner/project"}).status_code == 403


def test_explanation_validates_provider_citations(postgres_store, repository_id, monkeypatch):
    app = create_app(
        Settings(postgres_store.database_url, gemini_api_key="test-key", gemini_model="gemini-test"),
        embedder=TestEmbedder(),
    )

    def provider(reference):
        def respond(url, *, headers, json, timeout):
            assert json["generationConfig"]["responseMimeType"] == "application/json"
            assert headers["x-goog-api-key"] == "test-key"
            return httpx.Response(
                200, request=httpx.Request("POST", url),
                json={"candidates": [{"content": {"parts": [{"text": json_module_claim(reference)}]}}]},
            )
        return respond

    def json_module_claim(reference):
        return json.dumps({"claims": [{"text": "The route checks a user.", "sources": [reference]}]})

    with TestClient(app) as client:
        app.state.index.index(RepositorySnapshot(repository_id, "b" * 40, [
            make_file("main.py", "def verify_user():\n    return True\n"),
        ]))
        query = {"repository": repository_id, "query": "verify_user", "mode": "keyword"}
        monkeypatch.setattr("backend.app.services.explanations.httpx.post", provider(8))
        assert client.post("/api/explain", json=query).json()["kind"] == "evidence"
        monkeypatch.setattr("backend.app.services.explanations.httpx.post", provider(1))
        assert client.post("/api/explain", json=query).json()["kind"] == "gemini"
