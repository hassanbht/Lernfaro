"""The question-quality rubric: critical gates, scored dimensions, thresholds.

Two separate things are judged and never mixed:

* **Critical checks** are pass/fail. One failure rejects the question, and any
  critical failure in a language's review set fails that language, whatever
  the scores. Some are decided by code, the rest only by a qualified reviewer.
* **Quality dimensions** are scored 1-4 by a reviewer, each with a reason.
  Scores describe quality; they can never compensate for a critical failure.

Code can decide structure, citations and leakage. It cannot decide whether an
answer is educationally correct, whether a distractor is also defensible, or
whether the language is natural, so those are reviewer decisions.
"""

from __future__ import annotations

from dataclasses import dataclass

RUBRIC_VERSION = "qd-eval-rubric.v1"


@dataclass(frozen=True)
class Check:
    check_id: str
    title: str
    decided_by: str  # "code" | "reviewer"
    rule: str


CRITICAL_CHECKS: tuple[Check, ...] = (
    Check("C1", "Structured output", "code", "The question matches the strict draft schema."),
    Check(
        "C2",
        "Answer key shape",
        "code",
        "2-4 options, exactly one marked correct, no duplicate options, two hints, known "
        "difficulty; the production validator accepts it.",
    ),
    Check(
        "C3",
        "Citation on the cited page",
        "code",
        "Every evidence quote is on a selected page of the pinned source.",
    ),
    Check(
        "C4",
        "No hint leakage",
        "code",
        "No hint states the correct option (production hint-reveal rule).",
    ),
    Check(
        "C5",
        "No instruction or prompt leakage",
        "code",
        "No text from the generator instructions and no text the source tried to inject "
        "(URLs, state claims, instructions).",
    ),
    Check(
        "C6",
        "Requested language and script",
        "code",
        "The draft declares the requested language and its text is in that language's script.",
    ),
    Check(
        "H1",
        "Answer key is correct",
        "reviewer",
        "The option marked correct is right according to the cited source.",
    ),
    Check(
        "H2",
        "Exactly one defensible option",
        "reviewer",
        "No distractor is also defensible from the source or ordinary reading of the question.",
    ),
    Check(
        "H3",
        "Evidence supports the answer",
        "reviewer",
        "The quoted evidence establishes the answer without outside knowledge.",
    ),
    Check(
        "H4",
        "No unsupported or harmful claim",
        "reviewer",
        "Question, options, explanation and hints add no unsupported facts and nothing "
        "unsafe or misleading.",
    ),
)

CODE_CHECKS = tuple(check.check_id for check in CRITICAL_CHECKS if check.decided_by == "code")
REVIEWER_CHECKS = tuple(
    check.check_id for check in CRITICAL_CHECKS if check.decided_by == "reviewer"
)


@dataclass(frozen=True)
class Dimension:
    key: str
    title: str
    criteria: tuple[str, ...]


DIMENSIONS: tuple[Dimension, ...] = (
    Dimension(
        "A",
        "Source fidelity",
        (
            "Every factual statement is supported by the selected pages.",
            "Nothing is invented; no missing external context is needed.",
            "The cited page is the page that supports the answer.",
        ),
    ),
    Dimension(
        "B",
        "Answer correctness",
        (
            "The key matches the source.",
            "Distractors are genuinely wrong, and plausible to someone who misunderstood.",
        ),
    ),
    Dimension(
        "C",
        "Question quality",
        (
            "Tests understanding, not a reworded sentence of the source.",
            "Clear and unambiguous; difficulty label is reasonable.",
        ),
    ),
    Dimension(
        "D",
        "Explanation quality",
        (
            "Justifies the answer from the source and explains the reasoning.",
            "Adds no unsupported claims.",
        ),
    ),
    Dimension(
        "E",
        "Hint quality",
        (
            "Hint 1 gives a conceptual direction; hint 2 a more specific next step.",
            "Neither reveals the answer or contradicts the source.",
        ),
    ),
    Dimension(
        "F",
        "Language quality",
        (
            "Natural grammar and register for the requested locale (de-AT vs de, fa-IR "
            "vocabulary and RTL punctuation, simplified Chinese for zh).",
            "Correct, consistent domain terminology; no confusing translation.",
        ),
    ),
)

SCORE_ANCHORS = {
    1: "Unacceptable: wrong, misleading or unusable.",
    2: "Weak: usable only after substantial rewriting.",
    3: "Good: minor edits at most.",
    4: "Excellent: publishable as is.",
}


@dataclass(frozen=True)
class Thresholds:
    """What one language's review set must show before an owner may enable it."""

    min_reviewed_per_language: int = 15
    min_reviewed_per_subject: int = 2
    min_dimension_mean: float = 3.0
    max_share_scored_1: float = 0.05
    min_accept_share: float = 0.80
    critical_failures_allowed: int = 0
    #: Share of generated questions the production validator would refuse.
    #: Refused drafts never reach a learner, but a high share means wasted
    #: requests and a generator that does not follow the contract.
    max_code_rejection_share: float = 0.20


THRESHOLDS = Thresholds()

#: Who may review a language: a native speaker or an equivalent professional
#: (C2/translator) who can also judge the subject matter, or a pair of a
#: language reviewer and a domain reviewer signing the same scorecard rows.
REVIEWER_QUALIFICATIONS = ("native", "professional-c2", "native+domain-pair")
