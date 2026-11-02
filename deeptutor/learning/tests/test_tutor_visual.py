import pytest
from deeptutor.learning.tutor import (
    build_concept_map,
    build_process_flow,
    build_hierarchy,
    build_table,
    VisualSpec,
    provider_status,
)


def test_provider_status_blocked():
    s = provider_status()
    assert s["available"] is False
    assert s["provider_dependent_features_blocked"] is True


def test_concept_map_valid():
    spec = build_concept_map(
        "Concepts",
        [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
        [{"source": "a", "target": "b", "relation": "prerequisite"}],
    )
    assert spec.visual_type == "concept_map"
    assert spec.validate() == []
    d = spec.to_dict()
    assert len(d["nodes"]) == 2
    assert len(d["edges"]) == 1


def test_concept_map_invalid_edge_dropped():
    spec = build_concept_map(
        "Concepts",
        [{"id": "a", "label": "A"}],
        [{"source": "a", "target": "missing"}],
    )
    assert spec.validate() == []
    assert len(spec.edges) == 0


def test_process_flow():
    spec = build_process_flow("Flow", ["step1", "step2", "step3"])
    assert spec.validate() == []
    assert len(spec.steps) == 3
    assert len(spec.edges) == 2


def test_hierarchy():
    spec = build_hierarchy("H", "root", {"root": ["child1", "child2"]})
    assert spec.validate() == []
    assert len(spec.nodes) >= 3


def test_table():
    spec = build_table("T", ["A", "B"], [["1", "2"], ["3", "4"]])
    assert spec.validate() == []
    assert spec.columns == ["A", "B"]
    assert len(spec.rows) == 2


def test_visual_spec_rejects_bad_type():
    spec = VisualSpec(visual_type="evil", title="x")
    assert "unknown visual_type" in spec.validate()[0]


def test_visual_spec_rejects_unknown_edge():
    spec = VisualSpec(visual_type="concept_map", title="x",
                      nodes=[__import__("deeptutor.learning.tutor", fromlist=["VisualNode"]).VisualNode(id="a", label="A")],
                      edges=[__import__("deeptutor.learning.tutor", fromlist=["VisualEdge"]).VisualEdge(source="a", target="zzz")])
    errs = spec.validate()
    assert any("edge target unknown" in e for e in errs)


def test_max_limits():
    concepts = [{"id": f"c{i}", "label": f"C{i}"} for i in range(100)]
    spec = build_concept_map("Many", concepts, [])
    assert len(spec.nodes) <= 60
