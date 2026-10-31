"""What a provider actually handed back: an image, an audio file, or neither.

The lesson pipeline accepts bytes from a TTS provider and an image provider and
must refuse anything that is not the media it asked for. FFprobe would answer
both questions, but it is exactly the tool this deployment is most likely to be
missing — so the runner needs a check that works without it.

Two deliberate limits:

* Sniffing proves the *container*, not that the audio contains speech or the
  image contains the scene. It is reported as such (``validation_level``), and
  it is never described as stream validation.
* Duration is measured only for containers this module can parse from the bytes
  (WAV and MPEG Layer III). For anything else it says *unknown*, and the caller
  falls back to the planned duration and records that it did.

Nothing here shells out, and nothing here is a security boundary.
"""

from __future__ import annotations

import io
import struct
import wave

#: MPEG-1 Layer III and MPEG-2/2.5 Layer III bitrate tables, kbit/s.
_MP3_BITRATES_V1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
_MP3_BITRATES_V2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_MP3_RATES = {
    3: (44100, 48000, 32000),
    2: (22050, 24000, 16000),
    0: (11025, 12000, 8000),
}
#: Samples per Layer III frame.
_MP3_SAMPLES = {3: 1152, 2: 576, 0: 576}
#: A cap on the frames walked, so a malformed file cannot spin for minutes.
_MAX_FRAMES = 200_000

IMAGE_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
)


def sniff_image(data: bytes) -> str | None:
    """The image format of ``data``, or ``None`` when it is not an image.

    Only the formats every provider and FFmpeg accept are recognised; an
    unrecognised container is refused rather than guessed at.
    """

    head = (data or b"")[:16]
    for signature, name in IMAGE_SIGNATURES:
        if head.startswith(signature):
            return name
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def sniff_audio(data: bytes) -> str | None:
    """The audio format of ``data``, or ``None`` when it is not audio."""

    head = (data or b"")[:16]
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"OggS":
        return "ogg"
    if head[:4] == b"fLaC":
        return "flac"
    if head[4:8] == b"ftyp":
        return "m4a"
    if head[:3] == b"ID3" or _mp3_frame_header(data or b"", _id3_end(data or b"") or 0):
        return "mp3"
    return None


def _id3_end(data: bytes) -> int | None:
    """Byte offset of the first frame when the file starts with an ID3v2 tag."""

    if data[:3] != b"ID3":
        return 0
    if len(data) < 10:
        return None
    size = 0
    for byte in data[6:10]:
        size = (size << 7) | (byte & 0x7F)
    total = 10 + size
    # An ID3v2.4 footer is another ten bytes.
    if data[5] & 0x10:
        total += 10
    return total if total < len(data) else None


def _mp3_frame_header(data: bytes, offset: int) -> tuple[int, int, int] | None:
    """``(frame_bytes, samples, sample_rate)`` for the Layer III frame at ``offset``."""

    if offset + 4 > len(data):
        return None
    header = int.from_bytes(data[offset : offset + 4], "big")
    if (header >> 21) & 0x7FF != 0x7FF:
        return None
    version = (header >> 19) & 0x3  # 3 = MPEG-1, 2 = MPEG-2, 0 = MPEG-2.5
    layer = (header >> 17) & 0x3  # 1 = Layer III
    bitrate_index = (header >> 12) & 0xF
    rate_index = (header >> 10) & 0x3
    padding = (header >> 9) & 0x1
    if version == 1 or layer != 1 or bitrate_index in (0, 15) or rate_index == 3:
        return None
    table = _MP3_BITRATES_V1 if version == 3 else _MP3_BITRATES_V2
    bitrate = table[bitrate_index] * 1000
    sample_rate = _MP3_RATES[version][rate_index]
    if bitrate <= 0 or sample_rate <= 0:
        return None
    frame_bytes = (144 if version == 3 else 72) * bitrate // sample_rate + padding
    if frame_bytes < 4:
        return None
    return frame_bytes, _MP3_SAMPLES[version], sample_rate


def _mp3_seconds(data: bytes) -> float | None:
    offset = _id3_end(data)
    if offset is None:
        return None
    frames = 0
    seconds = 0.0
    while offset + 4 <= len(data) and frames < _MAX_FRAMES:
        header = _mp3_frame_header(data, offset)
        if header is None:
            # Resynchronise by one byte; a single bad frame should not discard
            # the duration of a file a provider just produced.
            offset += 1
            continue
        frame_bytes, samples, sample_rate = header
        seconds += samples / sample_rate
        offset += frame_bytes
        frames += 1
    if frames == 0:
        return None
    return seconds


def audio_duration_seconds(data: bytes) -> tuple[float | None, str]:
    """``(seconds, container)`` for narration bytes; seconds may be ``None``.

    ``None`` is not an error: the provider may return a container this module
    does not parse (Opus, AAC). The caller then uses the planned duration and
    records that it did not measure the audio.
    """

    container = sniff_audio(data)
    if container is None:
        return None, ""
    if container == "wav":
        try:
            with wave.open(io.BytesIO(data), "rb") as handle:
                frames = handle.getnframes()
                rate = handle.getframerate()
                if rate > 0 and frames > 0:
                    return frames / rate, "wav"
        except (wave.Error, EOFError, struct.error):
            return None, "wav"
        return None, "wav"
    if container == "mp3":
        return _mp3_seconds(data), "mp3"
    return None, container


__all__ = [
    "IMAGE_SIGNATURES",
    "audio_duration_seconds",
    "sniff_audio",
    "sniff_image",
]
