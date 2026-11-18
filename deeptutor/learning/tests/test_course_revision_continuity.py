"""Course-revision continuity: learner progress survives a new publication.

Two layers, both real:

* The pure mapping (``continuity.map_revisions`` / ``project_progress``) over
  constructed revisions — this is where the six prompt scenarios live:
  unchanged, compatible, materially changed, removed, new, and ambiguous
  (which must refuse every automatic transfer, including text-similarity
  matches).
* The publication flow over the real store, real service, real citation
  validator and a real synthetic PDF — proving the mapping is computed at
  publish time, stored with the new revision, and never rewrites the
  revision it superseded.

No progress store is built here: nothing in this product keys learner
progress to a course today, so the mapping plus the projection helper is the
smallest contract the actual data model justifies.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deeptutor.learning.course_factory import continuity, generator as gen, service
from deeptutor.learning.course_factory.models import (
    CourseOutline,
    CourseRevision,
    OutlineConcept,
    OutlineModule,
    OutlineObjective,
    PrerequisiteSuggestion,
)
from deeptutor.learning.course_factory.store import CourseStore
from deeptutor.learning.tests.test_course_factory import (
    PAGE_ONE,
    PAGE_THREE,
    PAGE_TWO,
    _approve_all,
    _to_lessons,
    _write_pdf,
)

# ---------------------------------------------------------------------------
# Pure mapping: constructed revisions, no store
# ---------------------------------------------------------------------------


def _objective(
    objective_id: str,
    text: str,
    *,
    concepts: tuple[str, ...] = ("c1",),
    evidence: tuple[str, ...] = ("e1",),
) -> OutlineObjective:
    return OutlineObjective(
        id=objective_id,
        text=text,
        concept_ids=list(concepts),
        evidence_ids=list(evidence),
    )


def _module(
    module_id: str,
    objectives: list[OutlineObjective],
    *,
    order: int = 0,
    concepts: list[OutlineConcept] | None = None,
) -> OutlineModule:
    return OutlineModule(
        id=module_id,
        title=f"Module {module_id}",
        order=order,
        objectives=objectives,
        concepts=concepts
        or [OutlineConcept(id="c1", name="Concept one", evidence_ids=["e1"])],
    )


def _revision(
    number: int,
    modules: list[OutlineModule],
    *,
    prerequisites: list[PrerequisiteSuggestion] | None = None,
) -> CourseRevision:
    return CourseRevision(
        number=number,
        state="published",
        outline=CourseOutline(
            title="Course",
            modules=modules,
            prerequisites=prerequisites or [],
        ),
    )


def _pair(prev_modules, curr_modules, *, prerequisites=None):
    return (
        _revision(1, prev_modules),
        _revision(2, curr_modules, prerequisites=prerequisites),
    )


def test_identical_revisions_map_every_objective_unchanged_and_transferable():
    modules = lambda: [  # noqa: E731 - a fresh but equal outline each side
        _module(
            "m1",
            [
                _objective("m1o1", "Define a pure function"),
                _objective("m1o2", "Call a function with arguments"),
            ],
        )
    ]
    previous, current = _pair(modules(), modules())

    mapping = continuity.map_revisions(previous, current)

    assert mapping.policy_version == continuity.CONTINUITY_POLICY_VERSION
    assert (mapping.from_revision, mapping.to_revision) == (1, 2)
    assert {entry.objective_id: entry.kind for entry in mapping.objectives} == {
        "m1o1": "unchanged",
        "m1o2": "unchanged",
    }
    assert mapping.transferable_ids() == ["m1o1", "m1o2"]
    assert all(entry.transfer for entry in mapping.objectives)


def test_progress_carries_forward_for_every_transferable_objective():
    previous, current = _pair(
        [_module("m1", [_objective("m1o1", "Define a pure function")])],
        [_module("m1", [_objective("m1o1", "Define a pure function")])],
    )
    mapping = continuity.map_revisions(previous, current)

    projection = continuity.project_progress(
        mapping, {"m1o1": "mastered", "ghost": "learning"}
    )

    assert projection["objectives"]["m1o1"] == {
        "state": "mastered",
        "origin": "carried",
        "previous_state": "mastered",
        "kind": "unchanged",
    }
    # The snapshot is read, never rewritten: an unknown id is not imported
    # into the new revision.
    assert "ghost" not in projection["objectives"]
    assert projection["removed_history"] == {}


def test_regrounded_objective_is_compatible_and_still_carries():
    previous, current = _pair(
        [_module("m1", [_objective("m1o1", "Explain glycolysis", evidence=("e1",))])],
        [_module("m1", [_objective("m1o1", "Explain glycolysis", evidence=("e2",))])],
    )

    mapping = continuity.map_revisions(previous, current)
    entry = mapping.kind_of("m1o1")

    assert entry == "compatible"
    carried = continuity.project_progress(mapping, {"m1o1": "proficient"})
    assert carried["objectives"]["m1o1"]["origin"] == "carried"
    assert continuity.NOTE_GROUNDING_CHANGED in mapping.objectives[0].notes


def test_changed_dependencies_are_flagged_without_breaking_carry_over():
    concepts = [
        OutlineConcept(id="c1", name="Alpha", evidence_ids=["e1"]),
        OutlineConcept(id="c2", name="Beta", evidence_ids=["e1"]),
    ]
    objectives = [_objective("m1o1", "Apply alpha before beta", concepts=("c1", "c2"))]
    previous, current = _pair(
        [_module("m1", objectives, concepts=concepts)],
        [_module("m1", objectives, concepts=concepts)],
        prerequisites=[
            PrerequisiteSuggestion(
                id="p1",
                prerequisite_concept_id="c1",
                dependent_concept_id="c2",
                status="accepted",
            )
        ],
    )

    mapping = continuity.map_revisions(previous, current)

    assert mapping.kind_of("m1o1") == "compatible"
    assert mapping.objectives[0].transfer is True
    assert continuity.NOTE_DEPENDENCIES_CHANGED in mapping.objectives[0].notes


def test_materially_changed_statement_refuses_carry_over_and_keeps_the_old_state():
    previous, current = _pair(
        [_module("m1", [_objective("m1o1", "Explain the Krebs cycle")])],
        [_module("m1", [_objective("m1o1", "Derive the Nernst equation")])],
    )

    mapping = continuity.map_revisions(previous, current)
    entry = mapping.objectives[0]

    assert entry.kind == "materially_changed"
    assert entry.transfer is False
    assert mapping.transferable_ids() == []
    assert continuity.NOTE_STATEMENT_CHANGED in entry.notes

    projection = continuity.project_progress(mapping, {"m1o1": "mastered"})
    shown = projection["objectives"]["m1o1"]
    # Not certified as mastered, but the previous state is not destroyed either.
    assert shown["origin"] == "reset"
    assert shown["state"] == "not_started"
    assert shown["previous_state"] == "mastered"
    assert projection["removed_history"] == {}


def test_concept_change_refuses_carry_over_even_with_identical_wording():
    previous, current = _pair(
        [_module("m1", [_objective("m1o1", "Explain the result", concepts=("c1",))])],
        [_module(
            "m1",
            [_objective("m1o1", "Explain the result", concepts=("c9",))],
            concepts=[OutlineConcept(id="c9", name="Other", evidence_ids=["e1"])],
        )],
    )

    mapping = continuity.map_revisions(previous, current)

    assert mapping.kind_of("m1o1") == "materially_changed"
    assert mapping.objectives[0].transfer is False
    assert continuity.NOTE_CONCEPT_CHANGED in mapping.objectives[0].notes


def test_removed_objective_keeps_history_out_of_the_new_projection():
    previous, current = _pair(
        [
            _module(
                "m1",
                [
                    _objective("m1o1", "Explain topic one"),
                    _objective("m1o2", "Explain topic two"),
                ],
            )
        ],
        [_module("m1", [_objective("m1o1", "Explain topic one")])],
    )

    mapping = continuity.map_revisions(previous, current)
    assert mapping.kind_of("m1o2") == "removed"
    assert "m1o2" not in mapping.transferable_ids()

    projection = continuity.project_progress(
        mapping, {"m1o1": "mastered", "m1o2": "developing"}
    )
    # The removed objective's state is preserved as history — it is simply no
    # longer part of what the learner is currently measured on.
    assert projection["removed_history"] == {"m1o2": "developing"}
    assert "m1o2" not in projection["objectives"]


def test_new_objective_starts_not_started():
    previous, current = _pair(
        [_module("m1", [_objective("m1o1", "Explain topic one")])],
        [
            _module(
                "m1",
                [
                    _objective("m1o1", "Explain topic one"),
                    _objective("m1o2", "Explain a brand new topic"),
                ],
            )
        ],
    )

    mapping = continuity.map_revisions(previous, current)
    assert mapping.kind_of("m1o2") == "new"

    projection = continuity.project_progress(mapping, {"m1o1": "mastered"})
    shown = projection["objectives"]["m1o2"]
    assert shown == {
        "state": "not_started",
        "origin": "not_started",
        "previous_state": None,
        "kind": "new",
    }


def test_statement_moved_to_another_id_requires_review_and_never_transfers():
    # The old statement reappears under a different id while its old slot is
    # rewritten: text identity across ids is exactly the match that must not
    # transfer on its own.
    previous, current = _pair(
        [
            _module("m1", [_objective("m1o1", "Graph a linear equation")], order=0),
            _module("m2", [_objective("m2o1", "Factor a quadratic")], order=1),
        ],
        [
            _module("m1", [_objective("m1o1", "Interpret a scatter plot")], order=0),
            _module("m2", [_objective("m2o1", "Graph a linear equation")], order=1),
        ],
    )

    mapping = continuity.map_revisions(previous, current)

    assert mapping.kind_of("m1o1") == "review_required"
    assert mapping.kind_of("m2o1") == "review_required"
    assert mapping.transferable_ids() == []
    for entry in mapping.objectives:
        assert entry.transfer is False
        assert continuity.NOTE_REIDENTIFICATION in entry.notes

    projection = continuity.project_progress(mapping, {"m1o1": "mastered"})
    for objective_id in ("m1o1", "m2o1"):
        shown = projection["objectives"][objective_id]
        assert shown["origin"] == "review"
        # An ambiguous objective inherits no state at all — a human decides.
        assert shown["state"] is None
    # Nothing was silently carried anywhere.
    assert projection["carried"] == {}


def test_near_identical_wording_is_never_matched_by_similarity():
    previous, current = _pair(
        [
            _module(
                "m1",
                [
                    _objective("m1o1", "Photosynthesis converts light into chemical energy"),
                    _objective("m1o2", "Graph the line y = mx + b"),
                ],
            )
        ],
        [
            _module(
                "m1",
                [
                    # Reworded at the same id: not the same statement.
                    _objective(
                        "m1o1",
                        "Photosynthesis converts light into chemical energy.",
                    ),
                    # A look-alike under the new id is still not the old unit.
                    _objective("m1o2", "Graph the line y = mx + b please"),
                ],
            )
        ],
    )

    mapping = continuity.map_revisions(previous, current)

    assert mapping.kind_of("m1o1") == "materially_changed"
    assert mapping.kind_of("m1o2") == "materially_changed"
    assert mapping.transferable_ids() == []
    projection = continuity.project_progress(mapping, {"m1o1": "mastered", "m1o2": "mastered"})
    assert projection["carried"] == {}


def test_project_progress_is_pure_and_repeatable():
    previous, current = _pair(
        [_module("m1", [_objective("m1o1", "Explain topic one")])],
        [
            _module(
                "m1",
                [
                    _objective("m1o1", "Explain topic one"),
                    _objective("m1o2", "Explain topic two"),
                ],
            )
        ],
    )
    mapping = continuity.map_revisions(previous, current)
    snapshot = {"m1o1": "mastered"}

    first = continuity.project_progress(mapping, snapshot)
    second = continuity.project_progress(mapping, snapshot)

    assert first == second
    assert snapshot == {"m1o1": "mastered"}
    # Recomputing the mapping over the same pair yields the same verdicts
    # (only the mapping's own creation stamp differs).
    recomputed = continuity.map_revisions(previous, current)
    assert recomputed.objectives == mapping.objectives
    assert recomputed.policy_version == mapping.policy_version
    assert (recomputed.from_revision, recomputed.to_revision) == (
        mapping.from_revision,
        mapping.to_revision,
    )


# ---------------------------------------------------------------------------
# Publication flow: real store, real service, real citations
# ---------------------------------------------------------------------------


@pytest.fixture
def pdf(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "notes.pdf"
    _write_pdf(path, [PAGE_ONE, PAGE_TWO, PAGE_THREE])

    def resolve(kb_ref: str, document_key: str):
        if kb_ref == "kb1" and document_key == "notes.pdf" and path.exists():
            return path
        return None

    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path", resolve
    )
    monkeypatch.delenv("DEEPTUTOR_COURSE_FACTORY_PROVIDER", raising=False)
    return path


@pytest.fixture
def store(tmp_path) -> CourseStore:
    return CourseStore(root=tmp_path / "course_factory")


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.TEST_PROVIDER_ID)


@pytest.fixture
def outlined(pdf, store, fake):
    course = service.create_course(store, kb_ref="kb1", document_key="notes.pdf")
    return service.generate_outline(store, course.id, request_id="req-outline")[0]


def _approve_active(store: CourseStore, course_id: str):
    """Approve every lesson still in the outline; superseded ones are kept but
    never part of the course and can no longer be approved."""

    course = store.load(course_id)
    for lesson in course.current().lessons:
        if lesson.state in ("needs_review", "draft"):
            course = service.approve_lesson(store, course_id, lesson_id=lesson.id)
    return course


def _publish_first(store: CourseStore, course_id: str):
    _approve_active(store, _to_lessons(store, course_id).id)
    return service.publish(store, course_id)


def _publish_second(store: CourseStore, course_id: str):
    service.revise(store, course_id)
    _approve_active(store, course_id)
    return service.publish(store, course_id)


def _edited_payload(course, *, retitle_objective_id: str, retitle: str, drop_module_id: str):
    revision = course.current()
    modules = []
    kept_concepts: set[str] = set()
    for module in revision.outline.modules:
        if module.id == drop_module_id:
            continue
        kept_concepts.update(concept.id for concept in module.concepts)
        objectives = []
        for objective in module.objectives:
            text = retitle if objective.id == retitle_objective_id else objective.text
            objectives.append(
                {
                    "id": objective.id,
                    "text": text,
                    "concept_ids": objective.concept_ids,
                    "evidence_ids": objective.evidence_ids,
                }
            )
        modules.append(
            {
                "id": module.id,
                "title": module.title,
                "objectives": objectives,
                "concepts": [
                    {"id": c.id, "name": c.name, "evidence_ids": c.evidence_ids}
                    for c in module.concepts
                ],
                "evidence_ids": module.evidence_ids,
                "section_ids": module.section_ids,
            }
        )
    known = kept_concepts
    return {
        "title": revision.outline.title,
        "modules": modules,
        # Edges touching a dropped module's concepts would name an unknown
        # concept; the surviving graph is what the new revision declares.
        "prerequisites": [
            edge.model_dump(mode="json")
            for edge in revision.outline.prerequisites
            if edge.prerequisite_concept_id in known and edge.dependent_concept_id in known
        ],
    }


def test_first_publication_stores_no_mapping(outlined, store, fake):
    published = _publish_first(store, outlined.id)

    assert published.state == "published"
    assert published.current().continuity is None


def test_republishing_an_unchanged_revision_maps_every_objective_unchanged(
    outlined, store, fake
):
    first = _publish_first(store, outlined.id)
    first_outline = first.published().outline.model_dump()

    second = _publish_second(store, outlined.id)
    mapping = second.current().continuity

    assert mapping is not None
    assert (mapping.from_revision, mapping.to_revision) == (1, 2)
    assert mapping.objectives, "an unchanged republication still maps its objectives"
    assert all(entry.kind == "unchanged" for entry in mapping.objectives)
    assert all(entry.transfer for entry in mapping.objectives)
    # Progress keyed to revision one reads straight across.
    snapshot = {entry.objective_id: "mastered" for entry in mapping.objectives}
    projection = continuity.project_progress(mapping, snapshot)
    assert all(
        item["origin"] == "carried" for item in projection["objectives"].values()
    )
    # The revision one outline this was compared against is byte-identical to
    # what was published the first time.
    reloaded = store.load(outlined.id)
    assert reloaded.revisions[0].outline.model_dump() == first_outline


def test_publishing_an_edited_outline_records_the_verdicts(outlined, store, fake):
    first = _publish_first(store, outlined.id)
    original = first.published().outline
    target = original.modules[0].objectives[0]
    dropped_module = original.modules[1]

    service.revise(store, outlined.id)
    service.update_outline(
        store,
        outlined.id,
        payload=_edited_payload(
            store.load(outlined.id),
            retitle_objective_id=target.id,
            retitle="Rewritten by the owner for the second edition.",
            drop_module_id=dropped_module.id,
        ),
    )
    _approve_active(store, outlined.id)
    second = service.publish(store, outlined.id)
    mapping = second.current().continuity

    assert mapping is not None
    assert mapping.kind_of(target.id) == "materially_changed"
    dropped_ids = {objective.id for objective in dropped_module.objectives}
    for objective_id in dropped_ids:
        assert mapping.kind_of(objective_id) == "removed"
    unchanged_ids = {
        objective.id
        for module in (original.modules[0], original.modules[2])
        for objective in module.objectives
        if objective.id != target.id
    }
    for objective_id in unchanged_ids:
        assert mapping.kind_of(objective_id) == "unchanged"
    assert set(mapping.transferable_ids()) == unchanged_ids

    # A learner's snapshot against revision one reads honestly against two:
    # the retitled objective is reset with its history kept, the dropped
    # module's objectives survive only as history.
    snapshot = {
        objective.id: "mastered"
        for module in original.modules
        for objective in module.objectives
    }
    projection = continuity.project_progress(mapping, snapshot)
    assert projection["objectives"][target.id]["origin"] == "reset"
    assert projection["objectives"][target.id]["previous_state"] == "mastered"
    assert set(projection["removed_history"]) == dropped_ids
    assert dropped_ids.isdisjoint(projection["objectives"])


def test_the_superseded_revision_keeps_its_own_history_untouched(
    outlined, store, fake
):
    first = _publish_first(store, outlined.id)
    before = first.published().model_dump()

    _publish_second(store, outlined.id)
    reloaded = store.load(outlined.id)

    superseded = reloaded.revisions[0]
    assert superseded.number == 1
    assert superseded.state == "superseded"
    assert superseded.superseded_by == 2
    # The mapping belongs to the revision that was published second; the
    # superseded revision never gains one, and its payload is unchanged apart
    # from the two lifecycle marks publication is allowed to set.
    assert superseded.continuity is None
    lifecycle = {"state", "superseded_by"}
    assert {
        k: v for k, v in superseded.model_dump().items() if k not in lifecycle
    } == {k: v for k, v in before.items() if k not in lifecycle}
    # Re-publishing the live revision is idempotent and does not recompute a
    # second mapping over the same pair.
    again = service.publish(store, outlined.id)
    assert again.current().continuity == reloaded.current().continuity
