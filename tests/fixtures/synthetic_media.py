"""Structurally valid, non-playable MP4 bytes for media-validation tests.

The tests need a file whose ISO base media *structure* a parser can read —
``ftyp`` + ``moov`` (``mvhd`` + one box per declared track) + ``mdat`` — without
depending on FFmpeg or a real provider render. This builder writes exactly the
boxes :func:`deeptutor.services.media.container.validate_container` reads and
nothing else, so a test that passes proves the parser did its job; it does not
prove decodability, which the parser never claims either.
"""

from __future__ import annotations

import struct


def _box(kind: str, payload: bytes = b"") -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind.encode("latin-1") + payload


def wav_bytes(*, seconds: float = 3.0, sample_rate: int = 8000) -> bytes:
    """A silent mono WAV of ``seconds``, real enough for ``wave`` to read."""

    import io
    import wave

    frames = int(seconds * sample_rate)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


def mp3_bytes(*, frames: int = 38, sample_rate: int = 44100, kbps: int = 128) -> bytes:
    """``frames`` MPEG-1 Layer III frames at 128 kbit/s, 44.1 kHz.

    One frame carries 1152 samples (26.12 ms), so 38 frames describe about one
    second of audio. The bytes are frame headers plus zero padding: this fixture
    exists to exercise the duration parser, not to be decoded.
    """

    index = {
        32: 1,
        40: 2,
        48: 3,
        56: 4,
        64: 5,
        80: 6,
        96: 7,
        112: 8,
        128: 9,
        160: 10,
        192: 11,
        224: 12,
        256: 13,
        320: 14,
    }[kbps]
    rate_index = {44100: 0, 48000: 1, 32000: 2}[sample_rate]
    header = 0x7FF << 21 | 0b11 << 19 | 0b01 << 17 | 0b01 << 16 | index << 12 | rate_index << 10
    frame_bytes = 144 * kbps * 1000 // sample_rate
    frame = header.to_bytes(4, "big") + b"\x00" * (frame_bytes - 4)
    return frame * frames


def png_bytes() -> bytes:
    """A one-pixel PNG: a real image signature and a real IHDR/IEND."""

    import zlib

    def chunk(kind: bytes, payload: bytes) -> bytes:
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    raw = b"\x00" + b"\x00\x00\x00"
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def mp4_bytes(*, seconds: float = 2.0, timescale: int = 1000, tracks: int = 2) -> bytes:
    """A minimal complete container declaring ``tracks`` tracks of ``seconds``."""

    mvhd_payload = (
        b"\x00\x00\x00\x00"  # version 0, flags 0
        + struct.pack(">II", 0, 0)  # creation, modification
        + struct.pack(">II", timescale, int(seconds * timescale))
        + b"\x00" * 80  # rate, volume, matrix, pre_defined, next_track_ID
    )
    children = [_box("mvhd", mvhd_payload)] + [_box("trak") for _ in range(tracks)]
    moov = _box("moov", b"".join(children))
    ftyp = _box("ftyp", b"isom" + struct.pack(">I", 512) + b"isomiso2mp41")
    mdat = _box("mdat", b"\x00" * 64)
    return ftyp + moov + mdat
