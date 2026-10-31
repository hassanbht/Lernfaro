"""A deterministic stand-in voice, for tests and pipeline rehearsal only.

This provider exists so the lesson pipeline can be exercised end to end — three
scenes, three stills, real assembly, real stream validation — on a machine with
no speech credential. It produces **real WAV bytes** (a quiet tone whose length
and pitch derive from the text), so every downstream stage handles genuine audio
rather than a mock object.

It is not a voice, and it says so:

* ``synthetic=True`` on every result;
* ``provider_id = "stub"``, which the lesson artifact records;
* the tone carries no speech, and the interface can therefore never claim a
  narrated lesson was produced from it.

Nothing in the application selects this provider implicitly. It is constructed
by tests and by the explicit rehearsal script, never by a fallback path.
"""

from __future__ import annotations

import hashlib
import io
import math
import struct
import wave

from deeptutor.services.narration.contract import (
    NarrationCapabilities,
    NarrationRequest,
    NarrationResult,
)

PROVIDER_ID = "stub"
MODEL_VERSION = "stub-tone-v1"

#: Roughly the pace of speech, so a stub lesson has plausible scene lengths.
SECONDS_PER_CHARACTER = 0.055
MIN_SECONDS = 0.8
MAX_SECONDS = 12.0
SAMPLE_RATE = 24_000


class StubNarrationProvider:
    """Deterministic, offline, obviously-not-speech audio."""

    provider_id = PROVIDER_ID
    model_version = MODEL_VERSION
    #: Tells the service that zero cost is a known fact, not an unknown price.
    synthetic = True

    def __init__(self, *, amplitude: int = 1_200) -> None:
        self.amplitude = int(amplitude)

    def capabilities(self) -> NarrationCapabilities:
        return NarrationCapabilities(
            provider_id=PROVIDER_ID,
            configured=True,
            enabled=True,
            voices=("stub-tone",),
            formats=("wav",),
            reason_key="synthetic",
            detail="A deterministic test tone; not speech.",
        )

    def duration_for(self, text: str) -> float:
        characters = len(" ".join(str(text or "").split()))
        return round(min(MAX_SECONDS, max(MIN_SECONDS, characters * SECONDS_PER_CHARACTER)), 3)

    async def synthesize(self, request: NarrationRequest) -> NarrationResult:
        request.validate()
        text = request.normalized_text()
        seconds = self.duration_for(text)
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        # A pitch per text, so two scenes are audibly different without ever
        # resembling speech.
        frequency = 180.0 + (digest[0] / 255.0) * 120.0
        frames = int(seconds * SAMPLE_RATE)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(SAMPLE_RATE)
            payload = bytearray()
            for index in range(frames):
                envelope = min(
                    1.0, index / (SAMPLE_RATE * 0.05), (frames - index) / (SAMPLE_RATE * 0.05)
                )
                sample = int(
                    self.amplitude
                    * max(0.0, envelope)
                    * math.sin(2 * math.pi * frequency * index / SAMPLE_RATE)
                )
                payload += struct.pack("<h", sample)
            handle.writeframes(bytes(payload))
        audio = buffer.getvalue()
        return NarrationResult(
            audio=audio,
            content_type="audio/wav",
            output_format="wav",
            provider=PROVIDER_ID,
            model_version=MODEL_VERSION,
            voice=request.voice or "stub-tone",
            locale=request.locale,
            characters=len(text),
            duration_seconds=seconds,
            cost_usd=0.0,
            synthetic=True,
        )


__all__ = [
    "MAX_SECONDS",
    "MIN_SECONDS",
    "MODEL_VERSION",
    "PROVIDER_ID",
    "SAMPLE_RATE",
    "StubNarrationProvider",
]
