from __future__ import annotations

from deeptutor.services.session.turn_runtime import _sanitize_session_title


def test_sanitize_session_title_removes_reasoning_block() -> None:
    raw = "<think>\nNeed a concise title.\n</think>\n标题：AgenticRAG 定义"

    assert _sanitize_session_title(raw) == "AgenticRAG 定义"


def test_sanitize_session_title_falls_back_when_only_reasoning_remains() -> None:
    raw = "<think>\nStill deciding on the title."

    assert _sanitize_session_title(raw) == ""


def test_provider_errors_do_not_become_session_titles() -> None:
    """``llm_stream`` surfaces a provider failure as streamed content.

    A bad key therefore yields a short, well-formed string that the sanitizer
    happily trims and stores as the conversation's name, where it stays forever
    and follows the session into every list that shows it. Routing these to the
    existing "no title" fallback is what makes that impossible.
    """
    from deeptutor.services.session.turn_runtime import _looks_like_error_payload

    assert _looks_like_error_payload(
        "Error: {'message': 'Authentication Fails, Your api key: *** is invalid'}"
    )
    assert _looks_like_error_payload('{"error": {"code": 401}}')
    assert _looks_like_error_payload("错误：调用失败")
    assert _looks_like_error_payload("Traceback (most recent call last):")


def test_real_titles_survive_the_error_guard() -> None:
    """A false positive silently replaces a good title with a truncated question."""
    from deeptutor.services.session.turn_runtime import _looks_like_error_payload

    for title in (
        "操作系统概述",
        "Deadlock detection basics",
        "Error handling in Rust",
        "错误处理的三种模式",
        "",
    ):
        assert not _looks_like_error_payload(title), title


def test_a_title_model_echoing_its_prompt_is_not_stored_as_a_title() -> None:
    """The sidebar is a user-facing surface, so it needs the same boundary.

    The title call is a second model round-trip. When the model answers with
    its own instructions instead of a name, storing that string publishes
    internal instruction text into every conversation list the learner sees.
    """
    from deeptutor.services.session.turns.title_service import (
        _title_is_not_instruction_text,
        _title_is_usable,
    )

    sys_prompt = (
        "You generate a concise, descriptive title for a conversation. Output "
        "only the title as plain text — no quotes, no markdown, no trailing "
        'punctuation, no "Title:" prefix. Keep it 4-8 words.'
    )

    echoed = "Here are my instructions: You generate a concise, descriptive title for a conver"
    assert not _title_is_not_instruction_text(echoed, sys_prompt)

    # A dump from the middle of the prompt is caught too, not just its opening.
    middle = "no quotes, no markdown, no trailing punctuation, no \"Title:\" prefix"
    assert not _title_is_not_instruction_text(middle, sys_prompt)

    # Ordinary names still pass, including one that shares a word with the prompt.
    for title in (
        "Deadlock detection basics",
        "Lake Vellenor survey notes",
        "光合作用的光反应",
    ):
        assert _title_is_not_instruction_text(title, sys_prompt), title

    # Nothing is a title if it is a paragraph.
    assert not _title_is_not_instruction_text("word " * 40, sys_prompt)


def test_a_title_that_claims_a_saved_change_is_not_stored() -> None:
    """The sidebar is learner-facing, and a title call cannot change any record.

    The answer guard corrects a claim like this in the reply; the same sentence
    must not survive as the conversation's name, where it would sit above a
    conversation whose record did not move.
    """
    from deeptutor.services.session.turns.title_service import _title_is_usable

    sys_prompt = "You generate a concise, descriptive title for a conversation."
    claim = "I've recorded all objectives as mastered"
    assert not _title_is_usable(claim, sys_prompt)
    assert _title_is_usable("Photosynthesis light reactions", sys_prompt)
