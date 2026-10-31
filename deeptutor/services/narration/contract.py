"""The narration contract: what the lesson pipeline needs from any voice.

The pipeline speaks one approved scene at a time. It does not care whether the
bytes came from Azure, a local model or a test double, so this module defines
the smallest shape that all of them can satisfy:

* a **request** that names exactly what affects the audio (text, locale, voice,
  provider, model version, output format, prosody), so two requests that would
  produce the same file hash to the same cache key;
* a **result** that carries the bytes *and* the facts a job record needs —
  duration, provider, model, voice, characters, cost — because "the provider
  returned 200" is not evidence of anything a learner can be shown;
* a **sanitized error** with a stable code. Upstream response bodies are never
  part of an error: they can echo the submitted text.

Nothing here performs I/O, and nothing here knows about lesson plans,
persistence, authorization or media assembly. A provider adapter implements
:class:`NarrationProvider` and nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
import unicodedata
from typing import Protocol, runtime_checkable

#: Bumped when the canonical form of a request changes. It is part of the cache
#: key, so an old entry can never be mistaken for one produced under new rules.
CACHE_KEY_VERSION = "narration-key.v1"

#: Characters one request may carry. Azure's real-time endpoint accepts far
#: more, but a scene that long is a planning bug, not a narration job.
MAX_REQUEST_CHARS = 4000

#: Characters one speaking-style directive may carry. Long enough for the
#: language, accent and delivery instruction the mixed-language benchmark sends,
#: short enough that a style field cannot become a second transcript.
MAX_STYLE_CHARS = 600

_LOCALE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
#: A voice identifier. Deliberately *not* Azure's ``fa-IR-DilaraNeural`` shape: a
#: provider with a different naming scheme (Google's prebuilt voices are bare names
#: like ``Charon``) must be expressible through the same contract. What this rule
#: guards is the cache key and the request bodies — no whitespace, no control
#: characters, no markup — while each adapter keeps its own allowlist of voices it
#: will actually send. Azure's ``voice_supported`` and the Gemini adapter's
#: documented list are where a wrong-but-well-formed voice is caught.
_VOICE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
#: An output-format identifier, in either of the two shapes providers use: Azure's
#: request token (``audio-24khz-48kbitrate-mono-mp3``) or a MIME type
#: (``audio/wav``). Both are format identifiers and this contract is shared, so both
#: are expressible; each adapter still refuses anything it cannot actually request.
_FORMAT = re.compile(r"^[a-z0-9][a-z0-9\-]{2,80}$|^[a-z]+/[a-z0-9.+-]{2,40}$")
_PROSODY = re.compile(r"^[+-]\d{1,3}%$")

#: A speaking-style directive: prose, not an identifier.
#:
#: Azure's standard neural voices ignore it entirely (Persian supports no styles),
#: while the Google Gemini TTS models take it as ``speech_metadata.style`` — the
#: documented place for delivery *and* language/accent guidance. It is therefore
#: a sentence rather than a token. Angle brackets and braces stay excluded on
#: purpose: Gemini reads ``<...>`` as an inline vocal tag, so a caller must not be
#: able to smuggle one into the style field and have it performed.
_STYLE = re.compile(r"^[^\x00-\x1f<>{}]+$")


class NarrationError(RuntimeError):
    """A narration request that could not be completed.

    ``code`` is stable and translatable; ``public_message`` is application copy,
    never an upstream body. ``retryable`` says whether the same request may be
    attempted again without changing anything — a 429 is, a 401 is not.
    """

    def __init__(
        self,
        code: str,
        *,
        public_message: str = "",
        retryable: bool = False,
        status_code: int | None = None,
    ) -> None:
        self.code = code
        self.public_message = public_message or code
        self.retryable = retryable
        self.status_code = status_code
        super().__init__(self.public_message)


class NarrationRequestError(NarrationError):
    """The request itself is malformed; no provider was contacted."""

    def __init__(self, message: str) -> None:
        super().__init__("invalid_request", public_message=message)


@dataclass(frozen=True, slots=True)
class NarrationRequest:
    """Everything that determines the produced audio.

    Two requests with equal canonical fields must produce interchangeable audio;
    that is the property the cache key depends on, so a field that changes the
    sound (voice, rate, pitch, style, format) is part of the key and a field that
    does not (a display name) is not.
    """

    text: str
    locale: str = "fa-IR"
    voice: str = ""
    provider: str = ""
    model_version: str = ""
    output_format: str = "audio-24khz-48kbitrate-mono-mp3"
    rate: str = ""
    pitch: str = ""
    style: str = ""

    def normalized_text(self) -> str:
        """The exact text that will be spoken, in one canonical form.

        Unicode is normalised to NFC and every run of whitespace becomes one
        space, because a provider treats those as the same utterance while a
        cache key would not.
        """

        text = unicodedata.normalize("NFC", str(self.text or ""))
        return " ".join(text.split())

    def validate(self) -> None:
        """Raise :class:`NarrationRequestError` for anything unusable."""

        text = self.normalized_text()
        if not text:
            raise NarrationRequestError("There is no text to speak.")
        if len(text) > MAX_REQUEST_CHARS:
            raise NarrationRequestError(
                f"One narration request may contain at most {MAX_REQUEST_CHARS} characters."
            )
        if not _LOCALE.match(str(self.locale or "")):
            raise NarrationRequestError("The narration locale is not a valid language tag.")
        if self.voice and not _VOICE.match(str(self.voice)):
            raise NarrationRequestError("The narration voice identifier is not valid.")
        if not _FORMAT.match(str(self.output_format or "")):
            raise NarrationRequestError("The requested audio format is not valid.")
        for name, value in (("rate", self.rate), ("pitch", self.pitch)):
            if value and not _PROSODY.match(str(value)):
                raise NarrationRequestError(
                    f"Prosody {name} must look like '+10%' or '-5%'."
                )
        if self.style:
            style = str(self.style)
            if len(style) > MAX_STYLE_CHARS:
                raise NarrationRequestError(
                    f"A speaking style may contain at most {MAX_STYLE_CHARS} characters."
                )
            if not _STYLE.match(style):
                raise NarrationRequestError("The speaking style is not valid.")

    def canonical(self) -> dict[str, str]:
        """The fields that define this request, in a fixed order."""

        return {
            "text": self.normalized_text(),
            "locale": str(self.locale or "").strip(),
            "voice": str(self.voice or "").strip(),
            "provider": str(self.provider or "").strip(),
            "model_version": str(self.model_version or "").strip(),
            "output_format": str(self.output_format or "").strip(),
            "rate": str(self.rate or "").strip(),
            "pitch": str(self.pitch or "").strip(),
            "style": str(self.style or "").strip(),
        }

    def cache_key(self) -> str:
        """A SHA-256 over the canonical form, prefixed with the key version."""

        payload = json.dumps(
            {"version": CACHE_KEY_VERSION, **self.canonical()},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @property
    def characters(self) -> int:
        return len(self.normalized_text())


@dataclass(frozen=True, slots=True)
class NarrationResult:
    """What a provider actually produced."""

    audio: bytes
    content_type: str
    output_format: str
    provider: str
    model_version: str
    voice: str
    locale: str
    characters: int
    duration_seconds: float | None = None
    cost_usd: float | None = None
    #: True when the bytes came from the cache rather than a new request. A
    #: cached result costs nothing and must not be counted twice.
    cached: bool = False
    #: True for a deterministic test double. Never true for a real provider, and
    #: recorded on the lesson artifact so a stub can never read as real speech.
    synthetic: bool = False
    request_id: str = ""
    latency_ms: int = 0
    sha256: str = ""

    def __post_init__(self) -> None:
        if not self.sha256 and self.audio:
            object.__setattr__(self, "sha256", hashlib.sha256(self.audio).hexdigest())

    @property
    def size_bytes(self) -> int:
        return len(self.audio or b"")

    def as_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "model_version": self.model_version,
            "voice": self.voice,
            "locale": self.locale,
            "output_format": self.output_format,
            "content_type": self.content_type,
            "characters": self.characters,
            "duration_seconds": (
                None if self.duration_seconds is None else round(self.duration_seconds, 3)
            ),
            "cost_usd": None if self.cost_usd is None else round(self.cost_usd, 6),
            "cached": self.cached,
            "synthetic": self.synthetic,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "latency_ms": self.latency_ms,
        }


@runtime_checkable
class NarrationProvider(Protocol):
    """One voice backend.

    Implementations must be stateless between calls and must never fall back to
    another provider: the pipeline refuses to speak at all rather than speak in
    a voice nobody approved.
    """

    provider_id: str
    model_version: str

    async def synthesize(self, request: NarrationRequest) -> NarrationResult:
        """Produce audio for one validated request."""


@dataclass(frozen=True, slots=True)
class NarrationCapabilities:
    """What a provider says it can do, for readiness reporting."""

    provider_id: str
    configured: bool
    enabled: bool
    voices: tuple[str, ...] = ()
    formats: tuple[str, ...] = ()
    reason_key: str = ""
    detail: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider_id,
            "configured": self.configured,
            "enabled": self.enabled,
            "voices": list(self.voices),
            "formats": list(self.formats),
            "reason_key": self.reason_key,
        }


__all__ = [
    "CACHE_KEY_VERSION",
    "MAX_REQUEST_CHARS",
    "MAX_STYLE_CHARS",
    "NarrationCapabilities",
    "NarrationError",
    "NarrationProvider",
    "NarrationRequest",
    "NarrationRequestError",
    "NarrationResult",
]
