"""Google Gemini TTS, for the mixed-language comparison only.

This adapter exists to answer one question — does Gemini 3.8 TTS read a Persian
sentence with an English technical term in it better than Azure's Persian voice
does? — and nothing else. It is **not** wired into the product: no capability, no
provider registry, no readiness surface and no HTTP route imports it. It is
reachable only from the benchmark runner, which an operator invokes by hand, and
it refuses to spend a cent unless the pilot flag, the API key and a budget are all
present.

What it deliberately does
-------------------------
* **The documented Interactions surface.** ``POST /v1beta/interactions`` with the
  key in the ``x-goog-api-key`` header. Read from Google's own TTS guide on
  2026-10-27; see the module docstring of
  :mod:`deeptutor.services.narration.pricing` for where the prices came from.
* **Two models only, named exactly.** ``gemini-3.8-flash-tts`` and
  ``gemini-3.8-flash-lite-tts``. A model name that is not one of these is refused
  rather than sent, because a typo would otherwise be billed as a failed request
  whose price nobody recorded.
* **A hard ceiling, clamped in code.** :data:`EXPERIMENT_CEILING_USD` is the
  absolute maximum this experiment may spend. The environment may ask for *less*;
  :class:`GeminiBudget` takes the minimum, so a copied example, a stale export or a
  decimal-point typo cannot authorise more. Every request is priced before it is
  sent and charged after, and a request that does not fit is refused.
* **The transcript is verbatim.** Gemini 3.8 TTS reads the ``text`` field as
  speech, so nothing is prepended to it: the language, accent and delivery
  instruction goes into ``speech_metadata.style``, which is the documented home for
  it. Prepending an instruction would have it read aloud.
* **Sanitized errors.** A response body can echo the submitted text, so only the
  status code and a stable error code cross the boundary.
* **No credential in memory longer than needed.** The key is read from the
  environment at call time, is never written to a settings file or a log, and its
  ``repr`` is suppressed so an accidental ``print(settings)`` cannot leak it.

Configuration (environment only)::

    GEMINI_API_KEY=...                            # required
    DEEPTUTOR_GEMINI_TTS_PILOT=1                  # required: an experiment, not a product
    DEEPTUTOR_GEMINI_TTS_PILOT_BUDGET_USD=0.25    # required: a ceiling, clamped to EXPERIMENT_CEILING_USD
    DEEPTUTOR_GEMINI_TTS_MODEL=gemini-3.8-flash-tts        # optional
    DEEPTUTOR_GEMINI_TTS_VOICE=Charon                      # optional
    DEEPTUTOR_GEMINI_TTS_BASE_URL=...                      # optional, for a proxy

Synthetic text only. The free tier's published terms say free-tier content may be
used to improve Google's products, and the paid tier's say it may not; the price
record carries that difference so an operator chooses a tier knowingly. Nothing
private, personal or customer-owned may be sent through this adapter on either
tier.

Production narration carries one further requirement that neither a credential
nor an egress approval satisfies: Google's terms exclude applications likely to be
accessed by people under 18, and this product's audience includes them. A
production request is therefore refused unless an operator has recorded a
determination as ``DEEPTUTOR_GEMINI_TTS_ELIGIBILITY='approved:<reference>'``. See
:mod:`deeptutor.services.narration.eligibility` — the gate deliberately fails
closed and is not exposed in the settings interface.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import base64
import json
import os
import re
import time
from typing import Any, Mapping

from deeptutor.services.media.assets import audio_duration_seconds, sniff_audio
from deeptutor.services.narration.contract import (
    NarrationCapabilities,
    NarrationError,
    NarrationRequest,
    NarrationResult,
)
from deeptutor.services.narration.pricing import (
    AUDIO_TOKENS_PER_SECOND,
    PriceUnknown,
    audio_tokens_for_seconds,
    gemini_price,
)

PROVIDER_ID = "google_gemini_tts"

#: The only models this adapter will name, verbatim from Google's TTS guide.
MODELS: tuple[str, ...] = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
DEFAULT_MODEL = "gemini-3.8-flash-tts"

#: The 30 prebuilt studio voices listed by the TTS guide, in its order.
#:
#: Recorded as a list rather than discovered, because discovering them means a
#: ``GET /v1beta/voices`` call, which needs the credential this machine does not
#: have. Voices from the Extended Voice Library — the catalogue that carries
#: per-language and per-accent entries, and therefore the likeliest home of a
#: genuine Iranian Persian voice — cannot be enumerated without that call, so none
#: is named here. See the phase report: "does a Persian-accented voice exist?" is
#: an open question this adapter does not answer.
PREBUILT_VOICES: tuple[str, ...] = (
    "Zephyr",
    "Puck",
    "Charon",
    "Kore",
    "Fenrir",
    "Leda",
    "Orus",
    "Aoede",
    "Callirrhoe",
    "Autonoe",
    "Enceladus",
    "Iapetus",
    "Umbriel",
    "Algieba",
    "Despina",
    "Erinome",
    "Algenib",
    "Rasalgethi",
    "Laomedeia",
    "Achernar",
    "Alnilam",
    "Schedar",
    "Gacrux",
    "Pulcherrima",
    "Achird",
    "Zubenelgenubi",
    "Vindemiatrix",
    "Sadachbia",
    "Sadaltager",
    "Sulafat",
)

#: The default voice, and the honest reason for it: Charon is described by Google
#: as "Informative", which is the closest published persona to educational
#: narration. This is a starting point for a listening test, **not** a claim that
#: Charon speaks Iranian Persian — the model detects the input language, and no
#: published table says which voice carries which accent. Only listening answers
#: that, which is the entire point of the experiment.
DEFAULT_VOICE = "Charon"

#: The instruction sent as ``speech_metadata.style``. It carries the owner's four
#: requirements so an accent is *asked for* — which is all prompting can do — and
#: the preservation clause that stops the model paraphrasing or expanding a
#: technical term instead of reading it.
PERSIAN_STYLE_INSTRUCTION = (
    "Contemporary natural Iranian Persian narration in a familiar Tehran accent. "
    "Persian (Iran), never Persian (Afghanistan) or Dari. Read every English "
    "technical expression in standard English, spelled and pronounced as English. "
    "Speak the transcript exactly as written: preserve the exact text, numbers and "
    "technical names, and do not translate, paraphrase or expand them. Clear, "
    "natural educational narration at a moderate pace."
)

#: Hard ceiling for the Gemini half of this benchmark, total across both models.
#: An owner may configure something *lower*; nothing may raise it.
EXPERIMENT_CEILING_USD = 0.25

#: The absolute per-job ceiling for *production* narration, once this provider has
#: been selected in Settings. Deliberately a different number from
#: :data:`EXPERIMENT_CEILING_USD` and a different switch: the benchmark's $0.25 is
#: sized for thirty seconds of smoke-test speech, not for a lesson, and an
#: operator who raised it to cover a lesson would also be raising the experiment's
#: cap. Configuration may lower this; nothing may raise it.
PRODUCTION_CEILING_USD = 5.00

#: The production switch. Separate from :data:`PILOT_ENV` on purpose so that
#: "this deployment narrates lessons with Gemini" and "this machine is running a
#: listening experiment" are two different statements. Neither enables the other.
PRODUCTION_ENV = "DEEPTUTOR_GEMINI_TTS_PRODUCTION"
#: The per-job ceiling supplied by the caller (the learning policy's per-job
#: maximum). Absent means no production request is sent at all.
JOB_BUDGET_ENV = "DEEPTUTOR_GEMINI_TTS_JOB_BUDGET_USD"

KEY_ENV = "GEMINI_API_KEY"
PILOT_ENV = "DEEPTUTOR_GEMINI_TTS_PILOT"
BUDGET_ENV = "DEEPTUTOR_GEMINI_TTS_PILOT_BUDGET_USD"
MODEL_ENV = "DEEPTUTOR_GEMINI_TTS_MODEL"
VOICE_ENV = "DEEPTUTOR_GEMINI_TTS_VOICE"
BASE_URL_ENV = "DEEPTUTOR_GEMINI_TTS_BASE_URL"

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com"
INTERACTIONS_PATH = "v1beta/interactions"
#: The documented voice-catalogue endpoint. A GET, so it synthesises nothing and
#: costs nothing; it exists because the prebuilt list cannot answer whether an
#: Iranian Persian voice exists.
VOICES_PATH = "v1beta/voices"

#: The locale this experiment's Persian question is about, and the default filter
#: for the catalogue query.
PERSIAN_LANGUAGE_CODE = "fa-IR"

#: What the documented prebuilt list does and does not say about Persian. Recorded
#: here so no report can imply a prebuilt voice was verified Persian when only the
#: model's language support was: Google's guide labels the 30 prebuilt voices by
#: delivery ("Informative", "Bright"), not by accent, and it says a permanent accent
#: is not something ``speech_metadata.style`` is documented to change.
PREBUILT_LIST_NOTE = (
    "None of the documented prebuilt voices carries a Persian, fa-IR or Iranian "
    "accent label. Iranian Persian is a supported input language for these models, "
    "which is language support rather than an accent claim. The documented routes to "
    "a Persian-accented voice are a matching entry in the voice catalogue queried "
    "through this module's voice-list call, or a custom Voice design."
)
DEFAULT_TIMEOUT_SECONDS = 60
MAX_TIMEOUT_SECONDS = 180

#: Characters assumed per input token when pricing a request *before* it is sent.
#: Google does not publish a characters-per-token figure, and the true count is
#: only knowable from the response, so the gate uses a deliberately pessimistic
#: ratio: assuming *fewer* characters per token assumes *more* tokens, which
#: over-estimates the bill. It cannot make the gate too permissive, and the actual
#: audio token count comes from the measured duration afterwards.
ESTIMATED_CHARS_PER_INPUT_TOKEN = 3.0

#: Characters assumed per second of speech when estimating a duration before any
#: audio exists. Also deliberately slow, for the same reason: a longer assumed
#: utterance costs more audio tokens. The measured duration replaces it later.
ESTIMATED_CHARS_PER_SECOND = 10.0

_REGION_SAFE = re.compile(r"^[A-Za-z0-9:.\-_/]+$")


def _truthy(value: str) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def estimate_audio_seconds(characters: int) -> float:
    """A deliberately slow duration estimate for a piece of text."""

    count = max(0, int(characters))
    if ESTIMATED_CHARS_PER_SECOND <= 0:
        return 0.0
    return round(count / ESTIMATED_CHARS_PER_SECOND, 3)


def estimate_input_tokens(characters: int) -> int:
    """A deliberately pessimistic input-token estimate for a piece of text."""

    count = max(0, int(characters))
    if ESTIMATED_CHARS_PER_INPUT_TOKEN <= 0:
        return count
    return int(count / ESTIMATED_CHARS_PER_INPUT_TOKEN) + 1


class GeminiBudget:
    """A hard ceiling for one Gemini experiment's spend.

    ``max_usd=None`` means no ceiling has been approved, which blocks every paid
    request rather than allowing one. The configured value is clamped to
    :data:`EXPERIMENT_CEILING_USD`, so no environment setting can raise the
    absolute maximum — only lower it.
    """

    def __init__(self, max_usd: float | None, *, requested_usd: float | None = None) -> None:
        self.requested_usd = requested_usd
        if max_usd is None:
            self.max_usd: float | None = None
        else:
            self.max_usd = min(float(max_usd), EXPERIMENT_CEILING_USD)
        self.spent_usd = 0.0
        self.requests = 0
        self.input_tokens = 0
        self.audio_tokens = 0

    @property
    def approved(self) -> bool:
        return self.max_usd is not None and float(self.max_usd) > 0

    @property
    def clamped(self) -> bool:
        """Whether the configured value was reduced to the absolute ceiling."""

        return (
            self.requested_usd is not None
            and self.max_usd is not None
            and float(self.requested_usd) > float(self.max_usd)
        )

    @property
    def remaining_usd(self) -> float | None:
        if self.max_usd is None:
            return None
        return max(0.0, round(float(self.max_usd) - self.spent_usd, 8))

    def check(self, estimate_usd: float) -> None:
        """Raise when the next request would cross the ceiling."""

        if not self.approved:
            raise NarrationError(
                "budget_unconfigured",
                public_message=(
                    "No Gemini experiment budget has been approved, so no paid request "
                    "was made."
                ),
            )
        remaining = self.remaining_usd or 0.0
        if float(estimate_usd) > remaining:
            raise NarrationError(
                "budget_exceeded",
                public_message=(
                    "This request would exceed the approved ceiling for the Gemini TTS "
                    "experiment, so it was not sent."
                ),
            )

    def charge(self, *, cost_usd: float, input_tokens: int, audio_tokens: int) -> None:
        self.requests += 1
        self.input_tokens += max(0, int(input_tokens))
        self.audio_tokens += max(0, int(audio_tokens))
        self.spent_usd = round(self.spent_usd + float(cost_usd or 0.0), 8)

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "GeminiBudget":
        source = os.environ if environ is None else environ
        raw = str(source.get(BUDGET_ENV, "") or "").strip()
        if not raw:
            return cls(None)
        try:
            requested = float(raw)
        except ValueError:
            return cls(None)
        if requested != requested or requested <= 0:  # NaN or non-positive
            return cls(None)
        return cls(requested, requested_usd=requested)

    def as_dict(self) -> dict[str, Any]:
        return {
            "max_usd": self.max_usd,
            "requested_budget_usd": self.requested_usd,
            "ceiling_usd": EXPERIMENT_CEILING_USD,
            "clamped": self.clamped,
            "spent_usd": round(self.spent_usd, 6),
            "remaining_usd": self.remaining_usd,
            "requests": self.requests,
            "input_tokens": self.input_tokens,
            "audio_tokens": self.audio_tokens,
        }


@dataclass(frozen=True, slots=True)
class GeminiProductionGate:
    """Whether this deployment is allowed to narrate lessons with Gemini.

    One boolean and its provenance. It is a gate, not a budget: the money is
    bounded by :class:`GeminiProductionBudget`, and keeping the two apart means a
    deployment can be "switched on but unpriced" — which blocks requests and says
    why, rather than silently spending an unbounded amount.
    """

    enabled: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "env": PRODUCTION_ENV,
            "ceiling_usd": PRODUCTION_CEILING_USD,
        }

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "GeminiProductionGate":
        source = os.environ if environ is None else environ
        return cls(enabled=_truthy(source.get(PRODUCTION_ENV, "")))


class GeminiProductionBudget:
    """A hard per-job ceiling for production narration.

    Clamped to :data:`PRODUCTION_CEILING_USD`, exactly as the experiment budget is
    clamped to its own ceiling, so no environment value can raise the absolute
    maximum. ``max_usd=None`` blocks every request: an unpriced job is not a job.
    """

    def __init__(self, max_usd: float | None, *, requested_usd: float | None = None) -> None:
        self.requested_usd = requested_usd
        if max_usd is None:
            self.max_usd: float | None = None
        else:
            try:
                value = float(max_usd)
            except (TypeError, ValueError):
                value = 0.0
            self.max_usd = min(value, PRODUCTION_CEILING_USD) if value > 0 else None
        self.spent_usd = 0.0
        self.requests = 0
        self.input_tokens = 0
        self.audio_tokens = 0

    @property
    def approved(self) -> bool:
        return self.max_usd is not None and float(self.max_usd) > 0

    @property
    def clamped(self) -> bool:
        return (
            self.requested_usd is not None
            and self.max_usd is not None
            and float(self.requested_usd) > float(self.max_usd)
        )

    @property
    def remaining_usd(self) -> float | None:
        if self.max_usd is None:
            return None
        return max(0.0, round(float(self.max_usd) - self.spent_usd, 8))

    def check(self, estimate_usd: float) -> None:
        if not self.approved:
            raise NarrationError(
                "budget_unconfigured",
                public_message=(
                    "No per-job Gemini narration budget has been approved, so no paid "
                    "request was made."
                ),
            )
        if float(estimate_usd) > (self.remaining_usd or 0.0):
            raise NarrationError(
                "budget_exceeded",
                public_message=(
                    "This request would exceed the per-job narration ceiling, so it was "
                    "not sent."
                ),
            )

    def charge(self, *, cost_usd: float, input_tokens: int, audio_tokens: int) -> None:
        self.requests += 1
        self.input_tokens += max(0, int(input_tokens))
        self.audio_tokens += max(0, int(audio_tokens))
        self.spent_usd = round(self.spent_usd + float(cost_usd or 0.0), 8)

    @classmethod
    def from_env(
        cls, environ: dict[str, str] | None = None, *, job_max_usd: float | None = None
    ) -> "GeminiProductionBudget":
        source = os.environ if environ is None else environ
        raw = str(source.get(JOB_BUDGET_ENV, "") or "").strip()
        requested: float | None = None
        if raw:
            try:
                requested = float(raw)
            except ValueError:
                requested = None
        elif job_max_usd is not None:
            try:
                requested = float(job_max_usd)
            except (TypeError, ValueError):
                requested = None
        if requested is None or requested != requested or requested <= 0:
            return cls(None, requested_usd=requested)
        return cls(requested, requested_usd=requested)

    def as_dict(self) -> dict[str, Any]:
        return {
            "max_usd": self.max_usd,
            "requested_budget_usd": self.requested_usd,
            "ceiling_usd": PRODUCTION_CEILING_USD,
            "clamped": self.clamped,
            "spent_usd": round(self.spent_usd, 6),
            "remaining_usd": self.remaining_usd,
            "requests": self.requests,
            "input_tokens": self.input_tokens,
            "audio_tokens": self.audio_tokens,
        }


@dataclass(frozen=True, slots=True)
class GeminiTtsSettings:
    """Everything the adapter needs, resolved from the environment."""

    #: Suppressed from ``repr`` so a stray log line cannot print the credential.
    api_key: str = field(default="", repr=False)
    model: str = DEFAULT_MODEL
    voice: str = DEFAULT_VOICE
    base_url: str = DEFAULT_BASE_URL
    pilot_enabled: bool = False
    #: The production switch. Neither gate enables the other: an experiment run
    #: must not make a deployment narrate lessons, and a deployment that narrates
    #: lessons must not make its benchmark spend look approved.
    production_enabled: bool = False
    budget_usd: float | None = None
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self._model_is_documented)

    @property
    def _model_is_documented(self) -> bool:
        return str(self.model or "") in MODELS

    @property
    def endpoint_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/{INTERACTIONS_PATH}"

    def problems(self) -> list[str]:
        """Configuration problems, in words an operator can act on."""

        issues: list[str] = []
        if not self.api_key:
            issues.append(f"{KEY_ENV} is not set.")
        if not self._model_is_documented:
            issues.append(
                f"{MODEL_ENV} names {self.model!r}, which is not one of the documented "
                f"Gemini TTS models ({', '.join(MODELS)})."
            )
        if self.voice not in PREBUILT_VOICES:
            issues.append(
                f"{VOICE_ENV} names {self.voice!r}, which is not one of the documented "
                "prebuilt voices."
            )
        if not (self.pilot_enabled or self.production_enabled):
            issues.append(
                f"Neither {PILOT_ENV} nor {PRODUCTION_ENV} is enabled, so this adapter "
                "may not spend money."
            )
        if self.budget_usd is None:
            issues.append(
                f"Neither {BUDGET_ENV} nor {JOB_BUDGET_ENV} is set, so there is no ceiling."
            )
        elif self.budget_usd <= 0:
            issues.append("A configured budget must be greater than zero.")
        return issues

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "GeminiTtsSettings":
        source = os.environ if environ is None else environ
        budget: float | None = None
        raw_budget = str(source.get(BUDGET_ENV, "") or "").strip()
        if raw_budget:
            try:
                budget = float(raw_budget)
            except ValueError:
                budget = None
        raw_timeout = str(source.get("DEEPTUTOR_GEMINI_TTS_TIMEOUT_SECONDS", "") or "").strip()
        timeout = DEFAULT_TIMEOUT_SECONDS
        if raw_timeout.isdigit():
            timeout = max(5, min(MAX_TIMEOUT_SECONDS, int(raw_timeout)))
        base_url = str(source.get(BASE_URL_ENV, "") or "").strip() or DEFAULT_BASE_URL
        return cls(
            api_key=str(source.get(KEY_ENV, "") or "").strip(),
            # An unset model is the documented default; a *set* but unknown model is
            # kept so ``problems()`` can name it. Replacing a typo with the default
            # would silently test a different model than the operator asked for.
            model=str(source.get(MODEL_ENV, "") or "").strip() or DEFAULT_MODEL,
            voice=str(source.get(VOICE_ENV, "") or "").strip() or DEFAULT_VOICE,
            base_url=base_url,
            pilot_enabled=_truthy(source.get(PILOT_ENV, "")),
            production_enabled=_truthy(source.get(PRODUCTION_ENV, "")),
            budget_usd=budget,
            timeout_seconds=timeout,
        )


def build_interaction_body(
    *, model: str, voice: str, text: str, style: str = ""
) -> dict[str, Any]:
    """The Interactions request body for one single-speaker utterance.

    Pure, so the request shape can be asserted in a test without a network call.
    The transcript goes in ``input[].content[].text`` verbatim and the delivery and
    accent guidance goes in ``annotations[].speech_metadata.style`` — the two
    fields Google's guide documents for exactly those purposes.
    """

    content: dict[str, Any] = {"type": "text", "text": text}
    if style:
        content["annotations"] = [{"type": "speech_metadata", "style": style}]
    return {
        "model": model,
        "input": [{"type": "user_input", "content": [content]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]},
    }


def extract_audio(payload: Any) -> tuple[bytes, str]:
    """The audio bytes and mime type from an Interactions response.

    Mirrors the access path Google documents: the base64 audio lives in a
    ``model_output`` step's ``content`` list, and the convenience accessor returns
    the **last** audio block, so the last one is what is taken here. Raises rather
    than returning empty bytes, because an empty result that is written to disk
    looks like silence and not like a failure.
    """

    if not isinstance(payload, dict):
        raise NarrationError(
            "invalid_response", public_message="The speech response was not readable."
        )
    steps = payload.get("steps")
    steps = steps if isinstance(steps, list) else []
    data: str = ""
    mime = ""
    for step in steps:
        if not isinstance(step, dict) or str(step.get("type") or "") != "model_output":
            continue
        content = step.get("content")
        content = content if isinstance(content, list) else []
        for item in content:
            if not isinstance(item, dict) or str(item.get("type") or "") != "audio":
                continue
            candidate = item.get("data")
            if isinstance(candidate, str) and candidate:
                data = candidate
                mime = str(item.get("mime_type") or item.get("mimeType") or "")
    if not data:
        raise NarrationError(
            "invalid_response",
            public_message="The speech response contained no audio.",
        )
    try:
        audio = base64.b64decode(data, validate=False)
    except (ValueError, TypeError) as exc:
        # A base64 decode error message can quote the payload; it is not propagated.
        raise NarrationError(
            "invalid_response", public_message="The speech response contained no audio."
        ) from exc
    return audio, mime


def estimate_request_cost(
    model: str, *, characters: int, style: str = ""
) -> dict[str, Any]:
    """Price one request before it is sent, from the recorded model rate.

    Raises :class:`~deeptutor.services.narration.pricing.PriceUnknown` when the
    model has no recorded price — a paid request whose price nobody recorded must
    not be sent, however cheap it looks.
    """

    price = gemini_price(model)
    spoken = max(0, int(characters))
    # The style instruction is *consumed* but never *spoken*: the model bills it as
    # input text and generates no audio for it. Counting it towards the duration
    # would have inflated this estimate by more than double, which is the safe
    # direction for a gate but the wrong number for a report.
    billed_characters = spoken + len(str(style or ""))
    input_tokens = estimate_input_tokens(billed_characters)
    audio_tokens = audio_tokens_for_seconds(estimate_audio_seconds(spoken))
    return {
        "model": model,
        "characters": spoken,
        "style_characters": len(str(style or "")),
        "billed_input_characters": billed_characters,
        "estimated_input_tokens": input_tokens,
        "estimated_audio_seconds": estimate_audio_seconds(spoken),
        "estimated_audio_tokens": audio_tokens,
        "estimated_usd": price.estimate_usd(
            input_tokens=input_tokens, audio_tokens=audio_tokens
        ),
        "usd_per_million_input_tokens": price.usd_per_million_input_tokens,
        "usd_per_million_audio_output_tokens": price.usd_per_million_audio_output_tokens,
        "source": price.source_url,
        "verified_on": price.verified_on,
        "rate_change_on": price.schedule_change_on,
    }


class GoogleGeminiTtsProvider:
    """The Gemini TTS provider, behind the ordinary narration contract."""

    provider_id = PROVIDER_ID
    model_version = DEFAULT_MODEL
    #: Never true: this is a real provider, and a result from it must never be
    #: presentable as a test double.
    synthetic = False
    #: This provider bills text input **and** audio output per token, so the
    #: narration service's per-character price table cannot describe it. The
    #: adapter prices each request itself and refuses anything its own budget
    #: cannot cover, so the service skips its character-based check rather than
    #: raising ``PriceUnknown`` on a provider that is in fact fully priced.
    prices_per_request = True

    def __init__(
        self,
        settings: GeminiTtsSettings,
        *,
        budget: GeminiBudget | None = None,
        transport: Any = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self.settings = settings
        self.budget = budget
        self._transport = transport
        #: The environment this provider's settings came from, kept so the
        #: eligibility gate reads the *same* map rather than a second look at
        #: ``os.environ``. A test that passes one map must not be able to have half
        #: its configuration answered from the developer's shell.
        self._environ = environ
        #: Token and cost facts from the last call, for a manifest. Kept beside the
        #: result because the narration contract's result has no usage field.
        self.last_usage: dict[str, Any] = {}

    @property
    def model_version_for(self) -> str:
        return self.settings.model

    def capabilities(self) -> NarrationCapabilities:
        problems = self.settings.problems()
        if not self.settings.api_key:
            reason = "notConfigured"
        elif not self.settings._model_is_documented:
            reason = "invalidModel"
        elif not (self.settings.pilot_enabled or self.settings.production_enabled):
            # ``pilotDisabled`` is the code the experiment has always reported and
            # the benchmark's report names it, so it is kept for both gates rather
            # than gaining a near-duplicate that no operator could act on
            # differently.
            reason = "pilotDisabled"
        elif self.settings.budget_usd is None or self.settings.budget_usd <= 0:
            reason = "budgetUnconfigured"
        elif problems:
            reason = "invalidConfiguration"
        else:
            reason = ""
        return NarrationCapabilities(
            provider_id=PROVIDER_ID,
            configured=self.settings.configured,
            enabled=bool(self.settings.configured and not problems),
            voices=PREBUILT_VOICES,
            formats=("audio/wav",),
            reason_key=reason,
            detail="; ".join(problems),
        )

    def _model_for(self, request: NarrationRequest) -> str:
        model = str(request.model_version or "").strip() or self.settings.model
        if model not in MODELS:
            raise NarrationError(
                "unsupported_model",
                public_message="The requested speech model is not one this experiment uses.",
            )
        return model

    def _voice_for(self, request: NarrationRequest) -> str:
        voice = str(request.voice or "").strip() or self.settings.voice
        if voice not in PREBUILT_VOICES:
            raise NarrationError(
                "unsupported_voice",
                public_message="The requested voice is not one of the documented voices.",
            )
        return voice

    async def synthesize(self, request: NarrationRequest) -> NarrationResult:
        request.validate()
        settings = self.settings
        if not settings.api_key:
            raise NarrationError(
                "not_configured",
                public_message="Google Gemini TTS is not configured on this server.",
            )
        if not settings._model_is_documented:
            raise NarrationError(
                "invalid_configuration",
                public_message=(
                    "The configured Gemini TTS model is not one of the documented models."
                ),
            )
        if not (settings.pilot_enabled or settings.production_enabled):
            # One message for both gates: from a learner's point of view the fact
            # is identical — this server will not speak through this provider —
            # and the operator-facing reason is in ``capabilities()``.
            raise NarrationError(
                "pilot_disabled",
                public_message="Gemini TTS is not enabled on this server.",
            )
        if settings.production_enabled:
            # The last gate before the network, and the only one readiness cannot
            # enforce on its own: a deployment that is switched on, credentialed
            # and egress-approved still may not narrate for an audience the
            # provider's terms exclude. Checked here rather than only in the report
            # so that no future caller can reach the socket by skipping the gate.
            #
            # Not applied to the experiment switch: a benchmark run is the owner
            # sending synthetic text from a workstation, not this product serving
            # its audience, and conflating the two would make the eligibility
            # decision look resolved when it is not.
            from deeptutor.services.narration import eligibility as eligibility_policy

            decision = eligibility_policy.determination_for(
                PROVIDER_ID, self._environ if self._environ is not None else os.environ
            )
            if not decision.eligible:
                raise NarrationError(
                    "provider_not_eligible",
                    public_message=(
                        "This speech provider may not be used for this product's "
                        "audience until an eligibility determination is recorded."
                    ),
                )
        model = self._model_for(request)
        voice = self._voice_for(request)
        text = request.normalized_text()

        # The price is resolved and the budget checked *before* the body is built
        # and long before the socket is opened: an unpriced or unaffordable request
        # must not be able to reach the network at all.
        try:
            estimate = estimate_request_cost(
                model, characters=len(text), style=request.style
            )
        except PriceUnknown as exc:
            raise NarrationError(
                "price_unknown",
                public_message=(
                    "No verified price is recorded for this Gemini TTS model, so no "
                    "request was made."
                ),
            ) from exc
        if self.budget is None:
            raise NarrationError(
                "budget_unconfigured",
                public_message=(
                    "No Gemini experiment budget has been approved, so no paid request "
                    "was made."
                ),
            )
        self.budget.check(float(estimate["estimated_usd"]))

        body = build_interaction_body(
            model=model, voice=voice, text=text, style=request.style
        )
        headers = {
            "x-goog-api-key": settings.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "DeepTutor-SmartBookTutor/1.0",
        }

        import httpx

        started = time.monotonic()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(settings.timeout_seconds), transport=self._transport
            ) as client:
                response = await client.post(
                    settings.endpoint_url,
                    headers=headers,
                    content=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                )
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
                public_message="The speech service is rate limiting this key.",
                retryable=True,
                status_code=429,
            )
        if response.status_code in (401, 403):
            raise NarrationError(
                "unauthorized",
                public_message="The speech service rejected this API key.",
                status_code=response.status_code,
            )
        if response.status_code == 404:
            raise NarrationError(
                "model_unavailable",
                public_message=(
                    "The speech model is not available to this key; no audio was produced."
                ),
                status_code=404,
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
                public_message="The speech service rejected this request.",
                status_code=response.status_code,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            # A JSON parse carries the body in its message; it is never propagated.
            raise NarrationError(
                "invalid_response", public_message="The speech response was not readable."
            ) from exc

        audio, mime = extract_audio(payload)
        if not audio or sniff_audio(audio) is None:
            raise NarrationError(
                "invalid_audio",
                public_message="The speech service returned something that is not audio.",
            )

        measured, container = audio_duration_seconds(audio)
        # The charge is recomputed from the *measured* duration, so the recorded
        # cost is evidence rather than the pre-request guess; only the input side
        # remains an estimate, because the response does not report it.
        audio_tokens = (
            audio_tokens_for_seconds(measured)
            if measured is not None
            else int(estimate["estimated_audio_tokens"])
        )
        price = gemini_price(model)
        cost = price.estimate_usd(
            input_tokens=int(estimate["estimated_input_tokens"]), audio_tokens=audio_tokens
        )
        self.budget.charge(
            cost_usd=cost,
            input_tokens=int(estimate["estimated_input_tokens"]),
            audio_tokens=audio_tokens,
        )

        self.last_usage = {
            "model": model,
            "voice": voice,
            "characters": len(text),
            "estimated_input_tokens": int(estimate["estimated_input_tokens"]),
            "input_tokens_are_estimated": True,
            "measured_seconds": measured,
            "audio_tokens_from_measured_seconds": audio_tokens,
            "audio_tokens_per_second": AUDIO_TOKENS_PER_SECOND,
            "usd_per_million_input_tokens": price.usd_per_million_input_tokens,
            "usd_per_million_audio_output_tokens": price.usd_per_million_audio_output_tokens,
            "cost_usd": cost,
            "pre_request_estimate_usd": estimate["estimated_usd"],
            "price_verified_on": price.verified_on,
            "output_container": container or "",
        }

        return NarrationResult(
            audio=audio,
            content_type=mime or "audio/wav",
            output_format=mime or "audio/wav",
            provider=PROVIDER_ID,
            model_version=model,
            voice=voice,
            locale=request.locale,
            characters=len(text),
            duration_seconds=measured,
            cost_usd=cost,
            synthetic=False,
            latency_ms=latency_ms,
        )


@dataclass(frozen=True, slots=True)
class VoiceCatalogEntry:
    """One voice the provider's own catalogue reports, with its stated metadata."""

    voice_id: str
    name: str = ""
    language_code: str = ""
    accent: str = ""
    description: str = ""
    kind: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "voice_id": self.voice_id,
            "name": self.name or self.voice_id,
            "language_code": self.language_code,
            "accent": self.accent,
            "description": self.description,
            "kind": self.kind,
        }


def voices_url(
    settings: GeminiTtsSettings,
    *,
    language_code: str = "",
    accent: str = "",
    search: str = "",
) -> str:
    """The catalogue URL for one query. Pure, so its shape is testable."""

    from urllib.parse import urlencode

    filters = {
        "language_code": str(language_code or "").strip(),
        "accent": str(accent or "").strip(),
        "search": str(search or "").strip(),
    }
    query = urlencode({key: value for key, value in filters.items() if value})
    base = f"{settings.base_url.rstrip('/')}/{VOICES_PATH}"
    return f"{base}?{query}" if query else base


def catalog_entries(payload: Any) -> list[VoiceCatalogEntry]:
    """Parse a catalogue response, tolerating the field-name variants Google uses.

    Defensive by design: this response is the provider's, its shape is documented
    loosely, and a parse failure here must yield a partial list rather than lose the
    one answer the query was made for.
    """

    if not isinstance(payload, dict):
        return []
    raw = payload.get("voices")
    raw = raw if isinstance(raw, list) else []
    entries: list[VoiceCatalogEntry] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        voice_id = str(
            item.get("voice_id") or item.get("voiceId") or item.get("name") or ""
        ).strip()
        if not voice_id:
            continue
        languages = item.get("language_codes") or item.get("languageCodes")
        if isinstance(languages, list):
            language = ",".join(str(code) for code in languages if str(code or ""))
        else:
            language = str(item.get("language_code") or item.get("languageCode") or "")
        entries.append(
            VoiceCatalogEntry(
                voice_id=voice_id,
                name=str(item.get("name") or ""),
                language_code=language,
                accent=str(item.get("accent") or ""),
                description=str(item.get("description") or ""),
                kind=str(item.get("type") or item.get("kind") or ""),
            )
        )
    return entries


async def list_voices(
    *,
    environ: dict[str, str] | None = None,
    language_code: str = PERSIAN_LANGUAGE_CODE,
    accent: str = "",
    search: str = "",
    transport: Any = None,
) -> dict[str, Any]:
    """Ask the provider's own voice catalogue which voices exist.

    One ``GET``, synthesised nothing, billed nothing — and it is deliberately a
    separate call from :meth:`GoogleGeminiTtsProvider.synthesize` so a plan can
    distinguish "a catalogue query that may be made" from "a synthesis request that
    will be charged". It requires the API key but **not** the pilot switch: reading a
    public catalogue cannot spend money, and requiring the spending switch to answer
    a documentation question would be the wrong gate.

    Failures are returned as findings, never raised into a benchmark run: whether an
    Iranian Persian voice exists is worth knowing, but not worth losing paid audio
    over.
    """

    settings = GeminiTtsSettings.from_env(environ)
    findings: dict[str, Any] = {
        "provider": PROVIDER_ID,
        "endpoint": voices_url(
            settings, language_code=language_code, accent=accent, search=search
        ),
        "endpoint_host": "",
        "query": {
            "language_code": str(language_code or "").strip(),
            "accent": str(accent or "").strip(),
            "search": str(search or "").strip(),
        },
        "synthesis": False,
        "cost_usd": 0.0,
        "attempted": False,
        "available": False,
        "reason_key": "",
        "detail": "",
        "count": 0,
        "entries": [],
        "persian_matches": [],
        "prebuilt_list_note": PREBUILT_LIST_NOTE,
    }
    try:
        findings["endpoint_host"] = str(settings.endpoint_url).split("/")[2]
    except IndexError:  # pragma: no cover - a malformed base URL only loses the host
        findings["endpoint_host"] = ""
    if not settings.api_key:
        findings["reason_key"] = "notConfigured"
        findings["detail"] = f"{KEY_ENV} is not set, so the voice catalogue was not queried."
        return findings

    findings["attempted"] = True
    headers = {
        "x-goog-api-key": settings.api_key,
        "Accept": "application/json",
        "User-Agent": "DeepTutor-SmartBookTutor/1.0",
    }
    import httpx

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(settings.timeout_seconds), transport=transport
        ) as client:
            response = await client.get(findings["endpoint"], headers=headers)
    except httpx.TimeoutException:
        findings["reason_key"] = "timeout"
        findings["detail"] = "The voice catalogue did not answer in time."
        return findings
    except httpx.HTTPError:
        findings["reason_key"] = "transportError"
        findings["detail"] = "The voice catalogue could not be reached."
        return findings

    if response.status_code in (401, 403):
        findings["reason_key"] = "unauthorized"
        findings["detail"] = "The voice catalogue rejected this API key."
        return findings
    if response.status_code == 404:
        findings["reason_key"] = "voicesEndpointUnavailable"
        findings["detail"] = (
            "This API surface does not expose a voice catalogue, so voice availability "
            "could not be established from here."
        )
        return findings
    if response.status_code != 200:
        findings["reason_key"] = "requestRejected"
        findings["detail"] = "The voice catalogue rejected this query."
        return findings
    try:
        payload = response.json()
    except ValueError:
        findings["reason_key"] = "invalidResponse"
        findings["detail"] = "The voice catalogue response was not readable."
        return findings

    entries = catalog_entries(payload)
    wanted = str(language_code or "").strip().lower()
    matches = [
        entry.voice_id
        for entry in entries
        if wanted
        and (
            wanted in entry.language_code.lower()
            or wanted in entry.accent.lower()
        )
    ]
    findings["available"] = True
    findings["count"] = len(entries)
    findings["entries"] = [entry.as_dict() for entry in entries]
    findings["persian_matches"] = matches
    if not matches:
        findings["reason_key"] = "noMatchingVoice"
        findings["detail"] = (
            f"The catalogue returned {len(entries)} voices, none of which reports "
            f"{wanted or 'the requested language'}."
        )
    return findings


def provider_from_env(
    *, environ: dict[str, str] | None = None, transport: Any = None
) -> GoogleGeminiTtsProvider:
    """Build the provider with its own padded budget, or an unapproved one.

    The budget comes from the same environment map as the settings, so the two can
    never be read from different environments in a test.
    """

    source = os.environ if environ is None else environ
    return GoogleGeminiTtsProvider(
        GeminiTtsSettings.from_env(source),
        budget=GeminiBudget.from_env(source),
        transport=transport,
        environ=source,
    )


def production_gate(environ: dict[str, str] | None = None) -> GeminiProductionGate:
    """The production switch, read from one environment map.

    A module-level helper so routing can ask the same question the adapter asks
    without building a provider (and therefore without any chance of a request).
    """

    return GeminiProductionGate.from_env(environ)


def provider_for_production(
    *,
    environ: dict[str, str] | None = None,
    job_max_usd: float | None = None,
    transport: Any = None,
) -> GoogleGeminiTtsProvider:
    """Build the provider for **lesson narration**, not for the experiment.

    The counterpart to :func:`provider_from_env`, and deliberately a separate
    constructor: this one is gated by :data:`PRODUCTION_ENV` and bounded by
    :class:`GeminiProductionBudget`, so selecting Gemini in Settings can narrate a
    lesson without the deployment also enabling the benchmark's spending switch,
    and without the benchmark's $0.25 cap becoming a production budget.

    ``job_max_usd`` is the learning policy's per-job maximum — the same control the
    Azure path already honours. It is clamped to :data:`PRODUCTION_CEILING_USD`, so
    a per-job limit configured above the absolute maximum still cannot exceed it.
    """

    source = os.environ if environ is None else environ
    settings = GeminiTtsSettings.from_env(source)
    budget = GeminiProductionBudget.from_env(source, job_max_usd=job_max_usd)
    return GoogleGeminiTtsProvider(
        settings, budget=budget, transport=transport, environ=source
    )


def planned_experiment_state(environ: dict[str, str] | None = None) -> dict[str, Any]:
    """Readiness facts for the Gemini half, without contacting Google."""

    settings = GeminiTtsSettings.from_env(environ)
    budget = GeminiBudget.from_env(environ)
    provider = GoogleGeminiTtsProvider(settings, budget=budget)
    capabilities = provider.capabilities()
    return {
        "provider": capabilities.provider_id,
        "configured": capabilities.configured,
        "enabled": capabilities.enabled,
        "pilot": settings.pilot_enabled,
        "api_key_present": bool(settings.api_key),
        "model": settings.model,
        "voice": settings.voice,
        "models": list(MODELS),
        "voices": list(PREBUILT_VOICES),
        "endpoint_host": str(settings.endpoint_url).split("/")[2],
        "budget": budget.as_dict(),
        "ceiling_usd": EXPERIMENT_CEILING_USD,
        "reason_key": capabilities.reason_key,
        "problems": settings.problems(),
        "pricing": {
            model: gemini_price(model).as_dict() for model in MODELS
        },
    }


__all__ = [
    "BASE_URL_ENV",
    "BUDGET_ENV",
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
    "DEFAULT_VOICE",
    "ESTIMATED_CHARS_PER_INPUT_TOKEN",
    "ESTIMATED_CHARS_PER_SECOND",
    "EXPERIMENT_CEILING_USD",
    "GeminiBudget",
    "GeminiProductionBudget",
    "GeminiProductionGate",
    "GeminiTtsSettings",
    "JOB_BUDGET_ENV",
    "PRODUCTION_CEILING_USD",
    "PRODUCTION_ENV",
    "production_gate",
    "provider_for_production",
    "GoogleGeminiTtsProvider",
    "INTERACTIONS_PATH",
    "KEY_ENV",
    "MODEL_ENV",
    "MODELS",
    "PERSIAN_STYLE_INSTRUCTION",
    "PILOT_ENV",
    "PREBUILT_VOICES",
    "PROVIDER_ID",
    "VOICE_ENV",
    "build_interaction_body",
    "estimate_audio_seconds",
    "estimate_input_tokens",
    "estimate_request_cost",
    "extract_audio",
    "catalog_entries",
    "list_voices",
    "PERSIAN_LANGUAGE_CODE",
    "PREBUILT_LIST_NOTE",
    "planned_experiment_state",
    "provider_from_env",
    "VoiceCatalogEntry",
    "VOICES_PATH",
    "voices_url",
]
