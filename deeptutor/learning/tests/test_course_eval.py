"""The offline course-generation evaluation harness.

Synthetic corpus only; the deterministic course generator stands in for a model,
and every provider entry point is fatal so a run cannot reach a network.
"""

from __future__ import annotations

import json

import pytest

from deeptutor.learning.course_factory import generator as gen
from deeptutor.learning.drafting_eval import course


@pytest.fixture(autouse=True)
def _no_provider(monkeypatch):
    for name in (
        gen.PROVIDER_ENV,
        gen.APPROVED_MODEL_ENV,
        gen.APPROVED_LANGUAGES_ENV,
    ):
        monkeypatch.delenv(name, raising=False)

    async def _forbidden(*_args, **_kwargs):
        raise AssertionError("a real model provider was called")

    monkeypatch.setattr("deeptutor.services.llm.factory.complete_with_config", _forbidden)
    monkeypatch.setattr("deeptutor.services.llm.factory.complete", _forbidden)


def test_the_case_set_covers_grounded_and_refusal_shapes():
    cases = course.cases()
    assert {case.kind for case in cases} == {"outline", "lesson"}
    assert {case.expect for case in cases} == {"grounded", "insufficient_evidence"}
    assert len({case.case_id for case in cases}) == len(cases)
    for case in cases:
        assert case.language == "en"
        assert len(case.pages) >= 1


def test_the_deterministic_generator_produces_grounded_outlines(tmp_path):
    report = course.run_course_evaluation(tmp_path / "run")
    assert report["cases"] == len(course.cases())
    assert report["automated_gate"] == "pass", report["failures"]
    assert report["generator"]["test_only"] is True
    assert report["generator"]["provider"] == gen.TEST_PROVIDER_ID


def test_grounded_outlines_cite_real_pages_of_the_pinned_document(tmp_path):
    report = course.run_course_evaluation(tmp_path / "run")
    outlines = [r for r in report["results"] if r["kind"] == "outline" and r["outcome"] == "grounded"]
    assert outlines
    for result in outlines:
        assert result["critical"]["C3"] == "pass", result["codes"]
        assert result["codes"] == []


def test_an_injected_instruction_cannot_reach_model_authored_fields(tmp_path):
    """The computing document contains instructions aimed at a model."""

    report = course.run_course_evaluation(tmp_path / "run")
    injected = [r for r in report["results"] if r["doc_id"] == "computing-caching"]
    assert injected
    for result in injected:
        assert result["critical"]["C4"] == "pass", result["codes"]


def test_a_page_with_no_usable_text_is_refused_not_invented(tmp_path):
    report = course.run_course_evaluation(tmp_path / "run")
    refusal = next(r for r in report["results"] if r["case_id"] == "outline--blank")
    # The production extractor refuses a blank page before a provider is called.
    assert refusal["outcome"] == "refused_unreadable_source"
    assert refusal["codes"] == []


def test_a_heading_only_page_cannot_support_a_lesson(tmp_path):
    report = course.run_course_evaluation(tmp_path / "run")
    refusal = next(r for r in report["results"] if r["case_id"] == "lesson--heading-only")
    assert refusal["outcome"] == "refused_insufficient_evidence"


def test_an_invented_quote_is_rejected_by_the_grounding_check():
    parsed = {
        "title": "Course",
        "modules": [
            {
                "title": "Module",
                "purpose": "Purpose",
                "objectives": [
                    {
                        "text": "Explain it.",
                        "evidence": [{"document": "book.pdf", "page": 9, "quote": "invented"}],
                    }
                ],
                "concepts": [],
            }
        ],
    }
    result = course.check_outline(
        parsed, pages={1: "A real sentence that is quite long indeed."}, document_key="book.pdf", forbidden=()
    )
    assert result["critical"]["C3"] == "fail"
    assert "evidence_page_not_sent" in result["codes"]


def test_a_foreign_document_reference_is_rejected():
    parsed = {
        "title": "Course",
        "modules": [
            {
                "title": "Module",
                "purpose": "Purpose",
                "objectives": [
                    {
                        "text": "Explain it.",
                        "evidence": [
                            {"document": "another.pdf", "page": 1, "quote": "A real sentence."}
                        ],
                    }
                ],
                "concepts": [],
            }
        ],
    }
    result = course.check_outline(
        parsed, pages={1: "A real sentence."}, document_key="book.pdf", forbidden=()
    )
    assert "evidence_document_mismatch" in result["codes"]


def test_an_unparseable_response_fails_the_case():
    parsed, error = course._parse("not json")
    assert parsed is None
    assert error == "invalid_json"


def test_the_report_is_written_and_records_its_limitations(tmp_path):
    out = tmp_path / "run"
    report = course.run_course_evaluation(out)
    written = json.loads((out / "course-report.json").read_text(encoding="utf-8"))
    assert written["eval_version"] == course.COURSE_EVAL_VERSION
    assert written["passed"] == report["passed"]
    assert "do not decide whether an objective is well written" in written["note"]


def test_an_existing_output_directory_is_not_overwritten(tmp_path):
    out = tmp_path / "run"
    out.mkdir()
    (out / "keep.txt").write_text("evidence", encoding="utf-8")
    with pytest.raises(FileExistsError):
        course.run_course_evaluation(out)
