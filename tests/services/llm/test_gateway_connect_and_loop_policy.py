"""The connect budget at the transport, and the agent loop's gateway policy.

Two gaps the provider-level matrix could not see:

* ``connect_timeout_seconds`` was carried, validated and stored but never given
  to the SDK client, so nothing bounded connection establishment;
* the agent loop builds its own client from the endpoint alone and retries an
  interrupted stream, so a gateway-bound learner turn had no window and could
  replay a request that may already have been billed.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx

from deeptutor.agents.loop.agent_loop import AgentLoop
from deeptutor.runtime.agentic.client import (
    LLMClientConfig,
    _build_openai_client,
    _ProviderOpenAIAdapter,
)
from deeptutor.services.llm.openai_http_client import (
    OPENAI_SDK_DEFAULT_TIMEOUT_SECONDS,
    openai_sdk_client_kwargs,
)
from deeptutor.services.llm.provider_core.openai_compat_provider import OpenAICompatProvider

GATEWAY_CLIENT = {
    "binding": "openai",
    "model": "lernfaro-test",
    "api_key": "test-key",
    "base_url": "http://127.0.0.1:9/v1",
    "gateway_governed": True,
    "connect_timeout_seconds": 2.0,
    "first_response_timeout_seconds": 3.0,
    "stream_idle_timeout_seconds": 4.0,
    "total_request_timeout_seconds": 5.0,
}


def test_the_connect_budget_reaches_the_transport():
    kwargs = openai_sdk_client_kwargs(
        api_key="k",
        base_url="http://127.0.0.1:9/v1",
        connect_timeout_seconds=2.5,
    )

    timeout = kwargs["timeout"]
    assert isinstance(timeout, httpx.Timeout)
    assert timeout.connect == 2.5
    # Only connect is tightened; the SDK's other defaults are not removed.
    assert timeout.read == OPENAI_SDK_DEFAULT_TIMEOUT_SECONDS


def test_an_absent_or_unusable_connect_budget_changes_nothing():
    for value in (None, 0, -1, "abc", True):
        kwargs = openai_sdk_client_kwargs(
            api_key="k",
            base_url="http://127.0.0.1:9/v1",
            connect_timeout_seconds=value,
        )
        assert "timeout" not in kwargs, value


def test_the_provider_builds_its_client_with_the_connect_budget():
    provider = OpenAICompatProvider(
        api_key="k",
        api_base="http://127.0.0.1:9/v1",
        provider_name="custom",
        connect_timeout_seconds=3,
    )

    assert provider.connect_timeout_seconds == 3
    assert provider._client.timeout.connect == 3


def test_a_gateway_turn_client_is_the_policy_bounded_provider():
    client = _build_openai_client(LLMClientConfig(**GATEWAY_CLIENT), disable_ssl_verify=False)

    provider = client._provider
    assert isinstance(provider, OpenAICompatProvider)
    # The bounds come from the turn's own configuration, not from whatever the
    # ambient config says when the call is made.
    assert provider.gateway_governed is True
    assert provider.connect_timeout_seconds == 2.0
    assert provider.first_response_timeout_seconds == 3.0
    assert provider.stream_idle_timeout_seconds == 4.0
    assert provider.total_request_timeout_seconds == 5.0


def test_a_direct_turn_client_is_unchanged():
    config = LLMClientConfig(
        binding="openai",
        model="m",
        api_key="k",
        base_url="http://127.0.0.1:9/v1",
    )

    client = _build_openai_client(config, disable_ssl_verify=False)

    assert not isinstance(client, _ProviderOpenAIAdapter)
    assert client.timeout.read == OPENAI_SDK_DEFAULT_TIMEOUT_SECONDS


def test_a_gateway_turn_never_replays_a_dispatched_request():
    loop = SimpleNamespace(_gateway_governed=True)

    for attempt in range(3):
        assert (
            AgentLoop._may_replay_provider_request(loop, output_emitted=False, attempt=attempt)
            is False
        )


def test_a_direct_turn_keeps_the_historical_replay_rule():
    loop = SimpleNamespace(_gateway_governed=False)

    assert AgentLoop._may_replay_provider_request(loop, output_emitted=False, attempt=0) is True
    assert AgentLoop._may_replay_provider_request(loop, output_emitted=True, attempt=0) is False
    assert AgentLoop._may_replay_provider_request(loop, output_emitted=False, attempt=2) is False
