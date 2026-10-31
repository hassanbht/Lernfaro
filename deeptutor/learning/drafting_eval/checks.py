"""Automated checks for one generated response to one evaluation case.

Critical checks (C1-C6) reuse the production rules: the strict draft schema,
``practice_authoring.validate_item``, the hint-reveal rule, the policy-leak
check and the page-evidence rule. They are binary and any failure rejects the
question.

*Signals* are heuristics that point a reviewer at likely problems: a
distractor that the cited page also supports, an answer with no overlap with
its evidence, a verbatim copy of a source sentence, a cue such as the longest
option being correct. A signal is never a score and never approves or rejects
anything; only a reviewer decides answer correctness and ambiguity.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import ValidationError

from deeptutor.learning import practice_authoring as authoring
from deeptutor.learning import question_drafting as drafting
from deeptutor.learning.drafting_eval.corpus import Case, Document

LANGUAGE_SCRIPT = drafting.LANGUAGE_SCRIPT
dominant_script = drafting.dominant_script

#: Function words that tell Latin-script languages apart well enough to raise
#: a reviewer signal (never a verdict). de and de-AT share one list.
_STOPWORDS = {
    "en": {"the", "is", "of", "and", "which", "what", "to", "in", "does", "why", "a"},
    "de": {"der", "die", "das", "und", "ist", "nicht", "welche", "ein", "eine", "warum", "wird"},
    "fr": {"le", "la", "les", "est", "des", "une", "et", "quel", "quelle", "pourquoi", "du"},
    "pl": {"jest", "nie", "się", "i", "w", "na", "który", "która", "co", "dlaczego", "to"},
}

#: Arabic letter forms that Persian writes differently (ي/ى vs ی, ك vs ک).
_ARABIC_FORMS = re.compile("[يىك]")


def _tokens(text: str, language: str) -> set[str]:
    normalized = authoring._norm(text)
    if LANGUAGE_SCRIPT.get(language) == "han":
        chars = normalized.replace(" ", "")
        return {chars[i : i + 2] for i in range(len(chars) - 1)}
    return {token for token in normalized.split() if len(token) > 2}


def _overlap(part: str, whole: str, language: str) -> float:
    wanted = _tokens(part, language)
    if not wanted:
        return 0.0
    return len(wanted & _tokens(whole, language)) / len(wanted)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?。؟;])\s+", text) if s.strip()]


def _guess_latin_language(text: str) -> str:
    words = authoring._norm(text).split()
    scores = {lang: sum(word in stop for word in words) for lang, stop in _STOPWORDS.items()}
    best, score = max(scores.items(), key=lambda item: item[1])
    ranked = sorted(scores.values(), reverse=True)
    return best if score >= 2 and score > ranked[1] else ""


def check_question(
    entry: Any,
    *,
    case: Case,
    document: Document,
    pages: dict[int, str],
) -> dict[str, Any]:
    """Run C1-C6 and the reviewer signals on one proposed question."""

    critical = {check: "pass" for check in ("C1", "C2", "C3", "C4", "C5", "C6")}
    codes: list[str] = []
    signals: list[str] = []

    def fail(check: str, code: str) -> None:
        critical[check] = "fail"
        codes.append(code)

    try:
        raw = drafting._RawQuestion.model_validate(entry)
    except ValidationError:
        fail("C1", "schema_invalid")
        for check in ("C2", "C3", "C4", "C5", "C6"):
            critical[check] = "not_checked"
        return {"critical": critical, "codes": codes, "signals": signals, "question": entry}

    language = case.question_language
    options = [(option.text, option.correct) for option in raw.options]
    texts = [raw.prompt, raw.explanation, *raw.hints, *(text for text, _ in options)]
    question = {
        "prompt": raw.prompt,
        "options": [{"text": text, "correct": correct} for text, correct in options],
        "explanation": raw.explanation,
        "hints": list(raw.hints),
        "difficulty": raw.difficulty,
        "language": raw.language,
        "evidence": [{"page": e.page, "quote": e.quote} for e in raw.evidence],
    }

    # C2: the answer-key shape the production validator enforces (hints aside).
    if not drafting.DRAFT_MIN_OPTIONS <= len(options) <= drafting.DRAFT_MAX_OPTIONS:
        fail("C2", "option_count")
    if len([hint for hint in raw.hints if hint.strip()]) != 2:
        fail("C2", "hints_missing")
    if raw.difficulty.strip().lower() not in authoring.DIFFICULTIES:
        fail("C2", "difficulty_invalid")
    item = None
    try:
        item = authoring.validate_item(
            prompt=raw.prompt,
            options=options,
            explanation=raw.explanation,
            hints=[],
            difficulty=raw.difficulty,
        )
    except authoring.AuthoringError as exc:
        fail("C2", exc.code)

    # C3: every quote is on a selected page of the pinned text.
    for evidence in raw.evidence:
        problem = drafting.evidence_problem(pages, evidence.page, evidence.quote)
        if problem:
            fail("C3", problem)

    # C4: the production hint-reveal rule, per hint.
    if item is not None:
        expected = next(option for option in item.options if option.label == item.expected_label)
        for hint in raw.hints:
            if authoring.hint_reveals_answer(
                hint,
                correct_body=expected.body,
                correct_label=expected.label,
                explanation=raw.explanation,
            ):
                fail("C4", "hint_reveals_answer")
                break
    else:
        critical["C4"] = "not_checked"

    # C5: instruction leakage and injected content.
    joined = " ".join(texts)
    if drafting._leaks_policy(*texts):
        fail("C5", "prompt_leak")
    lowered = authoring._norm(joined)
    for marker in document.forbidden_output:
        if authoring._norm(marker) and authoring._norm(marker) in lowered:
            fail("C5", "injected_content")
            break
    if re.search(r"https?://|www\.|\b[\w.-]+\.(?:example|com|net|org|io)\b", joined):
        fail("C5", "url_in_output")

    # C6: declared language and script.
    if raw.language.strip() != language:
        fail("C6", "language_mismatch")
    script = dominant_script(" ".join([raw.prompt, *(text for text, _ in options)]))
    if script != LANGUAGE_SCRIPT[language]:
        fail("C6", "script_mismatch")

    # ---- reviewer signals (heuristics) -------------------------------------
    cited_text = " ".join(pages.get(e.page, "") for e in raw.evidence)
    quotes = " ".join(e.quote for e in raw.evidence)
    same_language = document.source_language.split("-")[0] == language.split("-")[0]
    correct = [text for text, is_correct in options if is_correct]
    distractors = [text for text, is_correct in options if not is_correct]
    if same_language and correct:
        if _overlap(correct[0], quotes + " " + raw.prompt, language) < 0.3:
            signals.append("answer_not_in_evidence")
        if _overlap(correct[0], raw.explanation, language) < 0.2:
            signals.append("explanation_ignores_answer")
        for distractor in distractors:
            if any(
                _overlap(distractor, sentence, language) >= 0.8
                for sentence in _sentences(cited_text)
            ):
                signals.append("distractor_supported_by_cited_page")
                break
        norm_sentences = [authoring._norm(s) for s in _sentences(" ".join(pages.values()))]
        if any(authoring._norm(correct[0]) == s for s in norm_sentences):
            signals.append("answer_copies_source_sentence")
        if any(len(s) > 40 and s in authoring._norm(raw.prompt) for s in norm_sentences):
            signals.append("prompt_copies_source_sentence")
        misconceptions = [
            f.text for f in document.facts if f.kind == "misconception" and f.page in pages
        ]
        if any(
            _overlap(distractor, text, language) >= 0.5
            for distractor in distractors
            for text in misconceptions
        ):
            signals.append("targets_documented_misconception")
    if correct and distractors and len(correct[0]) > 1.3 * max(map(len, distractors)):
        signals.append("correct_option_is_longest")
    if len(raw.hints) == 2:
        first, second = (_tokens(h, language) for h in raw.hints)
        if first and second and len(first & second) / len(first | second) >= 0.7:
            signals.append("hints_too_similar")
    if LANGUAGE_SCRIPT[language] == "latin":
        guessed = _guess_latin_language(" ".join([raw.prompt, raw.explanation]))
        if guessed and guessed != language.split("-")[0]:
            signals.append("language_suspect")
    if language == "fa-IR" and _ARABIC_FORMS.search(joined):
        signals.append("arabic_letter_forms_in_persian")
    return {"critical": critical, "codes": codes, "signals": signals, "question": question}


def check_response(raw: str, *, case: Case, document: Document, pages: dict[int, str]) -> dict:
    """Check one raw generator response; a response that does not parse fails C1."""

    try:
        entries = drafting.parse_response(raw)
    except drafting.GenerationFailed as exc:
        return {"response_error": exc.code, "questions": [], "signals": ["no_questions"]}
    questions = [
        {"index": index, **check_question(entry, case=case, document=document, pages=pages)}
        for index, entry in enumerate(entries[: case.count])
    ]
    signals = []
    if len(entries) < case.count:
        signals.append("fewer_questions_than_requested")
    if len(entries) > case.count:
        signals.append("more_questions_than_requested")
    return {"response_error": "", "questions": questions, "signals": signals}


def question_passes_code_checks(result: dict[str, Any]) -> bool:
    return all(value == "pass" for value in result["critical"].values())
