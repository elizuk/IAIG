"""Run a paired UC1 experiment. Only --live enables paid analysis."""

import argparse
import csv
import json
import re
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from time import perf_counter

from pydantic import BaseModel, Field

from app.agents.fundamental_agent import FundamentalAgent
from app.config import DEFAULT_OPENAI_MODEL, get_settings
from app.models.schemas import AnalysisRequest, FinancialIndicator
from app.observations import Observations, current_run
from app.services.claim_verification import metric_lookup
from app.services.company_snapshot import SnapshotLookupError, get_company_snapshot_service
from app.services.llm_provider import LLMUnavailable
from app.services.plain_analysis import run_plain_analysis
from app.tools.document_search import DOCUMENT_TOOL, DocumentSearch
from app.tools.financial_tools import FINANCIAL_INDICATOR_TOOL
from app.tools.sec_edgar import SecCatalogUnavailable

COMPANIES = ["AAPL", "NVDA", "MSFT", "GOOGL"]
VARIANTS = ["plain", "single_agent", "single_agent_rag"]
DIMENSIONS = {
    "growth": {"revenue_growth_yoy", "net_income_change", "operating_income_change"},
    "profitability": {"operating_margin", "net_profit_margin"},
    "cash_generation": {"free_cash_flow", "free_cash_flow_margin"},
    "financial_health": {"current_ratio", "debt_to_equity", "net_debt", "total_debt"},
    "valuation": {"annual_pe"},
}


class Rates(BaseModel, extra="forbid", allow_inf_nan=False):
    input: float | None = Field(None, ge=0)
    cached_input: float | None = Field(None, ge=0)
    output: float | None = Field(None, ge=0)
    embedding: float | None = Field(None, ge=0)


class Prices(BaseModel, extra="forbid"):
    as_of: date
    currency: str = Field(pattern="^[A-Z]{3}$")
    models: dict[str, Rates]


def _total(values):
    return None if None in values else sum(values)


def _cost(row, prices):
    """Rates per million tokens. Cached tokens are a subset of input."""
    rates = prices.models if prices else {}
    llm = rates.get(row["model"])
    embedding = rates.get(row["embedding_model"])
    costs = dict.fromkeys(("input_cost", "cached_input_cost", "output_cost", "embedding_cost"))
    inputs, cached = row["input_tokens"], row["cached_input_tokens"]
    if llm and inputs is not None and cached is not None and 0 <= cached <= inputs:
        if llm.input is not None:
            costs["input_cost"] = (inputs - cached) * llm.input / 1e6
        if not cached or llm.cached_input is not None:
            costs["cached_input_cost"] = cached * (llm.cached_input or 0) / 1e6
    if llm and llm.output is not None and row["output_tokens"] is not None:
        costs["output_cost"] = row["output_tokens"] * llm.output / 1e6
    if not row["embedding_calls"]:
        costs["embedding_cost"] = 0
    elif embedding and embedding.embedding is not None and row["embedding_tokens"] is not None:
        costs["embedding_cost"] = row["embedding_tokens"] * embedding.embedding / 1e6
    row.update(
        costs,
        estimated_cost=_total(costs.values()),
        currency=prices.currency if prices else None,
        pricing_date=prices.as_of.isoformat() if prices else None,
    )


def _usage(row, trace):
    calls = trace.completions
    row.update(
        llm_calls=len(calls),
        embedding_calls=len(trace.embedding_tokens),
        embedding_tokens=_total(trace.embedding_tokens),
    )
    if calls:
        row.update(model=calls[0]["model"], prompt_revision=calls[0]["prompt_revision"])
    for key in (
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_tokens",
        "total_tokens",
    ):
        row[key] = _total([c["usage"].get(key) for c in calls]) if calls else None
    if row["total_tokens"] is None:
        row["total_tokens"] = _total([row["input_tokens"], row["output_tokens"]])

    financial = [t for t in trace.tools if t["name"] == FINANCIAL_INDICATOR_TOOL["name"]]
    passages = [p for search in trace.searches for p in search["passages"]]
    returned = {p["evidence"]["evidence_id"] for p in passages}
    cited = set()
    for claim in trace.document_citations:
        cited.update(claim["ids"])
        claim["unretrieved_ids"] = sorted(set(claim["ids"]) - returned)
    row.update(
        financial_requests=len(financial),
        financial_executions=sum(not t["error"] for t in financial),
        search_requests=sum(t["name"] == DOCUMENT_TOOL["name"] for t in trace.tools),
        search_executions=sum(s["executed"] for s in trace.searches),
        rejected_calls=sum(
            t["status"] == "duplicate_query"
            or t["error"] in {"unknown_tool", "tool_limit", "invalid_arguments", "search_limit"}
            for t in trace.tools
        ),
        passages=len(passages),
        unique_passages=len(returned),
        unique_cited_passages=len(cited & returned),
        unknown_citations=len(cited - returned),
    )
    if trace.searches and trace.searches[0]["executed"]:
        row.update(
            index_version=trace.searches[0]["version"], index_reused=trace.searches[0]["reused"]
        )


def _assess(row, finding, snapshot):
    original = metric_lookup(snapshot)
    available = {
        m.metric
        for m in original.values()
        if isinstance(m, FinancialIndicator) and m.status == "available"
    }
    counts = Counter(c.verification for c in finding.claims)
    missing = {ref for claim in finding.claims for ref in claim.metric_refs if ref not in original}
    covered = set()
    mismatches = []
    for claim in finding.claims:
        if claim.verification != "verified":
            continue
        ref = claim.metric_refs[0] if len(claim.metric_refs) == 1 else None
        result = original.get(ref)
        # Compare original typed values, periods and inputs, never the display string.
        if result is None or result != claim.result:
            mismatches.append({"ref": ref, "issue": "missing" if result is None else "mismatch"})
        elif isinstance(result, FinancialIndicator):
            covered.add(result.metric)
    for name, metrics in DIMENSIONS.items():
        row[name] = (
            "covered"
            if covered & metrics
            else "available"
            if available & metrics
            else "unavailable"
        )
    report = finding.retrieval
    row.update(
        status=finding.status,
        verified=counts["verified"],
        unchecked=counts["unchecked"],
        unverified=counts["unverified"],
        limitations=len(finding.limitations) + (len(report.limitations) if report else 0),
        summary_returned=finding.summary.startswith("Model summary (not independently verified)"),
        deterministic_fallback=finding.summary.startswith(
            "Model summary withheld. Deterministic fallback"
        ),
        covered_dimensions=sum(row[k] == "covered" for k in DIMENSIONS),
        applicable_dimensions=sum(row[k] != "unavailable" for k in DIMENSIONS),
        missing_references=len(missing),
        snapshot_mismatches=len(mismatches) if counts["verified"] else None,
    )
    if report:
        row.update(index_version=report.version, index_reused=report.index_reused)
    return {"missing_references": sorted(missing), "verified_discrepancies": mismatches}


def _elapsed(start):
    return round((perf_counter() - start) * 1000, 3)


def _acquire(ticker):
    trace = Observations()
    start = perf_counter()
    info = {"ticker": ticker, "retrieval_eligible": False, "error_code": None}
    snapshot = document = None
    try:
        with current_run.set(trace):
            snapshot, document = get_company_snapshot_service().gather_with_document(ticker)
    except SnapshotLookupError as exc:
        info.update(error_code=exc.code, message=str(exc))
    except SecCatalogUnavailable:
        info.update(error_code="catalog_unavailable", message="SEC listing catalog unavailable.")
    except Exception:
        info.update(error_code="snapshot_error", message="Could not acquire the shared snapshot.")
    info["snapshot_ms"] = _elapsed(start)
    if snapshot:
        cover = snapshot.instrument_verification
        pe = snapshot.annual_pe
        info.update(
            name=snapshot.company.name,
            cik=snapshot.company.cik,
            exchange=snapshot.listing.exchange,
            resolved_ticker=snapshot.listing.ticker,
            snapshot_timestamp=snapshot.gathered_at.isoformat(),
            verification=cover.status if cover else None,
            filing=document.filing.model_dump(mode="json") if document else trace.filing,
            single_common_class=cover.single_common_class if cover else None,
            facts=[
                f.model_dump(mode="json", include={"metric", "fiscal_year", "period_end"})
                for f in snapshot.financial_facts
            ],
            indicators=[
                i.model_dump(
                    mode="json",
                    include={"metric", "period_end", "comparison_period_end", "status", "reason"},
                )
                for i in snapshot.indicators()
            ],
            annual_pe=pe.status if pe else None,
            issues=[i.model_dump(mode="json") for i in snapshot.issues],
        )
        if (
            snapshot.listing.ticker != ticker
            or (snapshot.instrument and snapshot.instrument.ticker != ticker)
            or (cover and cover.ticker != ticker)
        ):
            info.update(
                error_code="ticker_mismatch", message="Resolved ticker differs from request."
            )
        elif not snapshot.instrument or not cover or cover.status != "confirmed":
            issue = next((i for i in snapshot.issues if i.component == "instrument"), None)
            info.update(
                error_code=issue.code if issue else "instrument_unverified",
                message=issue.message if issue else "Instrument not verified.",
            )
        else:
            info["retrieval_eligible"] = DocumentSearch(snapshot, document).document is not None
    return info, snapshot, document


def _attempt(config, ticker, variant, repetition, info, snapshot, document, prices):
    plain = variant == "plain"
    rag = variant == "single_agent_rag"
    row = dict(
        experiment_id=config["experiment_id"],
        ticker=ticker,
        variant=variant,
        repetition=repetition,
        timestamp=datetime.now(UTC).isoformat(),
        model=config["model"],
        embedding_model=config["embedding_model"] if rag else None,
        search_required=rag and info["retrieval_eligible"],
        prompt_revision=None,
        snapshot_timestamp=None if plain else info.get("snapshot_timestamp"),
        filing_accession=None if plain else (info.get("filing") or {}).get("accession_number"),
        snapshot_ms=None if plain else info["snapshot_ms"],
        agent_ms=None,
        end_to_end_ms=None,
        outcome="blocked",
        status=None,
        error_category=None,
        error_code=None,
        message=None,
    )
    trace = Observations()
    detail = {
        "metrics": row,
        "output": None,
        "snapshot_discrepancies": None,
        "calls": trace.completions,
        "tools": trace.tools,
        "searches": trace.searches,
        "embedding_batches": trace.embedding_tokens,
    }
    if not plain and info["error_code"]:
        row.update(
            error_category="snapshot", error_code=info["error_code"], message=info["message"]
        )
    else:
        start = perf_counter()
        try:
            with current_run.set(trace):
                if plain:
                    result = run_plain_analysis(ticker)
                else:
                    request = AnalysisRequest(
                        subject=ticker, context=snapshot.model_copy(deep=True)
                    )
                    result = FundamentalAgent().run(
                        request,
                        rag=rag,
                        document=document.model_copy(deep=True) if rag and document else None,
                    )
            row["agent_ms"] = _elapsed(start)
            detail["output"] = result.model_dump(mode="json")
            if not plain:
                detail["snapshot_discrepancies"] = _assess(row, result, snapshot)
            row["outcome"] = "success"
        except LLMUnavailable as exc:
            row.update(
                outcome="error",
                error_category="model",
                error_code=exc.code,
                message="Model request or response failed.",
            )
        except Exception:
            row.update(
                outcome="error",
                error_category="execution",
                error_code="analysis_error",
                message="Analysis could not be completed.",
            )
        if row["agent_ms"] is None:
            row["agent_ms"] = _elapsed(start)
        row["end_to_end_ms"] = round(row["agent_ms"] + (row["snapshot_ms"] or 0), 3)
    detail["document_citations"] = trace.document_citations
    _usage(row, trace)
    _cost(row, prices)
    return detail


def _checkpoint(directory, data):
    temporary = directory / "results.tmp"
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(directory / "results.json")
    rows = [run["metrics"] for run in data["runs"]]
    if rows:
        fields = dict.fromkeys(key for row in rows for key in row)
        with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(fields))
            writer.writeheader()
            writer.writerows(rows)
        temporary.replace(directory / "summary.csv")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true", help="Check SEC and market data only")
    mode.add_argument("--live", action="store_true", help="Allow paid model requests")
    parser.add_argument("--companies", nargs="+", type=str.upper, default=COMPANIES)
    parser.add_argument("--variants", nargs="+", choices=VARIANTS, default=VARIANTS)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--prices", type=Path, help="Dated per-million token rates in JSON")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "evaluation" / "results",
    )
    args = parser.parse_args(argv)
    if args.repetitions < 1 or any(
        not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", t) for t in args.companies
    ):
        parser.error("Use exact tickers and positive repetitions.")
    if any(len(set(items)) != len(items) for items in (args.companies, args.variants)):
        parser.error("Duplicate companies or variants.")
    try:
        prices = Prices.model_validate_json(args.prices.read_bytes()) if args.prices else None
    except OSError, ValueError:
        parser.error("Cannot read or validate the price file.")
    settings = get_settings()
    experiment = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    directory = args.output_dir / experiment
    directory.mkdir(parents=True)
    print(directory, flush=True)
    config = dict(
        experiment_id=experiment,
        preflight=args.preflight,
        companies=args.companies,
        variants=args.variants,
        repetitions=args.repetitions,
        llm_provider=settings.llm_provider.strip(),
        embedding_provider=settings.embedding_provider.strip(),
        model=settings.llm_model.strip() or DEFAULT_OPENAI_MODEL,
        embedding_model=settings.embedding_model.strip(),
        prices=prices.model_dump(mode="json") if prices else None,
    )
    data = {"config": config, "references": {}, "runs": []}
    failed = False
    for ticker in args.companies:
        info, snapshot, document = _acquire(ticker)
        data["references"][ticker] = {
            "preflight": info,
            "snapshot": snapshot.model_dump(mode="json") if snapshot and args.live else None,
        }
        _checkpoint(directory, data)
        if args.preflight:
            print(json.dumps(info, indent=2))
            failed |= bool(info["error_code"])
            continue
        for index in range(args.repetitions):
            offset = index % len(args.variants)
            for variant in args.variants[offset:] + args.variants[:offset]:
                run = _attempt(config, ticker, variant, index + 1, info, snapshot, document, prices)
                data["runs"].append(run)
                _checkpoint(directory, data)
                outcome = run["metrics"]["outcome"]
                failed |= outcome != "success"
                print(ticker, variant, index + 1, outcome, flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
