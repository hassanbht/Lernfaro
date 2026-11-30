"""Raw agent-SDK requests must not carry private replay state to a provider.

The agent loop calls the OpenAI SDK directly, outside the services provider's
request builder. Its history carries internal envelope keys that are ours, not
the provider's: they must be projected away before the request crosses the wire,
while the reasoning a thinking model actually returned is still replayed.
"""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest

from deeptutor.runtime.agentic import client as agentic_client
from deeptutor.services.llm.provider_core.openai_compat_provider import OpenAICompatProvider


def _fake_sdk(sent: list[dict]) -> SimpleNamespace:
    async def create(**kwargs):
        sent.append(kwargs)
        return {"ok": True}

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


@pytest.mark.asyncio
async def test_private_replay_state_is_not_sent_but_reasoning_is_kept():
    sent: list[dict] = []
    client = agentic_client._sanitize_chat_client(_fake_sdk(sent))
    messages = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_original",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": "{}"},
                }
            ],
            "_provider_response_state": {"reasoning_content": "retained reasoning"},
            "_responses_output_items": [{"type": "reasoning", "id": "rs_private"}],
        },
        {"role": "tool", "tool_call_id": "call_original", "content": "result"},
    ]
    original = deepcopy(messages)

    result = await client.chat.completions.create(model="thinking-model", messages=messages, stream=True)

    assert result == {"ok": True}
    # The caller's history is never rewritten by a request.
    assert messages == original
    assistant, tool = sent[0]["messages"]
    assert "_provider_response_state" not in assistant
    assert "_responses_output_items" not in assistant
    assert assistant["reasoning_content"] == "retained reasoning"
    # A tool result must still point at the id the assistant turn carried.
    assert assistant["tool_calls"][0]["id"] == tool["tool_call_id"]


@pytest.mark.asyncio
async def test_requests_without_messages_are_passed_through():
    sent: list[dict] = []
    client = agentic_client._sanitize_chat_client(_fake_sdk(sent))

    await client.chat.completions.create(model="m", input="hello")

    assert sent == [{"model": "m", "input": "hello"}]


def test_sanitation_does_not_require_a_provider_instance():
    """The projection is reusable as a class method, which is what lets the raw
    SDK path share it instead of duplicating the rule."""

    cleaned = OpenAICompatProvider._sanitize_messages(
        [{"role": "user", "content": "hi", "_internal": "drop me"}]
    )

    assert cleaned == [{"role": "user", "content": "hi"}]
