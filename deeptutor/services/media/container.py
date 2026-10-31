"""Structural validation for a downloaded video when FFprobe is unavailable.

``validate_artifact`` in :mod:`deeptutor.services.media.assembly` is the real
validator: it reads the container with FFprobe and confirms a video stream, an
audio stream and a duration. On a deployment without FFmpeg there is no way to
run it, and a job must not be published as ``ready`` on the strength of a
non-empty file.

This module gives that situation one honest, narrow check: parse the ISO base
media file structure (MP4/MOV) directly and confirm the file is a complete
container — a ``ftyp`` brand, a ``moov`` movie header, the ``mdat`` payload and a
finite duration in ``mvhd`` — and count the tracks it declares. It cannot name
codecs, cannot confirm a decodable video stream, and cannot confirm audio
content. Callers must record which validator produced the facts
(``validation_level``) so nothing downstream claims more than was checked.
"""

from __future__ import annotations

from pathlib import Path
import struct
from typing import Any

from deeptutor.services.media.assembly import MediaValidationError

#: Boxes that must be present for a file to be a usable MP4/MOV.
REQUIRED_BOXES = ("ftyp", "moov", "mdat")

MAX_HEADER_BYTES = 64 * 1024 * 1024


def _boxes(handle, limit: int = 64) -> list[tuple[str, int, int]]:
    """Read top-level box ``(type, start, size)`` triples from an open file."""

    found: list[tuple[str, int, int]] = []
    offset = 0
    handle.seek(0, 2)
    total = handle.tell()
    while offset + 8 <= total and len(found) < limit:
        handle.seek(offset)
        header = handle.read(8)
        if len(header) < 8:
            break
        size = struct.unpack(">I", header[:4])[0]
        kind = header[4:8].decode("latin-1")
        if size == 1:
            extended = handle.read(8)
            if len(extended) < 8:
                break
            size = struct.unpack(">Q", extended)[0]
        elif size == 0:
            size = total - offset
        if size < 8 or offset + size > total:
            break
        found.append((kind, offset, size))
        offset += size
    return found


def _movie_header(handle, start: int, size: int) -> dict[str, Any]:
    """Read ``mvhd`` (duration/timescale) and count ``trak`` boxes in ``moov``."""

    end = start + size
    cursor = start + 8
    facts: dict[str, Any] = {"timescale": 0, "duration_units": 0, "tracks": 0}
    handle.seek(cursor)
    while cursor + 8 <= end:
        handle.seek(cursor)
        header = handle.read(8)
        if len(header) < 8:
            break
        box_size = struct.unpack(">I", header[:4])[0]
        kind = header[4:8].decode("latin-1")
        if box_size < 8:
            break
        if kind == "trak":
            facts["tracks"] += 1
        elif kind == "mvhd":
            body = handle.read(1)
            if not body:
                break
            version = body[0]
            handle.read(3)  # flags
            if version == 1:
                handle.read(16)  # creation + modification times
                timescale, duration = struct.unpack(">IQ", handle.read(12))
            else:
                handle.read(8)
                timescale, duration = struct.unpack(">II", handle.read(8))
            facts["timescale"] = int(timescale)
            facts["duration_units"] = int(duration)
        cursor += box_size
    return facts


def validate_container(path: Path) -> dict[str, Any]:
    """Confirm *path* is a complete MP4/MOV container and report what it declares.

    Raises :class:`MediaValidationError` when the structure is absent, truncated
    or has no usable duration. The returned facts say ``validation_level:
    "container"`` so no caller can present them as FFprobe's stream-level result.
    """

    path = Path(path)
    if not path.is_file():
        raise MediaValidationError(["The video file does not exist."])
    size = path.stat().st_size
    if size <= 0:
        raise MediaValidationError(["The video file is empty."])

    with path.open("rb") as handle:
        boxes = _boxes(handle)
        kinds = [kind for kind, _start, _size in boxes]
        if not kinds or kinds[0] != "ftyp":
            raise MediaValidationError(
                ["The file does not start with an ISO base media ``ftyp`` box."]
            )
        missing = [name for name in REQUIRED_BOXES if name not in kinds]
        if missing:
            raise MediaValidationError(
                ["The file is not a complete video container; missing " + ", ".join(missing) + "."]
            )
        moov_start, moov_size = next(
            (start, box_size) for kind, start, box_size in boxes if kind == "moov"
        )
        if moov_size > MAX_HEADER_BYTES:
            raise MediaValidationError(["The movie header is implausibly large."])
        header = _movie_header(handle, moov_start, moov_size)
        handle.seek(8)
        brand = handle.read(4).decode("latin-1")

    timescale = int(header["timescale"])
    duration_units = int(header["duration_units"])
    if timescale <= 0 or duration_units <= 0:
        raise MediaValidationError(["The movie header declares no duration."])
    duration = duration_units / timescale
    if duration <= 0 or duration > 24 * 3600:
        raise MediaValidationError([f"The declared duration is not plausible ({duration:.1f}s)."])
    if int(header["tracks"]) <= 0:
        raise MediaValidationError(["The movie header declares no tracks."])

    return {
        "path": str(path),
        "size_bytes": size,
        "duration_seconds": round(duration, 3),
        "container": "mov" if brand in {"qt  "} else "mp4",
        "brand": brand.strip(),
        "boxes": kinds,
        "track_count": int(header["tracks"]),
        "validation_level": "container",
        "streams_verified": False,
    }


__all__ = ["REQUIRED_BOXES", "validate_container"]
