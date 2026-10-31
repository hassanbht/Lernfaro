"""What a provider handed back: image sniffing and audio duration measurement.

The lesson runner publishes nothing it cannot identify. FFprobe is the tool that
would answer both questions properly, and it is the tool this deployment is most
likely to be missing — so the checks it can do from the bytes are tested here,
including the case where the answer is honestly "unknown".
"""

from __future__ import annotations

from deeptutor.services.media.assets import (
    audio_duration_seconds,
    sniff_audio,
    sniff_image,
)
from tests.fixtures.synthetic_media import mp3_bytes, png_bytes, wav_bytes


def _close(actual, expected, tol: float = 1e-6) -> bool:
    return actual is not None and abs(float(actual) - float(expected)) <= tol


def test_a_png_is_recognised():
    assert sniff_image(png_bytes()) == "png"


def test_jpeg_webp_and_gif_signatures_are_recognised():
    assert sniff_image(b"\xff\xd8\xff\xe0" + b"\x00" * 8) == "jpeg"
    assert sniff_image(b"RIFF\x24\x00\x00\x00WEBPVP8 ") == "webp"
    assert sniff_image(b"GIF89a" + b"\x00" * 8) == "gif"


def test_a_pdf_or_empty_payload_is_not_an_image():
    assert sniff_image(b"%PDF-1.7") is None
    assert sniff_image(b"") is None


def test_audio_containers_are_recognised():
    assert sniff_audio(wav_bytes(seconds=1)) == "wav"
    assert sniff_audio(mp3_bytes(frames=2)) == "mp3"
    assert sniff_audio(b"OggS" + b"\x00" * 8) == "ogg"
    assert sniff_audio(b"fLaC" + b"\x00" * 8) == "flac"
    assert sniff_audio(b"\x00\x00\x00\x20ftypM4A ") == "m4a"


def test_text_is_not_audio():
    assert sniff_audio(b"the provider returned an apology") is None


def test_wav_duration_is_measured():
    seconds, container = audio_duration_seconds(wav_bytes(seconds=2.5))

    assert container == "wav"
    assert _close(seconds, 2.5, tol=0.01)


def test_mp3_duration_is_measured_from_frames():
    # 38 frames of 1152 samples at 44.1 kHz is 0.9927 s.
    seconds, container = audio_duration_seconds(mp3_bytes(frames=38))

    assert container == "mp3"
    assert _close(seconds, 0.99, tol=0.02)


def test_an_id3_tag_does_not_break_the_duration():
    tagged = b"ID3\x04\x00\x00\x00\x00\x00\x10" + b"\x00" * 16 + mp3_bytes(frames=38)

    seconds, container = audio_duration_seconds(tagged)

    assert container == "mp3"
    assert _close(seconds, 0.99, tol=0.02)


def test_an_unparseable_container_reports_unknown_rather_than_guessing():
    seconds, container = audio_duration_seconds(b"OggS" + b"\x00" * 128)

    assert container == "ogg"
    assert seconds is None


def test_a_truncated_wav_reports_unknown():
    payload = wav_bytes(seconds=1)[:20]

    seconds, container = audio_duration_seconds(payload)

    assert container == "wav"
    assert seconds is None
