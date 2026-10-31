"""Non-destructive backup, verify, and restore for DeepTutor's mixed data tree.

The product persists data in a mixed architecture: a single ``data`` tree that
holds JSON settings/metadata, per-account workspaces, knowledge bases, task
state and per-account SQLite databases (workspace/learning/cron stores, the
MarginNote 4 device store, reading catalogs, ...), plus — where deployed — a
PocketBase sidecar whose files also live under ``data``.  PostgreSQL holds the
account/security foundation (Phase 4.6) but is not the authoritative store for
those tree-resident domains yet, so this tool backs up the *tree*, not the
database server, and never claims more than it does.

Guarantees implemented here:

- Non-destructive: the source tree is opened read-only and never modified.
- Consistency: SQLite databases are snapshotted through the SQLite online
  backup API (a consistent committed state), not a blind file copy of a live
  database; their ``-wal``/``-shm`` sidecar files are excluded from the copy
  set because they belong to the live database, not to the snapshot.
- Inventory: every backed-up file is recorded in ``manifest.json`` with its
  relative path, byte size, and SHA-256 content hash.
- Integrity: a backup is "successful" only after every written file re-hashes
  equal to its manifest entry and the manifest itself verifies.
- Bounded scope: disposable caches/temp trees are excluded by default and the
  exclusion list is recorded in the manifest; no cache file is silently
  mixed into the recovery set as if it were durable data.
- Safety: refuses to write the backup inside the source tree, refuses to
  overwrite an existing backup, and restores only into a fresh, empty
  destination after verifying the backup's full integrity.

Deployment operators may alternatively run a full ``pg_dump`` for the
PostgreSQL server itself; this module does not replace that for
database-internal objects such as indexes.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from typing import Any

MANIFEST_FORMAT = "deeptutor-backup"
MANIFEST_VERSION = 1
MANIFEST_NAME = "manifest.json"

#: Excluded from backup by default: derived caches and process-local state whose
#: loss never violates the documented recovery contract. Recorded in the
#: manifest so a restore can show what was intentionally skipped.
DEFAULT_EXCLUDES: tuple[str, ...] = (
    "parse_cache/",
    "memory/trace/",
    "user/.runtime/",
    "user/logs/",
    "__pycache__/",
    "*.pyc",
    "*.tmp",
    "*.temp",
    "*.pid",
    "*.lock",
)

#: File suffixes treated as SQLite databases (snapshotted via the online backup
#: API and excluded from plain copying). Anything matching these suffixes MUST
#: open as SQLite or the backup fails explicitly rather than blurring the
#: integrity contract.
SQLITE_SUFFIXES = frozenset({".db", ".sqlite", ".sqlite3"})


class BackupError(RuntimeError):
    """Raised for configuration, safety, or integrity failures.

    Messages describe counts and paths relevant to the operation but never
    print file contents or secret values.
    """


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_excluded(relative_path: str, patterns: tuple[str, ...] | list[str]) -> bool:
    """Whether ``relative_path`` (posix separators) matches an exclusion.

    A ``dir/`` pattern excludes everything below that directory; plain
    ``fnmatch`` patterns match the path itself.
    """
    normalized = relative_path.replace(os.sep, "/")
    for pattern in patterns:
        prefix = pattern.replace(os.sep, "/")
        if prefix.endswith("/"):
            if normalized.startswith(prefix):
                return True
        elif fnmatch.fnmatch(normalized, prefix):
            return True
    return False


def is_sqlite_sidecar(relative_path: str) -> bool:
    """Whether a path is a live SQLite WAL/SHM sidecar (``db-wal``, ``db-shm``)."""
    normalized = relative_path.replace(os.sep, "/").lower()
    return normalized.endswith(("-wal", "-shm", ".wal", ".shm"))


def collect_source_files(source_root: Path, excludes: tuple[str, ...] | list[str]) -> list[Path]:
    """All non-excluded files under ``source_root``, stably ordered."""
    found: list[Path] = []
    for root, dirnames, filenames in os.walk(source_root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not is_excluded(os.path.relpath(os.path.join(root, d), source_root), excludes)
        )
        for filename in sorted(filenames):
            path = Path(root) / filename
            rel = path.relative_to(source_root).as_posix()
            if is_excluded(rel, excludes):
                continue
            if is_sqlite_sidecar(rel):
                continue
            found.append(path)
    return sorted(found)


def _refuse_overlaps(source_root: Path, destination: Path) -> None:
    source = source_root.resolve()
    dest = destination.resolve()
    if dest == source:
        raise BackupError("destination equals the source; backups must be written elsewhere")
    if source in dest.parents:
        raise BackupError(
            "destination lies inside the source tree; refusing to back up into itself"
        )
    if dest in source.parents:
        raise BackupError("source lies inside the destination directory")
    if dest.exists() and any(dest.iterdir()):
        raise BackupError(f"destination already exists and is not empty; not overwriting: {dest}")


def _refuse_restore_overlaps(backup_dir: Path, destination: Path) -> None:
    src = backup_dir.resolve()
    dest = destination.resolve()
    if dest == src:
        raise BackupError("restore destination equals the backup directory")
    if src in dest.parents:
        raise BackupError("restore destination lies inside the backup directory")
    if dest in src.parents:
        raise BackupError("backup directory lies inside the restore destination")
    if dest.exists() and any(dest.iterdir()):
        raise BackupError(
            f"restore destination already exists and is not empty; "
            f"restore only into a fresh, empty location: {dest}"
        )


def _snapshot_sqlite(source: Path, destination: Path) -> None:
    """Snapshot one live SQLite database into ``destination``.

    Opens the source read-only via URI and uses sqlite3's online backup, which
    reads a consistent committed state (including WAL content) without
    checkpointing or otherwise touching the original file.
    """
    uri = f"file:{source.as_posix()}?mode=ro"
    try:
        source_connection = sqlite3.connect(uri, uri=True, timeout=30)
    except sqlite3.Error as error:
        raise BackupError(f"database is not readable as SQLite: {source.name}: {error}") from error
    try:
        with closing(source_connection):
            with closing(sqlite3.connect(destination)) as target:
                source_connection.backup(target)
    except sqlite3.Error as error:
        raise BackupError(
            f"SQLite snapshot failed for {source.name}; the suffix suggested SQLite but the "
            f"file could not be backed up as a database: {error}"
        ) from error


def _build_manifest(
    source_root: Path,
    entries: list[dict[str, Any]],
    excludes: tuple[str, ...] | list[str],
) -> dict[str, Any]:
    return {
        "format": MANIFEST_FORMAT,
        "version": MANIFEST_VERSION,
        "created_at": _utc_now_iso(),
        "source_name": source_root.name,
        "excludes": list(excludes),
        "counts": {
            "files": sum(1 for entry in entries if entry["kind"] == "file"),
            "sqlite_databases": sum(1 for entry in entries if entry["kind"] == "sqlite"),
            "total": len(entries),
        },
        "files": entries,
    }


def _hash_backend_entries(backup_root: Path) -> dict[str, dict[str, Any]]:
    manifest = load_manifest(backup_root)
    hashed: dict[str, dict[str, Any]] = {}
    for entry in manifest["files"]:
        rel = entry["path"]
        path = backup_root / rel
        hashed[rel] = {**entry, "actual_size": None, "actual_sha256": None}
        if not path.is_file():
            continue
        hashed[rel]["actual_size"] = path.stat().st_size
        hashed[rel]["actual_sha256"] = _sha256_file(path)
    return hashed


def load_manifest(backup_dir: Path) -> dict[str, Any]:
    manifest_path = Path(backup_dir) / MANIFEST_NAME
    if not manifest_path.is_file():
        raise BackupError(f"no {MANIFEST_NAME} in {backup_dir.name}; this is not a verified backup")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise BackupError(f"manifest is unreadable: {error}") from error
    if not isinstance(manifest, dict):
        raise BackupError("manifest has an unexpected shape")
    if manifest.get("format") != MANIFEST_FORMAT:
        raise BackupError(f"manifest is not a {MANIFEST_FORMAT} manifest")
    if manifest.get("version") != MANIFEST_VERSION:
        raise BackupError(f"unsupported manifest version: {manifest.get('version')}")
    files = manifest.get("files")
    if not isinstance(files, list):
        raise BackupError("manifest has no file list")
    return manifest


def verify_backup(backup_dir: Path) -> dict[str, Any]:
    """Verify a backup's integrity without touching any file's content.

    Fails when: the manifest is missing/unreadable/wrong format, any manifest
    entry is missing on disk, any file's size or content hash differs from the
    manifest, or any unmanifested file is present in the backup directory.
    """
    backup_root = Path(backup_dir)
    if not backup_root.is_dir():
        raise BackupError(f"backup directory does not exist: {backup_dir}")
    manifest = load_manifest(backup_root)
    hashed = _hash_backend_entries(backup_root)

    missing = sorted(rel for rel, entry in hashed.items() if entry["actual_sha256"] is None)
    size_mismatch = sorted(
        rel
        for rel, entry in hashed.items()
        if entry["actual_size"] is not None and entry["actual_size"] != entry["size"]
    )
    hash_mismatch = sorted(
        rel
        for rel, entry in hashed.items()
        if entry["actual_sha256"] is not None and entry["actual_sha256"] != entry["sha256"]
    )
    manifest_paths = {entry["path"] for entry in manifest["files"]}
    on_disk = {
        p.relative_to(backup_root).as_posix()
        for p in backup_root.rglob("*")
        if p.is_file() and p != backup_root / MANIFEST_NAME
    }
    unmanifested = sorted(on_disk - manifest_paths)

    problems = {
        "missing": missing,
        "size_mismatch": size_mismatch,
        "hash_mismatch": hash_mismatch,
        "unmanifested": unmanifested,
    }
    if any(problems.values()):
        summary_bits = ", ".join(
            f"{name}={len(paths)}" for name, paths in problems.items() if paths
        )
        example = next((paths[0] for paths in problems.values() if paths), "")
        raise BackupError(
            f"backup verification failed ({summary_bits}); first affected entry: {example}"
        )
    return {
        "verified": True,
        "manifest_counts": manifest.get("counts", {}),
        "checked": len(hashed),
    }


def create_backup(
    source_root: Path,
    destination: Path,
    *,
    excludes: tuple[str, ...] | list[str] = DEFAULT_EXCLUDES,
) -> dict[str, Any]:
    """Create an integrity-verified backup of ``source_root`` at ``destination``.

    Writes into a staging directory and atomically renames it, so a partially
    built backup can never be mistaken for a completed one.
    """
    source_root = Path(source_root)
    destination = Path(destination)
    if not source_root.is_dir():
        raise BackupError(f"source is not a directory: {source_root}")
    _refuse_overlaps(source_root, destination)

    staging = destination.parent / f".{destination.name}.building-{os.getpid()}"
    if staging.exists():
        if any(staging.iterdir()):
            raise BackupError(f"staging directory already in use, remove it first: {staging}")
    staging.mkdir(parents=True, exist_ok=True)

    entries: list[dict[str, Any]] = []
    try:
        for source_path in collect_source_files(source_root, excludes):
            rel = source_path.relative_to(source_root).as_posix()
            destination_path = staging / rel
            destination_path.parent.mkdir(parents=True, exist_ok=True)
            kind: str
            if source_path.suffix.lower() in SQLITE_SUFFIXES:
                _snapshot_sqlite(source_path, destination_path)
                kind = "sqlite"
            else:
                shutil.copyfile(source_path, destination_path)
                kind = "file"
            # The manifest describes exactly what this backup contains.  For a
            # SQLite snapshot the written bytes legitimately differ from the
            # live source file (page layout differs), so the inventory hashes
            # the *backup file*; database faithfulness comes from using the
            # online backup API instead of byte-level comparison.
            entries.append(
                {
                    "path": rel,
                    "size": destination_path.stat().st_size,
                    "sha256": _sha256_file(destination_path),
                    "kind": kind,
                }
            )

        manifest = _build_manifest(source_root, entries, excludes)
        manifest_path = staging / MANIFEST_NAME
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        # A backup is not "successful" merely because files exist: re-verify
        # every written byte against the inventory before renaming staging in.
        verify_backup(staging)
        if destination.exists():
            if any(destination.iterdir()):
                staging = _remove_tree(staging)
                raise BackupError(
                    f"destination appeared during backup; not overwriting: {destination}"
                )
        staging.rename(destination)
    except BaseException:
        staging = staging if staging.exists() else None
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        raise

    return {
        "backup": str(destination),
        "created_at": manifest["created_at"],
        "counts": manifest["counts"],
        "excludes": list(excludes),
    }


def restore_backup(
    backup_dir: Path,
    destination: Path,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Restore a verified backup into a fresh destination.

    Integrity-verify first, restore second — a damaged or incomplete backup
    never finds its data copied, partial, into the destination.
    """
    backup_root = Path(backup_dir)
    destination = Path(destination)
    verification = verify_backup(backup_root)
    _refuse_restore_overlaps(backup_root, destination)
    manifest = load_manifest(backup_root)

    if dry_run:
        return {"dry_run": True, "verified": True, "counts": manifest["counts"]}

    destination.mkdir(parents=True, exist_ok=True)
    for entry in manifest["files"]:
        src = backup_root / entry["path"]
        target = destination / entry["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)

    verifier = _hash_installed_files(backup_root, destination)
    mismatched = sorted(rel for rel, equal in verifier.items() if not equal)
    if mismatched:
        raise BackupError(
            f"restore integrity check failed: {len(mismatched)} file(s) differ from the "
            f"verified backup (first: {mismatched[0]}); recovery data is inconsistent"
        )
    return {
        "restore": str(destination),
        "counts": manifest["counts"],
        "verified": True,
        **verification,
    }


def _hash_installed_files(backup_root: Path, destination: Path) -> dict[str, bool]:
    manifest = load_manifest(backup_root)
    matches: dict[str, bool] = {}
    for entry in manifest["files"]:
        src = backup_root / entry["path"]
        dst = destination / entry["path"]
        matches[entry["path"]] = (
            dst.is_file()
            and dst.stat().st_size == entry["size"]
            and _sha256_file(dst) == entry["sha256"]
        )
    return matches


def _remove_tree(path: Path) -> Path:
    shutil.rmtree(path, ignore_errors=True)
    return path


__all__ = [
    "BackupError",
    "DEFAULT_EXCLUDES",
    "MANIFEST_NAME",
    "MANIFEST_VERSION",
    "SQLITE_SUFFIXES",
    "create_backup",
    "collect_source_files",
    "is_excluded",
    "load_manifest",
    "restore_backup",
    "verify_backup",
]
