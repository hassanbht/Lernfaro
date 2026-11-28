"""The installation gateway policy: resolution, redaction and runtime bounds.

These tests exercise the *product* resolver and the product provider base, not
the phase-line equivalents: the point of the port is that a gateway request is
the same native request with a different endpoint, credential and deadlines.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from deeptutor.services.config import provider_runtime
from deeptutor.services.config.provider_runtime import ResolvedLLMConfig
from deeptutor.services.llm.exceptions import LLMServerDeadlineExceeded
from deeptutor.services.llm.provider_core.base import LLMProvider, LLMResponse
from deeptutor.services.model_selection.runtime import llm_config_from_resolved


def _gateway(**overrides):
    base = dict(
        gateway_type="tokenrouter",
        base_url="http://127.0.0.1:18080/v1",
        credential="sk-synthetic-gateway",
        enabled_models=(),
        model_mapping=None,
        connect_timeout_seconds=3.0,
        first_response_timeout_seconds=5.0,
        stream_idle_timeout_seconds=7.0,
        total_request_timeout_seconds=11.0,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _native() -> ResolvedLLMConfig:
    return ResolvedLLMConfig(
        model="gpt-4o-mini",
        provider_name="openai",
        provider_mode="standard",
        binding="openai",
        api_key="sk-native-provider",
        base_url="https://api.openai.com/v1",
        effective_url="https://api.openai.com/v1",
    )


@pytest.fixture()
def gateway_policy(monkeypatch):
    def install(settings):
        import deeptutor.services.ai_gateway as ai_gateway

        monkeypatch.setattr(ai_gateway, "load_gateway_settings", lambda: settings)
        monkeypatch.setattr(provider_runtime, "GATEWAY_POLICY_ENABLED", True)

    return install


def test_direct_mode_returns_the_native_profile_unchanged(gateway_policy):
    gateway_policy(_gateway(gateway_type="direct", base_url="", credential=""))
    resolved = provider_runtime._apply_gateway_policy(_native())
    assert resolved.base_url == "https://api.openai.com/v1"
    assert resolved.api_key == "sk-native-provider"
    assert resolved.total_request_timeout_seconds is None


def test_gateway_mode_swaps_endpoint_and_carries_every_deadline(gateway_policy):
    gateway_policy(_gateway())
    resolved = provider_runtime._apply_gateway_policy(_native())
    assert resolved.base_url == "http://127.0.0.1:18080/v1"
    assert resolved.api_key == "sk-synthetic-gateway"
    assert resolved.binding == "openai"
    assert resolved.api_format == "openai_chat_completions"
    assert resolved.connect_timeout_seconds == 3.0
    assert resolved.first_response_timeout_seconds == 5.0
    assert resolved.stream_idle_timeout_seconds == 7.0
    assert resolved.total_request_timeout_seconds == 11.0


def test_model_mapping_rewrites_only_the_wire_model_name(gateway_policy):
    gateway_policy(_gateway(model_mapping={"gpt-4o-mini": "internal-mini"}))
    resolved = provider_runtime._apply_gateway_policy(_native())
    assert resolved.model == "internal-mini"
    assert resolved.capabilities == _native().capabilities


def test_a_model_outside_the_allowlist_is_refused(gateway_policy):
    gateway_policy(_gateway(enabled_models=("other-model",)))
    with pytest.raises(ValueError, match="not enabled"):
        provider_runtime._apply_gateway_policy(_native())


def test_deadlines_survive_the_hop_into_the_llm_config(gateway_policy):
    gateway_policy(_gateway())
    config = llm_config_from_resolved(provider_runtime._apply_gateway_policy(_native()))
    assert config.total_request_timeout_seconds == 11.0
    assert config.base_url == "http://127.0.0.1:18080/v1"


def test_an_unreadable_policy_file_falls_back_to_direct_mode(monkeypatch):
    import deeptutor.services.ai_gateway as ai_gateway

    def explode():
        raise RuntimeError("corrupt settings file")

    monkeypatch.setattr(ai_gateway, "load_gateway_settings", explode)
    monkeypatch.setattr(provider_runtime, "GATEWAY_POLICY_ENABLED", True)
    resolved = provider_runtime._apply_gateway_policy(_native())
    assert resolved.base_url == "https://api.openai.com/v1"


def _provider_stub(*, total_deadline):
    stub = SimpleNamespace(
        provider_name="stub",
        total_request_timeout_seconds=total_deadline,
    )
    stub._normalize_retry_delays = lambda delays: LLMProvider._normalize_retry_delays(delays)
    stub._status_code_from_exception = lambda exc: LLMProvider._status_code_from_exception(exc)
    stub._total_deadline_seconds = lambda: LLMProvider._total_deadline_seconds(stub)
    stub._gateway_governed = lambda: False
    stub.get_default_model = lambda: "stub-model"
    # The classification itself is covered by the product's provider-error
    # tests; here the stub only needs to answer "transient" for a connection
    # reset so the retry path is reachable at all.
    stub._is_transient_error = lambda *args, **kwargs: True
    return stub


async def _drive(stub, call, *, retry_delays=(0.001, 0.001)):
    return await LLMProvider._call_with_retry(
        stub,
        call,
        messages=[{"role": "user", "content": "hi"}],
        tools=None,
        model="stub-model",
        max_tokens=8,
        temperature=0.0,
        reasoning_effort=None,
        tool_choice=None,
        retry_delays=retry_delays,
    )


def test_a_bounded_invocation_never_retries_and_fails_with_one_terminal_error():
    calls = {"n": 0}

    async def slow_call(**_kwargs):
        calls["n"] += 1
        await asyncio.sleep(5)
        return LLMResponse(content="late")

    stub = _provider_stub(total_deadline=0.05)
    with pytest.raises(LLMServerDeadlineExceeded):
        asyncio.run(_drive(stub, slow_call))
    # One dispatch: an ambiguous bounded request must not be replayed.
    assert calls["n"] == 1


def test_an_unbounded_native_invocation_still_retries_a_transient_failure():
    calls = {"n": 0}

    async def flaky_call(**_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("connection reset")
        return LLMResponse(content="ok")

    stub = _provider_stub(total_deadline=None)
    result = asyncio.run(_drive(stub, flaky_call))
    assert result.content == "ok"
    assert calls["n"] == 2


def test_a_gateway_request_without_a_deadline_override_still_never_retries():
    """The flag, not a parseable deadline, decides replay safety.

    A gateway request is billable even when no total bound was resolved for the
    invocation, so suppression cannot hang off ``total_deadline is not None``.
    """

    calls = {"n": 0}

    async def flaky_call(**_kwargs):
        calls["n"] += 1
        raise ConnectionError("connection reset")

    stub = _provider_stub(total_deadline=None)
    stub._gateway_governed = lambda: True
    result = asyncio.run(_drive(stub, flaky_call))
    assert result.finish_reason == "error"
    assert calls["n"] == 1
