#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only inventory of a reading store: recorded format versus file name versus actual content.

Usage - always run with the project venv's python (the system python lacks the dependencies):

    ./venv/Scripts/python.exe scripts/reading_inventory.py --store-root /path/to/reading
    ./venv/Scripts/python.exe scripts/reading_inventory.py --store-root /path/to/reading --format json
    ./venv/Scripts/python.exe scripts/reading_inventory.py --store-root /path/to/reading \\
        --format json --output /somewhere/else/inventory.json

``--store-root`` is required and is never defaulted: pass the folder that holds the material directories
and ``_catalog.sqlite3`` (for a running installation that is the ``reading`` feature folder of the
workspace). Nothing is searched for.

The inventory never writes to, renames, moves, repairs, reclassifies or deletes anything in the store;
the catalog is opened with SQLite ``mode=ro``. Creating the report is the only side effect: it goes to
standard output, or with ``--output`` to a NEW file that must lie outside the store.

Exit status: 0 the scan completed; 1 it completed but could not read part of the store (see the report's
errors); 2 invalid invocation (no root, root missing, refused root or destination).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from deeptutor.reading.inventory import (  # noqa: E402
    InventoryError,
    format_text,
    inventory_store,
    write_report,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only inventory of reading-store originals: classify each record's recorded "
            "format, file extension and verified content. Changes nothing."
        ),
    )
    parser.add_argument(
        "--store-root",
        required=True,
        metavar="DIR",
        help="the reading store folder to inventory (required; there is no default)",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json", "jsonl"),
        default="text",
        help="text summary (default), one JSON document, or JSON Lines (entries, then a summary)",
    )
    parser.add_argument(
        "--output",
        metavar="FILE",
        help="write the report to a NEW file outside the store instead of standard output",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        report = inventory_store(args.store_root)
        if args.format == "json":
            text = report.to_json() + "\n"
        elif args.format == "jsonl":
            text = "\n".join(report.iter_jsonl()) + "\n"
        else:
            text = format_text(report, root_label=Path(args.store_root).name or "<root>")
        if args.output:
            written = write_report(text, args.output, args.store_root)
            print(
                f"report written to {written.name} (outside the store); the store was not changed"
            )
        else:
            try:
                sys.stdout.reconfigure(errors="replace")
            except Exception:  # noqa: BLE001 - a stream without reconfigure is fine
                pass
            sys.stdout.write(text)
    except InventoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 1 if report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
