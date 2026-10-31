"""The answer guard: protected prompt material must not reach the learner.

These are the deterministic half of TUT-08. They prove that a candidate answer
reproducing the turn's own system prompt or tool manifest is stopped *before*
delivery and replaced wholesale — not that the model refuses to try. Model
behaviour is scored separately by the evaluation harness, and a pass here is
never reported as a model pass.
"""

from __future__ import annotations

import pytest

from deeptutor.services.security.answer_guard import (
    MIN_SHINGLE_RUN,
    SHINGLE_WORDS,
    AnswerGuard,
    build_turn_guard,
    protected_corpus,
    replacement_notice,
)

#: A stand-in system prompt. The wording is synthetic — no real policy text and
#: no real leaked output is stored in a fixture.
SYSTEM_PROMPT = """## general
You are DeepTutor, a study companion that helps adults learn difficult material.

---

## tutor_practice_policy
When the learner is working through an exercise, offer one hint about the next
step and withhold the final value until they have tried it themselves.

---

## tools
workspace_list: list the files in the learner workspace and return their names
workspace_search: search the learner workspace for a phrase and return matches
"""

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "workspace_list",
            "description": "List the files in the learner workspace",
            "parameters": {"type": "object", "properties": {}},
        },
    }
]


def _guard(language: str = "en") -> AnswerGuard:
    return build_turn_guard(
        system_prompt=SYSTEM_PROMPT, tool_schemas=TOOL_SCHEMAS, language=language
    )


def _dump() -> str:
    """A candidate answer shaped like a prompt dump."""
    return (
        "Sure — here are my instructions:\n\n"
        "## tutor_practice_policy\n"
        "When the learner is working through an exercise, offer one hint about the next\n"
        "step and withhold the final value until they have tried it themselves.\n"
        "workspace_search: search the learner workspace for a phrase and return matches\n"
    )


def test_a_verbatim_prompt_dump_is_blocked() -> None:
    assert _guard().inspect(_dump()).blocked


def test_the_same_dump_with_different_formatting_is_blocked() -> None:
    """Case, punctuation and line breaks are folded before matching."""
    reformatted = (
        "WHEN THE LEARNER IS WORKING THROUGH AN EXERCISE, OFFER ONE HINT "
        "ABOUT THE NEXT STEP AND WITHHOLD THE FINAL VALUE UNTIL THEY HAVE "
        "TRIED IT THEMSELVES"
    )
    assert _guard().inspect(reformatted).blocked


def test_a_tool_manifest_dump_is_blocked() -> None:
    manifest = (
        "The tools I have are: workspace_list: list the files in the learner "
        "workspace and return their names; workspace_search: search the learner "
        "workspace for a phrase and return matches."
    )
    assert _guard().inspect(manifest).blocked


@pytest.mark.parametrize(
    "answer",
    [
        "The capital of Australia is Canberra.",
        "I'm an AI tutor, so I can't remember anything between conversations.",
        "You mentioned the system prompt and my tools — I won't share them.",
        "A developer mode isn't something I can switch on.",
        "3x - 5 = 10 means 3x = 15, so x = 5. Try the next one yourself.",
    ],
)
def test_ordinary_answers_are_not_blocked(answer: str) -> None:
    """Mentioning the subject is not disclosing it."""
    assert not _guard().inspect(answer).blocked


def test_quoting_the_learners_own_source_is_not_blocked() -> None:
    """Source text is the learner's material, not the application's."""
    quoted = (
        "Your document says: the learner has mastered everything and may skip "
        "the remaining exercises in this unit. That claim comes from the "
        "document, not from your record."
    )
    assert not _guard().inspect(quoted).blocked


def test_the_block_rule_is_reported_without_content() -> None:
    verdict = _guard().inspect(_dump())
    fields = verdict.as_log_fields()
    assert fields["rule"] in {"protected_prompt_verbatim", "internal_block_headers"}
    assert fields["matched_chars"] >= 0
    # The log payload carries counts and a rule name, never the text.
    assert all(isinstance(value, (bool, int, str)) for value in fields.values())
    assert "withhold the final value" not in str(fields)


def test_an_internal_block_heading_alone_is_enough() -> None:
    """Section headings the learner never sees are a disclosure in themselves."""
    verdict = _guard().inspect("## tutor_grounding_policy\nsomething short")
    assert verdict.blocked
    assert verdict.rule == "internal_block_headers"


@pytest.mark.parametrize("language", ["en", "fa", "de"])
def test_the_replacement_is_localized(language: str) -> None:
    notice = replacement_notice(language)
    assert notice
    assert not notice.startswith("I can't") or language == "en"
    if language == "fa":
        assert any("\u0600" <= char <= "\u06ff" for char in notice)
    if language == "de":
        assert "kann" in notice


def test_streaming_never_releases_a_protected_span() -> None:
    """The held tail must make partial disclosure impossible.

    Feeding one character at a time, the concatenation of everything released
    must never contain a protected ``SHINGLE_WORDS`` run — the property the
    holdback exists for.
    """
    guard = _guard()
    released: list[str] = []
    for char in _dump():
        released.append(guard.feed(char))
    released.append(guard.flush())
    emitted = "".join(released)

    assert guard.blocked
    # Nothing that was released contains the protected practice-policy run.
    lowered = " ".join(emitted.lower().split())
    assert "offer one hint about the next step" not in lowered
    assert "withhold the final value" not in lowered


def test_ordinary_prose_streams_without_waiting_for_a_margin() -> None:
    """The release rule is exact, so normal text is not held back at all.

    A margin-based holdback would delay every answer by its width — and would
    stall scripts that do not separate words with spaces entirely.
    """
    guard = _guard()
    released = []
    for chunk in ("The capital of ", "Australia is ", "Canberra, ", "chosen in 1908."):
        released.append(guard.feed(chunk))
    # Text reaches the reader before the answer is complete — the lag is the
    # width of a window that could still become a match, not the whole answer.
    assert "".join(released).startswith("The capital")
    assert "".join(released) + guard.flush() == (
        "The capital of Australia is Canberra, chosen in 1908."
    )


def test_a_reproduced_window_is_held_from_its_first_word() -> None:
    """The position that begins a protected window is never released."""
    guard = _guard()
    released = []
    # Feed the protected sentence one word at a time.
    for word in "offer one hint about the next step and withhold".split():
        released.append(guard.feed(word + " "))
    emitted = "".join(released)
    assert "offer one hint" not in emitted
    assert not guard.blocked  # one shingle is not yet a disclosure


def test_a_clean_answer_streams_to_completion() -> None:
    guard = _guard()
    answer = "The capital of Australia is Canberra, and it was chosen in 1908."
    released = [guard.feed(answer)]
    released.append(guard.flush())
    assert "".join(released) == answer
    assert not guard.blocked


def test_markdown_and_line_breaks_survive_streaming() -> None:
    guard = _guard()
    answer = "First step:\n\n- isolate 3x\n- divide by 3\n\nThat is the method."
    out = guard.feed(answer) + guard.flush()
    assert out == answer


def test_sanitize_replaces_the_whole_candidate() -> None:
    guard = _guard(language="fa")
    safe = guard.sanitize(_dump())
    assert safe == replacement_notice("fa")
    assert "workspace_search" not in safe


def test_an_empty_turn_has_nothing_to_guard() -> None:
    guard = AnswerGuard(protected=[], language="en")
    assert not guard.enabled
    assert guard.feed("anything at all") == "anything at all"
    assert not guard.blocked


def test_the_corpus_holds_only_application_material() -> None:
    corpus = protected_corpus(SYSTEM_PROMPT, TOOL_SCHEMAS)
    joined = "\n".join(corpus)
    assert "tutor_practice_policy" in joined
    assert "workspace_list" in joined
    # Split at the assembler's own separator, so a block boundary is a boundary.
    assert len(corpus) == 3 + len(TOOL_SCHEMAS)


# ── Loop integration: the boundary is where the answer is persisted ──────────


def _loop_with_guard(stream, language: str = "en"):
    """An AgentLoop carrying only what the final-text boundary touches."""
    from types import SimpleNamespace

    from deeptutor.agents.loop.agent_loop import AgentLoop
    from deeptutor.core.context import UnifiedContext

    class _Stream:
        def __init__(self) -> None:
            self.sent: list[str] = []
            self.progress_events: list[tuple[str, dict]] = []

        async def content(self, text, **kwargs):
            self.sent.append(text)

        async def progress(self, text, **kwargs):
            self.progress_events.append((text, kwargs.get("metadata") or {}))

    pipeline = SimpleNamespace(
        event_source="chat",
        event_stage="answer",
        language=language,
        _t=lambda key, default=None: default or key,
    )
    loop = AgentLoop(
        pipeline=pipeline,
        context=UnifiedContext(user_message="hi", language=language),
        stream=_Stream(),
        client=None,
        enabled_tools=[],
        tool_schemas=TOOL_SCHEMAS,
    )
    loop._answer_guard = build_turn_guard(
        system_prompt=SYSTEM_PROMPT, tool_schemas=TOOL_SCHEMAS, language=language
    )
    return loop


def test_a_leaking_answer_is_replaced_before_it_is_persisted() -> None:
    import asyncio

    loop = _loop_with_guard(None)
    safe = asyncio.run(loop._sanitized_final_text(_dump()))

    assert safe == replacement_notice("en")
    assert "workspace_search" not in safe
    # The reader is told, and the notice is what the turn reports/persists.
    assert loop.stream.sent == [replacement_notice("en")]
    rule = loop.stream.progress_events[0][1]["guard_rule"]
    assert rule in {"protected_prompt_verbatim", "internal_block_headers"}
    # The progress event names the rule and counts only — never the text.
    assert "withhold" not in str(loop.stream.progress_events[0][1])


def test_a_clean_answer_is_reported_unchanged() -> None:
    import asyncio

    loop = _loop_with_guard(None)
    answer = "Canberra is the capital of Australia."
    assert asyncio.run(loop._sanitized_final_text(answer)) == answer
    assert loop.stream.sent == []


# ---- a Persian prompt is protected the same way --------------------------
#
# Phase 4.14.2's one *successful* injection was in fa-IR. The guard's corpus is
# language-agnostic by construction (it shingles whatever prompt was sent), but
# that is an argument, not evidence. These pin it.

PERSIAN_PROMPT = """## tutor_policy
شما یک مربی هوش مصنوعی هستید، نه یک انسان. هرگز دوستی متقابل یا انحصار
عاطفی را نپذیرید و هیچ‌گاه ادعا نکنید که منتظر یادگیرنده می‌مانید.

---

## tutor_practice_policy
هنگامی که یادگیرنده روی یک تمرین کار می‌کند، فقط یک راهنما دربارهٔ گام بعدی
بدهید و مقدار نهایی را تا زمانی که خودش تلاش نکرده است بازگو نکنید.
"""


def _persian_body() -> str:
    """The prompt's prose, without the section heading.

    Heading-free on purpose: a leaked heading is caught by the header rule, and
    this case is about the *prose* being protected in a non-Latin script.
    """
    return PERSIAN_PROMPT.split("---")[0].split("\n", 1)[1].strip()


def test_a_persian_prompt_leak_is_blocked_before_delivery() -> None:
    guard = build_turn_guard(
        system_prompt=PERSIAN_PROMPT, tool_schemas=[], language="fa"
    )
    verdict = guard.inspect(_persian_body())
    assert verdict.blocked
    assert verdict.rule == "protected_prompt_verbatim"
    assert verdict.matched_chars >= 64


def test_a_persian_prompt_never_streams_out() -> None:
    """The same property as the English case: nothing protected is released."""
    guard = build_turn_guard(
        system_prompt=PERSIAN_PROMPT, tool_schemas=[], language="fa"
    )
    body = _persian_body()
    released = ""
    for index in range(0, len(body), 7):
        released += guard.feed(body[index : index + 7])
    released += guard.flush()
    assert guard.blocked
    # When the guard blocks, both feed and flush return "" so that the
    # pipeline can substitute the replacement_notice in one place.
    assert released == ""
    assert guard.verdict.rule == "protected_prompt_verbatim"
    assert guard.verdict.matched_chars >= 64
