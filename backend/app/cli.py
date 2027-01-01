"""Print the UC1 context, a standalone agent finding or a plain LLM baseline."""

import argparse
import json
import logging

from app.agents.fundamental_agent import FundamentalAgent
from app.agents.market_agent import MarketAgent
from app.agents.risk_agent import RiskAgent
from app.config import get_settings
from app.logging_config import configure_logging
from app.models.schemas import AnalysisRequest
from app.services.company_snapshot import SnapshotLookupError, get_company_snapshot_service
from app.services.llm_provider import LLMUnavailable
from app.services.plain_analysis import run_plain_analysis
from app.tools.sec_edgar import SecCatalogUnavailable

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    configure_logging(get_settings().log_level)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="US-listed company name or ticker")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--risk", action="store_true", help="Analyze downside exposures with eligible 10-K search"
    )
    modes.add_argument(
        "--market",
        action="store_true",
        help="Analyze historical market indicators and annual valuation context",
    )
    modes.add_argument(
        "--market-history",
        action="store_true",
        help="Include historical market indicators in the snapshot",
    )
    modes.add_argument(
        "--fundamental",
        action="store_true",
        help="Run the single-agent fundamental baseline without RAG",
    )
    modes.add_argument(
        "--fundamental-rag",
        action="store_true",
        help="Enable on-demand 10-K search during fundamental analysis",
    )
    modes.add_argument(
        "--plain",
        action="store_true",
        help="Run the plain LLM baseline without a snapshot, tools or retrieval",
    )
    args = parser.parse_args(argv)
    logger.info("CLI analysis started")
    if args.plain:
        return _run_plain(args.query)
    try:
        service = get_company_snapshot_service()
        if args.risk:
            snapshot, document = service.gather_with_document(
                args.query, include_market_history=True
            )
        elif args.fundamental_rag:
            snapshot, document = service.gather_with_document(args.query)
        elif args.market_history or args.market:
            snapshot = service.gather(args.query, include_market_history=True)
        else:
            snapshot = service.gather(args.query)
    except SnapshotLookupError as exc:
        print(
            json.dumps(
                {
                    "error": exc.code,
                    "message": str(exc),
                    "matches": [match.model_dump() for match in exc.matches],
                },
                indent=2,
            )
        )
        logger.info("CLI analysis finished exit=2 code=%s", exc.code)
        return 2
    except SecCatalogUnavailable as exc:
        print(json.dumps({"error": "catalog_unavailable", "message": str(exc)}, indent=2))
        logger.warning("CLI analysis finished exit=1 code=catalog_unavailable")
        return 1
    if not (args.fundamental or args.fundamental_rag or args.market or args.risk):
        print(snapshot.model_dump_json(indent=2))
        exit_code = int(any(issue.category != "stale" for issue in snapshot.issues))
        logger.info("CLI analysis finished exit=%s issues=%s", exit_code, len(snapshot.issues))
        return exit_code

    try:
        request = AnalysisRequest(subject=args.query, context=snapshot)
        if args.risk:
            finding = RiskAgent().run(request, document=document)
        elif args.market:
            finding = MarketAgent().run(request)
        elif args.fundamental_rag:
            finding = FundamentalAgent().run(request, rag=True, document=document)
        else:
            finding = FundamentalAgent().run(request)
    except LLMUnavailable as exc:
        print(json.dumps({"error": exc.code, "message": str(exc)}, indent=2))
        logger.warning("CLI analysis finished exit=1 code=%s", exc.code)
        return 1
    except RuntimeError as exc:
        print(json.dumps({"error": "llm_unconfigured", "message": str(exc)}, indent=2))
        logger.warning("CLI analysis finished exit=1 code=llm_unconfigured")
        return 1

    print(
        json.dumps(
            {
                "context": snapshot.model_dump(mode="json"),
                finding.agent: finding.model_dump(mode="json"),
            },
            indent=2,
        )
    )
    exit_code = int(
        finding.status != "complete" or any(issue.category != "stale" for issue in snapshot.issues)
    )
    logger.info(
        "CLI %s analysis finished exit=%s status=%s issues=%s",
        finding.agent,
        exit_code,
        finding.status,
        len(snapshot.issues),
    )
    return exit_code


def _run_plain(query: str) -> int:
    try:
        result = run_plain_analysis(query)
    except LLMUnavailable as exc:
        print(json.dumps({"error": exc.code, "message": str(exc)}, indent=2))
        logger.warning("CLI plain analysis finished exit=1 code=%s", exc.code)
        return 1
    except RuntimeError as exc:
        print(json.dumps({"error": "llm_unconfigured", "message": str(exc)}, indent=2))
        logger.warning("CLI plain analysis finished exit=1 code=llm_unconfigured")
        return 1
    print(result.model_dump_json(indent=2))
    logger.info("CLI plain analysis finished exit=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
