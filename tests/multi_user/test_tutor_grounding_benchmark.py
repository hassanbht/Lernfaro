"""Phase 4.23 — BM25 retrieval benchmark for the Visual Tutor.

Reproducible, honestly scoped: it measures retrieval + comparison-cell
behaviour on the deterministic Phase 4.23 grounding fixture only. The numbers
describe *this* synthetic dataset; they do not claim general performance
across all books.

Run:
    python -m pytest tests/multi_user/test_tutor_grounding_benchmark.py -q
"""

from __future__ import annotations

import json

import pytest

# Reuse the grounding course seeder from the integration test module.
from tests.multi_user.test_tutor_grounding import (  # noqa: E402
    COURSE_GROUND,
    REVISION,
    OBJECTIVE_COMP_ID,
    _seed_course_ground,
)


def _find_module_objective(course, objective_id):
    for module in course.revision(REVISION).outline.modules:
        for obj in module.objectives:
            if obj.id == objective_id:
                return module, obj
    return None, None


def _evidence_for_pair(store, course, sections, module, objective, entity, dimension):
    """Run the real comparison evidence path for one (entity, dimension) pair."""
    from deeptutor.api.routers.tutor import (
        _extract_candidate_values,
        _resolve_evidence,
        retrieve,
    )

    entity_name = None
    for concept in module.concepts:
        if concept.id == entity:
            entity_name = concept.name
    if entity_name is None:
        return {"outcome": "error", "reason": "unknown entity"}

    lesson = course.revision(REVISION).lesson_for_module(module.id)
    block = next((b for b in (lesson.blocks if lesson else []) if b.id == dimension), None)
    if block is None:
        return {"outcome": "error", "reason": "unknown dimension"}
    label = block.heading
    explanation = block.body or ""

    pack = retrieve(store, pins=course.sources, sections=sections, query=label)
    hits = [h for h in pack.hits[:6] if entity_name.lower() in h.text.lower()]
    candidates = []
    refs = []
    for hit in hits:
        for value in _extract_candidate_values(hit.text, entity_name, label, explanation):
            if value not in candidates:
                candidates.append(value)
                refs.append(hit.chunk_id)

    citations = _resolve_evidence(store, course.sources, refs)
    resolved_titles = {c["chunk_id"]: c["document_title"] for c in citations.values()}

    if not candidates:
        return {"outcome": "missing", "retrieved": len(pack.hits)}
    if len(candidates) == 1:
        return {
            "outcome": "supported",
            "value": candidates[0],
            "evidence_refs": refs,
            "citations": {r: resolved_titles.get(r, "") for r in refs},
            "retrieved": len(pack.hits),
        }
    return {
        "outcome": "conflict",
        "values": candidates,
        "evidence_refs": refs,
        "citations": {r: resolved_titles.get(r, "") for r in refs},
        "retrieved": len(pack.hits),
    }


def _full_matrix(store, course, sections, module, objective):
    entities = [c.id for c in module.concepts]
    lesson = course.revision(REVISION).lesson_for_module(module.id)
    dimensions = [b.id for b in (lesson.blocks if lesson else [])]
    results = {}
    for entity in entities:
        for dimension in dimensions:
            results[(entity, dimension)] = _evidence_for_pair(
                store, course, sections, module, objective, entity, dimension
            )
    return results, entities, dimensions


@pytest.fixture
def benchmark(mu_isolated_root, as_user):
    """Runs the full retrieval + extraction path once, inside the user context.

    Returns a dict with the per-pair matrix and retrieval metrics, so no store
    access happens outside the authenticated context.
    """
    from deeptutor.learning.course_factory.retrieval import retrieve, tokenize
    from deeptutor.learning.course_factory.store import CourseStore

    with as_user("bench-learner"):
        _seed_course_ground()
        store = CourseStore()
        course = store.load(COURSE_GROUND)
        module, objective = _find_module_objective(course, OBJECTIVE_COMP_ID)
        sections = [s for s in course.sections if s.review != "excluded"]

        matrix, entities, dimensions = _full_matrix(
            store, course, sections, module, objective
        )

        # Retrieval metrics at the per-dimension query level.
        dimension_queries = {
            "b_light": "Light requirement",
            "b_energy": "Energy product",
            "b_location": "Location",
            "b_formula": "Chemical formula",
        }
        expected_support_chunks = {
            "b_light": {"chunk:g-photo-light", "chunk:g-photo-light-2", "chunk:g-resp-light"},
            "b_energy": {"chunk:g-photo-energy", "chunk:g-resp-energy"},
            "b_location": {"chunk:g-resp-location-mito", "chunk:g-resp-location-cyto"},
            "b_formula": {"chunk:g-photo-formula"},
        }

        total_retrieved = 0
        total_relevant = 0
        coverage_ok = True
        for dimension, query in dimension_queries.items():
            pack = retrieve(store, pins=course.sources, sections=sections, query=query)
            query_tokens = set(tokenize(query))
            for hit in pack.hits:
                total_retrieved += 1
                if query_tokens & set(tokenize(hit.text)):
                    total_relevant += 1
            retrieved_ids = {h.chunk_id for h in pack.hits}
            if not (expected_support_chunks[dimension] & retrieved_ids):
                coverage_ok = False

        precision = total_relevant / total_retrieved if total_retrieved else 0.0

    return {
        "matrix": matrix,
        "entities": entities,
        "dimensions": dimensions,
        "retrieval": {
            "queries": len(dimension_queries),
            "retrieved": total_retrieved,
            "relevant": total_relevant,
            "precision_at_limit": round(precision, 3),
            "coverage_ok": coverage_ok,
        },
    }


def test_benchmark_supported_cells_match_accepted_evidence(benchmark):
    matrix = benchmark["matrix"]
    expected_supported = {
        ("c_photo", "b_light"): "Photosynthesis requires light.",
        ("c_photo", "b_energy"): "Photosynthesis stores energy as glucose.",
        ("c_photo", "b_formula"): "Photosynthesis glucose chemical formula C6H12O6.",
        ("c_resp", "b_light"): "Cellular respiration does not need light.",
        ("c_resp", "b_energy"): "Cellular respiration releases energy as ATP.",
    }
    checked = 0
    for (entity, dimension), expected_value in expected_supported.items():
        result = matrix[(entity, dimension)]
        assert result["outcome"] == "supported", (entity, dimension, result)
        assert result["value"] == expected_value, (entity, dimension, result)
        assert result["evidence_refs"], (entity, dimension)
        checked += 1
    assert checked == len(expected_supported)


def test_benchmark_missing_evidence_stays_missing(benchmark):
    matrix = benchmark["matrix"]
    expected_missing = {
        ("c_photo", "b_location"),
        ("c_comb", "b_light"),
        ("c_comb", "b_energy"),
        ("c_comb", "b_location"),
        ("c_comb", "b_formula"),
    }
    for pair in expected_missing:
        result = matrix[pair]
        assert result["outcome"] == "missing", (pair, result)


def test_benchmark_conflict_detected_with_both_identities(benchmark):
    matrix = benchmark["matrix"]
    result = matrix[("c_resp", "b_location")]
    assert result["outcome"] == "conflict", result
    values = set(result["values"])
    assert values == {
        "Cellular respiration location is the mitochondria.",
        "Cellular respiration location is the cytoplasm.",
    }
    assert len(result["evidence_refs"]) == 2


def test_benchmark_citation_resolution_success(benchmark):
    matrix = benchmark["matrix"]
    resolved = 0
    total = 0
    for result in matrix.values():
        if result["outcome"] in ("supported", "conflict"):
            for ref in result["evidence_refs"]:
                total += 1
                if result["citations"].get(ref):
                    resolved += 1
    assert total > 0
    assert resolved == total, f"{resolved}/{total} citations resolved"


def test_benchmark_retrieval_precision_and_coverage(benchmark):
    m = benchmark["retrieval"]
    print(json.dumps(m, sort_keys=True))
    assert m["coverage_ok"] is True
    assert m["precision_at_limit"] >= 0.8, m
