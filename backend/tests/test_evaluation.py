"""Exercise the actual three analysis paths with fixed HTTP responses."""

import csv
import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from qdrant_client import QdrantClient

from app import cli, evaluation as ev
from app.config import get_settings
from app.models.schemas import DataIssue, FundamentalFinding
from app.rag.embeddings import DIMENSIONS
from app.rag.ingestion import ingest_document
from app.rag.retriever import QdrantRetriever
from app.tools import document_search as docs
from tests.test_company_snapshot import APPLE_FILING, FIXTURES, snapshot_api as snapshot_api
from tests.test_fundamental_rag import selected as selected

USAGE = {
    "input_tokens": 100,
    "input_tokens_details": {"cached_tokens": 30},
    "output_tokens": 20,
    "output_tokens_details": {"reasoning_tokens": 8},
    "total_tokens": 120,
}


@pytest.fixture
def offline(monkeypatch, selected):
    acquisitions, requests = [], []

    def gather(ticker):
        acquisitions.append(ticker)
        context, doc = [item.model_copy(deep=True) for item in selected]
        context.listing.ticker = context.instrument.ticker = (
            context.instrument_verification.ticker
        ) = ticker
        context.company.cik = context.listing.cik = doc.filing.cik = str(
            ev.COMPANIES.index(ticker)
        ).zfill(10)
        return context, doc

    service = SimpleNamespace(gather_with_document=gather)
    monkeypatch.setattr(ev, "get_company_snapshot_service", lambda: service)
    for name, value in dict(
        LLM_PROVIDER="openai",
        LLM_API_KEY="fixture-secret",
        LLM_MODEL="test-model",
        EMBEDDING_PROVIDER="openai",
        EMBEDDING_MODEL="text-embedding-3-small",
    ).items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()

    def post(url, **kwargs):
        body = kwargs["json"]
        requests.append(body)
        payload = answer(body) if "tools" in body else {"output_text": "Plain assessment"}
        return response(url, payload)

    monkeypatch.setattr(httpx, "post", post)
    yield service, acquisitions, requests
    get_settings.cache_clear()


def answer(body, claims=None):
    metrics = json.loads(body["input"][1]["content"].split("AnalysisContext:\n")[1])["metrics"]
    key = next(k for k, v in metrics.items() if v["metric"] == "net_profit_margin")
    return {
        "output_text": json.dumps(
            {
                "summary": "Review margins.",
                "selected_metrics": [key, "missing"],
                "claims": claims or [],
            }
        )
    }


def response(url, payload):
    return httpx.Response(200, json=payload, request=httpx.Request("POST", url))


def execute(path, *args, code=0):
    assert ev.main(["--output-dir", str(path), *args]) == code
    directory = next(path.iterdir())
    raw = (directory / "results.json").read_text(encoding="utf-8")
    assert "fixture-secret" not in raw and "Authorization" not in raw
    data = json.loads(raw)
    if data["runs"]:
        with (directory / "summary.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == len(data["runs"])
        assert [r["outcome"] for r in rows] == [r["metrics"]["outcome"] for r in data["runs"]]
    return data


def test_full_matrix(tmp_path, offline, monkeypatch):
    _, acquisitions, requests = offline
    original = ev.FundamentalAgent.run

    def run(self, request, *, rag, document):
        assert request.context.listing.ticker == request.subject
        assert request.context.financial_facts
        if rag:
            assert document.filing.cik == request.context.company.cik and document.html
            document.html = ""
        else:
            assert document is None
        finding = original(self, request, rag=rag, document=document)
        request.context.financial_facts.clear()
        return finding

    monkeypatch.setattr(ev.FundamentalAgent, "run", run)
    data = execute(tmp_path, "--live")
    assert acquisitions == ["AAPL", "NVDA", "MSFT", "GOOGL"]
    assert list(data["references"]) == acquisitions
    assert len(requests) == len(data["runs"]) == 36
    for i, (run, body) in enumerate(zip(data["runs"], requests)):
        row = run["metrics"]
        ticker = acquisitions[i // 9]
        repetition = i // 3 % 3
        assert (row["ticker"], row["variant"], row["repetition"]) == (
            ticker,
            ev.VARIANTS[(i + repetition) % 3],
            repetition + 1,
        )
        assert (
            row["search_required"]
            == ("tool_choice" in body)
            == (row["variant"] == "single_agent_rag")
        )
        assert row["model"] == "test-model" and row["prompt_revision"]
        assert row["llm_calls"] == 1 and row["total_tokens"] is None
        assert row["estimated_cost"] is None
        assert len(body["input"]) == 2
        if row["variant"] == "plain":
            assert "tools" not in body and "AnalysisContext" not in str(body)
            assert ticker in body["input"][1]["content"]
            assert row["snapshot_ms"] is None and row.get("verified") is None
            assert run["output"]["content"] == "Plain assessment"
        else:
            assert row["status"] == "partial" and row["outcome"] == "success"
            assert row["verified"] == row["unverified"] == 1
            assert row["snapshot_mismatches"] == 0 and row["deterministic_fallback"]
            assert row["profitability"] == "covered" and row["covered_dimensions"] == 1
            assert row["applicable_dimensions"] >= 1
            assert row["snapshot_ms"] == data["references"][ticker]["preflight"]["snapshot_ms"]


def test_preflight_and_authorization(tmp_path, offline):
    service, acquisitions, requests = offline
    for args in ([], ["--li"], ["--preflight", "--live"], ["--live", "--repetitions", "0"]):
        with pytest.raises(SystemExit):
            ev.main(["--output-dir", str(tmp_path), *args])
    assert not acquisitions
    gather = service.gather_with_document

    def acquire(ticker):
        context, doc = gather(ticker)
        if ticker == "MSFT":
            context.instrument = None
            context.issues.append(
                DataIssue(
                    component="instrument",
                    code="unconfirmed_instrument",
                    message="Missing exchange.",
                )
            )
        if ticker == "GOOGL":
            context.listing.ticker = "GOOG"
        return context, doc

    service.gather_with_document = acquire
    refs = execute(tmp_path, "--preflight", code=1)["references"]
    assert acquisitions == ev.COMPANIES and not requests
    apple = refs["AAPL"]["preflight"]
    assert apple["retrieval_eligible"] and apple["filing"]["form"] == "10-K"
    assert apple["facts"] and apple["indicators"] and apple["annual_pe"]
    assert refs["MSFT"]["preflight"]["message"] == "Missing exchange."
    assert refs["GOOGL"]["preflight"]["error_code"] == "ticker_mismatch"


def test_preflight_keeps_filing_when_instrument_check_fails(tmp_path, snapshot_api, monkeypatch):
    _, downloads, overrides = snapshot_api
    cover = (FIXTURES / "sec-apple-cover.html").read_text()
    overrides[APPLE_FILING] = httpx.Response(200, text=cover.replace("California", ""))
    monkeypatch.setattr(ev, "get_company_snapshot_service", cli.get_company_snapshot_service)
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: pytest.fail("Unexpected model call"))
    data = execute(tmp_path, "--preflight", "--companies", "AAPL", code=1)
    info = data["references"]["AAPL"]["preflight"]
    assert downloads.count(APPLE_FILING) == 1
    assert info["error_code"] == "unconfirmed_instrument" and not info["retrieval_eligible"]
    assert info["filing"]["report_date"] == "2024-09-28"


def test_continue_after_failures(tmp_path, offline, monkeypatch):
    service, _, _ = offline
    gather = service.gather_with_document

    def acquire(ticker):
        if ticker == "AAPL":
            raise RuntimeError("fixture-secret")
        return gather(ticker)

    service.gather_with_document = acquire
    attempts = []

    def post(url, **kwargs):
        attempts.append(url)
        if len(attempts) == 3:
            return response(url, {"output_text": "fixture-secret", "usage": USAGE})
        return response(
            url, answer(kwargs["json"]) if len(attempts) > 3 else {"output_text": "Plain"}
        )

    monkeypatch.setattr(httpx, "post", post)
    data = execute(tmp_path, "--live", "--companies", "AAPL", "NVDA", "--repetitions", "1", code=1)
    rows = [run["metrics"] for run in data["runs"]]
    assert [r["outcome"] for r in rows] == [
        "success",
        "blocked",
        "blocked",
        "success",
        "error",
        "success",
    ]
    assert len(attempts) == 4
    assert rows[1]["error_code"] == "snapshot_error" and rows[1]["agent_ms"] is None
    assert rows[4]["error_code"] == "invalid_structured_output" and rows[4]["total_tokens"] == 120


def test_rag_usage_and_evidence(tmp_path, offline, monkeypatch):
    client = QdrantClient(":memory:")
    monkeypatch.setattr(docs, "ingest_document", lambda doc: ingest_document(doc, client=client))
    monkeypatch.setattr(docs, "QdrantRetriever", lambda: QdrantRetriever(client=client))

    def post(url, **kwargs):
        body = kwargs["json"]
        items = body["input"]
        if url.endswith("/embeddings"):
            return response(
                url,
                {
                    "usage": {"total_tokens": 10},
                    "data": [
                        {"index": i, "embedding": [1.0] + [0.0] * (DIMENSIONS - 1)}
                        for i in range(len(items))
                    ],
                },
            )
        if len(items) == 2:
            args = [
                ("get_financial_indicator", {"metric": "net_profit_margin"}),
                ("get_financial_indicator", {}),
                ("search_company_documents", {"query": "Supply risks?"}),
            ]
            payload = {
                "output": [
                    {
                        "type": "function_call",
                        "name": name,
                        "call_id": str(i),
                        "arguments": json.dumps(arg),
                    }
                    for i, (name, arg) in enumerate(args)
                ]
            }
        else:
            doc = json.loads(items[-1]["output"])["passages"][0]["evidence_id"]
            payload = answer(
                body,
                [
                    {
                        "kind": "fact",
                        "statement": "Supply risks.",
                        "metric_refs": [],
                        "evidence_ids": [doc, "ev_" + "f" * 16],
                    }
                ],
            )
        return response(url, dict(payload, usage=USAGE))

    monkeypatch.setattr(httpx, "post", post)
    prices = tmp_path / "prices.json"
    prices.write_text(
        json.dumps(
            {
                "as_of": "2026-01-01",
                "currency": "USD",
                "models": {
                    "test-model": {"input": 2, "cached_input": 1, "output": 5},
                    "text-embedding-3-small": {"embedding": 3},
                },
            }
        )
    )
    data = execute(
        tmp_path / "out",
        "--live",
        "--companies",
        "AAPL",
        "--variants",
        "single_agent_rag",
        "--repetitions",
        "2",
        "--prices",
        str(prices),
    )
    client.close()
    first, second = data["runs"]
    assert first["metrics"]["index_reused"] is False
    row = second["metrics"]
    assert row["index_reused"] and row["index_version"]
    assert row["llm_calls"] == 2 and row["embedding_calls"] == 1 and row["embedding_tokens"] == 10
    assert row["input_tokens"] == 200 and row["cached_input_tokens"] == 60
    assert row["total_tokens"] == 240 and row["reasoning_tokens"] == 16
    assert row["estimated_cost"] == pytest.approx((140 * 2 + 60 + 40 * 5 + 10 * 3) / 1e6)
    assert (
        row["financial_requests"] == 2 and row["financial_executions"] == row["rejected_calls"] == 1
    )
    assert row["search_requests"] == row["search_executions"] == 1
    assert row["passages"] == row["unique_passages"] == 3
    assert row["unique_cited_passages"] == row["unknown_citations"] == 1
    search = second["searches"][0]
    passage = search["passages"][0]
    assert search["query"] == "Supply risks?" and passage["rank"] == 1 and passage["text"]
    assert passage["evidence"]["locator"] and passage["score"] == 1
    assert second["document_citations"][0]["ids"][0] == passage["evidence"]["evidence_id"]
    ev._cost(row, ev.Prices(as_of="2026-01-01", currency="USD", models={}))
    assert row["estimated_cost"] is None


def test_snapshot_consistency(tmp_path, offline):
    service, _, _ = offline
    snapshot, doc = service.gather_with_document("AAPL")
    service.gather_with_document = lambda ticker: (snapshot, doc)
    run = execute(
        tmp_path,
        "--live",
        "--companies",
        "AAPL",
        "--variants",
        "single_agent",
        "--repetitions",
        "1",
    )["runs"][0]
    assert run["snapshot_discrepancies"]["missing_references"] == ["missing"]
    finding = FundamentalFinding.model_validate(run["output"])
    fact = finding.claims[0]
    assert fact.result.inputs and fact.evidence_ids
    assert any(item.value == 391035000000 for item in fact.result.inputs)
    row = {}
    original = fact.result
    for changed in (
        {"value": original.value + Decimal("0.000000000001")},
        {"period_end": None},
        {"metric": "operating_margin"},
    ):
        fact.result = original.model_copy(update=changed)
        ev._assess(row, finding, snapshot)
        assert row["snapshot_mismatches"] == 1 and row["profitability"] == "available"
    fact.metric_refs = ["foreign"]
    assert ev._assess(row, finding, snapshot)["verified_discrepancies"] == [
        {"ref": "foreign", "issue": "missing"}
    ]


def test_missing_usage_is_not_zero():
    call = {
        "model": "demo",
        "prompt_revision": "v1",
        "usage": {"input_tokens": 10, "output_tokens": 5, "cached_input_tokens": 0},
    }
    trace = ev.Observations(completions=[call], embedding_tokens=[0, None])
    row = {}
    ev._usage(row, trace)
    assert row["total_tokens"] == 15 and row["cached_input_tokens"] == 0
    assert row["reasoning_tokens"] is None and row["embedding_tokens"] is None
    trace.completions.append(dict(call, usage={}))
    ev._usage(row, trace)
    assert row["llm_calls"] == 2 and row["total_tokens"] is None and row["input_tokens"] is None


def test_interrupt_keeps_completed_analysis(tmp_path, offline, monkeypatch):
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(ev.FundamentalAgent, "run", interrupt)
    with pytest.raises(KeyboardInterrupt):
        ev.main(["--live", "--output-dir", str(tmp_path)])
    directory = next(tmp_path.iterdir())
    assert len(json.loads((directory / "results.json").read_text(encoding="utf-8"))["runs"]) == 1
    assert len((directory / "summary.csv").read_text(encoding="utf-8-sig").splitlines()) == 2
