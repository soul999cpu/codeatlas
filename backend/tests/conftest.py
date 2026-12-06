import os
from uuid import uuid4

import pytest

from backend.app.services.repository_store import RepositoryStore


@pytest.fixture
def postgres_store():
    url = os.getenv("CODEATLAS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CODEATLAS_TEST_DATABASE_URL to run the PostgreSQL integration tests.")
    store = RepositoryStore(url)
    store.initialize()
    return store


@pytest.fixture
def repository_id(postgres_store):
    slug = f"codeatlas-test/repo-{uuid4().hex}"
    yield slug
    with postgres_store.connect() as connection:
        connection.execute("DELETE FROM codeatlas.repositories WHERE slug = %s", (slug,))
