"""Command line entry point for ingestion.

Examples (run from the project folder):
    python -m finsight.ingest                     # all PDFs, with embeddings and ChromaDB
    python -m finsight.ingest --skip-embeddings   # only pages and chunks (fast check)
    python -m finsight.ingest --only Infosys TCS
"""

from __future__ import annotations

import argparse
import json
import sys

from finsight.config import load_settings
from finsight.ingestion.pipeline import run_ingestion
from finsight.logging_setup import setup_logging


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest annual report PDFs.")
    parser.add_argument("--skip-embeddings", action="store_true", help="only extract and chunk")
    parser.add_argument("--only", nargs="+", metavar="COMPANY", help="ingest only these companies")
    args = parser.parse_args(argv)

    settings = load_settings()
    setup_logging(settings.log_level)
    reports = run_ingestion(settings, skip_embeddings=args.skip_embeddings, only=args.only)

    summary = [
        {k: getattr(r, k) for k in ("company", "fiscal_year", "status", "pages", "usable_pages", "chunks", "stored", "message")}
        | {"broken_font_repaired": r.cleanup.get("broken_font", False),
           "warnings_after_cleanup": r.quality_after.get("warnings", [])}
        for r in reports
    ]
    print(json.dumps(summary, indent=2))
    return 0 if all(r.status in {"ok", "missing"} for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
