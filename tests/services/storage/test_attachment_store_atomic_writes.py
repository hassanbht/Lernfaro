"""Concurrent attachment writes must not disturb each other's staging file.

The writer stages bytes in a temporary file and renames it into place. A fixed
staging name per target means two writers of the same target race on that one
file: one can replace the other's bytes or delete the path the other is about to
rename, which surfaces as a truncated attachment or a failed upload. Each call
must therefore own a unique staging file.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from deeptutor.services.storage.attachment_store import LocalDiskAttachmentStore


def _payloads(count: int) -> list[bytes]:
    return [f"attachment-payload-{index:03d}".encode() * 512 for index in range(count)]


def test_concurrent_writes_to_one_target_all_succeed(tmp_path: Path) -> None:
    target = tmp_path / "session" / "attachment.bin"
    payloads = _payloads(24)

    with ThreadPoolExecutor(max_workers=8) as pool:
        # Any exception here is the race: the old fixed ``.tmp`` staging path let
        # one writer unlink the file another was about to rename into place.
        list(pool.map(lambda data: LocalDiskAttachmentStore._write_sync(target, data), payloads))

    assert target.exists()
    # The surviving file is exactly one writer's payload — never a partial blend.
    assert target.read_bytes() in payloads


def test_a_write_leaves_no_staging_file_behind(tmp_path: Path) -> None:
    target = tmp_path / "attachment.bin"
    LocalDiskAttachmentStore._write_sync(target, b"only-writer")

    assert target.read_bytes() == b"only-writer"
    assert [item.name for item in tmp_path.iterdir()] == ["attachment.bin"]


def test_concurrent_writes_to_distinct_targets_stay_isolated(tmp_path: Path) -> None:
    targets = [tmp_path / f"attachment-{index}.bin" for index in range(12)]

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(
            pool.map(
                lambda target: LocalDiskAttachmentStore._write_sync(
                    target, f"body-{target.name}".encode()
                ),
                targets,
            )
        )

    for target in targets:
        assert target.read_bytes() == f"body-{target.name}".encode()
    assert len([item for item in tmp_path.iterdir()]) == len(targets)
