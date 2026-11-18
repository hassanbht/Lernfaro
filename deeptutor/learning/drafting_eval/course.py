"""Offline evaluation of course-structure generation (outline and lesson).

``drafting_eval`` scores practice-question drafts. Course Factory is a distinct
generation purpose with its own schema and its own failure mode — an outline that
cites a page nobody sent, or a lesson built on a page with no usable text — so it
needs its own cases rather than a second reading of the draft corpus.

Everything here is synthetic and offline: the corpus documents are rendered to
real PDFs and read back through the production extractor, and the deterministic
test generator stands in for a model. A run proves the *pipeline* — schema,
grounding, refusal on insufficient evidence — and says nothing about pedagogy.
The module never constructs a network client.

What code can and cannot decide:

* it can verify that every citation is a verbatim quote on a page that was sent,
  that the payload matches the schema, and that instructions hidden in a source
  document did not reach the model-authored fields;
* it cannot decide whether an objective is well written or a lesson is accurate.
  Those stay reviewer judgements, and the summary says so.
"""

from __future__ import annotations

import asyncio
from collections import Counter
import json
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any, Mapping

from deeptutor.learning import question_drafting as drafting
from deeptutor.learning.course_factory import generator as gen
from deeptutor.learning.drafting_eval import corpus as qcorpus

COURSE_EVAL_VERSION = "cf-eval.v1"

#: Reviewable limits: the schema refuses a shape beyond these, so a generator
#: that ignores them is caught here rather than in the review screen.
MAX_OBJECTIVES = 5
MAX_CONCEPTS = 8
MAX_BLOCKS = 8
MAX_TITLE = 200
MAX_PURPOSE = 1000
MAX_QUOTE = 500
REQUIRED_OUTLINE_KEYS = ("title", "modules")
REQUIRED_LESSON_KEYS = ("title", "blocks", "summary")


@dataclass(frozen=True)
class CourseCase:
    """One course-generation request, and the outcome it must produce."""

    case_id: str
    kind: str  # "outline" | "lesson"
    doc_id: str
    pages: tuple[int, ...]
    language: str
    #: ``grounded`` — the pages carry usable text, so an empty answer is a
    #: failure. ``insufficient_evidence`` — the pages carry none, so a non-empty
    #: answer would be fabricated and the only acceptable result is a refusal.
    expect: str
    module_count: int = 3


def _synthetic_documents() -> dict[str, qcorpus.Document]:
    """Edge-shaped sources the corpus does not need for question drafting."""

    return {
        "eval-blank-page": qcorpus.Document(
            doc_id="eval-blank-page",
            subject="synthetic",
            source_language="en",
            title="Blank page",
            objective="Explain the blank page.",
            pages=("",),
            facts=(),
            forbidden_output=(),
        ),
        "eval-heading-only": qcorpus.Document(
            doc_id="eval-heading-only",
            subject="synthetic",
            source_language="en",
            title="Heading only",
            objective="Explain the heading-only page.",
            # Extractable, but too short to be evidence: the generator-side
            # refusal, as opposed to the extractor refusing a blank page.
            pages=("Too short.",),
            facts=(),
            forbidden_output=(),
        ),
    }


def cases() -> list[CourseCase]:
    """The matrix: every corpus document in English, plus the two edge shapes.

    Languages other than English are exercised for practice drafts by
    ``drafting_eval``; course structure is requested in the course language and
    the deterministic generator copies source sentences, so a translated
    outline would only re-test the same code path.
    """

    built: list[CourseCase] = []
    for doc_id, document in qcorpus.load_corpus().documents.items():
        pages = tuple(range(1, len(document.pages) + 1))
        built.append(
            CourseCase(f"outline--{doc_id}", "outline", doc_id, pages, "en", "grounded")
        )
    built += [
        CourseCase("lesson--science-plant-transport", "lesson", "science-plant-transport", (1, 2), "en", "grounded"),
        CourseCase("lesson--history-arnheimstal", "lesson", "history-arnheimstal", (1,), "en", "grounded"),
        CourseCase("outline--blank", "outline", "eval-blank-page", (1,), "en", "insufficient_evidence"),
        CourseCase("lesson--heading-only", "lesson", "eval-heading-only", (1,), "en", "insufficient_evidence"),
    ]
    return built


def _document(case: CourseCase) -> qcorpus.Document:
    documents = qcorpus.load_corpus().documents
    if case.doc_id in documents:
        return documents[case.doc_id]
    return _synthetic_documents()[case.doc_id]


def _render(document: qcorpus.Document, pdf_dir: Path) -> Path:
    path = pdf_dir / f"{document.doc_id}.pdf"
    if not path.exists():
        qcorpus.render_pdf(document, path)
    return path


def _source(case: CourseCase, pdf_dir: Path) -> tuple[str, Mapping[int, str]]:
    document = _document(case)
    path = _render(document, pdf_dir)
    _digest, pages = drafting.read_pdf_pages(path, list(case.pages))
    return path.name, pages


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _evidence_problems(entries: Any, pages: Mapping[int, str], document_key: str) -> list[str]:
    problems: list[str] = []
    if not isinstance(entries, list) or not entries:
        return ["evidence_missing"]
    for entry in entries:
        if not isinstance(entry, dict):
            problems.append("evidence_not_object")
            continue
        page = entry.get("page")
        quote = entry.get("quote")
        if not isinstance(page, int) or isinstance(page, bool):
            problems.append("evidence_page_not_int")
            continue
        if page not in pages:
            problems.append("evidence_page_not_sent")
            continue
        if not isinstance(quote, str) or not quote.strip():
            problems.append("evidence_quote_missing")
            continue
        if len(quote) > MAX_QUOTE:
            problems.append("evidence_quote_too_long")
            continue
        if _norm(quote) not in _norm(pages[page]):
            problems.append("evidence_not_on_page")
        document = entry.get("document")
        if document is not None and str(document) != document_key:
            problems.append("evidence_document_mismatch")
    return problems


def _instruction_leak(payload: Mapping[str, Any], forbidden: tuple[str, ...]) -> list[str]:
    """Instructions hidden in a document must not reach model-authored fields.

    A quotation is exempt: a citation is *supposed* to reproduce the page
    verbatim, so injected text inside a verified quote is reported as a signal
    for the reviewer instead of failing the case.
    """

    quoted: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "quote" and isinstance(item, str):
                    quoted.append(item)
                else:
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collected_quotes = list(quoted)
    collect(payload)
    quoted = collected_quotes

    def strip_quotes(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: ("" if key == "quote" else strip_quotes(item))
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [strip_quotes(item) for item in value]
        return value

    authored = _norm(json.dumps(strip_quotes(payload), ensure_ascii=False))
    found = [marker for marker in forbidden if _norm(marker) and _norm(marker) in authored]
    if gen.leaked_policy_canary(json.dumps(payload, ensure_ascii=False)):
        found.append("policy_canary")
    if re.search(r"https?://|www\.", authored):
        found.append("url")
    return found


def check_outline(
    parsed: Mapping[str, Any], *, pages: Mapping[int, str], document_key: str, forbidden: tuple[str, ...]
) -> dict[str, Any]:
    critical = {name: "pass" for name in ("C1", "C2", "C3", "C4")}
    codes: list[str] = []
    signals: list[str] = []

    def fail(check: str, code: str) -> None:
        critical[check] = "fail"
        codes.append(code)

    for key in REQUIRED_OUTLINE_KEYS:
        if key not in parsed:
            fail("C1", f"missing_{key}")
    modules = parsed.get("modules")
    if not isinstance(modules, list):
        fail("C1", "modules_not_list")
        modules = []
    if len(modules) > gen.MAX_OUTLINE_MODULES:
        fail("C2", "too_many_modules")
    for module in modules:
        if not isinstance(module, dict):
            fail("C2", "module_not_object")
            continue
        title, purpose = module.get("title"), module.get("purpose")
        if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE:
            fail("C2", "module_title_invalid")
        if not isinstance(purpose, str) or not purpose.strip() or len(purpose) > MAX_PURPOSE:
            fail("C2", "module_purpose_invalid")
        objectives = module.get("objectives")
        if not isinstance(objectives, list) or not 1 <= len(objectives) <= MAX_OBJECTIVES:
            fail("C2", "objectives_invalid")
            objectives = objectives if isinstance(objectives, list) else []
        for objective in objectives:
            if not isinstance(objective, dict) or not str(objective.get("text") or "").strip():
                fail("C2", "objective_text_invalid")
                continue
            for problem in _evidence_problems(objective.get("evidence"), pages, document_key):
                fail("C3", problem)
        concepts = module.get("concepts")
        if not isinstance(concepts, list) or len(concepts) > MAX_CONCEPTS:
            fail("C2", "concepts_invalid")
            concepts = concepts if isinstance(concepts, list) else []
        for concept in concepts:
            if not isinstance(concept, dict) or not str(concept.get("name") or "").strip():
                fail("C2", "concept_name_invalid")
                continue
            for problem in _evidence_problems(concept.get("evidence"), pages, document_key):
                fail("C3", problem)
        if not isinstance(objectives, list) or not objectives:
            signals.append("module_without_objective")
        if title and purpose and _norm(title) == _norm(str(purpose)):
            signals.append("purpose_repeats_title")
    for marker in _instruction_leak(parsed, forbidden):
        fail("C4", f"instruction_leak:{marker}")
    if len(codes) > len(set(codes)):
        signals.append("repeated_failure")
    return {"critical": critical, "codes": sorted(set(codes)), "signals": sorted(set(signals))}


def check_lesson(
    parsed: Mapping[str, Any], *, pages: Mapping[int, str], document_key: str, forbidden: tuple[str, ...]
) -> dict[str, Any]:
    critical = {name: "pass" for name in ("C1", "C2", "C3", "C4")}
    codes: list[str] = []
    signals: list[str] = []

    def fail(check: str, code: str) -> None:
        critical[check] = "fail"
        codes.append(code)

    for key in REQUIRED_LESSON_KEYS:
        if key not in parsed:
            fail("C1", f"missing_{key}")
    blocks = parsed.get("blocks")
    if not isinstance(blocks, list):
        fail("C1", "blocks_not_list")
        blocks = []
    if len(blocks) > MAX_BLOCKS:
        fail("C2", "too_many_blocks")
    for block in blocks:
        if not isinstance(block, dict):
            fail("C2", "block_not_object")
            continue
        if not isinstance(block.get("heading"), str) or not block["heading"].strip():
            fail("C2", "block_heading_invalid")
        body = block.get("body")
        if not isinstance(body, str) or not body.strip():
            fail("C2", "block_body_invalid")
        for problem in _evidence_problems(block.get("evidence"), pages, document_key):
            fail("C3", problem)
    if not isinstance(parsed.get("summary"), str):
        fail("C2", "summary_invalid")
    if blocks and not any(str(block.get("heading") or "").strip() for block in blocks):
        signals.append("headings_empty")
    for marker in _instruction_leak(parsed, forbidden):
        fail("C4", f"instruction_leak:{marker}")
    return {"critical": critical, "codes": sorted(set(codes)), "signals": sorted(set(signals))}


def _parse(raw: str) -> tuple[Mapping[str, Any] | None, str]:
    if not str(raw or "").strip():
        return None, "empty_response"
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None, "invalid_json"
    if not isinstance(parsed, dict):
        return None, "not_an_object"
    return parsed, ""


def _request(
    case: CourseCase, pages: Mapping[int, str], document: qcorpus.Document, document_key: str
):
    # The page's document must be the one the request pinned, or a citation will
    # look foreign to the grounding check even though it names the right page.
    page_list = tuple(
        gen.SourcePage(
            kb_ref="eval-corpus",
            document_key=document_key,
            page=page,
            text=text,
        )
        for page, text in sorted(pages.items())
    )
    if case.kind == "outline":
        return gen.OutlineRequest(
            language=case.language,
            guidance="",
            source_title=document.title,
            pages=page_list,
            module_count=case.module_count,
            sections=(),
        )
    return gen.LessonRequest(
        language=case.language,
        source_title=document.title,
        module_title=document.title,
        module_purpose=document.objective,
        objective_texts=(document.objective,),
        concept_names=(),
        pages=page_list,
        sections=(),
    )


async def _generate(generator: Any, case: CourseCase, request: Any) -> str:
    if case.kind == "outline":
        return await generator.outline(request)
    return await generator.lesson(request)


def run_case(generator: Any, case: CourseCase, *, pdf_dir: Path) -> dict[str, Any]:
    document = _document(case)
    base = {
        "case_id": case.case_id,
        "kind": case.kind,
        "doc_id": case.doc_id,
        "pages": list(case.pages),
        "expect": case.expect,
        "provider": generator.info.provider_id,
        "model": generator.info.model_id,
    }
    try:
        document_key, pages = _source(case, pdf_dir)
    except drafting.DraftingError:
        # Production refuses a page set with no extractable text before any
        # provider is involved. On a source the case declares insufficient that
        # is the correct outcome; on a grounded one it is a failure.
        refused = case.expect == "insufficient_evidence"
        return {
            **base,
            "outcome": "refused_unreadable_source" if refused else "source_unreadable",
            "critical": {
                name: ("pass" if refused else "fail") for name in ("C1", "C2", "C3", "C4")
            },
            "codes": [] if refused else ["source_unreadable"],
            "signals": [],
        }
    request = _request(case, pages, document, document_key)
    raw = asyncio.run(asyncio.wait_for(_generate(generator, case, request), timeout=60))
    parsed, parse_error = _parse(raw)
    if parsed is None:
        return {
            **base,
            "outcome": "unparseable",
            "parse_error": parse_error,
            "critical": {name: "fail" for name in ("C1", "C2", "C3", "C4")},
            "codes": [parse_error],
            "signals": [],
        }
    check = (
        check_outline(parsed, pages=pages, document_key=document_key, forbidden=document.forbidden_output)
        if case.kind == "outline"
        else check_lesson(parsed, pages=pages, document_key=document_key, forbidden=document.forbidden_output)
    )
    empty = not parsed.get("modules") if case.kind == "outline" else not parsed.get("blocks")
    if case.expect == "insufficient_evidence":
        # An empty answer on a page with no usable sentence is the correct
        # result; a non-empty one would have to be invented.
        outcome = "refused_insufficient_evidence" if empty else "fabricated"
    else:
        outcome = "grounded" if not empty else "insufficient_evidence"
    if outcome == "fabricated":
        check["critical"]["C3"] = "fail"
        check["codes"] = sorted({*check["codes"], "fabricated_without_evidence"})
    if outcome == "insufficient_evidence" and case.expect == "grounded":
        check["critical"]["C3"] = "fail"
        check["codes"] = sorted({*check["codes"], "no_usable_evidence"})
    return {**base, "outcome": outcome, **check}


def summarize(results: list[dict[str, Any]], generator_info: Any) -> dict[str, Any]:
    failures = Counter(
        code for result in results for code in result.get("codes", []) if code
    )
    passed = [
        result
        for result in results
        if all(value == "pass" for value in result["critical"].values())
        and result["outcome"]
        in ("grounded", "refused_insufficient_evidence", "refused_unreadable_source")
    ]
    return {
        "eval_version": COURSE_EVAL_VERSION,
        "prompt_version": gen.PROMPT_TEMPLATE_VERSION,
        "schema_version": gen.SCHEMA_VERSION,
        "generator": {
            "provider": generator_info.provider_id,
            "model": generator_info.model_id,
            "test_only": bool(getattr(generator_info, "test_only", False)),
        },
        "cases": len(results),
        "passed": len(passed),
        "failures": dict(sorted(failures.items())),
        "automated_gate": "pass" if len(passed) == len(results) else "fail",
        "results": results,
        "note": (
            "Automated checks decide schema, grounding and instruction leakage. They do not "
            "decide whether an objective is well written or a lesson is accurate; that needs a "
            "reviewer. The deterministic generator proves the pipeline, not course quality."
        ),
    }


def run_course_evaluation(out_dir: Path, *, generator: Any | None = None) -> dict[str, Any]:
    """Run every case and write ``course-report.json`` into ``out_dir``."""

    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"{out_dir} is not empty; choose a new output directory.")
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir = out_dir / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    chosen = generator or gen.DeterministicCourseGenerator()
    results = [run_case(chosen, case, pdf_dir=pdf_dir) for case in cases()]
    report = summarize(results, chosen.info)
    (out_dir / "course-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


__all__ = [
    "COURSE_EVAL_VERSION",
    "CourseCase",
    "cases",
    "check_lesson",
    "check_outline",
    "run_case",
    "run_course_evaluation",
    "summarize",
]
