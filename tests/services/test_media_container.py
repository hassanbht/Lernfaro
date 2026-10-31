"""Structural container validation: what it proves and what it refuses.

Runs on a deployment without FFmpeg, so the facts come from the file's own ISO
base media structure. Each rejection below is a shape a provider can plausibly
return (an error page saved as bytes, a truncated download, a header with no
duration) and none of them may be published as a finished video.
"""

from __future__ import annotations

import pathlib
import struct

from deeptutor.services.media.assembly import MediaValidationError
from deeptutor.services.media.container import validate_container
from tests.fixtures.synthetic_media import mp4_bytes


def _write(tmp_path: pathlib.Path, name: str, payload: bytes) -> pathlib.Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def test_complete_container_reports_its_declared_duration_and_tracks(tmp_path) -> None:
    path = _write(tmp_path, "clip.mp4", mp4_bytes(seconds=3.5, timescale=1000, tracks=2))
    facts = validate_container(path)
    assert facts["duration_seconds"] == 3.5
    assert facts["track_count"] == 2
    assert facts["boxes"] == ["ftyp", "moov", "mdat"]
    assert facts["validation_level"] == "container"
    assert facts["streams_verified"] is False, "structure alone never verifies streams"
    assert facts["size_bytes"] == path.stat().st_size


def test_html_error_page_saved_as_bytes_is_not_a_video(tmp_path) -> None:
    path = _write(tmp_path, "error.mp4", b"<html><body>502 Bad Gateway</body></html>")
    try:
        validate_container(path)
    except MediaValidationError as exc:
        assert "ftyp" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("an error page must not pass as a video")


def test_truncated_download_is_rejected(tmp_path) -> None:
    payload = mp4_bytes(seconds=2)
    path = _write(tmp_path, "cut.mp4", payload[: len(payload) // 2])
    try:
        validate_container(path)
    except MediaValidationError as exc:
        assert "complete" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a truncated container must not pass")


def test_header_without_duration_is_rejected(tmp_path) -> None:
    mvhd = b"\x00\x00\x00\x00" + struct.pack(">II", 0, 0) + struct.pack(">II", 0, 0) + b"\x00" * 80
    moov = (
        struct.pack(">I", 8 + 8 + len(mvhd))
        + b"moov"
        + struct.pack(">I", 8 + len(mvhd))
        + b"mvhd"
        + mvhd
    )
    ftyp = struct.pack(">I", 16) + b"ftypisom" + b"\x00\x00\x02\x00"
    mdat = struct.pack(">I", 16) + b"mdat" + b"\x00" * 8
    path = _write(tmp_path, "nodur.mp4", ftyp + moov + mdat)
    try:
        validate_container(path)
    except MediaValidationError as exc:
        assert "duration" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a container without a duration must not pass")


def test_empty_file_is_rejected(tmp_path) -> None:
    path = _write(tmp_path, "empty.mp4", b"")
    try:
        validate_container(path)
    except MediaValidationError as exc:
        assert "empty" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("an empty file must not pass")


def test_missing_file_is_rejected(tmp_path) -> None:
    try:
        validate_container(tmp_path / "absent.mp4")
    except MediaValidationError as exc:
        assert "does not exist" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a missing file must not pass")
