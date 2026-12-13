# Architecture

Investment Assistant is a modular monolith prepared for a hackathon MVP. Business logic lives in one backend application. Docker Compose runs that application next to a Streamlit UI and a Qdrant database.

See [UC1](uc1.md) for the report contract and acceptance criteria.

## Modular monolith

The backend is one Python process. Agents, the LangGraph workflow, the RAG pipeline, HTTP routes, and SQLAlchemy sessions are modules in that process. They share configuration and can share database sessions later. There is no per-agent service, queue, or separate API.

Three containers are enough for the MVP:

| Container | Image | Responsibility |
| --- | --- | --- |
| `backend` | Built from `backend/Dockerfile` (`python:3.14-slim`) | HTTP API, agent workflow, RAG clients, SQLite |
| `frontend` | Built from `frontend/Dockerfile` (`python:3.14-slim`) | User interface only |
| `qdrant` | `qdrant/qdrant:v1.20.2` | Persistent vector storage |

The frontend does not import backend code. It learns about the API only through HTTP.

## Frontend and backend

Compose sets `BACKEND_URL=http://backend:8000` on the frontend. The Streamlit app calls `GET /health` on that URL and shows whether the API is available. Later screens will use the same base URL for analysis requests.

The API listens on `0.0.0.0:8000` inside the container and is published on the host as port 8000. Current routes:

- `GET /health` returns `{"status": "ok"}` when the process is up.
- `GET /api/v1/status` reports the environment and whether SQLite, Qdrant, the LLM, embeddings, and market data are configured. It checks SQLite locally. It does not call Qdrant or an external API.
- `GET /api/v1/companies/resolve?query=AAPL` resolves a name or ticker through the SEC catalog. The backend downloads it on demand, reuses it in memory for 24 hours, and keeps the last successful copy if a refresh fails.
- `GET /api/v1/companies/snapshot?query=AAPL` runs the same acquisition service as `python -m app.cli AAPL` from `backend/`. It returns company and instrument identities, price, financial facts and issues.

Startup creates the SQLite file. Missing provider keys do not stop the process.

## Backend and Qdrant

Compose sets `QDRANT_URL=http://qdrant:6333` on the backend. The retriever in `backend/app/rag/retriever.py` reads that URL. Search is still a placeholder, so application startup does not open a Qdrant connection.

The backend waits until the Qdrant healthcheck passes, then starts. Qdrant data is stored on the `qdrant_data` volume at `/qdrant/storage`. Host access for local development is published only on `127.0.0.1:6333`.

## LangGraph orchestration

`backend/app/workflows/investment_workflow.py` is the workflow entry point. Five agents are ordinary Python classes:

| Module | Responsibility in the workflow |
| --- | --- |
| `fundamental_agent` | Company filings and financial statements |
| `market_agent` | Price, volume, and market context |
| `risk_agent` | Downside scenarios and other material risks |
| `reviewer_agent` | Check evidence and contradictions across the three findings |
| `decision_agent` | Synthesize a suggested horizon and assessments of risk and attractiveness |

Fundamental, market, and risk analysis share one workflow state and run in parallel. The reviewer runs after all three have written their findings. The decision agent runs last. Each agent accepts an `AnalysisRequest` and returns its own finding model. The current bodies return placeholders and do not call a model or an external data source.

`backend/app/services/llm_provider.py` defines the completion interface those agents can use later. An empty `LLM_PROVIDER` yields a provider that refuses completions. A configured name is accepted, and the adapter for an external API or a local runtime such as Ollama is still to be added.

## SQLite persistence

SQLAlchemy opens a SQLite file at `DATABASE_PATH`. In Compose that path is `/data/investments.db` on the `backend_data` volume. Local runs default to `data/investments.db` under the working directory.

`backend/app/database/connection.py` creates the engine, the session factory, and tables. `AnalysisHistory` in `backend/app/database/models.py` is the example table for a later analysis record (`subject`, `summary`, `created_at`). The workflow does not write rows yet.

Session handling stays the same if the database URL changes. `build_database_url()` passes a `postgresql://` or `postgresql+psycopg://` value through and continues to build a SQLite URL for a filesystem path.

## RAG and external data

The planned UC1 workflow indexes SEC filings on demand, reuses previously indexed documents, and keeps filing URLs, publication dates, and sections with the indexed fragments.

RAG is part of the backend package:

- `rag/pipeline.py` will chunk source documents.
- `rag/embeddings.py` selects an embedding provider from `EMBEDDING_PROVIDER` and `EMBEDDING_MODEL`. No model is loaded yet.
- `rag/retriever.py` will query the `documents` collection in Qdrant.

`services/company_snapshot.py` resolves the listing through the catalog and confirms eligibility from the latest original 10-K cover page. `tools/sec_edgar.py` fetches the catalog, submissions, filing HTML and raw Company Facts. `services/financial_facts.py` normalizes supported annual XBRL facts in Python. `tools/market_data.py` fetches and validates the Massive closing price. Both clients run on demand. The analytical workflow is still a scaffold.

## Future migration

These changes fit the current layout when the MVP needs them:

- Choose an LLM adapter behind `LLMProvider`, including a local runtime such as Ollama, by reading `LLM_PROVIDER`.
- Choose an embedding model behind `EmbeddingProvider` and implement chunking plus Qdrant upserts in the existing RAG modules.
- Move from SQLite to PostgreSQL by supplying a PostgreSQL URL and installing the matching driver. Table models and session code stay in `backend/app/database`.
- Fill `evaluation/` with fixtures once the agents produce real findings.

The process boundary can stay as it is while those pieces grow. Splitting agents into their own services is unnecessary for this MVP.
