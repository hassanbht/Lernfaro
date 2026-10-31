"""Operator CLI for DeepTutor data-tree backup, verification, and restore.

Usage:
    python scripts/backup_restore.py backup  --source <data-dir>  --dest <backup-dir>
    python scripts/backup_restore.py verify  --backup <backup-dir>
    python scripts/backup_restore.py restore --backup <backup-dir> --dest <fresh-dir> [--dry-run]

Exit codes: 0 success; 2 configuration/safety error (bad paths, overlaps,
non-empty destinations); 3 integrity failure (damaged or incomplete backup).
The listing never prints file contents or secret values.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from deeptutor.services.ops.backup import (
    BackupError,
    create_backup,
    restore_backup,
    verify_backup,
)


def _print_counts(counts: dict) -> None:
    print(
        f"  files={counts.get('files', 0)} sqlite_databases={counts.get('sqlite_databases', 0)}"
        f" total={counts.get('total', 0)}"
    )


def cmd_backup(args: argparse.Namespace) -> int:
    summary = create_backup(Path(args.source), Path(args.dest))
    print("Backup complete and integrity-verified.")
    print(f"  backup: {summary['backup']}")
    print(f"  created_at: {summary['created_at']}")
    _print_counts(summary["counts"])
    print(f"  excluded patterns: {', '.join(summary['excludes'])}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    summary = verify_backup(Path(args.backup))
    print("Backup verification passed.")
    print(f"  entries checked: {summary['checked']}")
    _print_counts(summary["manifest_counts"])
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    summary = restore_backup(
        Path(args.backup),
        Path(args.dest),
        dry_run=bool(args.dry_run),
    )
    if summary.get("dry_run"):
        print("Restore dry-run passed; backup is complete and integrity-verified.")
        _print_counts(summary["counts"])
        return 0
    print("Restore complete and hash-verified against the backup manifest.")
    print(f"  destination: {summary['restore']}")
    _print_counts(summary["counts"])
    print(
        "  next step: apply store migrations explicitly (they do not run automatically),"
        " then run the application's own readiness checks."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    backup_parser = sub.add_parser("backup", help="back up the data tree (non-destructive)")
    backup_parser.add_argument(
        "--source", required=True, help="the application data directory (e.g. ./data)"
    )
    backup_parser.add_argument(
        "--dest", required=True, help="backup output directory (must not exist or be empty)"
    )
    backup_parser.set_defaults(func=cmd_backup)

    verify_parser = sub.add_parser("verify", help="verify an existing backup's integrity")
    verify_parser.add_argument(
        "--backup", required=True, help="backup directory containing manifest.json"
    )
    verify_parser.set_defaults(func=cmd_verify)

    restore_parser = sub.add_parser(
        "restore", help="restore a verified backup into a fresh directory"
    )
    restore_parser.add_argument(
        "--backup", required=True, help="backup directory containing manifest.json"
    )
    restore_parser.add_argument("--dest", required=True, help="fresh, empty restore destination")
    restore_parser.add_argument("--dry-run", action="store_true", help="verify only; do not copy")
    restore_parser.set_defaults(func=cmd_restore)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except BackupError as error:
        print(f"error: {error}", file=sys.stderr)
        return (
            3
            if "verification failed" in str(error) or "integrity check failed" in str(error)
            else 2
        )
    except KeyboardInterrupt:
        print("interrupted; no destination was completed", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
