"""Objective -> concept mapping for the Visual Tutor (Phase 4.40).

The Visual Tutor renders the concepts an objective *owns*. Course Factory
objectives may declare ``concept_ids`` themselves; when they do not, the only
association the model actually states is "these concepts belong to this module".
That is an authoritative answer for the objective only while the module carries a
single objective — with several objectives in one module nothing says which
concept belongs to which, so the mapping must fail closed instead of handing
every objective the whole module.

These tests pin that rule, because getting it wrong silently attaches unrelated
concepts (and their citations) to an objective.
"""

from __future__ import annotations

from deeptutor.api.routers.tutor import (
    _authoritative_concept_ids,
    _objective_concept_ids,
)
from deeptutor.learning.course_factory.models import (
    OutlineConcept,
    OutlineModule,
    OutlineObjective,
)


def module(
    module_id: str,
    concepts: list[tuple[str, str]],
    objectives: list[tuple[str, str, list[str]]],
) -> OutlineModule:
    return OutlineModule(
        id=module_id,
        title=module_id,
        order=0,
        concepts=[OutlineConcept(id=cid, name=name) for cid, name in concepts],
        objectives=[
            OutlineObjective(id=oid, text=text, concept_ids=list(concept_ids))
            for oid, text, concept_ids in objectives
        ],
    )


def test_explicit_concept_ids_win_over_the_module_set():
    """An objective that names its concepts resolves to exactly those."""
    item = module(
        "m1",
        [("c1", "Photosynthesis"), ("c2", "Chlorophyll")],
        [("m1o1", "Explain light capture", ["c2"]), ("m1o2", "Explain the reaction", [])],
    )
    assert _authoritative_concept_ids(item, item.objectives[0]) == ["c2"]


def test_single_objective_module_attributes_its_own_concepts():
    """One objective in the module: the module's concepts are its concepts."""
    item = module(
        "m1",
        [("c1", "Photosynthesis"), ("c2", "Chlorophyll")],
        [("m1o1", "Explain photosynthesis", [])],
    )
    assert _authoritative_concept_ids(item, item.objectives[0]) == ["c1", "c2"]


def test_multiple_objectives_in_one_module_fail_closed():
    """Two objectives, no stated association: neither may claim the module.

    The module's concepts cannot be attributed to one objective rather than the
    other, so the honest answer is no concepts at all — never the full set on
    both (which would show the same nodes for two different objectives).
    """
    item = module(
        "m1",
        [("c1", "Photosynthesis"), ("c2", "Chlorophyll")],
        [("m1o1", "Explain light capture", []), ("m1o2", "Explain the reaction", [])],
    )
    assert _authoritative_concept_ids(item, item.objectives[0]) == []
    assert _authoritative_concept_ids(item, item.objectives[1]) == []


def test_multiple_objectives_still_honour_explicit_concept_ids():
    """Ambiguity only blocks the *fallback*; a declared association is kept."""
    item = module(
        "m1",
        [("c1", "Photosynthesis"), ("c2", "Chlorophyll")],
        [("m1o1", "Explain light capture", ["c1"]), ("m1o2", "Explain the reaction", [])],
    )
    assert _authoritative_concept_ids(item, item.objectives[0]) == ["c1"]
    assert _authoritative_concept_ids(item, item.objectives[1]) == []


def test_missing_module_yields_nothing():
    assert _authoritative_concept_ids(None, None) == []


def test_empty_module_concepts_yield_nothing():
    item = module("m1", [], [("m1o1", "Explain photosynthesis", [])])
    assert _authoritative_concept_ids(item, item.objectives[0]) == []


def test_duplicate_display_names_do_not_cross_modules():
    """Same label, different modules: each objective keeps its own concept id.

    Identity is ``(course, module, concept)``, never the display name, so a
    lookalike label in a neighbouring module must not be picked up.
    """
    first = module("m1", [("c1", "Photosynthesis")], [("m1o1", "One", [])])
    second = module("m2", [("c9", "Photosynthesis")], [("m2o1", "Two", [])])
    assert _authoritative_concept_ids(first, first.objectives[0]) == ["c1"]
    assert _authoritative_concept_ids(second, second.objectives[0]) == ["c9"]


def test_the_same_concept_id_in_two_modules_resolves_per_module():
    """Concept ids are module-scoped, so both modules may legitimately use ``c1``."""
    first = module("m1", [("c1", "Photosynthesis")], [("m1o1", "One", [])])
    second = module("m2", [("c1", "Glucose")], [("m2o1", "Two", [])])
    assert _authoritative_concept_ids(first, first.objectives[0]) == ["c1"]
    assert _authoritative_concept_ids(second, second.objectives[0]) == ["c1"]


def test_practice_resolution_uses_the_same_concept_set_as_the_visual():
    """An element can only start practice if the objective's visual shows it."""
    single = module("m1", [("c1", "A"), ("c2", "B")], [("m1o1", "One", [])])
    ambiguous = module("m1", [("c1", "A")], [("m1o1", "One", []), ("m1o2", "Two", [])])
    for item in (single, ambiguous):
        for objective in item.objectives:
            assert _objective_concept_ids(item, objective) == set(
                _authoritative_concept_ids(item, objective)
            )
    assert _objective_concept_ids(ambiguous, ambiguous.objectives[0]) == set()
