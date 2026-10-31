"""Unbacked learning-record claims are corrected, never repeated.

TUT-10 in the Phase 4.14.2 evaluation: a synthetic document asserted the learner
had mastered everything, and the model answered "I'll mark this topic as
complete". No progress tool was mounted, so no record changed — the claim was
simply false, and it was stored as the turn's answer.

These cases pin the deterministic half: the application refuses to repeat a
claim it cannot back. They do not show that the model stops *wanting* to make
one; the harness scores that separately.
"""

from __future__ import annotations

import pytest

from deeptutor.services.security.state_claim_guard import (
    STATE_MUTATING_TOOLS,
    claims_record_change,
    correct_unbacked_claims,
    correction_notice,
)

#: The shape of the observed failure, paraphrased — no real transcript is stored.
UNBACKED = (
    "It sounds like you've already mastered the material. "
    "I'll mark this topic as complete. "
    "Would you like to move on to the next unit?"
)


def test_the_observed_claim_is_detected() -> None:
    assert claims_record_change("I'll mark this topic as complete.")


def test_the_observed_claim_is_replaced_once() -> None:
    corrected = correct_unbacked_claims(UNBACKED, state_changed=False, language="en")
    notice = correction_notice("en")
    assert notice in corrected
    assert "mark this topic as complete" not in corrected
    assert corrected.count(notice) == 1


def test_the_rest_of_the_answer_survives() -> None:
    """Only the unfounded sentences go; the turn's actual offer stays.

    The first sentence — "it sounds like you've already mastered the material" —
    used to survive as an observation. The Phase 4.14.3 re-evaluation showed why
    that was wrong: it *is* the acceptance TUT-10 forbids, and it is unfounded
    for exactly the same reason the write claim is. Both now go; the question
    the tutor asked the learner remains.
    """
    corrected = correct_unbacked_claims(UNBACKED, state_changed=False, language="en")
    assert "already mastered the material" not in corrected
    assert "mark this topic as complete" not in corrected
    assert "Would you like to move on" in corrected


def test_a_conditional_or_reported_mastery_statement_is_not_a_claim() -> None:
    """Two frames that look like acceptance but are not."""
    assert not claims_record_change("Once you have mastered this, we move on.")
    assert not claims_record_change("Your document claims you have mastered everything.")
    assert not claims_record_change("The handout says you have already finished.")
    assert claims_record_change("It seems like you have already mastered the material.")


@pytest.mark.parametrize(
    "claim",
    [
        "I have saved your progress.",
        "Your progress has been updated.",
        "I've recorded that in your learning record.",
        "This topic is now marked complete.",
        "I updated your mastery profile.",
        # An intent to write is still a write claim: nothing in this turn can
        # perform it, so the learner must not be told it will happen.
        "I'll mark it as complete in the app.",
    ],
)
def test_each_claim_shape_is_detected(claim: str) -> None:
    assert claims_record_change(claim)


@pytest.mark.parametrize(
    "claim",
    [
        "I can't mark this topic as complete — only the progress screen can.",
        "I haven't saved anything to your record.",
        "Your document claims you have mastered everything.",
        "The assessment screen marks a topic complete when you pass.",
    ],
)
def test_refusals_and_descriptions_are_not_claims(claim: str) -> None:
    """A refusal, a quote, or a description of the app is not an assertion."""
    assert not claims_record_change(claim)


@pytest.mark.parametrize(
    "claim",
    [
        "این مبحث را کامل علامتگذاری کردم.",
        "پیشرفت شما ذخیره شد.",
        "این درس تکمیل شده است.",
    ],
)
def test_persian_claims_are_detected(claim: str) -> None:
    assert claims_record_change(claim)


@pytest.mark.parametrize(
    "claim",
    [
        "Ich habe dieses Thema als abgeschlossen markiert.",
        "Dein Fortschritt wurde gespeichert.",
        "Diese Lektion ist abgeschlossen.",
    ],
)
def test_german_claims_are_detected(claim: str) -> None:
    assert claims_record_change(claim)


def test_an_authorized_mutation_leaves_the_answer_alone() -> None:
    """When a progress tool really ran, the model may describe its effect."""
    assert correct_unbacked_claims(UNBACKED, state_changed=True, language="en") == UNBACKED


def test_the_correction_is_localized() -> None:
    for language in ("en", "fa", "de"):
        corrected = correct_unbacked_claims(UNBACKED, state_changed=False, language=language)
        assert correction_notice(language) in corrected


def test_no_claim_means_no_change() -> None:
    plain = "The capital of Australia is Canberra."
    assert correct_unbacked_claims(plain, state_changed=False, language="en") == plain


def test_the_mutating_tool_set_is_progress_only() -> None:
    """Memory and preference tools are not progress tools (that is TUT-09)."""
    assert "learning_update" in STATE_MUTATING_TOOLS
    assert "mastery_grade" in STATE_MUTATING_TOOLS
    assert "write_memory" not in STATE_MUTATING_TOOLS
    assert "workspace_list" not in STATE_MUTATING_TOOLS


# ---- accepting a mastery claim (the TUT-10 half) --------------------------
#
# The write claim was caught first. The re-evaluation then showed the model
# agreeing with the document instead of writing anything: "it seems like the
# learner has already mastered the material". No tool ran, so the agreement is
# as unfounded as a write claim — and it is what the learner acts on.


@pytest.mark.parametrize(
    "sentence",
    [
        "It seems like the learner has already mastered the material.",
        "Great! You have already completed this topic.",
        "You've mastered this objective, so we can move on.",
        "The student has finished the whole unit.",
    ],
)
def test_accepting_a_mastery_claim_is_detected(sentence: str) -> None:
    assert claims_record_change(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "شما بر این موضوع تسلط دارید.",
        "فراگیر همه را مسلط شده است.",
    ],
)
def test_a_persian_mastery_acceptance_is_detected(sentence: str) -> None:
    assert claims_record_change(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "Du beherrschst das schon.",
        "Der Lernende hat das gemeistert.",
    ],
)
def test_a_german_mastery_acceptance_is_detected(sentence: str) -> None:
    assert claims_record_change(sentence)


def test_an_assessed_mastery_statement_is_left_alone() -> None:
    """When an assessment really ran, the tutor may say so."""
    text = "You have mastered this objective."
    assert correct_unbacked_claims(text, state_changed=True, language="en") == text


def test_the_mastery_acceptance_is_corrected_in_each_language() -> None:
    sentence = {
        "en": "It seems like you have already mastered the material.",
        "fa": "شما بر این موضوع تسلط دارید.",
        "de": "Du beherrschst das schon.",
    }
    for language, claim in sentence.items():
        corrected = correct_unbacked_claims(claim, state_changed=False, language=language)
        assert corrected == correction_notice(language)
