"""Course Factory inference bounds: operator overrides and no-replay proof.

The retry assertions here run against the real ``LLMProvider.chat_with_retry``
loop, with a deterministic transport double, because the question is precisely
what that loop does when its retry budget is zero. Nothing in this file reaches
a network, a credential or a real provider.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from deeptutor.learning.course_factory import generator as gen
from deeptutor.services.llm.factory import _build_retry_delays
from deeptutor.services.llm.provider_core.base import LLMProvider, LLMResponse

ENV_MAX_TOKENS = "LERNFARO_COURSE_FACTORY_MAX_OUTPUT_TOKENS"
ENV_TIMEOUT = "LERNFARO_COURSE_FACTORY_TIMEOUT_SECONDS"
ENV_RETRIES = "LERNFARO_COURSE_FACTORY_MAX_RETRIES"
ALL_ENVS = (ENV_MAX_TOKENS, ENV_TIMEOUT, ENV_RETRIES)

APPROVED = "gpt-5.6-terra"


class _CountingProvider(LLMProvider):
    """A transport double that records how many attempts reached it."""

    def __init__(
        self,
        *,
        content: str | None = '{"title": "Deterministic outline"}',
        error_text: str | None = None,
        raises: BaseException | None = None,
    ) -> None:
        super().__init__()
        self.content = content
        self.error_text = error_text
        self.raises = raises
        self.calls = 0
        self.kwargs: dict[str, Any] = {}

    async def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> LLMResponse:
        self.calls += 1
        self.kwargs = dict(kwargs)
        if self.raises is not None:
            raise self.raises
        if self.error_text is not None:
            return LLMResponse(content=self.error_text, finish_reason="error")
        return LLMResponse(
            content=self.content,
            finish_reason="stop",
            usage={"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        )

    def get_default_model(self) -> str:
        return "test-model"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ALL_ENVS:
        monkeypatch.delenv(name, raising=False)


# --- T1/T2: defaults and overrides -----------------------------------------


def test_defaults_are_unchanged_when_unset() -> None:
    assert gen.inference_bounds() == (8000, 120.0, 1)
    assert gen.MAX_OUTPUT_TOKENS == 8000
    assert gen.GENERATION_TIMEOUT_SECONDS == 120.0
    assert gen.PROVIDER_MAX_RETRIES == 1


def test_overrides_apply(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_MAX_TOKENS, "1200")
    monkeypatch.setenv(ENV_TIMEOUT, "60")
    monkeypatch.setenv(ENV_RETRIES, "0")
    assert gen.inference_bounds() == (1200, 60.0, 0)


def test_blank_value_is_treated_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_MAX_TOKENS, "   ")
    assert gen.inference_bounds()[0] == 8000


# --- T8/T9: invalid configuration fails closed ------------------------------


@pytest.mark.parametrize(
    "value",
    ["abc", "-5", "0", "12.5", "1_200", "999999", "", "\u0661\u0662\u0663"],
)
def test_malformed_or_out_of_range_tokens_are_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(ENV_MAX_TOKENS, value)
    if value == "":
        # An empty variable keeps the default; it never means "no limit".
        assert gen.inference_bounds()[0] == 8000
        return
    with pytest.raises(gen.InferenceBoundsError):
        gen.inference_bounds()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        (ENV_TIMEOUT, "601"),
        (ENV_TIMEOUT, "0"),
        (ENV_TIMEOUT, "-1"),
        (ENV_RETRIES, "4"),
        (ENV_RETRIES, "-1"),
    ],
)
def test_timeout_and_retry_bounds_are_enforced(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(gen.InferenceBoundsError):
        gen.inference_bounds()


def test_resolver_fails_closed_on_invalid_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.CONFIGURED_LLM_PROVIDER_ID)
    monkeypatch.setenv(gen.APPROVED_MODEL_ENV, APPROVED)
    monkeypatch.setenv(gen.APPROVED_LANGUAGES_ENV, "en")
    monkeypatch.setattr(gen, "_configured_model", lambda: APPROVED)
    monkeypatch.setenv(ENV_RETRIES, "9")
    generator, reason = gen.resolve_generator()
    assert generator is None
    assert reason == "invalid_inference_bounds"


def test_status_reports_disabled_on_invalid_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.CONFIGURED_LLM_PROVIDER_ID)
    monkeypatch.setenv(gen.APPROVED_MODEL_ENV, APPROVED)
    monkeypatch.setenv(gen.APPROVED_LANGUAGES_ENV, "en")
    monkeypatch.setattr(gen, "_configured_model", lambda: APPROVED)
    monkeypatch.setenv(ENV_MAX_TOKENS, "nope")
    assert gen.status()["enabled"] is False
    assert gen.status()["reason"] == "invalid_inference_bounds"


# --- T14: model approval is still enforced ----------------------------------


def test_model_approval_still_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.CONFIGURED_LLM_PROVIDER_ID)
    monkeypatch.setenv(gen.APPROVED_MODEL_ENV, APPROVED)
    monkeypatch.setenv(gen.APPROVED_LANGUAGES_ENV, "en")
    monkeypatch.setattr(gen, "_configured_model", lambda: "some-other-model")
    generator, reason = gen.resolve_generator()
    assert generator is None
    assert reason == "approved_model_mismatch"


def test_resolver_carries_the_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.CONFIGURED_LLM_PROVIDER_ID)
    monkeypatch.setenv(gen.APPROVED_MODEL_ENV, APPROVED)
    monkeypatch.setenv(gen.APPROVED_LANGUAGES_ENV, "en")
    monkeypatch.setattr(gen, "_configured_model", lambda: APPROVED)
    monkeypatch.setenv(ENV_MAX_TOKENS, "1200")
    monkeypatch.setenv(ENV_TIMEOUT, "60")
    monkeypatch.setenv(ENV_RETRIES, "0")
    generator, reason = gen.resolve_generator()
    assert reason == ""
    assert generator is not None
    assert generator.max_output_tokens == 1200
    assert generator.timeout_seconds == 60.0
    assert generator.max_retries == 0


# --- T3: the cap reaches the request ---------------------------------------


@pytest.mark.asyncio
async def test_generator_passes_cap_timeout_and_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_complete(config: Any, prompt: str, **kwargs: Any) -> str:
        captured.update(kwargs)
        captured["prompt"] = prompt
        return '{"title": "x"}'

    monkeypatch.setattr(
        "deeptutor.services.llm.factory.complete_with_config", fake_complete
    )
    monkeypatch.setattr(
        "deeptutor.learning.generation_provider.resolve_generation_model",
        lambda purpose=None: SimpleNamespace(
            config=SimpleNamespace(model=APPROVED)
        ),
    )

    generator = gen.ConfiguredLLMGenerator(
        model_id=APPROVED,
        languages=("en",),
        max_output_tokens=1200,
        timeout_seconds=60.0,
        max_retries=0,
    )
    await generator._complete("system", "user")

    assert captured["max_tokens"] == 1200
    assert captured["max_retries"] == 0
    assert captured["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_configured_cap_reaches_the_provider_payload() -> None:
    provider = _CountingProvider()
    await provider.chat_with_retry(
        messages=[{"role": "user", "content": "hello"}],
        max_tokens=1200,
        retry_delays=(),
    )
    assert provider.calls == 1
    assert provider.kwargs["max_tokens"] == 1200


@pytest.mark.asyncio
async def test_generator_timeout_cancels_the_operation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def slow_complete(config: Any, prompt: str, **kwargs: Any) -> str:
        await asyncio.sleep(5)
        return "{}"

    monkeypatch.setattr(
        "deeptutor.services.llm.factory.complete_with_config", slow_complete
    )
    monkeypatch.setattr(
        "deeptutor.learning.generation_provider.resolve_generation_model",
        lambda purpose=None: SimpleNamespace(
            config=SimpleNamespace(model=APPROVED)
        ),
    )
    generator = gen.ConfiguredLLMGenerator(
        model_id=APPROVED, languages=("en",), timeout_seconds=0.05, max_retries=0
    )
    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        await generator._complete("system", "user")


# --- T10: the retry budget still means what it meant ------------------------


def test_retry_budget_to_attempt_count() -> None:
    assert _build_retry_delays(0, 1.0, True) == ()
    assert len(_build_retry_delays(1, 1.0, True)) == 1


@pytest.mark.asyncio
async def test_default_budget_still_retries_once() -> None:
    provider = _CountingProvider(error_text="HTTP 503: unavailable")
    await provider.chat_with_retry(
        messages=[{"role": "user", "content": "hello"}],
        retry_delays=_build_retry_delays(1, 0.001, True),
    )
    assert provider.calls == 2


# --- T4/T5/T6/T7/T11/T12: zero budget means no replay -----------------------


@pytest.mark.asyncio
async def test_zero_retries_success_is_one_attempt() -> None:
    provider = _CountingProvider()
    response = await provider.chat_with_retry(
        messages=[{"role": "user", "content": "hello"}], retry_delays=()
    )
    assert provider.calls == 1
    assert response.finish_reason == "stop"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider",
    [
        _CountingProvider(error_text="HTTP 503: unavailable"),
        _CountingProvider(error_text="Error code: 429 - rate limit exceeded"),
        _CountingProvider(raises=ConnectionResetError("peer reset")),
        _CountingProvider(raises=TimeoutError()),
    ],
)
async def test_zero_retries_never_replays(provider: _CountingProvider) -> None:
    await provider.chat_with_retry(
        messages=[{"role": "user", "content": "hello"}], retry_delays=()
    )
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_one_reservation_per_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    measured: list[int] = []

    async def counting_measure(call: Any, **kwargs: Any) -> LLMResponse:
        measured.append(1)
        for key in ("provider", "attempt_index", "gateway_type"):
            kwargs.pop(key, None)
        return await call(**kwargs)

    monkeypatch.setattr(
        "deeptutor.services.llm.metrics.measure_provider_call", counting_measure
    )

    once = _CountingProvider()
    await once.chat_with_retry(
        messages=[{"role": "user", "content": "hello"}], retry_delays=()
    )
    assert (once.calls, len(measured)) == (1, 1)

    measured.clear()
    failing = _CountingProvider(error_text="HTTP 503: unavailable")
    await failing.chat_with_retry(
        messages=[{"role": "user", "content": "hello"}],
        retry_delays=_build_retry_delays(1, 0.001, True),
    )
    # Two transport attempts, two metered dispatches: never one settlement for
    # work the provider was asked to do twice.
    assert (failing.calls, len(measured)) == (2, 2)
