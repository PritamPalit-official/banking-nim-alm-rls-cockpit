"""CLI script to refresh and persist multi-quarter historical FDIC Call Report snapshots."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bankkit.config import DEFAULT_FDIC_REPDTES, FDIC_SNAPSHOT_PATH  # noqa: E402
from bankkit.fdic_api import refresh_fdic_multi_quarter_snapshot  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Refresh multi-quarter FDIC Call Report snapshot JSON.")
    parser.add_argument(
        "--quarters",
        type=str,
        default=",".join(DEFAULT_FDIC_REPDTES),
        help="Comma-separated FDIC REPDTE dates (YYYYMMDD).",
    )
    parser.add_argument("--limit", type=int, default=80, help="Institutions per quarter.")
    parser.add_argument("--live", action="store_true", help="Attempt live FDIC BankFind API fetch first.")
    parser.add_argument(
        "--offline-fallback",
        action="store_true",
        help="Gracefully fall back to deterministic offline MockTransport if live fetch fails.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=FDIC_SNAPSHOT_PATH,
        help="Destination JSON path.",
    )
    args = parser.parse_args(argv)

    repdtes = [q.strip() for q in args.quarters.split(",") if q.strip()]
    snapshot = refresh_fdic_multi_quarter_snapshot(
        repdtes=repdtes,
        limit=args.limit,
        live=args.live,
        offline_fallback=args.offline_fallback or not args.live,
        output_path=args.output,
    )
    print(
        json.dumps(
            {
                "status": "ok",
                "output": str(args.output),
                "source_mode": snapshot["source_mode"],
                "quarters_persisted": snapshot["quarters_persisted"],
                "total_records": snapshot["total_records"],
                "unique_institutions": snapshot["unique_institutions"],
                "mapped_fact_rows": snapshot["mapped_fact_rows"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
