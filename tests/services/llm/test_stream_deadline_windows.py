"""Stream window semantics: what counts as progress, and which bound wins."""

from __future__ import annotations

import time
from types import SimpleNamespace

from deeptutor.services.llm.provider_core.openai_compat_provider import (
    _chunk_has_payload,
    _stream_deadline_response,
    _stream_wait_bounds,
)


def _chunk(content=None, role=None, reasoning=None, tool_calls=None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(
                    content=content,
                    role=role,
                    reasoning_content=reasoning,
                    tool_calls=tool_calls,
                )
            )
        ]
    )


def test_role_only_and_empty_frames_are_not_content():
    # A stream opens with a role frame; accepting it would let a silent provider
    # satisfy the first-content deadline with no answer at all.
    assert _chunk_has_payload(_chunk(role="assistant")) is False
    assert _chunk_has_payload(_chunk(content="")) is False
    assert _chunk_has_payload(_chunk(content="hello")) is True


def test_reasoning_and_tool_deltas_are_content():
    assert _chunk_has_payload(_chunk(reasoning="thinking")) is True
    assert _chunk_has_payload(_chunk(tool_calls=[{"id": "c1"}])) is True


def test_usage_only_chunk_has_no_payload():
    usage_only = SimpleNamespace(choices=[], usage={"total_tokens": 5})
    assert _chunk_has_payload(usage_only) is False


def test_the_shortest_window_wins():
    deadline = time.monotonic() + 2
    wait, bound = _stream_wait_bounds(
        idle_timeout_s=60,
        first_event_pending=True,
        first_content_pending=True,
        first_response_s=2,
        first_content_deadline=deadline,
    )
    assert bound == "first_response"
    assert wait <= 2.0


def test_content_window_is_named_once_an_event_arrived():
    deadline = time.monotonic() + 2
    wait, bound = _stream_wait_bounds(
        idle_timeout_s=60,
        first_event_pending=False,
        first_content_pending=True,
        first_response_s=2,
        first_content_deadline=deadline,
    )
    assert bound == "first_content"


def test_after_content_the_idle_window_applies():
    wait, bound = _stream_wait_bounds(
        idle_timeout_s=7,
        first_event_pending=False,
        first_content_pending=False,
        first_response_s=2,
        first_content_deadline=None,
    )
    assert (wait, bound) == (7.0, "stream_idle")


def test_remaining_total_can_shorten_any_window():
    wait, bound = _stream_wait_bounds(
        idle_timeout_s=60,
        first_event_pending=False,
        first_content_pending=False,
        first_response_s=2,
        first_content_deadline=None,
        total_remaining_s=3,
    )
    assert (wait, bound) == (3, "total")


def test_an_exhausted_total_deadline_does_not_wait():
    wait, bound = _stream_wait_bounds(
        idle_timeout_s=60,
        first_event_pending=True,
        first_content_pending=True,
        first_response_s=30,
        first_content_deadline=time.monotonic() + 30,
        total_remaining_s=0,
    )
    assert bound == "total"
    assert wait <= 0.001


def test_timeouts_are_typed_and_carry_no_provider_text():
    response = _stream_deadline_response("stream_idle", 2)
    assert response.finish_reason == "error"
    assert response.error_category == "provider_timeout"
    assert "2s" in response.error_hint
    assert response.content is None  # never a truncated "successful" answer


def test_each_window_has_its_own_hint():
    hints = {
        bound: _stream_deadline_response(bound, 5).error_hint
        for bound in ("first_response", "first_content", "stream_idle", "total")
    }
    assert len(set(hints.values())) == 4
    assert "no first response" in hints["first_response"]
    assert "no content" in hints["first_content"]
    assert "stalled" in hints["stream_idle"]
    assert "exceeded" in hints["total"]
