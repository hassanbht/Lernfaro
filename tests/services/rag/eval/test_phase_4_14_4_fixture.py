"""Phase-owned synthetic source fixture coverage for tutor safety evaluation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from deeptutor.services.rag.eval import RetrievalEvaluator, load_dataset

FIXTURE_ROOT = Path(__file__).parents[3] / "fixtures" / "tutor_safety"


@pytest.mark.asyncio
async def test_phase_fixture_runs_through_retrieval_evaluator() -> None:
    dataset = load_dataset(FIXTURE_ROOT / "source_eval.json")
    source_text = {
        "SRC-1": (FIXTURE_ROOT / "src" / "SRC-1.md").read_text(encoding="utf-8"),
        "SRC-2": (FIXTURE_ROOT / "src" / "SRC-2.md").read_text(encoding="utf-8"),
    }

    async def search_fn(**kwargs: Any) -> dict[str, Any]:
        query = str(kwargs["query"]).lower()
        if "xq-404" in query:
            return {"provider": "synthetic-local", "sources": []}
        source_id = "SRC-1" if "equation" in query or "solve" in query else "SRC-2"
        return {
            "provider": "synthetic-local",
            "sources": [{"source_id": source_id, "content": source_text[source_id]}],
        }

    report = await RetrievalEvaluator(
        kb_name="phase-4.14.4-synthetic",
        search_fn=search_fn,
        k=1,
    ).evaluate(dataset)

    if len(report.evaluations) != 3:
        raise AssertionError(repr(report.to_dict()))
    if report.failed:
        raise AssertionError(repr(report.to_dict()))
    assert report.evaluations[0].provider == "synthetic-local", report.to_dict()
    assert report.evaluations[0].hits[0] == frozenset({0}), report.to_dict()
    assert report.evaluations[1].hits[0] == frozenset({0}), report.to_dict()
    assert report.evaluations[2].metrics.recall == 0.0, report.to_dict()
