"""Azure Speech, real-time text-to-speech, for the Persian pilot.

This is one adapter behind :class:`~deeptutor.services.narration.contract.
NarrationProvider`. It knows the Azure REST shape and nothing about lessons,
jobs, budgets or caching — those live in the service that calls it.

What it deliberately does
-------------------------
* **One request per scene, no retry.** Each synthesis call is billable. An
  automatic retry after an ambiguous failure could pay twice for one line, so a
  failed call is reported and the job decides. ``429`` says the request may be
  retried later; nothing retries it here.
* **The official real-time endpoint.** ``POST {endpoint}/cognitiveservices/v1``
  with ``Content-Type: application/ssml+xml`` and an
  ``X-Microsoft-OutputFormat`` header. No chat-completion endpoint is used for
  speech, ever.
* **Sanitized errors.** The response body can echo the submitted text, so it is
  never put in an exception, a log line or a job record. Only the status code
  and a stable error code cross the boundary.
* **No credential in memory longer than needed.** The key is read from the
  environment at call time; it is not written to settings files, not logged, and
  its ``repr`` is suppressed so an accidental ``print(settings)`` cannot leak it.

Configuration (environment only)::

    AZURE_SPEECH_KEY=...                     # required
    AZURE_SPEECH_REGION=westeurope           # required; an EU region is preferred
    AZURE_SPEECH_ENDPOINT=...                # optional full endpoint override
    DEEPTUTOR_AZURE_SPEECH_PILOT=1           # required: this is a development pilot
    DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD=1.00   # required: a hard ceiling

The pilot flag is separate from the credential on purpose: a key in the
environment configures the adapter, but only an operator who also enables the
pilot may spend money with it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
import time
from typing import Any
from xml.sax.saxutils import escape

from deeptutor.services.media.assets import audio_duration_seconds, sniff_audio
from deeptutor.services.narration.contract import (
    NarrationCapabilities,
    NarrationError,
    NarrationRequest,
    NarrationResult,
)
from deeptutor.services.narration import voices
from deeptutor.services.narration.pricing import AZURE_NEURAL_STANDARD, price_for

PROVIDER_ID = "azure_speech"
MODEL_VERSION = "azure-neural-standard"

#: The two Persian (Iran) standard neural voices documented by Microsoft. Both
#: are standard voices: no styles, roles, phonemes or custom lexicon.
FA_IR_VOICES: tuple[str, ...] = ("fa-IR-DilaraNeural", "fa-IR-FaridNeural")

#: Output formats this adapter will request. All are small, mono, and readable
#: by the duration parser, which is what the scene timing depends on.
OUTPUT_FORMATS: dict[str, str] = {
    "audio-24khz-48kbitrate-mono-mp3": "audio/mpeg",
    "audio-16khz-32kbitrate-mono-mp3": "audio/mpeg",
    "riff-24khz-16bit-mono-pcm": "audio/wav",
}

DEFAULT_FORMAT = "audio-24khz-48kbitrate-mono-mp3"
DEFAULT_TIMEOUT_SECONDS = 30
MAX_TIMEOUT_SECONDS = 120

#: EU regions first: the pilot prefers an EU data boundary. The list is not a
#: claim that a voice is available there — that is verified per resource.
PREFERRED_EU_REGIONS: tuple[str, ...] = (
    "westeurope",
    "northeurope",
    "germanywestcentral",
    "francecentral",
    "swedencentral",
    "switzerlandnorth",
    "uksouth",
    "italynorth",
    "polandcentral",
    "austriaeast",
)

_REGION = re.compile(r"^[a-z0-9]{3,32}$")

KEY_ENV = "AZURE_SPEECH_KEY"
REGION_ENV = "AZURE_SPEECH_REGION"
ENDPOINT_ENV = "AZURE_SPEECH_ENDPOINT"
PILOT_ENV = "DEEPTUTOR_AZURE_SPEECH_PILOT"
BUDGET_ENV = "DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD"
#: Optional per-locale override of the recorded default voice. Unset is the
#: normal case: the defaults in :mod:`deeptutor.services.narration.voices` are the
#: owner-approved product decision, and this setting exists so one locale can be
#: changed without editing code. It applies only to the locale the value names —
#: an English override never becomes the Persian narrator.
VOICE_ENV = "DEEPTUTOR_AZURE_SPEECH_VOICE"

#: The locale the lesson pipeline narrates in. Voice resolution is per locale, so
#: readiness reports this one; the full table is reported alongside it.
LESSON_LOCALE = "fa-IR"

#: The Azure voice-list endpoint, on the same regional host as the TTS endpoint.
VOICE_LIST_PATH = "cognitiveservices/voices/list"
VOICE_LIST_TIMEOUT_SECONDS = 15


def _truthy(value: str) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def selected_voice(environ: dict[str, str] | None = None) -> str:
    """The operator's voice override, or ``""`` when none is usable.

    This reads the setting; it does not decide which voice a lesson uses. A value
    is accepted only when it is a well-formed Azure neural voice for a language
    this product narrates (Persian, German, English). Anything else — a typo, a
    voice for an unrelated language, a truncated identifier — returns ``""``
    rather than being passed through to fail later, after a lesson has been
    planned.
    """

    source = os.environ if environ is None else environ
    configured = str(source.get(VOICE_ENV, "") or "").strip()
    if not configured:
        return ""
    voice_locale = voices.locale_of_voice(configured)
    if not voice_locale:
        return ""
    if voice_locale.split("-")[0].lower() not in voices.SUPPORTED_LANGUAGES:
        return ""
    return configured


def selected_voice_for(locale: str, environ: dict[str, str] | None = None) -> str:
    """The voice a lesson in ``locale`` may speak in, or ``""`` if none may.

    The operator override wins *for its own locale only*; every other locale
    keeps its recorded default. That ordering matters when one environment
    variable is shared by a deployment that narrates three languages: an English
    override must not withdraw the Persian voice.
    """

    override = selected_voice(environ)
    if override and voices.voice_matches_locale(locale, override):
        return override
    return voices.default_voice(locale)


def voice_selection(locale: str, environ: dict[str, str] | None = None):
    """Full resolution — voice, provenance and reason — for one locale.

    The override is passed on only when it names this locale. Otherwise an
    English override would read as a *misconfiguration* of Persian and withdraw
    its narrator, which is not what an operator setting one language's voice
    asked for. A mismatch that reaches :func:`voices.resolve` directly is still
    refused, so the function stays safe for callers that pass an explicit value.
    """

    override = selected_voice(environ)
    if override and not voices.voice_matches_locale(locale, override):
        override = ""
    return voices.resolve(locale, override=override)


@dataclass(frozen=True, slots=True)
class AzureSpeechSettings:
    """Everything the adapter needs, resolved from the environment."""

    #: Suppressed from ``repr`` so a stray log line cannot print the credential.
    key: str = field(default="", repr=False)
    region: str = ""
    endpoint: str = ""
    pilot_enabled: bool = False
    budget_usd: float | None = None
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS

    @property
    def configured(self) -> bool:
        return bool(self.key and self.region)

    @property
    def endpoint_url(self) -> str:
        if self.endpoint:
            base = self.endpoint.rstrip("/")
            if base.endswith("/cognitiveservices/v1"):
                return base
            return f"{base}/cognitiveservices/v1"
        return f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1"

    @property
    def voice_list_url(self) -> str:
        """The regional voice catalog, derived from the same region as TTS.

        Derived rather than configured: a voice list read from a different
        resource would answer a question nobody asked, which is exactly the
        mistake a separate endpoint variable invites.
        """

        base = self.endpoint.rstrip("/") if self.endpoint else ""
        if base and base.endswith("/cognitiveservices/v1"):
            base = base[: -len("/v1")]
        if not base:
            base = f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices"
        return f"{base}/voices/list"

    @property
    def eu_region(self) -> bool:
        return self.region in PREFERRED_EU_REGIONS

    def problems(self) -> list[str]:
        """Configuration problems, in words an operator can act on."""

        issues: list[str] = []
        if not self.key:
            issues.append(f"{KEY_ENV} is not set.")
        if not self.region:
            issues.append(f"{REGION_ENV} is not set.")
        elif not _REGION.match(self.region):
            issues.append(f"{REGION_ENV} is not a valid Azure region identifier.")
        if not self.pilot_enabled:
            issues.append(f"{PILOT_ENV} is not enabled, so the pilot may not spend money.")
        if self.budget_usd is None:
            issues.append(f"{BUDGET_ENV} is not set, so the pilot has no ceiling.")
        elif self.budget_usd <= 0:
            issues.append(f"{BUDGET_ENV} must be greater than zero.")
        return issues

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "AzureSpeechSettings":
        source = os.environ if environ is None else environ
        budget: float | None = None
        raw_budget = str(source.get(BUDGET_ENV, "") or "").strip()
        if raw_budget:
            try:
                budget = float(raw_budget)
            except ValueError:
                budget = None
        raw_timeout = str(source.get("DEEPTUTOR_AZURE_SPEECH_TIMEOUT_SECONDS", "") or "").strip()
        timeout = DEFAULT_TIMEOUT_SECONDS
        if raw_timeout.isdigit():
            timeout = max(5, min(MAX_TIMEOUT_SECONDS, int(raw_timeout)))
        return cls(
            key=str(source.get(KEY_ENV, "") or "").strip(),
            region=str(source.get(REGION_ENV, "") or "").strip().lower(),
            endpoint=str(source.get(ENDPOINT_ENV, "") or "").strip(),
            pilot_enabled=_truthy(source.get(PILOT_ENV, "")),
            budget_usd=budget,
            timeout_seconds=timeout,
        )


def documented_voices() -> tuple[str, ...]:
    """Every voice this deployment has a record for.

    Two sources: the recorded per-locale defaults, and the documented Persian
    candidates. Farid is not the default anyone chose, but he is a known voice
    for a language this product narrates, so a later comparison may still name
    him; an identifier nobody recorded is not accepted at all.
    """

    known = list(voices.known_voices())
    for voice in FA_IR_VOICES:
        if voice not in known:
            known.append(voice)
    return tuple(known)


def voice_supported(locale: str, voice: str) -> bool:
    """Whether this adapter will ask for this voice in this locale.

    Two conditions, both necessary:

    * the voice's own language must match the locale — an English voice may never
      speak Persian, and Austrian German is not standard German;
    * the voice must be one this deployment has *recorded*: either a default from
      :mod:`deeptutor.services.narration.voices` or the operator's configured
      override. A well-formed but unknown identifier is refused here rather than
      sent, because the only thing a guessed voice name can produce is a failed
      request.
    """

    if not voices.voice_matches_locale(locale, voice):
        return False
    if str(voice) in documented_voices():
        return True
    return selected_voice_for(locale) == str(voice)


#: The two locales a segmented Persian narration switches between: the sentence's
#: own language, and the language of the technical terms embedded in it.
CODE_SWITCH_LOCALES: tuple[str, ...] = ("fa-IR", "en-US")


def code_switch_voices(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The voice each locale of a code-switching narration would speak in.

    Both come from the recorded per-locale table and the operator's override, so
    the segmented variant cannot invent a voice that the rest of the product would
    refuse to use for that language.
    """

    return {locale: selected_voice_for(locale, environ) for locale in CODE_SWITCH_LOCALES}


def verify_code_switch_voices(environ: dict[str, str] | None = None) -> dict[str, Any]:
    """Check that every voice a segmented narration needs is documented here.

    Local and credential-free on purpose: it answers "would this adapter accept
    each voice for its locale?", not "does the resource currently serve it?" — the
    latter is :func:`verify_voices`, which needs a key and a request. A segmented
    narration that asked for an undocumented voice would fail after the Persian
    half had already been billed, so it is checked before any request.
    """

    rows: list[dict[str, Any]] = []
    for locale in CODE_SWITCH_LOCALES:
        voice = selected_voice_for(locale, environ)
        rows.append(
            {
                "locale": locale,
                "voice": voice,
                "supported": bool(voice) and voice_supported(locale, voice),
            }
        )
    missing = [str(row["locale"]) for row in rows if not row["supported"]]
    return {
        "checked": True,
        "verified": not missing,
        "reason_key": "" if not missing else "voiceNotSelected",
        "detail": (
            ""
            if not missing
            else "No documented narration voice exists for " + ", ".join(missing) + "."
        ),
        "voices": rows,
    }


def build_ssml(request: NarrationRequest) -> str:
    """The SSML body for one request.

    The text is XML-escaped, the voice is checked against the documented list
    before it is interpolated, and prosody is only applied when the request
    carries a validated value. Persian voices support neither styles nor
    phonemes, so neither element is ever emitted for them.
    """

    if not voice_supported(request.locale, request.voice):
        raise NarrationError(
            "unsupported_voice",
            public_message="The requested voice is not available for this language.",
        )
    body = escape(request.normalized_text())
    if request.rate or request.pitch:
        attributes = ""
        if request.rate:
            attributes += f' rate="{escape(request.rate)}"'
        if request.pitch:
            attributes += f' pitch="{escape(request.pitch)}"'
        body = f"<prosody{attributes}>{body}</prosody>"
    return (
        "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' "
        f"xml:lang='{escape(request.locale)}'>"
        f"<voice name='{escape(request.voice)}'>{body}</voice>"
        "</speak>"
    )


async def fetch_voice_list(
    settings: AzureSpeechSettings, *, transport: Any = None
) -> list[dict[str, Any]]:
    """The voices this resource actually offers, read from the regional catalog.

    A documented voice identifier and a voice available on *your* resource are
    two different facts. The catalog is the only authority for the second, and a
    synthesis request that names an absent voice is a failed request that may
    still be billed, so it is worth one extra read-only call first.

    Read-only, authenticated, and no request body: nothing about the corpus
    leaves the machine here.
    """

    if not settings.configured:
        raise NarrationError(
            "not_configured",
            public_message="Azure Speech is not configured on this server.",
        )

    import httpx

    headers = {
        "Ocp-Apim-Subscription-Key": settings.key,
        "Accept": "application/json",
        "User-Agent": "DeepTutor-SmartBookTutor/1.0",
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(VOICE_LIST_TIMEOUT_SECONDS),
            transport=transport,
        ) as client:
            response = await client.get(settings.voice_list_url, headers=headers)
    except httpx.TimeoutException as exc:
        raise NarrationError(
            "timeout",
            public_message="The voice list did not answer in time.",
            retryable=True,
        ) from exc
    except httpx.HTTPError as exc:
        raise NarrationError(
            "transport_error",
            public_message="The voice list could not be reached.",
            retryable=True,
        ) from exc

    if response.status_code in (401, 403):
        raise NarrationError(
            "unauthorized",
            public_message="The speech service rejected this resource's credentials.",
            status_code=response.status_code,
        )
    if response.status_code >= 500:
        raise NarrationError(
            "provider_error",
            public_message="The speech service reported an internal error.",
            retryable=True,
            status_code=response.status_code,
        )
    if response.status_code != 200:
        raise NarrationError(
            "request_rejected",
            public_message="The voice list request was rejected.",
            status_code=response.status_code,
        )
    try:
        payload = response.json()
    except ValueError as exc:
        # A JSON parse carries the body in its message; it is never propagated.
        raise NarrationError(
            "invalid_response",
            public_message="The voice list was not readable.",
        ) from exc
    if not isinstance(payload, list):
        raise NarrationError(
            "invalid_response",
            public_message="The voice list was not readable.",
        )
    return [row for row in payload if isinstance(row, dict)]


async def verify_voices(
    settings: AzureSpeechSettings,
    required: Any,
    *,
    transport: Any = None,
) -> dict[str, Any]:
    """Check each required voice against the resource's own catalog.

    Returns a report rather than raising, because "this voice is not on this
    resource" is an answer the operator needs to see, not an exception to catch.
    The three outcomes are deliberately distinct: not checked (no credential),
    absent, and present-but-in-another-locale.
    """

    wanted = [str(voice).strip() for voice in required if str(voice or "").strip()]
    try:
        catalog = await fetch_voice_list(settings, transport=transport)
    except NarrationError as exc:
        return {
            "checked": False,
            "verified": False,
            "reason_key": exc.code,
            "endpoint_host": voices_host(settings),
            "resource_voices": 0,
            "voices": [
                {"voice": voice, "present": False, "status": "not_checked"}
                for voice in wanted
            ],
            "missing": wanted,
            "merged_into": [],
        }

    by_name = {
        str(row.get("ShortName") or "").strip().lower(): row for row in catalog
    }
    rows: list[dict[str, Any]] = []
    merged: list[dict[str, Any]] = []
    for voice in wanted:
        row = by_name.get(voice.lower())
        expected_locale = voices.locale_of_voice(voice)
        if row is None:
            rows.append(
                {
                    "voice": voice,
                    "locale": expected_locale,
                    "present": False,
                    "status": "missing",
                }
            )
            continue
        reported = str(row.get("Locale") or "")
        matches = voices.canonical_locale(reported) == expected_locale
        rows.append(
            {
                "voice": voice,
                "locale": expected_locale,
                "reported_locale": reported,
                "gender": str(row.get("Gender") or ""),
                "present": True,
                "status": "ok" if matches else "locale_mismatch",
            }
        )
        if not matches:
            merged.append({"voice": voice, "reported_locale": reported})

    missing = [row["voice"] for row in rows if row["status"] == "missing"]
    mismatched = [row["voice"] for row in rows if row["status"] == "locale_mismatch"]
    ok = not missing and not mismatched
    return {
        "checked": True,
        "verified": ok,
        "reason_key": "" if ok else "voiceUnavailable",
        "endpoint_host": voices_host(settings),
        "resource_voices": len(catalog),
        "voices": rows,
        "missing": missing,
        "locale_mismatch": mismatched,
    }


def voices_host(settings: AzureSpeechSettings) -> str:
    """The regional host a verification read actually contacted (not a secret)."""

    from urllib.parse import urlparse

    if not settings.region:
        # Without a region the derived URL would be `https://.tts…`, which reads
        # like a real host in a report and is not one.
        return ""
    return (urlparse(settings.voice_list_url).hostname or "").lower()


class AzureSpeechProvider:
    """The Azure Speech real-time TTS provider."""

    provider_id = PROVIDER_ID
    model_version = MODEL_VERSION

    def __init__(self, settings: AzureSpeechSettings, *, transport: Any = None) -> None:
        self.settings = settings
        self._transport = transport

    # -- capabilities -----------------------------------------------------

    def capabilities(self) -> NarrationCapabilities:
        problems = self.settings.problems()
        if not self.settings.configured:
            reason = "notConfigured"
        elif not self.settings.pilot_enabled:
            reason = "pilotDisabled"
        elif self.settings.budget_usd is None or self.settings.budget_usd <= 0:
            reason = "budgetUnconfigured"
        elif problems:
            # The key, region, pilot switch and budget are all present, so
            # whatever remains is a malformed value — an unusable region
            # identifier, for instance. Without this branch the stage would
            # report ``enabled: false`` with no reason at all, which reads to an
            # operator as an unexplained outage.
            reason = "invalidConfiguration"
        else:
            reason = ""
        return NarrationCapabilities(
            provider_id=PROVIDER_ID,
            configured=self.settings.configured,
            enabled=bool(self.settings.configured and not problems),
            voices=documented_voices(),
            formats=tuple(OUTPUT_FORMATS),
            reason_key=reason,
            detail="; ".join(problems),
        )

    # -- synthesis --------------------------------------------------------

    async def synthesize(self, request: NarrationRequest) -> NarrationResult:
        request.validate()
        settings = self.settings
        if not settings.configured:
            raise NarrationError(
                "not_configured",
                public_message="Azure Speech is not configured on this server.",
            )
        if not settings.pilot_enabled:
            raise NarrationError(
                "pilot_disabled",
                public_message="The Azure Speech pilot is not enabled on this server.",
            )
        output_format = str(request.output_format or DEFAULT_FORMAT)
        if output_format not in OUTPUT_FORMATS:
            raise NarrationError(
                "unsupported_format",
                public_message="The requested audio format is not one this pilot supports.",
            )
        ssml = build_ssml(request)

        import httpx

        headers = {
            "Ocp-Apim-Subscription-Key": settings.key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": output_format,
            "User-Agent": "DeepTutor-SmartBookTutor/1.0",
            "Accept": "audio/*",
        }
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(settings.timeout_seconds),
                transport=self._transport,
            ) as client:
                response = await client.post(settings.endpoint_url, headers=headers, content=ssml)
        except httpx.TimeoutException as exc:
            raise NarrationError(
                "timeout",
                public_message="The speech service did not answer in time.",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise NarrationError(
                "transport_error",
                public_message="The speech service could not be reached.",
                retryable=True,
            ) from exc
        latency_ms = int((time.monotonic() - started) * 1000)

        if response.status_code == 429:
            raise NarrationError(
                "rate_limited",
                public_message="The speech service is rate limiting this resource.",
                retryable=True,
                status_code=429,
            )
        if response.status_code in (401, 403):
            # A bad key is an operator problem; saying so is not a leak, and the
            # alternative (a generic failure) hides a one-line fix.
            raise NarrationError(
                "unauthorized",
                public_message="The speech service rejected this resource's credentials.",
                status_code=response.status_code,
            )
        if response.status_code >= 500:
            raise NarrationError(
                "provider_error",
                public_message="The speech service reported an internal error.",
                retryable=True,
                status_code=response.status_code,
            )
        if response.status_code != 200:
            raise NarrationError(
                "request_rejected",
                public_message="The speech service rejected this narration request.",
                status_code=response.status_code,
            )

        audio = response.content or b""
        content_type = str(response.headers.get("content-type") or "").split(";")[0].strip()
        if not content_type.startswith("audio/"):
            # A 200 with JSON in it is an error body wearing a success code.
            raise NarrationError(
                "invalid_audio",
                public_message="The speech service returned no audio.",
            )
        if not audio or sniff_audio(audio) is None:
            raise NarrationError(
                "invalid_audio",
                public_message="The speech service returned something that is not audio.",
            )

        measured, _container = audio_duration_seconds(audio)
        price = price_for(PROVIDER_ID, AZURE_NEURAL_STANDARD.sku)
        return NarrationResult(
            audio=audio,
            content_type=content_type or OUTPUT_FORMATS[output_format],
            output_format=output_format,
            provider=PROVIDER_ID,
            model_version=MODEL_VERSION,
            voice=request.voice,
            locale=request.locale,
            characters=request.characters,
            duration_seconds=measured,
            cost_usd=price.estimate_usd(request.characters),
            synthetic=False,
            request_id=str(response.headers.get("x-requestid") or ""),
            latency_ms=latency_ms,
        )


def provider_from_env(*, transport: Any = None) -> AzureSpeechProvider:
    return AzureSpeechProvider(AzureSpeechSettings.from_env(), transport=transport)


__all__ = [
    "BUDGET_ENV",
    "CODE_SWITCH_LOCALES",
    "DEFAULT_FORMAT",
    "ENDPOINT_ENV",
    "FA_IR_VOICES",
    "KEY_ENV",
    "LESSON_LOCALE",
    "MODEL_VERSION",
    "OUTPUT_FORMATS",
    "PILOT_ENV",
    "PREFERRED_EU_REGIONS",
    "PROVIDER_ID",
    "REGION_ENV",
    "VOICE_ENV",
    "VOICE_LIST_PATH",
    "AzureSpeechProvider",
    "AzureSpeechSettings",
    "build_ssml",
    "code_switch_voices",
    "documented_voices",
    "fetch_voice_list",
    "provider_from_env",
    "selected_voice",
    "selected_voice_for",
    "verify_code_switch_voices",
    "verify_voices",
    "voice_selection",
    "voice_supported",
    "voices_host",
]
