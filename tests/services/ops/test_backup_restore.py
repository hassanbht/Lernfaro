"""Backup/restore ops: round-trips, integrity verification, and safety refusals."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

import pytest

from deeptutor.services.ops.backup import (
    BackupError,
    create_backup,
    restore_backup,
    verify_backup,
)


def _build_source_tree(root: Path) -> dict[str, object]:
    """A representative mixed data tree: JSON settings, a marked file, cache junk,
    and a live SQLite database with WAL entries."""
    settings = root / "user" / "settings"
    settings.mkdir(parents=True)
    payload = {"system": {"auth": "enabled"}, "counters": {"logins": 3}}
    (settings / "system.json").write_text(json.dumps(payload), encoding="utf-8")

    user_file = root / "users" / "acct1"
    user_file.mkdir(parents=True)
    (user_file / "notes.txt").write_bytes(b"fixture bytes")

    cache_dir = root / "parse_cache"
    cache_dir.mkdir()
    (cache_dir / "junk.json").write_text("{}", encoding="utf-8")

    db_dir = root / "system"
    db_dir.mkdir()
    db_path = db_dir / "example.db"
    with sqlite3.connect(db_path) as connection:
        connection.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, label TEXT)")
        connection.execute(
            "INSERT INTO records (label) VALUES ('lead'), ('second')",
        )
        connection.commit()
    return {"fixture_rows": 2, "db_path": db_path}


def _count_rows(db_path: Path) -> int:
    with sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM records").fetchone()[0])


def test_sqlite_snapshot_includes_wal_committed_rows(tmp_path: Path) -> None:
    """A live database with un-checkpointed WAL content must still restore fully."""
    source = tmp_path / "data"
    source.mkdir()
    db_dir = source / "workspaces"
    db_dir.mkdir()
    db_path = db_dir / "live.db"
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, label TEXT)")
    connection.execute(
        "INSERT INTO records (label) VALUES ('committed-in-wal-a'), ('committed-in-wal-b')"
    )
    connection.commit()
    # Deliberately leave the connection open and skip any checkpoint.

    destination = tmp_path / "backup-out"
    create_backup(source, destination)
    restored = tmp_path / "restored"
    restore_backup(destination, restored)

    with sqlite3.connect(
        f"file:{(restored / 'workspaces' / 'live.db').as_posix()}?mode=ro", uri=True
    ) as restored_connection:
        labels = [
            row[0]
            for row in restored_connection.execute(
                "SELECT label FROM records ORDER BY id"
            ).fetchall()
        ]
    assert labels == ["committed-in-wal-a", "committed-in-wal-b"]

    # The backup copy set does not contain live-database sidecars; the snapshot
    # already covers committed WAL content.
    manifest_paths = {
        entry["path"]
        for entry in json.loads((destination / "manifest.json").read_text(encoding="utf-8"))[
            "files"
        ]
    }
    assert "workspaces/live.db-wal" not in manifest_paths
    assert "workspaces/live.db-shm" not in manifest_paths
    connection.close()


def test_backup_refuses_non_sqlite_file_with_sqlite_suffix(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    (source / "fake.db").write_bytes(b"not a database")
    destination = tmp_path / "backup-out"
    with pytest.raises(BackupError):
        create_backup(source, destination)
    assert not destination.exists()


def test_backup_round_trip_preserves_files_and_rows(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    source_hashes = {
        p.relative_to(source).as_posix(): p.read_bytes() for p in source.rglob("*") if p.is_file()
    }

    destination = tmp_path / "backup-out"
    summary = create_backup(source, destination)
    assert destination.is_dir()
    assert summary["counts"]["files"] == 2  # settings file + user file
    assert summary["counts"]["sqlite_databases"] == 1

    verification = verify_backup(destination)
    assert verification["verified"] is True
    assert verification["checked"] == 3

    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    paths = {entry["path"] for entry in manifest["files"]}
    assert paths == {
        "user/settings/system.json",
        "users/acct1/notes.txt",
        "system/example.db",
    }
    assert "parse_cache/junk.json" not in paths

    restored = tmp_path / "restored-data"
    restore_summary = restore_backup(destination, restored)
    assert restore_summary["verified"] is True
    assert _count_rows(restored / "system" / "example.db") == 2
    assert (restored / "user" / "settings" / "system.json").read_bytes() == bytes(
        json.dumps({"system": {"auth": "enabled"}, "counters": {"logins": 3}}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert (restored / "users" / "acct1" / "notes.txt").read_bytes() == b"fixture bytes"
    # Non-destructive: the source tree was never touched.
    assert {
        p.relative_to(source).as_posix(): p.read_bytes() for p in source.rglob("*") if p.is_file()
    } == source_hashes


def test_restore_fails_clearly_on_tampered_backup(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    destination = tmp_path / "backup-out"
    create_backup(source, destination)

    victim = destination / "users" / "acct1" / "notes.txt"
    victim.write_bytes(b"tampered")

    with pytest.raises(BackupError, match="hash_mismatch"):
        verify_backup(destination)
    with pytest.raises(BackupError, match="hash_mismatch"):
        restore_backup(destination, tmp_path / "restored")


def test_restore_fails_on_missing_manifest_entry_file(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    destination = tmp_path / "backup-out"
    create_backup(source, destination)
    (destination / "users" / "acct1" / "notes.txt").unlink()

    with pytest.raises(BackupError, match="missing"):
        verify_backup(destination)


def test_verify_rejects_unmanifested_files(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    destination = tmp_path / "backup-out"
    create_backup(source, destination)
    (destination / "unmanifested.bin").write_bytes(b"x")

    with pytest.raises(BackupError, match="unmanifested"):
        verify_backup(destination)


def test_restore_fails_on_incomplete_backup_manifest(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    destination = tmp_path / "backup-out"
    create_backup(source, destination)
    # Tamper with the manifest: truncate the entry list to simulate a torn copy.
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"] = manifest["files"][:1]
    (destination / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    # The surviving entry verifies, however the missing manifest entry itself
    # becomes an "unmanifested" file present on disk, which fails clearly.
    with pytest.raises(BackupError):
        verify_backup(destination)


def test_backup_refuses_overwrite_of_existing_backup(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    destination = tmp_path / "backup-out"
    create_backup(source, destination)
    with pytest.raises(BackupError, match="not overwriting"):
        create_backup(source, destination)
    assert (destination / "manifest.json").is_file()


def test_backup_refuses_destination_inside_source(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    nested = source / "backup"
    with pytest.raises(BackupError, match="inside the source tree"):
        create_backup(source, nested)
    assert not nested.exists()


def test_backup_refuses_destination_equal_to_source(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    with pytest.raises(BackupError, match="equals the source"):
        create_backup(source, source)


def test_restore_refuses_non_empty_destination(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    destination = tmp_path / "backup-out"
    create_backup(source, destination)
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("existing file", encoding="utf-8")
    with pytest.raises(BackupError, match=r"exists and is not empty"):
        restore_backup(destination, occupied)


def test_dry_run_restores_nothing(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    _build_source_tree(source)
    destination = tmp_path / "backup-out"
    create_backup(source, destination)
    target = tmp_path / "restored"
    summary = restore_backup(destination, target, dry_run=True)
    assert summary["dry_run"] is True
    assert not target.exists()
