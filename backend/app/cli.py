"""Print the UC1 analysis context as JSON."""

import argparse
import json
import logging

from app.config import get_settings
from app.logging_config import configure_logging
from app.services.company_snapshot import SnapshotLookupError, get_company_snapshot_service
from app.tools.sec_edgar import SecCatalogUnavailable

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    configure_logging(get_settings().log_level)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="US-listed company name or ticker")
    args = parser.parse_args(argv)
    logger.info("CLI analysis started")
    try:
        snapshot = get_company_snapshot_service().gather(args.query)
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
    print(snapshot.model_dump_json(indent=2))
    exit_code = int(any(issue.category != "stale" for issue in snapshot.issues))
    logger.info("CLI analysis finished exit=%s issues=%s", exit_code, len(snapshot.issues))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
