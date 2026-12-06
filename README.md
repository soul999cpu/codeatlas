# CodeAtlas

Search a public GitHub codebase by function name or by asking how it works. CodeAtlas returns source excerpts with line numbers and links pinned to the indexed commit.

[![CodeAtlas CI](https://github.com/soul999cpu/codeatlas/actions/workflows/ci.yml/badge.svg)](https://github.com/soul999cpu/codeatlas/actions/workflows/ci.yml)

![CodeAtlas workspace with a repository selected, ranked search results, and a line-numbered Python source preview](docs/workspace.jpg)

## Run the demo

```bash
git clone https://github.com/soul999cpu/codeatlas.git
cd codeatlas
docker compose up --build --wait
```

Open the [workspace](http://localhost:8000/app/). Use the repository import button to enter `soul999cpu/codeatlas`, then search for `scan_repository` or ask “How are repository snapshots written atomically?” Select a match to preview the source, or open the original lines on GitHub. The backend also provides [Swagger documentation](http://localhost:8000/docs).

The first image build downloads the embedding model. Docker Compose persists the index in a PostgreSQL volume and binds the app and database ports to localhost. Run `docker compose down` when done. Set `CODEATLAS_PORT` or `CODEATLAS_DB_PORT` if the default ports are already in use.

## How it works

```mermaid
flowchart LR
    Archive["GitHub snapshot"] --> Chunks["Line-aware code chunks"]
    Chunks --> Index["PostgreSQL and pgvector"]
    Index --> Ranking["Keyword and vector ranking"]
    Ranking --> Workspace["Cited results"]
```

- **Ingestion** reads the public GitHub default-branch archive without extracting it to disk. The reader filters unsupported files, links, common dependency directories, and oversized inputs. Each import uses one transaction to replace the previous snapshot.
- **Indexing** saves overlapping code excerpts with their original line ranges. FastEmbed runs the 384-dimensional BGE small model on CPU. PostgreSQL stores the vectors alongside full-text documents. [Embedding model card](https://huggingface.co/BAAI/bge-small-en-v1.5)
- **Retrieval** supports keyword, semantic, and hybrid modes. Hybrid combines ranks with reciprocal rank fusion. A search for an exact identifier prioritizes its declaration, and the results show the strongest hit from each file before additional hits from the same file.
- **Explanations** use the retrieved excerpts as evidence. Set `GEMINI_API_KEY` and `CODEATLAS_GEMINI_MODEL` to enable generated explanations. With both set, the API sends the query and selected public excerpts to Gemini and validates returned citation IDs. Without a provider, the workspace still shows the underlying evidence.

The app targets small public repositories. Import caps are 20 MiB compressed, 10,000 archive entries, 1,000 supported files, 2 MiB supported source, and 1,500 indexed chunks. Individual files over 1 MiB are skipped. Reimport to index a newer commit.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Check the API process |
| GET | `/api/config` | Get enabled workspace capabilities |
| GET | `/api/repositories` | List indexed repositories |
| POST | `/api/repositories` | Import a public GitHub URL or `owner/repo` |
| POST | `/api/search` | Search with `repository`, `query`, `mode`, and `limit` |
| POST | `/api/explain` | Return explanation claims or excerpts with source IDs |

## Development and tests

Use Python 3.13, Node 24, and a PostgreSQL database with pgvector. To start the local database from Compose, run `docker compose up -d db`, then set `DATABASE_URL` to `postgresql://codeatlas:codeatlas-local@127.0.0.1:5433/codeatlas` and set `CODEATLAS_ENABLE_IMPORT=true`. On Windows PowerShell, use `$env:DATABASE_URL = "..."` to set a session variable.

```bash
python -m venv .venv
# Activate the environment, then install dependencies.
python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn backend.app.main:app --reload
```

Activate with `source .venv/bin/activate` on macOS or Linux and `.\.venv\Scripts\Activate.ps1` on Windows PowerShell. For a frontend development server, use `npm --prefix frontend run dev` while the backend listens on port 8000.

```bash
python -m pytest backend/tests -v
```

Set `CODEATLAS_TEST_DATABASE_URL` to a pgvector-enabled test database to include the PostgreSQL integration cases. CI runs those cases, builds the frontend, and smoke-tests real repository import and hybrid search in Docker.

## Benchmark

With the app running and `soul999cpu/codeatlas` indexed, run:

```bash
python scripts/benchmark_search.py --repeats 3
```

The benchmark reports MRR@5 and recall@5 over five hand-labeled queries plus warm HTTP p50/p95 latency. Each query has one expected source file. This small set checks that the pipeline returns useful results on CodeAtlas itself.

One local run indexed [snapshot `c6b933c`](https://github.com/soul999cpu/codeatlas/tree/c6b933c7eaa9fbdef8792de6449d047345376502) with 28 source files and 144 chunks on PostgreSQL 16. Each mode handled 15 timed requests after a warm-up.

| Mode | MRR@5 | Recall@5 | p50 | p95 |
|---|---:|---:|---:|---:|
| Keyword | 0.567 | 80% | 16.3 ms | 39.1 ms |
| Semantic | 0.800 | 100% | 16.7 ms | 33.0 ms |
| Hybrid | 0.750 | 100% | 16.5 ms | 22.5 ms |

## Deploy the container

Each successful `main` run publishes a verified Linux Docker image archive for seven days. Download and unzip its artifact from [GitHub Actions](https://github.com/soul999cpu/codeatlas/actions/workflows/ci.yml), then load the archive and start the stack from this repository:

```bash
docker load -i codeatlas-image.tar.gz
docker compose up --no-build --wait
```

You can also build the image directly from this repository at any time.

For a hosted deployment, supply a separate PostgreSQL database with pgvector and provision the `vector` extension if your application role cannot enable it. Set `DATABASE_URL` via the host’s environment configuration. Imports on a standalone service are disabled by default. If you enable imports on a shared instance, set `CODEATLAS_IMPORT_TOKEN` and send it as a bearer token.

The container serves the React workspace and FastAPI on port 8000. A public deployment should terminate HTTPS at the hosting layer.

## Author and license

Moulc Doumbia · Computer Science, University of Central Arkansas

[MIT License](LICENSE)
