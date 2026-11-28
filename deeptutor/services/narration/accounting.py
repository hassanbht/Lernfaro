"""Accounting for narration (TTS) provider dispatches.

Narration is the third kind of billable AI operation in this product, and it
bills like neither of the other two:

* **Azure Speech** charges per character of *input* (the text spoken).
* **Gemini TTS** charges text input tokens **and** audio output tokens.
* A local/stub narrator charges nothing at all, and a cache hit charges nothing
  again — neither may ever appear as a provider dispatch.

So a narration row carries several native units at once. The canonical ledger
(``ai_reservations``) still owns the lifecycle — reserve, durable dispatch intent,
settle once — while ``ai_media_invocations`` holds the units, keyed by the same
reservation id and labelled ``capability="narration"``, ``modality="audio"``.

Two distinctions this module refuses to blur:

* **Characters sent is not characters billed.** It is the best evidence a client
  can have, and it is recorded as such — ``derived_from_evidence``, never
  ``provider_reported``.
* **Audio seconds measured is not audio seconds billed.** The duration comes from
  the audio bytes we received; the provider may bill a different quantity (a
  minimum, a rounded second, a voice tier). It is recorded as measured evidence
  with the charge left *unknown*.

Nothing here stores the spoken text, the audio, or a credential. The row records
which provider and voice spoke, how much text went in, how much audio came back,
and whether anyone could confirm the charge.
"""

from __future__ import annotations

import hashlib
from typing import Any, Mapping

from deeptutor.services.media_accounting import (
    CAPABILITY_NARRATION,
    MediaDispatch,
    begin_media_dispatch,
)

#: Native units, named for what they count rather than for a provider.
UNIT_CHARACTERS = "tts_characters"
UNIT_AUDIO_SECONDS = "tts_audio_seconds"
UNIT_INPUT_TOKENS = "tts_input_tokens"
UNIT_AUDIO_TOKENS = "tts_audio_tokens"

#: Providers that bill per character of input. Everything else that is not
#: synthetic is treated as token-billed, which is the honest default: an unknown
#: provider must not be reported as if it were character-billed.
CHARACTER_BILLED = ("azure_speech",)


def request_digest(text: str, *, voice: str, locale: str, model: str) -> str:
    """A stable id for one logical narration request.

    Used as the idempotency key, so a retried job that re-sends the *same*
    request resolves to the existing dispatch instead of opening a second
    billable attempt. The text itself never leaves this function.
    """

    digest = hashlib.sha256()
    for part in (text, voice, locale, model):
        digest.update(str(part).encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


def begin_narration_dispatch(
    *,
    provider: str,
    model: str,
    voice: str = "",
    characters: int = 0,
    operation: str = "synthesize",
    text: str = "",
    locale: str = "",
    dispatch_key: str = "",
    detail: Mapping[str, Any] | None = None,
) -> MediaDispatch:
    """Reserve one narration dispatch before the provider is called.

    The reservation holds **zero tokens**, like the other media capabilities, so
    speech can never be mistaken for text consumption. The characters sent are
    recorded as requested units; they are joined by measured audio units at
    settlement.
    """

    metadata = {
        "voice": voice,
        "characters": int(characters or 0),
        "billing_model": (
            "per_character" if provider in CHARACTER_BILLED else "per_token"
        ),
    }
    metadata.update(dict(detail or {}))

    key = dispatch_key or (
        "narration:"
        + request_digest(text, voice=voice, locale=locale, model=model)[:32]
        + f":{operation}"
    )

    return begin_media_dispatch(
        capability=CAPABILITY_NARRATION,
        modality="audio",
        provider=provider,
        model=model,
        operation=operation,
        unit_name=UNIT_CHARACTERS,
        units_requested=float(characters or 0),
        units={UNIT_CHARACTERS: float(characters or 0)},
        dispatch_key=key,
        detail=metadata,
    )


async def accounted_synthesize(provider: Any, request: Any, *, operation: str = "synthesize"):
    """Call a provider exactly once, accounted before transport.

    Used by the evaluation harnesses (voice pilot, mixed-language benchmark),
    which speak through a provider directly rather than through
    :class:`~deeptutor.services.narration.service.NarrationService`. A harness
    that spends an operator's credits is still a billable dispatch, so it gets
    the same reservation the production path gets.

    The exception contract is unchanged: whatever the provider raises is raised
    again, after the reservation is kept conservatively.
    """

    if getattr(provider, "synthetic", False):
        # A synthetic provider cannot spend money, so it writes no row.
        return await provider.synthesize(request)

    dispatch = begin_narration_dispatch(
        provider=getattr(provider, "provider_id", ""),
        model=getattr(provider, "model_version", ""),
        voice=getattr(request, "voice", "") or "",
        characters=getattr(request, "characters", 0) or 0,
        text=getattr(request, "text", "") or "",
        locale=getattr(request, "locale", "") or "",
        operation=operation,
    )
    try:
        result = await provider.synthesize(request)
    except BaseException as exc:
        dispatch.failed(detail=type(exc).__name__)
        raise

    audio_tokens = None
    usage = getattr(provider, "last_usage", None)
    if isinstance(usage, Mapping):
        raw = usage.get("audio_tokens_from_measured_seconds")
        audio_tokens = int(raw) if isinstance(raw, (int, float)) else None
    dispatch.settled(
        units=measured_units(
            characters=getattr(request, "characters", 0) or 0,
            duration_seconds=getattr(result, "duration_seconds", None),
            audio_tokens=audio_tokens,
        ),
        extra={
            "measured_seconds": getattr(result, "duration_seconds", None),
            "audio_tokens_derived": audio_tokens is not None,
        },
    )
    return result


def measured_units(
    *,
    characters: int,
    duration_seconds: float | None,
    audio_tokens: int | None = None,
) -> dict[str, float]:
    """The units a completed narration actually evidenced."""

    units = {UNIT_CHARACTERS: float(characters or 0)}
    if duration_seconds is not None and duration_seconds > 0:
        units[UNIT_AUDIO_SECONDS] = round(float(duration_seconds), 3)
    if audio_tokens is not None and audio_tokens > 0:
        units[UNIT_AUDIO_TOKENS] = float(audio_tokens)
    return units


__all__ = [
    "CHARACTER_BILLED",
    "UNIT_AUDIO_SECONDS",
    "UNIT_AUDIO_TOKENS",
    "UNIT_CHARACTERS",
    "UNIT_INPUT_TOKENS",
    "accounted_synthesize",
    "begin_narration_dispatch",
    "measured_units",
    "request_digest",
]
