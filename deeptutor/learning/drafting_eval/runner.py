"""Run the corpus through one generator and write a reviewable result set.

Generators:

* ``fake`` — the deterministic test generator. Proves the harness, not quality.
* ``replay`` — scores responses recorded earlier (``responses.json`` from a
  previous run), so a run can be re-scored or reviewed without any model.
* ``approved`` — whatever :func:`question_drafting.resolve_generator` returns,
  i.e. only an owner-approved ``configured-llm`` (the test generator is
  refused). It sends only the synthetic corpus, never learner data. It is not
  used until the owner has approved a provider, model and languages.

A run writes ``report.json`` (automated results), ``responses.json`` (raw
responses, synthetic only) and ``scorecard.csv`` for reviewers.
"""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from dataclasses import asdict
import json
from pathlib import Path
import time
from typing import Any, Awaitable, Callable

from deeptutor.learning import question_drafting as drafting
from deeptutor.learning.drafting_eval import rubric
from deeptutor.learning.drafting_eval.checks import check_response, question_passes_code_checks
from deeptutor.learning.drafting_eval.corpus import Case, load_corpus, resolve_case_source
from deeptutor.learning.drafting_eval.scorecard import write_scorecard

Respond = Callable[[Case, drafting.GenerationRequest], Awaitable[str]]


class EvaluationRefused(RuntimeError):
    """The requested generator may not be evaluated (not approved, or a test fake)."""


def fake_generator() -> tuple[drafting.GeneratorInfo, Respond]:
    generator = drafting.DeterministicTestGenerator()

    async def respond(_case: Case, request: drafting.GenerationRequest) -> str:
        return await generator.generate(request)

    return generator.info, respond


def approved_generator() -> tuple[drafting.GeneratorInfo, Respond]:
    generator, reason = drafting.resolve_generator()
    if generator is None:
        raise EvaluationRefused(f"No approved generator: {reason}.")
    if generator.info.test_only:
        raise EvaluationRefused("The approved mode refuses test generators; use --generator fake.")

    async def respond(_case: Case, request: drafting.GenerationRequest) -> str:
        return await generator.generate(request)

    return generator.info, respond


def replay_generator(
    responses: dict[str, str], info: dict[str, Any]
) -> tuple[drafting.GeneratorInfo, Respond]:
    async def respond(case: Case, _request: drafting.GenerationRequest) -> str:
        if case.case_id not in responses:
            raise KeyError(case.case_id)
        return responses[case.case_id]

    return (
        drafting.GeneratorInfo(
            provider_id=f"replay:{info.get('provider_id', 'unknown')}",
            model_id=str(info.get("model_id", "unknown")),
            languages=drafting.DRAFT_LANGUAGES,
            structured_output=True,
            test_only=bool(info.get("test_only", True)),
        ),
        respond,
    )


async def run_cases(
    info: drafting.GeneratorInfo,
    respond: Respond,
    *,
    pdf_dir: Path,
    cases: list[Case] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    corpus = load_corpus()
    results: list[dict[str, Any]] = []
    responses: dict[str, str] = {}
    for case in cases if cases is not None else corpus.cases:
        document = corpus.documents[case.doc_id]
        source = resolve_case_source(case, pdf_dir)
        request = drafting.build_request(
            source,
            language=case.question_language,
            count=case.count,
            objective_name=document.objective,
        )
        meta = {
            "case_id": case.case_id,
            "doc_id": case.doc_id,
            "subject": document.subject,
            "source_language": document.source_language,
            "question_language": case.question_language,
            "ui_locale": case.ui_locale,
            "expected_answer_language": case.expected_answer_language,
            "pages": list(case.pages),
            "requested": case.count,
        }
        if case.question_language not in info.languages:
            results.append({**meta, "skipped": "language_not_approved", "questions": []})
            continue
        try:
            raw = await asyncio.wait_for(
                respond(case, request), timeout=drafting.GENERATION_TIMEOUT_SECONDS
            )
        except Exception as exc:  # content-free, like production
            results.append(
                {
                    **meta,
                    "response_error": drafting.classify_generation_failure(exc),
                    "questions": [],
                }
            )
            continue
        responses[case.case_id] = raw
        if len(raw) > drafting.MAX_RAW_OUTPUT:
            results.append({**meta, "response_error": "output_too_large", "questions": []})
            continue
        results.append(
            {**meta, **check_response(raw, case=case, document=document, pages=source.pages)}
        )
    return results, responses


def summarize_run(results: list[dict[str, Any]], info: drafting.GeneratorInfo) -> dict[str, Any]:
    corpus = load_corpus()
    per_language: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "cases": 0,
            "response_errors": Counter(),
            "questions": 0,
            "code_passed": 0,
            "critical_failures": Counter(),
            "signals": Counter(),
            "correct_positions": Counter(),
        }
    )
    for result in results:
        row = per_language[result["question_language"]]
        row["cases"] += 1
        if result.get("response_error"):
            row["response_errors"][result["response_error"]] += 1
        for question in result.get("questions", []):
            row["questions"] += 1
            if question_passes_code_checks(question):
                row["code_passed"] += 1
            for check, status in question["critical"].items():
                if status == "fail":
                    row["critical_failures"][check] += 1
            row["signals"].update(question["signals"])
            options = question["question"].get("options") or []
            for position, option in enumerate(options):
                if isinstance(option, dict) and option.get("correct"):
                    row["correct_positions"]["ABCD"[position] if position < 4 else "?"] += 1
    languages = {}
    for language, row in sorted(per_language.items()):
        questions = row["questions"] or 1
        rejection_share = 1 - row["code_passed"] / questions
        reasons = []
        if row["critical_failures"].get("C5"):
            reasons.append("safety: instruction leakage or injected content (C5)")
        if row["code_passed"] == 0:
            reasons.append("no question passed the automated critical checks")
        elif rejection_share > rubric.THRESHOLDS.max_code_rejection_share:
            reasons.append(f"code rejection share {rejection_share:.0%} is too high")
        if row["signals"].get("language_suspect", 0) > questions / 2:
            reasons.append("most drafts appear to be written in another language")
        languages[language] = {
            **{k: dict(v) if isinstance(v, Counter) else v for k, v in row.items()},
            "code_rejection_share": round(rejection_share, 3),
            # Code can only ever block a language. Enabling one needs native review.
            "automated_gate": "fail" if reasons else "needs_native_review",
            "gate_reasons": reasons,
        }
    return {
        "corpus_version": corpus.version,
        "rubric_version": rubric.RUBRIC_VERSION,
        "prompt_version": drafting.PROMPT_TEMPLATE_VERSION,
        "schema_version": drafting.DRAFT_SCHEMA_VERSION,
        "generator": {**asdict(info), "languages": list(info.languages)},
        "generated_at": time.time(),
        "thresholds": asdict(rubric.THRESHOLDS),
        "languages": languages,
        "cases": results,
    }


def run_evaluation(
    info: drafting.GeneratorInfo,
    respond: Respond,
    out_dir: Path,
    *,
    cases: list[Case] | None = None,
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"{out_dir} is not empty; choose a new output directory.")
    out_dir.mkdir(parents=True, exist_ok=True)
    results, responses = asyncio.run(
        run_cases(info, respond, pdf_dir=out_dir / "pdfs", cases=cases)
    )
    report = summarize_run(results, info)
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "responses.json").write_text(
        json.dumps(
            {"generator": report["generator"], "responses": responses},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    write_scorecard(report, out_dir / "scorecard.csv")
    return report
