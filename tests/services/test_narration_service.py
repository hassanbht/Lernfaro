"""The narration service: cache hits, budgets, and the price gate.

These tests use a counting fake provider, so "was a request made?" is a fact
rather than an inference. The three rules under test are the ones that cost
money: a cache hit must not call the provider, an unknown price must not spend,
and a retry loop must not creep past the ceiling.
"""

from __future__ import annotations

import asyncio
import io
import wave

import pytest

from deeptutor.services.narration.cache import NarrationCache
from deeptutor.services.narration.contract import NarrationError, NarrationRequest, NarrationResult
from deeptutor.services.narration.service import NarrationBudget, NarrationService


def wav_bytes(seconds: float = 1.0) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(24_000)
        handle.writeframes(b"\x00\x00" * int(24_000 * seconds))
    return buffer.getvalue()


class CountingProvider:
    """A provider that records every call and returns real WAV bytes."""

    provider_id = "azure_speech"
    model_version = "test-v1"

    def __init__(self, *, seconds: float = 1.0, cost_per_char: float = 0.000015) -> None:
        self.calls = 0
        self.seconds = seconds
        self.cost_per_char = cost_per_char

    async def synthesize(self, request: NarrationRequest) -> NarrationResult:
        self.calls += 1
        audio = wav_bytes(self.seconds)
        return NarrationResult(
            audio=audio,
            content_type="audio/wav",
            output_format="wav",
            provider=self.provider_id,
            model_version=self.model_version,
            voice=request.voice,
            locale=request.locale,
            characters=request.characters,
            duration_seconds=self.seconds,
            cost_usd=request.characters * self.cost_per_char,
        )


def _request(text: str = "سلام دنیا", **overrides) -> NarrationRequest:
    defaults = dict(
        text=text,
        locale="fa-IR",
        voice="fa-IR-DilaraNeural",
        provider="azure_speech",
        model_version="test-v1",
        output_format="wav",
    )
    defaults.update(overrides)
    return NarrationRequest(**defaults)


# --- cache behaviour ------------------------------------------------------


def test_a_second_identical_request_is_served_from_cache(tmp_path):
    provider = CountingProvider()
    service = NarrationService(provider, cache=NarrationCache(tmp_path))

    first = asyncio.run(service.synthesize(_request()))
    second = asyncio.run(service.synthesize(_request()))

    assert provider.calls == 1
    assert first.cached is False
    assert second.cached is True
    assert second.audio == first.audio


def test_a_different_voice_misses_the_cache(tmp_path):
    provider = CountingProvider()
    service = NarrationService(provider, cache=NarrationCache(tmp_path))

    asyncio.run(service.synthesize(_request()))
    asyncio.run(service.synthesize(_request(voice="fa-IR-FaridNeural")))

    assert provider.calls == 2


def test_a_cached_result_costs_nothing_and_is_not_counted(tmp_path):
    provider = CountingProvider()
    budget = NarrationBudget(max_usd=1.0)
    service = NarrationService(provider, cache=NarrationCache(tmp_path), budget=budget)

    asyncio.run(service.synthesize(_request()))
    spent_after_first = budget.spent_usd
    requests_after_first = budget.requests

    asyncio.run(service.synthesize(_request()))

    assert budget.spent_usd == spent_after_first
    assert budget.requests == requests_after_first


# --- budget ---------------------------------------------------------------


def test_an_unapproved_budget_blocks_every_paid_request():
    provider = CountingProvider()
    budget = NarrationBudget(max_usd=None)
    service = NarrationService(provider, budget=budget)

    with pytest.raises(NarrationError) as caught:
        asyncio.run(service.synthesize(_request()))

    assert caught.value.code == "budget_unconfigured"
    assert provider.calls == 0


def test_a_request_that_would_cross_the_ceiling_is_refused_before_it_is_sent():
    provider = CountingProvider()
    # The estimate comes from the verified per-character price ($15/1M), not from
    # whatever the provider says afterwards; this ceiling is far below one line.
    budget = NarrationBudget(max_usd=0.0000001)
    service = NarrationService(provider, budget=budget)

    with pytest.raises(NarrationError) as caught:
        asyncio.run(service.synthesize(_request()))

    assert caught.value.code == "budget_exceeded"
    assert provider.calls == 0


def test_repeated_requests_cannot_creep_past_the_ceiling():
    provider = CountingProvider(cost_per_char=0.000015)
    # One request costs ~0.00015; five requests fit, the sixth must not.
    budget = NarrationBudget(max_usd=0.0008)
    service = NarrationService(provider, budget=budget)

    sent = 0
    for index in range(10):
        try:
            asyncio.run(service.synthesize(_request(text=f"جملهٔ شمارهٔ {index}")))
            sent += 1
        except NarrationError as exc:
            assert exc.code == "budget_exceeded"
            break

    assert sent < 10
    assert budget.spent_usd <= budget.max_usd + 1e-9


def test_the_budget_records_what_was_actually_charged():
    provider = CountingProvider(cost_per_char=0.000015)
    budget = NarrationBudget(max_usd=1.0)
    service = NarrationService(provider, budget=budget)

    result = asyncio.run(service.synthesize(_request()))

    assert budget.requests == 1
    assert budget.spent_usd == pytest.approx(float(result.cost_usd), rel=1e-6)


def test_an_unknown_price_fails_closed(monkeypatch):
    from deeptutor.services.narration import pricing

    monkeypatch.setattr(pricing, "_PRICES", {})
    provider = CountingProvider()
    provider.provider_id = "unknown_voice"
    service = NarrationService(provider)

    with pytest.raises(NarrationError) as caught:
        asyncio.run(service.synthesize(_request(provider="unknown_voice")))

    assert caught.value.code == "price_unknown"
    assert provider.calls == 0


# --- provider behaviour ---------------------------------------------------


def test_a_provider_returning_non_audio_is_refused_and_not_cached(tmp_path):
    class BadProvider(CountingProvider):
        async def synthesize(self, request: NarrationRequest) -> NarrationResult:
            self.calls += 1
            return NarrationResult(
                audio=b"<html>error</html>",
                content_type="text/html",
                output_format="wav",
                provider="azure_speech",
                model_version="test-v1",
                voice=request.voice,
                locale=request.locale,
                characters=request.characters,
            )

    cache = NarrationCache(tmp_path)
    service = NarrationService(BadProvider(), cache=cache)

    with pytest.raises(NarrationError) as caught:
        asyncio.run(service.synthesize(_request()))

    assert caught.value.code == "invalid_audio"
    assert cache.stats()["entries"] == 0


def test_a_stub_is_marked_synthetic_and_never_charged():
    from deeptutor.services.narration.stub import StubNarrationProvider

    budget = NarrationBudget(max_usd=0.0)
    service = NarrationService(StubNarrationProvider(), budget=budget)

    result = asyncio.run(service.synthesize(_request(output_format="wav")))

    assert result.synthetic is True
    assert result.provider == "stub"
    assert result.cost_usd == 0.0
    assert budget.spent_usd == 0.0


def test_the_lesson_narrator_reports_its_provenance(tmp_path):
    from deeptutor.services.narration.service import NarratorBinding

    provider = CountingProvider()
    service = NarrationService(provider, cache=NarrationCache(tmp_path))
    narrator = service.narrator(
        NarratorBinding(locale="fa-IR", voice="fa-IR-DilaraNeural", output_format="wav")
    )

    async def run() -> None:
        await narrator("صحنهٔ اول")
        await narrator("صحنهٔ دوم")

    asyncio.run(run())
    facts = narrator.facts()

    assert facts["narration_provider"] == "azure_speech"
    assert facts["narration_voice"] == "fa-IR-DilaraNeural"
    assert facts["narration_synthetic"] is False
    assert facts["narration_requests"] == 2
    assert facts["narration_cost_usd"] > 0
