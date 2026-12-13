# Investment Assistant

Investment Assistant is an MVP for researching an investment from one screen. A Streamlit interface calls a FastAPI backend. The backend will orchestrate analysis agents with LangGraph and store document embeddings in Qdrant. This repository is the runnable foundation: API, UI, database, and vector store are wired together, and the analysis steps are still placeholders.

See [UC1](docs/uc1.md) for the TEG scope, expected report, and acceptance criteria.

## Architecture

The system is a modular monolith in three containers.

| Service | Role | Host port |
| --- | --- | --- |
| `backend` | FastAPI, LangGraph agents, RAG, SQLite | 8000 |
| `frontend` | Streamlit user interface | 8501 |
| `qdrant` | Vector storage for embeddings | 127.0.0.1:6333 |

SQLite is a file inside the backend container, not its own service. Agents are Python modules in the backend, not separate containers. Containers talk to each other by Compose service name: the UI uses `http://backend:8000`, and the API uses `http://qdrant:6333`.

See [docs/architecture.md](docs/architecture.md) for responsibilities, data flow, and later migration options.

## Technology stack

- Python 3.14
- FastAPI and Uvicorn
- Streamlit
- SQLAlchemy with SQLite
- LangGraph
- Qdrant `v1.20.2`
- Docker Compose

LLM and embedding providers are configuration settings. No vendor is selected yet.

## Repository structure

```text
backend/          FastAPI application, agents, RAG, SQLite, tests
frontend/         Streamlit interface
evaluation/       Reserved for later evaluation assets
docs/             Architecture notes
compose.yaml      backend, frontend, and qdrant
.env.example      Environment template with placeholders only
```

## Prerequisites

- Docker Engine with Docker Compose v2
- Free local ports 8000, 8501, and 6333

Python on the host is needed to run the backend tests or CLI outside Docker.

## Environment

Copy the template and edit the copy. `.env` stays on the machine and is ignored by git.

```bash
cp .env.example .env
```

Leave `LLM_PROVIDER`, `LLM_API_KEY`, `EMBEDDING_PROVIDER`, and `EMBEDDING_MODEL` empty until those integrations are chosen. Set `MARKET_DATA_API_KEY` to a Massive key with access to US stock daily bars to include a closing price in the snapshot. The API starts with these settings empty. Compose always sets `QDRANT_URL` and `DATABASE_PATH` for the backend, and `BACKEND_URL` for the frontend, so those values inside the containers stay on the Compose network.

Set `SEC_USER_AGENT` to your team name and a real contact email before using SEC EDGAR. The placeholder value is `InvestmentAssistant contact@example.com`.

## Start

From the repository root:

```bash
docker compose up --build
```

Then open:

- UI: http://127.0.0.1:8501
- API health: http://127.0.0.1:8000/health
- API status: http://127.0.0.1:8000/api/v1/status
- Company lookup: http://127.0.0.1:8000/api/v1/companies/resolve?query=AAPL
- Company data snapshot: http://127.0.0.1:8000/api/v1/companies/snapshot?query=AAPL

The UI shows whether the backend health check succeeded. Qdrant is also reachable on this machine at http://127.0.0.1:6333. That binding is limited to localhost.

## UC1 data snapshot from the console

From `backend/` with the project environment active, pass one ticker or a quoted company name.

```bash
python -m app.cli AAPL
python -m app.cli "Apple Inc."
```

In a running Compose stack, use `docker compose exec -T backend python -m app.cli AAPL` from the repository root.

The JSON contains the SEC registrant, catalog listing, instrument verification, dated closing price, annual financial facts and source references. Decimal amounts are JSON strings. A partial response retains available data and lists failures in `issues`. The console exits with 0 for a complete snapshot, 1 for an incomplete snapshot or catalog outage, and 2 for invalid, unknown or ambiguous input. The HTTP snapshot returns 200 with `issues` for resolved listings with incomplete data. It returns 404 for an unknown listing, 409 for multiple listings, 422 for invalid input and 503 for an unavailable catalog.

See [UC1 acquisition rules](docs/uc1.md#data-acquisition) and the [provider fixtures](backend/tests/fixtures/README.md).

## Logs

Follow every service:

```bash
docker compose logs -f
```

Follow one service by adding its name: `backend`, `frontend`, or `qdrant`.

## Rebuild

`docker compose up --build` rebuilds images when Dockerfiles or dependencies change, then starts the stack. To rebuild without starting:

```bash
docker compose build
```

## Stop

Stop and remove the containers and the project network. Volumes are kept, so the SQLite file and Qdrant data remain for the next start.

```bash
docker compose down
```

## Persistent volumes

| Volume | Mount | Contents |
| --- | --- | --- |
| `backend_data` | `/data` in the backend | SQLite database `investments.db` |
| `qdrant_data` | `/qdrant/storage` in Qdrant | Vector collections and their metadata |

This command stops the stack and deletes both volumes. Stored application data is removed and cannot be restored from the containers.

```bash
docker compose down -v
```

## Backend tests

The health and workflow tests run without Docker and without API keys.

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m pytest
```

On macOS or Linux, use `.venv/bin/python` instead of `.venv/Scripts/python`.

## Troubleshooting

**The UI says the backend is unavailable.** Wait until `docker compose ps` shows the backend as healthy. The frontend container starts as soon as the backend process starts, and the first health check can still be in progress. Reload the page.

**Port 8000, 8501, or 6333 is already in use.** Stop the other process using that port, or stop a previous stack with `docker compose down`.

**Compose cannot find the daemon.** Start Docker Desktop or the Docker engine, then run `docker compose up --build` again.

**Qdrant is healthy on the host but the backend cannot reach it.** Inside the stack the URL is `http://qdrant:6333`. `localhost` inside a container is that container, not another service.

**A new `.env` value is missing in the API.** Recreate the backend container so it picks up the file: `docker compose up --build`.

**The database looks empty after a restart.** `docker compose down` keeps volumes. `docker compose down -v` deletes them, including `investments.db` and every stored embedding.
