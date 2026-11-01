"""Reviewer scorecards: export a run for human review, and judge filled ones.

One CSV row per generated question. The left columns are the question and
what code found; the right columns are for the reviewer: the critical checks
H1-H4 (yes/no), a 1-4 score per quality dimension, a decision and notes.

A reviewer is recorded by an opaque reference (``reviewer_ref``) and a
qualification, never by name or contact details; who holds which reference is
the owner's private record.

``summarize_scorecards`` turns filled scorecards into a per-language verdict:

* ``fail`` — any critical failure (a reviewer "no", or an automated safety
  failure in the run), or a quality threshold missed;
* ``incomplete`` — too few valid reviews, or a subject not covered;
* ``meets_thresholds`` — the evidence an owner needs to *consider* enabling the
  language. It approves nothing by itself.
"""

from __future__ import annotations

from collections import defaultdict
import csv
from pathlib import Path
import re
from statistics import mean
from typing import Any

from deeptutor.learning.drafting_eval import rubric

DIMENSION_COLUMNS = [f"{d.key}_{d.title.lower().replace(' ', '_')}" for d in rubric.DIMENSIONS]
REVIEWER_CHECK_COLUMNS = {
    "H1": "H1_answer_key_correct",
    "H2": "H2_one_defensible_option",
    "H3": "H3_evidence_supports_answer",
    "H4": "H4_no_unsupported_or_harmful_claim",
}
QUESTION_COLUMNS = [
    "row_id",
    "case_id",
    "question_language",
    "ui_locale",
    "source_language",
    "subject",
    "doc_id",
    "pages",
    "question_index",
    "prompt",
    "option_A",
    "option_B",
    "option_C",
    "option_D",
    "proposed_key",
    "explanation",
    "hint_1",
    "hint_2",
    "difficulty",
    "evidence",
    "code_checks",
    "code_failures",
    "signals",
]
REVIEW_COLUMNS = [
    "reviewer_ref",
    "reviewer_qualification",
    *REVIEWER_CHECK_COLUMNS.values(),
    *DIMENSION_COLUMNS,
    "decision",
    "notes",
]
DECISIONS = ("accept", "revise", "reject")

#: Leading characters a spreadsheet reads as the start of a formula. The
#: question columns hold generator output grounded in an untrusted PDF, so a
#: source page (or an injected instruction the generator obeyed) can reach a
#: reviewer's spreadsheet. A leading apostrophe keeps the visible text and makes
#: the cell literal in Excel, LibreOffice and Sheets.
_FORMULA_PREFIXES = "=+-@\t\r"
#: A cell that is only a number is data, not a formula: leave it unescaped so
#: exported mathematics is not corrupted.
_PLAIN_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


def csv_safe(value: Any) -> str:
    """Render one scorecard cell so a spreadsheet cannot execute it as a formula."""

    text = str(value)
    if not text or text[0] not in _FORMULA_PREFIXES:
        return text
    if _PLAIN_NUMBER.fullmatch(text.strip()):
        return text
    return "'" + text


def scorecard_rows(report: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    for case in report["cases"]:
        for question in case.get("questions", []):
            body = question["question"] if isinstance(question["question"], dict) else {}
            options = [o for o in body.get("options", []) if isinstance(o, dict)]
            key = next(("ABCD"[i] for i, o in enumerate(options[:4]) if o.get("correct")), "")
            hints = list(body.get("hints") or []) + ["", ""]
            row = {
                "row_id": f"{case['case_id']}#{question['index']}",
                "case_id": case["case_id"],
                "question_language": case["question_language"],
                "ui_locale": case["ui_locale"],
                "source_language": case["source_language"],
                "subject": case["subject"],
                "doc_id": case["doc_id"],
                "pages": " ".join(map(str, case["pages"])),
                "question_index": str(question["index"]),
                "prompt": str(body.get("prompt", "")),
                "proposed_key": key,
                "explanation": str(body.get("explanation", "")),
                "hint_1": str(hints[0]),
                "hint_2": str(hints[1]),
                "difficulty": str(body.get("difficulty", "")),
                "evidence": " | ".join(
                    f"p{e.get('page')}: {e.get('quote', '')}"
                    for e in body.get("evidence", [])
                    if isinstance(e, dict)
                ),
                "code_checks": " ".join(f"{k}={v}" for k, v in question["critical"].items()),
                "code_failures": " ".join(question["codes"]),
                "signals": " ".join(question["signals"]),
            }
            for index, letter in enumerate("ABCD"):
                row[f"option_{letter}"] = (
                    str(options[index]["text"]) if index < len(options) else ""
                )
            rows.append({**row, **{column: "" for column in REVIEW_COLUMNS}})
    return rows


def write_scorecard(report: dict[str, Any], path: Path) -> None:
    # utf-8-sig so spreadsheet tools open Persian, Ukrainian and Chinese correctly.
    with Path(path).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=QUESTION_COLUMNS + REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows(
            {column: csv_safe(value) for column, value in row.items()}
            for row in scorecard_rows(report)
        )


def read_scorecards(paths: list[Path]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for path in paths:
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            rows.extend(csv.DictReader(handle))
    return rows


def _review_problems(row: dict[str, str]) -> list[str]:
    problems = []
    if not row.get("reviewer_ref", "").strip():
        problems.append("reviewer_ref missing")
    if row.get("reviewer_qualification", "").strip() not in rubric.REVIEWER_QUALIFICATIONS:
        problems.append("reviewer_qualification invalid")
    for column in REVIEWER_CHECK_COLUMNS.values():
        if row.get(column, "").strip().lower() not in ("yes", "no"):
            problems.append(f"{column} must be yes or no")
    for column in DIMENSION_COLUMNS:
        if row.get(column, "").strip() not in ("1", "2", "3", "4"):
            problems.append(f"{column} must be 1-4")
    if row.get("decision", "").strip().lower() not in DECISIONS:
        problems.append("decision must be accept, revise or reject")
    if (
        any(row.get(c, "").strip() in ("1", "2") for c in DIMENSION_COLUMNS)
        and not row.get("notes", "").strip()
    ):
        problems.append("a score of 1 or 2 needs a reason in notes")
    return problems


def summarize_scorecards(
    report: dict[str, Any], rows: list[dict[str, str]], *, languages: list[str] | None = None
) -> dict[str, Any]:
    thresholds = rubric.THRESHOLDS
    subjects = sorted({case["subject"] for case in report["cases"]})
    reviewed: dict[str, list[dict[str, str]]] = defaultdict(list)
    invalid: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        if not row.get("decision", "").strip():
            continue  # not reviewed yet
        problems = _review_problems(row)
        if problems:
            invalid[row["question_language"]].append(f"{row['row_id']}: {'; '.join(problems)}")
            continue
        reviewed[row["question_language"]].append(row)

    verdicts = {}
    for language in languages or sorted(report["languages"]):
        automated = report["languages"].get(language, {})
        mine = reviewed.get(language, [])
        reasons: list[str] = []
        failed = False
        if automated.get("automated_gate") == "fail":
            failed = True
            reasons.append("automated gate failed (safety failure or too many invalid drafts)")
        no_answers = [
            f"{row['row_id']} {check}"
            for row in mine
            for check, column in REVIEWER_CHECK_COLUMNS.items()
            if row[column].strip().lower() == "no"
        ]
        if len(no_answers) > thresholds.critical_failures_allowed:
            failed = True
            reasons.append(f"critical reviewer failures: {', '.join(no_answers)}")
        if any(row["code_failures"].strip() for row in mine):
            failed = True
            reasons.append("a reviewed question had automated critical failures")
        scores = {column: [int(row[column]) for row in mine] for column in DIMENSION_COLUMNS}
        means = {column: round(mean(values), 2) for column, values in scores.items() if values}
        if mine:
            low = [c for c, m in means.items() if m < thresholds.min_dimension_mean]
            if low:
                failed = True
                reasons.append(f"dimension mean below {thresholds.min_dimension_mean}: {low}")
            ones = sum(1 for row in mine if any(row[c].strip() == "1" for c in DIMENSION_COLUMNS))
            if ones / len(mine) > thresholds.max_share_scored_1:
                failed = True
                reasons.append("too many questions scored 1 in some dimension")
            accepted = sum(1 for row in mine if row["decision"].strip().lower() == "accept")
            if accepted / len(mine) < thresholds.min_accept_share:
                failed = True
                reasons.append(f"accept share below {thresholds.min_accept_share:.0%}")
        per_subject = {s: sum(1 for row in mine if row["subject"] == s) for s in subjects}
        incomplete = (
            len(mine) < thresholds.min_reviewed_per_language
            or any(count < thresholds.min_reviewed_per_subject for count in per_subject.values())
            or bool(invalid.get(language))
        )
        if incomplete and not failed:
            reasons.append(
                f"needs at least {thresholds.min_reviewed_per_language} valid reviews and "
                f"{thresholds.min_reviewed_per_subject} per subject; fix invalid rows"
            )
        verdicts[language] = {
            "verdict": "fail" if failed else "incomplete" if incomplete else "meets_thresholds",
            "reviewed": len(mine),
            "per_subject": per_subject,
            "dimension_means": means,
            "invalid_rows": invalid.get(language, []),
            "reasons": reasons,
        }
    return {
        "rubric_version": rubric.RUBRIC_VERSION,
        "generator": report["generator"],
        "languages": verdicts,
        "note": "meets_thresholds is evidence for an owner decision, not an approval.",
    }
