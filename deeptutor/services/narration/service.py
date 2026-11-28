"""The narration service: cache, price, budget and one provider call.

The lesson runner needs one thing from this module — a callable that turns
approved scene text into audio bytes. Everything expensive or risky happens
here instead:

1. **Validate** the request (a malformed request never reaches a provider).
2. **Price it** before spending: an unknown price blocks, it does not default to
   zero.
3. **Look in the account's cache** under the request's own hash.
4. **Check the budget** against the estimate for *this* request.
5. **Call exactly one provider**, with no fallback to another voice.
6. **Validate what came back** (audio, not an error body).
7. **Charge the actual cost**, then cache the bytes.

The budget is per lesson, not per process: :class:`NarrationBudget` is created
for one job, so a retry loop inside a job cannot spend past the ceiling and a
second lesson starts from zero.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Mapping

from deeptutor.services.media.assets import audio_duration_seconds, sniff_audio
from deeptutor.services.narration.cache import NarrationCache
from deeptutor.services.narration.contract import (
    NarrationError,
    NarrationProvider,
    NarrationRequest,
    NarrationResult,
)
from deeptutor.services.narration.pricing import PriceUnknown, price_for

logger = logging.getLogger(__name__)


@dataclass
class NarrationBudget:
    """A hard ceiling for one lesson's speech spend.

    ``max_usd=None`` means no ceiling has been approved, which blocks every paid
    request rather than allowing one. ``spent_usd`` counts only requests that
    were actually made.
    """

    max_usd: float | None
    spent_usd: float = 0.0
    requests: int = 0
    characters: int = 0

    @property
    def approved(self) -> bool:
        return self.max_usd is not None and float(self.max_usd) > 0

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
                public_message="No per-lesson narration budget has been approved.",
            )
        remaining = self.remaining_usd or 0.0
        if float(estimate_usd) > remaining:
            raise NarrationError(
                "budget_exceeded",
                public_message=("This narration would exceed the approved budget for one lesson."),
            )

    def charge(self, cost_usd: float, characters: int) -> None:
        self.requests += 1
        self.characters += int(characters)
        self.spent_usd = round(self.spent_usd + float(cost_usd or 0.0), 8)

    def as_dict(self) -> dict[str, Any]:
        return {
            "max_usd": self.max_usd,
            "spent_usd": round(self.spent_usd, 6),
            "remaining_usd": self.remaining_usd,
            "requests": self.requests,
            "characters": self.characters,
        }


@dataclass(frozen=True, slots=True)
class NarratorBinding:
    """The voice a lesson speaks in."""

    locale: str = "fa-IR"
    voice: str = ""
    output_format: str = "audio-24khz-48kbitrate-mono-mp3"
    rate: str = ""
    pitch: str = ""
    #: Delivery guidance for providers that accept it (Gemini's
    #: ``speech_metadata.style``). Empty for Azure, whose standard neural voices
    #: ignore a style — sending one would be a silently discarded instruction.
    style: str = ""
    #: The model an administrator recorded for this route, when there is one. It
    #: has to travel on the binding: a provider constructed for a route reports its
    #: own default, so relying on that would let a selected model be stored and
    #: never sent. Empty means "whatever the provider itself narrates with".
    model: str = ""

    def request(self, text: str, *, provider: str, model_version: str) -> NarrationRequest:
        return NarrationRequest(
            text=text,
            locale=self.locale,
            voice=self.voice,
            provider=provider,
            model_version=self.model or model_version,
            output_format=self.output_format,
            rate=self.rate,
            pitch=self.pitch,
            style=self.style,
        )


class NarrationService:
    """One provider, one account's cache, one lesson's budget."""

    def __init__(
        self,
        provider: NarrationProvider,
        *,
        cache: NarrationCache | None = None,
        budget: NarrationBudget | None = None,
    ) -> None:
        self.provider = provider
        self.cache = cache
        self.budget = budget
        self.calls: list[dict[str, Any]] = []

    # -- the single entry point -------------------------------------------

    async def synthesize(
        self, request: NarrationRequest, *, use_cache: bool = True
    ) -> NarrationResult:
        request.validate()
        synthetic = bool(getattr(self.provider, "synthetic", False))

        #: A provider that bills by the token rather than by the character prices
        #: and enforces its own request, so the per-character table below cannot
        #: express its cost. Such a provider declares ``prices_per_request`` and
        #: brings its own hard ceiling; asking the character table for a Gemini
        #: price would raise ``PriceUnknown`` and block every request a correctly
        #: configured Gemini route could otherwise serve.
        self_pricing = bool(getattr(self.provider, "prices_per_request", False))

        price_usd: float | None
        if synthetic:
            price_usd = 0.0
        elif self_pricing:
            price_usd = None
        else:
            try:
                price_usd = price_for(self.provider.provider_id).estimate_usd(request.characters)
            except PriceUnknown as exc:
                raise NarrationError(
                    "price_unknown",
                    public_message=(
                        "No verified price is recorded for this speech provider, so the "
                        "cost cannot be checked before charging."
                    ),
                ) from exc

        key = request.cache_key()
        if use_cache and self.cache is not None:
            cached = self.cache.lookup(key)
            if cached is not None:
                logger.debug("narration cache hit %s (%d chars)", key[:12], request.characters)
                self.calls.append(
                    {
                        "cache": "hit",
                        "key": key[:12],
                        "characters": request.characters,
                        "cost_usd": 0.0,
                    }
                )
                return NarrationResult(
                    audio=cached.audio,
                    content_type=str(cached.record.get("content_type") or "audio/mpeg"),
                    output_format=str(cached.record.get("output_format") or request.output_format),
                    provider=str(cached.record.get("provider") or self.provider.provider_id),
                    model_version=str(
                        cached.record.get("model_version") or self.provider.model_version
                    ),
                    voice=str(cached.record.get("voice") or request.voice),
                    locale=str(cached.record.get("locale") or request.locale),
                    characters=int(cached.record.get("characters") or request.characters),
                    duration_seconds=cached.duration_seconds,
                    cost_usd=0.0,
                    cached=True,
                    synthetic=bool(cached.record.get("synthetic")),
                )

        if self.budget is not None and not synthetic and not self_pricing:
            # A synthetic provider cannot spend money, so an unapproved budget
            # must not block the pipeline rehearsal that uses it. A self-pricing
            # provider has already refused the request before opening a socket if
            # it would cross its own ceiling, so a second, character-based check
            # would only add a number it cannot compute. Both ledgers still record
            # the spend: the adapter's, and this job's.
            self.budget.check(float(price_usd or 0.0))

        # Accounting is part of the dispatch, not a report written afterwards: a
        # narration request that is about to spend money reserves its identity
        # first, exactly like chat, embeddings, image and video generation. It
        # sits after every local refusal (validation, unknown price, cache hit,
        # budget) so a request that is never sent reserves nothing.
        dispatch = None
        if not synthetic:
            from deeptutor.services.narration.accounting import begin_narration_dispatch

            dispatch = begin_narration_dispatch(
                provider=self.provider.provider_id,
                model=self.provider.model_version,
                voice=request.voice,
                characters=request.characters,
                text=request.text,
                locale=request.locale,
                operation="synthesize",
                detail={
                    "output_format": request.output_format,
                    "locale": request.locale,
                    "priced": "self_priced" if self_pricing else "priced",
                },
            )

        try:
            result = await self.provider.synthesize(request)
        except BaseException as exc:
            # The request may have reached the provider, so the charge is not
            # zero: keep the reservation conservatively rather than releasing it.
            if dispatch is not None:
                dispatch.failed(detail=type(exc).__name__)
            raise
        if not result.audio or sniff_audio(result.audio) is None:
            if dispatch is not None:
                dispatch.failed(detail="invalid_audio")
            raise NarrationError(
                "invalid_audio",
                public_message="The speech provider returned something that is not audio.",
            )
        if result.duration_seconds is None:
            measured, _container = audio_duration_seconds(result.audio)
            if measured is not None:
                object.__setattr__(result, "duration_seconds", measured)

        if dispatch is not None:
            from deeptutor.services.narration.accounting import measured_units

            audio_tokens = None
            usage = getattr(self.provider, "last_usage", None)
            if isinstance(usage, dict):
                raw = usage.get("audio_tokens_from_measured_seconds")
                audio_tokens = int(raw) if isinstance(raw, (int, float)) else None
            dispatch.settled(
                units=measured_units(
                    characters=request.characters,
                    duration_seconds=result.duration_seconds,
                    audio_tokens=audio_tokens,
                ),
                extra={
                    "measured_seconds": result.duration_seconds,
                    "audio_tokens_derived": audio_tokens is not None,
                    "cost_estimate_usd": round(float(result.cost_usd or 0.0), 6),
                },
            )

        actual_cost = 0.0 if synthetic else float(result.cost_usd or price_usd or 0.0)
        if self.budget is not None and not synthetic:
            self.budget.charge(actual_cost, request.characters)

        if use_cache and self.cache is not None:
            try:
                self.cache.store(
                    key,
                    audio=result.audio,
                    metadata={
                        "provider": result.provider,
                        "model_version": result.model_version,
                        "voice": result.voice,
                        "locale": result.locale,
                        "output_format": result.output_format,
                        "content_type": result.content_type,
                        "characters": result.characters,
                        "duration_seconds": result.duration_seconds,
                        "synthetic": result.synthetic,
                        "cost_usd": actual_cost,
                    },
                )
            except Exception as exc:  # noqa: BLE001 - a cache write must not fail a lesson
                logger.warning("Narration cache write failed: %s", type(exc).__name__)

        self.calls.append(
            {
                "cache": "miss",
                "key": key[:12],
                "characters": request.characters,
                "cost_usd": round(actual_cost, 6),
                "synthetic": synthetic,
            }
        )
        return result

    # -- the pipeline's view ----------------------------------------------

    def narrator(self, binding: NarratorBinding) -> "LessonNarrator":
        """A per-lesson callable for :func:`~deeptutor.services.media.lesson_runner.run_lesson_job`."""

        return LessonNarrator(service=self, binding=binding)


class LessonNarrator:
    """Adapts the service to the runner's ``Narrator`` callable.

    The runner calls ``await narrator(text)`` and gets ``(bytes, content_type)``.
    The object also exposes :meth:`facts` so the artifact can record which voice
    actually spoke — including the case where it was a stub, which must never be
    presentable as a narrated lesson.
    """

    def __init__(self, *, service: NarrationService, binding: NarratorBinding) -> None:
        self.service = service
        self.binding = binding
        self.results: list[NarrationResult] = []

    async def __call__(self, text: str) -> tuple[bytes, str]:
        request = self.binding.request(
            text,
            provider=self.service.provider.provider_id,
            model_version=self.service.provider.model_version,
        )
        result = await self.service.synthesize(request)
        self.results.append(result)
        return result.audio, result.content_type

    # ``speak`` is the same callable under a name the runner's type hints use.
    speak = __call__

    def facts(self) -> Mapping[str, Any]:
        """What the artifact should say about this narration."""

        provider = self.service.provider.provider_id
        synthetic = any(result.synthetic for result in self.results) or bool(
            getattr(self.service.provider, "synthetic", False)
        )
        measured = [result.duration_seconds for result in self.results if result.duration_seconds]
        return {
            "narration_provider": provider,
            "narration_voice": self.binding.voice,
            "narration_locale": self.binding.locale,
            "narration_synthetic": synthetic,
            "narration_requests": len(self.results),
            "narration_cache_hits": sum(1 for result in self.results if result.cached),
            "narration_cost_usd": round(
                sum(float(result.cost_usd or 0.0) for result in self.results), 6
            ),
            "narration_measured_seconds": (round(sum(measured), 3) if measured else None),
            "narration_budget": self.service.budget.as_dict() if self.service.budget else None,
        }


def service_for(
    provider: NarrationProvider,
    *,
    user_id: str | None = None,
    budget_usd: float | None = None,
    use_cache: bool = True,
) -> NarrationService:
    """Build a service for one lesson, with that account's cache and budget."""

    cache = None
    if use_cache and user_id:
        from deeptutor.services.narration.cache import account_cache_root

        cache = NarrationCache(account_cache_root(user_id))
    budget = NarrationBudget(max_usd=budget_usd) if budget_usd is not None else None
    return NarrationService(provider, cache=cache, budget=budget)


__all__ = [
    "LessonNarrator",
    "NarrationBudget",
    "NarrationService",
    "NarratorBinding",
    "service_for",
]
