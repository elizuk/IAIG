# Investment Assistant (IAIG)

IAIG is the TEG project for [UC1 company investment analysis](docs/uc1.md). The user supplies one input, a US-listed company's name or ticker. The target is a sourced report that suggests an investment horizon and assesses risk and potential attractiveness.

**Available today.** FastAPI and the CLI return the same `AnalysisContext` for a verified common stock listing. It includes a dated close, up to three fiscal years of facts, profitability and year-over-year changes, cash flow, financial health and annual P/E. Check `issues` and each indicator's status and evidence before using the results. Streamlit shows backend connectivity.

**Planned.** Agent analysis, document retrieval, report generation and saved analysis history. See the [current and target architecture](docs/architecture.md).

## Documentation

| Document | What it covers |
| --- | --- |
| [UC1 scope](docs/uc1.md) | User problem, GenAI role, report requirements and acceptance criteria |
| [Architecture](docs/architecture.md) | Acquisition flow, modules, data contracts, errors and limitations |
| [Evaluation](docs/evaluation.md) | Shared result format and the first reference cases |
| [Provider fixtures](backend/tests/fixtures/README.md) | Sources and expected values for the recorded test case |
| [Contributor instructions](AGENTS.md) | Repository rules and required checks |
| [Coding-agent report](AGENTS_REPORT.md) | Historical account of agent use |

## Configure

Startup, health checks and automated backend tests require no provider credentials. For live acquisition, copy [`.env.example`](.env.example) to `.env` in the repository root and fill in the relevant settings. Keep the local file out of Git.

| Setting | When to set it |
| --- | --- |
| `SEC_USER_AGENT` | Before live SEC requests. Use the team's name and a real contact email for the HTTP User-Agent. Public EDGAR endpoints require no API key. |
| `MARKET_DATA_API_KEY` | To include a live closing price. Supply a Massive key with access to US stock daily bars. Annual P/E also requires access to stock splits. With an empty value, a verified instrument can still return SEC financial facts and a `missing_api_key` issue. |
| `LOG_LEVEL` | Optional. Defaults to `INFO`. Logs record operation names, CIKs, error codes, model settings, latency and token counts. They do not record API keys, the SEC contact header, prompt text or completion text. |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` | Set `LLM_PROVIDER=openai` and an OpenAI API key for live completions. `LLM_MODEL` defaults to `gpt-6.2-sol`. Completions use a 30-second timeout, 4096 max output tokens and medium reasoning effort. Temperature is omitted because GPT-6.2 Sol with reasoning does not accept a custom value. Leave the provider and key empty for startup, health checks and automated tests. |
| `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL` | Reserved for future retrieval. Leave them empty for current usage. |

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
python -m pytest
```

Direct backend and frontend dependencies are pinned in `backend/requirements.txt`, `backend/requirements-dev.txt` and `frontend/requirements.txt`. Transitive packages are resolved from those pins and are not listed separately.

Run the suite from `backend/`. After dependency installation it needs no provider credentials, network requests or running services. It exercises FastAPI and the CLI with [recorded provider responses](backend/tests/fixtures/README.md). LLM provider tests mock OpenAI Responses API payloads, including timeouts and invalid structured output. Fundamental agent tests cover complete and incomplete snapshots with mocked completions. Run `python -m pytest tests/test_company_snapshot.py` for acquisition, `python -m pytest tests/test_fundamental_agent.py` for the Fundamental agent and `python -m pytest tests/test_workflow.py` for the LangGraph scaffold.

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

With the live provider settings configured, run from `backend/`.

```bash
python -m app.cli AAPL
python -m app.cli "Apple Inc."
python -m app.cli AAPL --fundamental
python -m app.cli AAPL --plain
```

In a running Compose stack, use `docker compose exec -T backend python -m app.cli AAPL` from the repository root. The CLI runs independently of the HTTP server. `--fundamental` gathers the same snapshot, then runs the single-agent Fundamental baseline without RAG. `--plain` asks the model using only the company name or ticker. Both LLM paths need `LLM_PROVIDER=openai` and `LLM_API_KEY`. The default snapshot command still runs without an LLM key. On Windows, set `PYTHONIOENCODING=utf-8` in the CLI process when capturing output that a reader expects in UTF-8.

For HTTP, use the [interactive API docs](http://127.0.0.1:8000/docs) or the lookup and snapshot URLs in the Compose table. Check that the name and ticker resolve to CIK `0000320193` and ticker `AAPL`. In the snapshot, check the instrument, close and session date, fiscal periods, sources and `issues`. Live prices and latest filings vary. The offline integration test covers the same paths, including ambiguous lookup and partial results. See [HTTP status and CLI exit codes](docs/architecture.md#errors-and-partial-results).

## Contributing

Start with the [UC1 scope](docs/uc1.md) and [module map](docs/architecture.md#module-responsibility-map). Trace the route or CLI through the acquisition service to the relevant provider or normalizer. For provider changes, extend fixed-response tests for both success and the affected failure. Record the source for new fixtures and keep live calls outside automated tests. Follow the [verification requirements](AGENTS.md#verification) and record what you actually checked.
