"""Print the UC1 analysis context as JSON."""

import argparse
import json

from app.services.company_snapshot import SnapshotLookupError, get_company_snapshot_service
from app.tools.sec_edgar import SecCatalogUnavailable


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="US-listed company name or ticker")
    args = parser.parse_args(argv)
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
        return 2
    except SecCatalogUnavailable as exc:
        print(json.dumps({"error": "catalog_unavailable", "message": str(exc)}, indent=2))
        return 1
    print(snapshot.model_dump_json(indent=2))
    return int(any(issue.category != "stale" for issue in snapshot.issues))


if __name__ == "__main__":
    raise SystemExit(main())
