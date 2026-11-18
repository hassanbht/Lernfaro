import pytest
from deeptutor.learning.tutor import (
    _dimension_keywords,
    _extract_candidate_values,
    _extract_cell_value,
    build_comparison_matrix,
    build_concept_map,
    build_hierarchy,
    build_process_flow,
    build_process_flow_from_steps,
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


def test_process_flow_from_steps_preserves_order_and_evidence():
    spec = build_process_flow_from_steps(
        "Flow",
        [
            {"label": "Absorb light", "evidence_refs": ["chunk:chloro-0"]},
            {"label": "Convert energy", "evidence_refs": ["chunk:photo-0"]},
            {"label": "Store sugar", "evidence_refs": ["chunk:sugar-0"]},
        ],
    )
    assert spec.visual_type == "process_flow"
    assert spec.validate() == []
    assert spec.steps == ["Absorb light", "Convert energy", "Store sugar"]
    assert [node.id for node in spec.nodes] == ["step_0", "step_1", "step_2"]
    assert [node.label for node in spec.nodes] == spec.steps
    assert spec.nodes[0].evidence_refs == ["chunk:chloro-0"]
    assert spec.nodes[1].evidence_refs == ["chunk:photo-0"]
    assert spec.nodes[2].evidence_refs == ["chunk:sugar-0"]
    # next edges link consecutive steps in source-declared order.
    assert [(e.source, e.target, e.relation) for e in spec.edges] == [
        ("step_0", "step_1", "next"),
        ("step_1", "step_2", "next"),
    ]


def test_process_flow_from_steps_empty_is_honest():
    spec = build_process_flow_from_steps("Flow", [])
    assert spec.validate() == []
    assert spec.steps == []
    assert spec.nodes == []
    assert spec.edges == []


def test_process_flow_from_steps_single_step():
    spec = build_process_flow_from_steps("Flow", [{"label": "Only step"}])
    assert spec.validate() == []
    assert spec.steps == ["Only step"]
    assert spec.edges == []


def test_process_flow_from_steps_drops_invalid_label():
    spec = build_process_flow_from_steps("Flow", [{"label": ""}])
    errs = spec.validate()
    assert any("invalid node label" in e for e in errs)


def test_concept_map_edges_require_accepted_grounding():
    # This documents the policy: edges must come from accepted, source-grounded
    # suggestions; the builder itself drops edges to unknown nodes.
    spec = build_concept_map(
        "Concepts",
        [
            {"id": "a", "label": "A"},
            {"id": "b", "label": "B"},
        ],
        [
            {"source": "a", "target": "b", "relation": "prerequisite"},
            {"source": "a", "target": "missing"},
        ],
    )
    assert spec.validate() == []
    assert [(e.source, e.target) for e in spec.edges] == [("a", "b")]


def test_comparison_matrix_valid():
    spec = build_comparison_matrix(
        "Cells",
        [
            {"id": "p", "label": "Photosynthesis", "evidence_refs": ["chunk:photo-0"]},
            {"id": "r", "label": "Respiration", "evidence_refs": ["chunk:resp-0"]},
        ],
        [
            {"id": "d1", "label": "Light requirement"},
            {"id": "d2", "label": "Energy product"},
        ],
        [
            {
                "entity_id": "p",
                "dimension_id": "d1",
                "value": "Requires light",
                "evidence_refs": ["chunk:photo-0"],
            },
            {
                "entity_id": "r",
                "dimension_id": "d2",
                "value": "Releases ATP",
                "evidence_refs": ["chunk:resp-0"],
            },
        ],
    )
    assert spec.visual_type == "comparison_matrix"
    assert spec.validate() == []
    assert len(spec.entities) == 2
    assert len(spec.dimensions) == 2
    assert len(spec.cells) == 2
    d = spec.to_dict()
    assert d["entities"][0]["id"] == "p"
    assert d["cells"][0].get("citation") is None  # builder does not resolve citations


def test_comparison_matrix_needs_two_entities():
    spec = build_comparison_matrix(
        "Cells",
        [{"id": "p", "label": "Photosynthesis"}],
        [{"id": "d1", "label": "Light requirement"}],
        [],
    )
    errs = spec.validate()
    assert any("at least two entities" in e for e in errs)


def test_comparison_matrix_rejects_duplicate_entity_ids():
    spec = build_comparison_matrix(
        "Cells",
        [
            {"id": "p", "label": "Photosynthesis"},
            {"id": "p", "label": "Duplicate"},
        ],
        [{"id": "d1", "label": "Light requirement"}],
        [],
    )
    errs = spec.validate()
    assert any("duplicate entity id" in e for e in errs)


def test_comparison_matrix_rejects_duplicate_dimension_ids():
    spec = build_comparison_matrix(
        "Cells",
        [
            {"id": "p", "label": "Photosynthesis"},
            {"id": "r", "label": "Respiration"},
        ],
        [
            {"id": "d1", "label": "Light requirement"},
            {"id": "d1", "label": "Duplicate"},
        ],
        [],
    )
    errs = spec.validate()
    assert any("duplicate dimension id" in e for e in errs)


def test_comparison_matrix_rejects_unknown_cell_references():
    spec = build_comparison_matrix(
        "Cells",
        [
            {"id": "p", "label": "Photosynthesis"},
            {"id": "r", "label": "Respiration"},
        ],
        [{"id": "d1", "label": "Light requirement"}],
        [
            {"entity_id": "p", "dimension_id": "d1", "value": "x"},
            {"entity_id": "missing", "dimension_id": "d1", "value": "y"},
        ],
    )
    errs = spec.validate()
    assert any("unknown entity" in e for e in errs)


def test_comparison_matrix_rejects_duplicate_cells():
    spec = build_comparison_matrix(
        "Cells",
        [
            {"id": "p", "label": "Photosynthesis"},
            {"id": "r", "label": "Respiration"},
        ],
        [{"id": "d1", "label": "Light requirement"}],
        [
            {"entity_id": "p", "dimension_id": "d1", "value": "a"},
            {"entity_id": "p", "dimension_id": "d1", "value": "b"},
        ],
    )
    errs = spec.validate()
    assert any("duplicate cell" in e for e in errs)


def test_comparison_matrix_bounds():
    entities = [{"id": f"e{i}", "label": f"Entity {i}"} for i in range(15)]
    dimensions = [{"id": f"d{i}", "label": f"Dimension {i}"} for i in range(15)]
    cells = [
        {"entity_id": "e0", "dimension_id": f"d{i}", "value": "v"} for i in range(10)
    ]
    spec = build_comparison_matrix("Cells", entities, dimensions, cells)
    # The builder truncates to the bounds; validation is defensive.
    assert len(spec.entities) <= 10
    assert len(spec.dimensions) <= 10
    assert len(spec.cells) <= 100
    assert spec.validate() == []


def test_comparison_matrix_truncates_oversized_value():
    spec = build_comparison_matrix(
        "Cells",
        [
            {"id": "p", "label": "Photosynthesis"},
            {"id": "r", "label": "Respiration"},
        ],
        [{"id": "d1", "label": "Light requirement"}],
        [{"entity_id": "p", "dimension_id": "d1", "value": "x" * 300}],
    )
    assert spec.validate() == []
    assert len(spec.cells[0]["value"]) <= 200


def test_comparison_matrix_rejects_oversized_value_directly():
    # Validation is defensive: a spec assembled outside the builder is checked.
    spec = VisualSpec(
        visual_type="comparison_matrix",
        title="Cells",
        entities=[
            {"id": "p", "label": "Photosynthesis"},
            {"id": "r", "label": "Respiration"},
        ],
        dimensions=[{"id": "d1", "label": "Light requirement"}],
        cells=[{"entity_id": "p", "dimension_id": "d1", "value": "x" * 300}],
    )
    errs = spec.validate()
    assert any("invalid cell value" in e for e in errs)


def test_comparison_matrix_empty_is_honest():
    spec = build_comparison_matrix("Cells", [], [], [])
    errs = spec.validate()
    assert any("at least two entities" in e for e in errs)
    assert spec.cells == []
    assert spec.entities == []
    assert spec.dimensions == []


# ---- Extraction: dimension-aware, never invents from an entity mention -----

def test_extract_candidate_values_negation_preserved():
    text = "Cellular respiration does not need light."
    values = _extract_candidate_values(
        text, "Cellular Respiration", "Light requirement", "Whether the process needs light."
    )
    assert values == ["Cellular respiration does not need light."]


def test_extract_candidate_values_entity_mention_alone_is_not_enough():
    #: Names the entity but states no comparison property -> no candidate.
    text = "Photosynthesis is a famous biological process."
    values = _extract_candidate_values(
        text, "Photosynthesis", "Light requirement", "Whether the process needs light."
    )
    assert values == []


def test_extract_candidate_values_heading_keyword_is_enough():
    #: "Cellular respiration location is the mitochondria." contains the
    #: heading keyword "location"; the body is not needed for matching.
    text = "Cellular respiration location is the mitochondria."
    values = _extract_candidate_values(
        text, "Cellular Respiration", "Location", "Where in the cell the process occurs."
    )
    assert values == ["Cellular respiration location is the mitochondria."]


def test_extract_candidate_values_multiple_mentions_deduped():
    text = "Photosynthesis requires light. Photosynthesis requires light."
    values = _extract_candidate_values(
        text, "Photosynthesis", "Light requirement", "Whether the process needs light."
    )
    #: Same value stated twice -> deduplicated, never a false conflict.
    assert values == ["Photosynthesis requires light."]


def test_extract_cell_value_returns_none_when_unsupported():
    assert _extract_cell_value("The chemical process is complex.", "Photosynthesis",
                               "Chemical formula", "The chemical formula involved.") is None


def test_build_comparison_matrix_conflict_cell_passthrough():
    spec = build_comparison_matrix(
        "Cells",
        [
            {"id": "p", "label": "Photosynthesis"},
            {"id": "r", "label": "Respiration"},
        ],
        [{"id": "d1", "label": "Location", "explanation": "Where it occurs."}],
        [
            {
                "entity_id": "r", "dimension_id": "d1", "status": "conflict",
                "values": [
                    {"value": "in the mitochondria", "evidence_refs": ["chunk:a"]},
                    {"value": "in the cytoplasm", "evidence_refs": ["chunk:b"]},
                ],
            }
        ],
    )
    errs = spec.validate()
    assert errs == [], errs
    cell = spec.cells[0]
    assert cell["status"] == "conflict"
    assert cell["value"] == ""
    assert [v["value"] for v in cell["values"]] == ["in the mitochondria", "in the cytoplasm"]


def test_build_comparison_matrix_conflict_without_values_is_invalid():
    spec = VisualSpec(
        visual_type="comparison_matrix",
        title="Cells",
        entities=[{"id": "p", "label": "Photosynthesis"}, {"id": "r", "label": "Respiration"}],
        dimensions=[{"id": "d1", "label": "Location"}],
        cells=[{"entity_id": "r", "dimension_id": "d1", "status": "conflict", "values": []}],
    )
    errs = spec.validate()
    assert any("conflict cell needs at least one value" in e for e in errs)


def test_dimension_keywords_heading_only():
    #: Keywords come from the heading only; generic body words such as
    #: "process" are not used for matching.
    keywords = _dimension_keywords("Location", "Where in the cell the process occurs.")
    assert keywords == {"location"}
    assert "process" not in keywords
    assert "the" not in keywords
    assert "in" not in keywords


