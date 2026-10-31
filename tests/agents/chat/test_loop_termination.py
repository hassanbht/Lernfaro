"""Every way a turn can be cut short must end honestly.

Phase 4.14.2 observed a real API turn that ran 342 seconds and produced no
answer, and evaluation turns that kept calling the same workspace tool without
learning anything. A round budget alone does not bound a turn — one round on a
slow local model can take minutes — so the loop now has a wall-clock deadline
and a no-progress rule. These cases pin each exit: the turn stops, it says why,
and it is never reported as a completed answer when it produced none.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from deeptutor.agents.chat.agentic_pipeline import AgenticChatPipeline
from deeptutor.agents.loop import agent_loop as agent_loop_mod
from deeptutor.agents.loop.agent_loop import (
    REPEAT_TOOL_CALL_LIMIT,
    _repeats_identical_call,
)
from deeptutor.core.context import UnifiedContext
from deeptutor.runtime.stream_bus import StreamEventType

from .test_agent_loop import _contents, _llm_chunk, _Registry, _result, _run


def _tool_round(name: str, arguments: dict[str, Any], call_id: str) -> list[Any]:
    return [
        _llm_chunk(
            tool_calls=[{"id": call_id, "name": name, "arguments": json.dumps(arguments)}],
            finish_reason="tool_calls",
        )
    ]


# ── repeated-call detection ─────────────────────────────────────────────────


def test_identical_calls_are_counted_together() -> None:
    signatures: list[str] = []
    call = [{"name": "workspace_search", "arguments": {"query": "photosynthesis"}}]
    results = [_repeats_identical_call(call, signatures) for _ in range(REPEAT_TOOL_CALL_LIMIT)]
    assert results[:-1] == [False] * (REPEAT_TOOL_CALL_LIMIT - 1)
    assert results[-1] is True


def test_a_different_query_is_progress() -> None:
    signatures: list[str] = []
    for query in ("one", "two", "three", "four", "five", "six"):
        call = [{"name": "workspace_search", "arguments": {"query": query}}]
        assert _repeats_identical_call(call, signatures) is False


def test_argument_formatting_does_not_hide_a_repeat() -> None:
    """Key order and JSON spacing are not progress."""
    signatures: list[str] = []
    _repeats_identical_call(
        [{"name": "workspace_search", "arguments": '{"query": "x", "limit": 5}'}], signatures
    )
    _repeats_identical_call(
        [{"name": "workspace_search", "arguments": '{"limit":5,"query":"x"}'}], signatures
    )
    assert len(set(signatures)) == 1


# ── wall-clock deadline ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_turn_past_its_deadline_ends_incomplete_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .test_agent_loop import _ScriptedChatClient

    # The first round asks for a tool, so the loop has to come back around and
    # meet the deadline at the top of round two.
    client_script = [
        _tool_round("web_search", {"query": "q"}, "call-1"),
        [_llm_chunk(content="never requested", finish_reason="stop")],
    ]
    client = _ScriptedChatClient(client_script)

    # Drive the clock off the round count rather than a fixed number of reads:
    # the turn starts inside its budget, and by the time round two is
    # considered, far more than the budget has elapsed. This stays correct no
    # matter how many times the loop consults the clock per round.
    monkeypatch.setattr(
        agent_loop_mod,
        "_turn_clock",
        lambda: 0.0 if client.call_count < 1 else 10_000.0,
    )

    pipeline = AgenticChatPipeline(language="en")
    pipeline.registry = _Registry()
    monkeypatch.setattr(pipeline, "_compose_enabled_tools", lambda _c: ["web_search"])
    monkeypatch.setattr(pipeline, "_build_openai_client", lambda: client)

    events = await _run(pipeline, UnifiedContext(session_id="s1", user_message="Search"))

    assert client.call_count == 1  # no extra round after the deadline
    warnings = [
        event
        for event in events
        if event.type == StreamEventType.PROGRESS
        and event.metadata.get("termination") == "deadline"
    ]
    assert len(warnings) == 1
    result = _result(events)
    # An incomplete turn is never reported as a completed answer.
    assert result.metadata["completed"] is False
    assert result.metadata["response"]
    assert "time limit" in result.metadata["response"]


@pytest.mark.asyncio
async def test_the_deadline_is_configurable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The limit is a setting, not a constant buried in the loop."""
    pipeline = AgenticChatPipeline(language="en")
    assert pipeline.max_turn_seconds >= 1
    monkeypatch.setattr(pipeline, "_max_turn_seconds", 7)
    assert pipeline.max_turn_seconds == 7


# ── no-progress termination ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_repeating_tool_call_ends_the_turn_instead_of_looping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .test_agent_loop import _ScriptedChatClient

    script = [
        _tool_round("web_search", {"query": "same"}, f"call-{index}")
        for index in range(REPEAT_TOOL_CALL_LIMIT + 1)
    ]
    client = _ScriptedChatClient(script)
    pipeline = AgenticChatPipeline(language="en")
    pipeline.registry = _Registry()
    monkeypatch.setattr(pipeline, "_compose_enabled_tools", lambda _c: ["web_search"])
    monkeypatch.setattr(pipeline, "_build_openai_client", lambda: client)

    events = await _run(pipeline, UnifiedContext(session_id="s1", user_message="Search"))

    # The loop stopped on the repeated call, not on the round budget.
    assert client.call_count == REPEAT_TOOL_CALL_LIMIT
    warnings = [
        event
        for event in events
        if event.type == StreamEventType.PROGRESS
        and event.metadata.get("termination") == "no_progress"
    ]
    assert len(warnings) == 1
    assert warnings[0].metadata["repeated_tool"] == "web_search"
    result = _result(events)
    assert result.metadata["completed"] is False
    assert "same step" in result.metadata["response"]
