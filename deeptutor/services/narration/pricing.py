"""What narration costs, and the refusal when nobody knows.

A paid stage may only run against a price the operator can point at. This module
holds the verified public list price for the Azure Speech standard neural voice
SKU, records where that number came from and when it was checked, and computes
an estimate before a request is made.

Three rules:

* **Unknown is not free.** No price record means :class:`PriceUnknown`, not
  ``0.0``. A job whose cost cannot be bounded is blocked.
* **The estimate is per request and per character**, because that is how the
  provider bills. Seconds of audio are an outcome, not a billing unit, so a
  per-second estimate would be a different (and wrong) number.
* **The price is not the video model's price.** The video provider's per-second
  rate is unrelated to speech synthesis and is never substituted here.

The record below is a *list price*. A deployment with a negotiated rate sets
``DEEPTUTOR_AZURE_SPEECH_USD_PER_MILLION_CHARS`` so the operator's own contract
is what the budget gate uses; the source note stays attached either way.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any

#: Environment override for an operator's negotiated rate.
PRICE_OVERRIDE_ENV = "DEEPTUTOR_AZURE_SPEECH_USD_PER_MILLION_CHARS"

#: Official source for the list price, and the date it was read.
#: The pricing page renders its figures client-side, so the number below was read
#: from the page's own published description of the "Neural/Neural HD Flash
#: (real-time and batch)" line item, not scraped from the table markup. The free
#: allowance and the per-character billing unit were confirmed on the same page.
AZURE_TTS_PRICING_URL = "https://azure.microsoft.com/en-us/pricing/details/speech/"
AZURE_TTS_PRICE_CHECKED_ON = "2026-10-26"
AZURE_TTS_FREE_TIER_CHARS_PER_MONTH = 500_000

#: Official source for the Gemini TTS list prices, and the date they were read.
#: Read from the page's own published description of the two TTS model rows, not
#: scraped from table markup.
GEMINI_TTS_PRICING_URL = "https://ai.google.dev/gemini-api/docs/pricing"
GEMINI_TTS_PRICE_CHECKED_ON = "2026-10-27"

#: How many audio tokens one second of speech is billed as. Google states this
#: rate on the pricing page next to the TTS rows, and it is the only way to turn a
#: duration into a token count without the provider's own usage report.
AUDIO_TOKENS_PER_SECOND = 25.0

#: The date these two models' published rates are scheduled to double. Recorded
#: because a budget approved today is not a budget approved next year, and an
#: estimate that silently used the wrong row would underspend or overspend by 2x.
GEMINI_TTS_RATE_CHANGE_ON = "2027-01-01"


class PriceUnknown(RuntimeError):
    """No verified price exists for this provider/SKU, so nothing may be spent."""

    def __init__(self, provider: str, sku: str) -> None:
        self.provider = provider
        self.sku = sku
        super().__init__(
            f"No verified price is recorded for {provider}/{sku}; a paid request cannot be "
            "estimated, so none was made."
        )


@dataclass(frozen=True, slots=True)
class TokenSpeechPrice:
    """One Gemini TTS model's price, which bills in tokens on both sides.

    Azure Speech bills per character of *input*, so one number describes it. The
    Gemini TTS models bill text input **and** audio output, at different rates and
    per token, so a per-character record cannot express this price and reusing
    Azure's shape would have produced a number that is simply wrong.
    """

    provider: str
    model: str
    usd_per_million_input_tokens: float
    usd_per_million_audio_output_tokens: float
    source_url: str
    verified_on: str
    schedule_change_on: str = ""
    free_tier: bool = False
    #: Whether the provider's own terms say free-tier content may be used to
    #: improve its products. Read per model from the pricing page, because it
    #: decides whether synthetic text is the *only* permissible kind.
    free_tier_used_for_training: bool = True
    note: str = ""

    def estimate_usd(self, *, input_tokens: int, audio_tokens: int) -> float:
        """The cost of one request, from its token counts.

        Both sides are counted. The free tier is deliberately *not* subtracted:
        it is a rate limit with its own data-use terms, so treating it as a
        discount rather than a quota would both understate the marginal cost and
        imply a privacy posture the operator has not chosen.
        """

        text = max(0, int(input_tokens))
        audio = max(0, int(audio_tokens))
        return round(
            text * float(self.usd_per_million_input_tokens) / 1_000_000
            + audio * float(self.usd_per_million_audio_output_tokens) / 1_000_000,
            8,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "usd_per_million_input_tokens": self.usd_per_million_input_tokens,
            "usd_per_million_audio_output_tokens": self.usd_per_million_audio_output_tokens,
            "audio_tokens_per_second": AUDIO_TOKENS_PER_SECOND,
            "free_tier": self.free_tier,
            "free_tier_used_for_training": self.free_tier_used_for_training,
            "source": self.source_url,
            "verified_on": self.verified_on,
            "rate_change_on": self.schedule_change_on,
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class SpeechPrice:
    """One provider SKU's price, with its provenance."""

    provider: str
    sku: str
    usd_per_million_characters: float
    source_url: str
    verified_on: str
    free_tier_characters_per_month: int = 0
    note: str = ""

    def estimate_usd(self, characters: int) -> float:
        """The cost of synthesising ``characters`` characters.

        The free tier is deliberately *not* subtracted: it is a monthly
        allowance shared with every other use of the resource, so treating it as
        available would understate the marginal cost of this lesson. It is
        recorded so an operator can reason about the month as a whole.
        """

        count = max(0, int(characters))
        return round(count * float(self.usd_per_million_characters) / 1_000_000, 8)

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "sku": self.sku,
            "usd_per_million_characters": self.usd_per_million_characters,
            "free_tier_characters_per_month": self.free_tier_characters_per_month,
            "source": self.source_url,
            "verified_on": self.verified_on,
            "note": self.note,
        }


#: Azure Speech, standard neural voice, real-time and batch synthesis.
AZURE_NEURAL_STANDARD = SpeechPrice(
    provider="azure_speech",
    sku="neural-standard",
    usd_per_million_characters=15.0,
    source_url=AZURE_TTS_PRICING_URL,
    verified_on=AZURE_TTS_PRICE_CHECKED_ON,
    free_tier_characters_per_month=AZURE_TTS_FREE_TIER_CHARS_PER_MONTH,
    note=(
        "List price for Standard Voice Neural, real-time and batch, which is the SKU "
        "the fa-IR prebuilt voices belong to. Azure bills per character and the F0 "
        "tier includes 0.5M neural characters per month; neither figure is adjusted "
        "here. Confirm the rate for your own region and agreement before enabling a "
        "paid pilot, and set " + PRICE_OVERRIDE_ENV + " if it differs."
    ),
)

_PRICES: dict[tuple[str, str], SpeechPrice] = {
    ("azure_speech", "neural-standard"): AZURE_NEURAL_STANDARD,
}

#: Gemini TTS list prices, Standard tier, as published on the date above. Both
#: models double on :data:`GEMINI_TTS_RATE_CHANGE_ON`; the number recorded here is
#: the rate in force now, and the future rate is named rather than folded in.
_GEMINI_TTS_NOTE = (
    "Standard tier. Both rates double on " + GEMINI_TTS_RATE_CHANGE_ON + ". The free "
    "tier exists for these models, and its terms say free-tier content IS used to "
    "improve Google's products, while the paid tier's say it is not. Price alone "
    "therefore does not settle which tier an experiment should use."
)

GEMINI_TTS_PRICES: dict[str, TokenSpeechPrice] = {
    "gemini-3.8-flash-tts": TokenSpeechPrice(
        provider="google_gemini_tts",
        model="gemini-3.8-flash-tts",
        usd_per_million_input_tokens=0.50,
        usd_per_million_audio_output_tokens=9.00,
        source_url=GEMINI_TTS_PRICING_URL,
        verified_on=GEMINI_TTS_PRICE_CHECKED_ON,
        schedule_change_on=GEMINI_TTS_RATE_CHANGE_ON,
        free_tier=True,
        free_tier_used_for_training=True,
        note=_GEMINI_TTS_NOTE,
    ),
    "gemini-3.8-flash-lite-tts": TokenSpeechPrice(
        provider="google_gemini_tts",
        model="gemini-3.8-flash-lite-tts",
        usd_per_million_input_tokens=0.50,
        usd_per_million_audio_output_tokens=6.00,
        source_url=GEMINI_TTS_PRICING_URL,
        verified_on=GEMINI_TTS_PRICE_CHECKED_ON,
        schedule_change_on=GEMINI_TTS_RATE_CHANGE_ON,
        free_tier=True,
        free_tier_used_for_training=True,
        note=_GEMINI_TTS_NOTE,
    ),
}


def gemini_price(model: str) -> TokenSpeechPrice:
    """The recorded price for a Gemini TTS model. Raises if the model is unknown.

    Deliberately not a fallback to "the other model's rate": the two models cost
    different amounts per second of audio, and substituting one for the other
    would make the spending gate wrong in the direction nobody notices.
    """

    found = GEMINI_TTS_PRICES.get(str(model or "").strip())
    if found is None:
        raise PriceUnknown("google_gemini_tts", str(model or ""))
    return found


def audio_tokens_for_seconds(seconds: float) -> int:
    """Audio output tokens for a duration, at the provider's published rate."""

    return max(0, int(round(float(seconds or 0.0) * AUDIO_TOKENS_PER_SECOND)))


def price_for(provider: str, sku: str = "neural-standard") -> SpeechPrice:
    """The recorded price, honouring an operator override. Raises if unknown."""

    base = _PRICES.get((str(provider), str(sku)))
    if base is None:
        raise PriceUnknown(str(provider), str(sku))
    override = os.getenv(PRICE_OVERRIDE_ENV, "").strip()
    if not override:
        return base
    try:
        parsed = float(override)
    except ValueError:
        return base
    if parsed < 0 or parsed != parsed:
        return base
    return SpeechPrice(
        provider=base.provider,
        sku=base.sku,
        usd_per_million_characters=parsed,
        source_url=base.source_url,
        verified_on=base.verified_on,
        free_tier_characters_per_month=base.free_tier_characters_per_month,
        note=f"{base.note} Overridden by {PRICE_OVERRIDE_ENV}.",
    )


def estimate_usd(provider: str, characters: int, *, sku: str = "neural-standard") -> float:
    """Convenience wrapper that fails closed on an unknown provider."""

    return price_for(provider, sku).estimate_usd(characters)


__all__ = [
    "AUDIO_TOKENS_PER_SECOND",
    "AZURE_NEURAL_STANDARD",
    "AZURE_TTS_FREE_TIER_CHARS_PER_MONTH",
    "AZURE_TTS_PRICE_CHECKED_ON",
    "AZURE_TTS_PRICING_URL",
    "GEMINI_TTS_PRICES",
    "GEMINI_TTS_PRICE_CHECKED_ON",
    "GEMINI_TTS_PRICING_URL",
    "GEMINI_TTS_RATE_CHANGE_ON",
    "PRICE_OVERRIDE_ENV",
    "PriceUnknown",
    "SpeechPrice",
    "TokenSpeechPrice",
    "audio_tokens_for_seconds",
    "estimate_usd",
    "gemini_price",
    "price_for",
]
