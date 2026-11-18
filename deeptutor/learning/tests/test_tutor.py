from deeptutor.learning.tutor import (
    PROVIDER_STATUS_UNCONFIGURED,
    VisualSpec,
    build_concept_map,
    build_hierarchy,
    build_process_flow,
    build_table,
    provider_status,
)


def test_provider_status_reporting():
    status = provider_status()
    assert status["provider_dependent_features_blocked"] is True
    assert status["provider_independent_features_available"] is True
    assert status["status"] == PROVIDER_STATUS_UNCONFIGURED
    # No real provider should be configured in development.
    assert status["available"] is False


def test_provider_independent_visual_generation():
    spec = build_concept_map(
        "Test Course", [], [],
    )
    assert spec.visual_type in {"concept_map", "process_flow"}
    assert spec.validate() == []


def test_provider_independent_visual_generation_with_data():
    spec = build_concept_map(
        "Test Course",
        [{"id": "c1", "label": "Concept 1"}, {"id": "c2", "label": "Concept 2"}],
        [{"source": "c1", "target": "c2", "relation": "relates"}],
    )
    # Should handle a small course gracefully.
    assert spec.validate() == []
    assert {n.id for n in spec.nodes} == {"c1", "c2"}


def test_visual_builders_stay_valid():
    assert build_hierarchy("H", "root", {"root": ["a1"], "a1": []}).validate() == []
    assert build_table("T", ["col"], [["v"]]).validate() == []
    assert build_process_flow("P", ["one", "two"]).validate() == []
