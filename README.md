# Investment Assistant (IAIG)

IAIG is the TEG project for [UC1 company investment analysis](docs/uc1.md). The user supplies one input, a US-listed company's name or ticker. The target is a sourced report that suggests an investment horizon and assesses risk and potential attractiveness.

**Available today.** FastAPI and the CLI return the same `AnalysisContext` for a verified common stock listing. It includes a dated close, up to three fiscal years of facts, profitability and year-over-year changes, cash flow, financial health and annual P/E. Check `issues` and each indicator's status and evidence before using the results. Streamlit shows backend connectivity.

**Standalone CLI analysis.** We evaluated [Fundamental](docs/architecture.md#fundamental-prototype), [Market](docs/architecture.md#standalone-market-agent) and [Risk](docs/architecture.md#standalone-risk-agent) independently and accepted [Risk v2](docs/evaluation.md#standalone-risk-agent) for the MVP. The CLI also offers a plain LLM baseline. LangGraph integration, Reviewer, Decision, multi-agent reports and saved history remain open.

## Documentation

| Document | What it covers |
| --- | --- |
| [UC1 scope](docs/uc1.md) | User problem, GenAI role, report requirements and acceptance criteria |
| [Architecture](docs/architecture.md) | Acquisition flow, modules, data contracts, errors and limitations |
| [Evaluation](docs/evaluation.md) | Comparative runner, reference cases and preliminary AAPL findings |
| [Provider fixtures](backend/tests/fixtures/README.md) | Sources and expected values for the recorded test case |
| [Contributor instructions](AGENTS.md) | Repository rules and required checks |
| [Coding-agent report](AGENTS_REPORT.md) | Historical account of agent use |

## Configure

Startup, health checks and automated backend tests require no provider credentials. For live acquisition, copy [`.env.example`](.env.example) to `.env` in the repository root and fill in the relevant settings. Keep the local file out of Git.

| Setting | When to set it |
| --- | --- |
| `SEC_USER_AGENT` | Before live SEC requests. Use the team's name and a real contact email for the HTTP User-Agent. Public EDGAR endpoints require no API key. |
| `MARKET_DATA_API_KEY` | To include a live closing price. Supply a Massive key with access to US stock daily bars. Annual P/E also requires access to stock splits. With an empty value, a verified instrument can still return SEC financial facts and a `missing_api_key` issue. |
| `LOG_LEVEL` | Optional. Defaults to `INFO`. See [logging and model settings](docs/architecture.md#current-architecture). |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` | Model modes use `openai`, an OpenAI key and the development default `gpt-6-luna`. Model calls incur API charges. |
| `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL` | `--fundamental-rag` and `--risk` can trigger paid filing and query embeddings. Use `openai`, `text-embedding-3-small` and the same `LLM_API_KEY`. |
| `QDRANT_URL` | For host access to Compose, use `http://127.0.0.1:6333`. Compose sets the internal URL automatically. |

For host runs, shell variables override `backend/.env`, the root `.env`, and the code defaults, in that order. Compose loads the root `.env` into the backend and sets its own database path and internal service URLs. Restart the host process or recreate the backend container after changing settings.

## Start with Docker Compose

Install Docker Engine or Docker Desktop with Compose v2. Make sure ports 8000, 8501 and 6333 are free. From the repository root, run

```bash
docker compose up --build --wait
```

| URL | Use |
| --- | --- |
| [Streamlit](http://127.0.0.1:8501) | Check the UI's connection to FastAPI |
| [API health](http://127.0.0.1:8000/health) | Expect `{"status":"ok"}` |
| [API status](http://127.0.0.1:8000/api/v1/status) | Check SQLite and see which dependency settings are present |
| [API documentation](http://127.0.0.1:8000/docs) | Inspect the OpenAPI contracts and try requests |
| [Resolve AAPL](http://127.0.0.1:8000/api/v1/companies/resolve?query=AAPL) | Query the live SEC listing catalog |
| [AAPL snapshot](http://127.0.0.1:8000/api/v1/companies/snapshot?query=AAPL) | Collect a live snapshot from SEC and, with a key, Massive |

Use `docker compose ps` to check readiness and `docker compose logs -f backend` for backend logs. Run the startup command again to rebuild after source changes. `docker compose down` stops the stack and retains the SQLite and Qdrant volumes.

## Run and test locally

Use Python 3.14 for parity with Docker. From the repository root, create a backend virtual environment.

```bash
cd backend
python -m venv .venv
```

Activate it with `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in PowerShell. If PowerShell blocks activation, use `.\.venv\Scripts\python.exe` in place of `python` below.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Direct backend and frontend dependencies are pinned in `backend/requirements.txt`, `backend/requirements-dev.txt` and `frontend/requirements.txt`. Transitive packages are resolved from those pins and are not listed separately.

The suite uses [fixed provider responses](backend/tests/fixtures/README.md) and mocked OpenAI turns. It runs offline from `backend/` without services. Focus on `tests/test_company_snapshot.py`, `tests/test_fundamental_agent.py` or `tests/test_workflow.py` as needed.

To run FastAPI locally, set `DATABASE_PATH` to `data/investments.db` with `export DATABASE_PATH=data/investments.db` in Bash or `$env:DATABASE_PATH = "data/investments.db"` in PowerShell. This keeps SQLite under `backend/data/` when the root `.env` contains the Docker path.

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Check [API health](http://127.0.0.1:8000/health). The backend and CLI can run locally without Qdrant. For local UI work, install the pinned `frontend/requirements.txt` in a separate environment, set `BACKEND_URL=http://127.0.0.1:8000` in the shell, then run `python -m streamlit run app.py` from `frontend/`.

### Quality checks

With the backend environment active, run these checks from the repository root.

```bash
ruff check backend frontend
ruff format --check backend frontend
docker compose config --quiet
```

[GitHub Actions CI](.github/workflows/ci.yml) runs these checks and the full offline backend suite on Ubuntu with Python 3.14 on pushes, pull requests and manual runs. Use `ruff format backend frontend` to apply formatting separately.

## CLI and API verification

For `--risk` and `--fundamental-rag`, first run `docker compose up -d qdrant` from the repository root and configure the host Qdrant URL above. With live provider settings configured, run from `backend/`.

```bash
python -m app.cli AAPL
python -m app.cli "Apple Inc."
python -m app.cli AAPL --market-history
python -m app.cli AAPL --market
python -m app.cli AAPL --risk
python -m app.cli AAPL --fundamental
python -m app.cli AAPL --fundamental-rag
python -m app.cli AAPL --plain
```

`--market-history` requests 400 calendar days of Massive history ending on the observed close session. Inspect `market_indicators` for six dated results and individual limitations, and `issues` for acquisition failures or conflicts.

`--market` gathers that snapshot once and runs only the Market agent. The JSON contains `context` and `market`. Check `market.status`, `summary`, `claims` and any `limitations`. Partial and unavailable findings remain in the output with exit code `1`. All CLI modes are mutually exclusive.

`--risk` returns `context` and `risk` from one snapshot with market history and eligible 10-K search. Inspect `risk.risks` in priority order, statement verification, shared facts in `risk.claims`, `risk.limitations` and `risk.retrieval`. An empty result gives no assurance of safety.

`--plain` sends only the query with baseline prompts. `--fundamental` adds claims and verification labels to the snapshot. Check `fundamental.retrieval` after `--fundamental-rag` for search calls, index reuse, sources and limitations.

In a running Compose stack, use `docker compose exec -T backend python -m app.cli AAPL` from the repository root. For UTF-8 capture on Windows, set `PYTHONIOENCODING=utf-8`.

Compare the [API results](http://127.0.0.1:8000/docs) with the CLI. Both queries should resolve to AAPL, CIK `0000320193`. Check session and filing dates, sources and issues. Live values vary. See [HTTP status and CLI exit codes](docs/architecture.md#errors-and-partial-results).

## Contributing

Start with the [UC1 scope](docs/uc1.md) and [module map](docs/architecture.md#module-responsibility-map). Extend fixed-response tests for provider changes, record fixture sources and keep live calls outside automated tests. Follow the [verification requirements](AGENTS.md#verification) and record what you actually checked.
