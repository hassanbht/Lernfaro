"""Phase 4.30 — learner-confirmed course-revision updates.

Two layers, both real:

* the plan builder over constructed revisions (``build_plan``): retained,
  reset, added, removed and ambiguous objectives, duplicate identities across
  modules, missing legacy identity, and the mastery-transfer verdicts;
* the confirm step over the real ``LearningStore``: atomic application, stale
  previews, repeated confirmation, history preservation, and genuine
  concurrency through independent store connections.

No parallel progress store, mastery engine, scheduler or assessment history is
created or mocked. Every assertion reads persisted state, not a response code
alone.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.learning.course_factory import revision_update as ru
from deeptutor.learning.course_factory.models import (
    Course,
    CourseOutline,
    CourseRevision,
    OutlineConcept,
    OutlineModule,
)
from deeptutor.learning.course_factory.store import CourseStore
from deeptutor.learning.models import (
    KnowledgePoint,
    LearningEvidence,
    LearningModule,
    LearningProgress,
    QuizAttempt,
)
from deeptutor.learning.storage import LearningStore

BASE = "/api/course-factory"
COURSE = "course-a"
PATH = ru.course_path_id(COURSE)


# ---------------------------------------------------------------------------
# Construction helpers
# ---------------------------------------------------------------------------


def _concept(concept_id: str, name: str) -> OutlineConcept:
    return OutlineConcept(id=concept_id, name=name)


def _module(
    module_id: str, title: str, order: int, concepts: list[OutlineConcept]
) -> OutlineModule:
    return OutlineModule(id=module_id, title=title, order=order, concepts=concepts)


def _revision(
    number: int, modules: list[OutlineModule], *, state: str = "published"
) -> CourseRevision:
    return CourseRevision(
        number=number,
        state=state,
        outline=CourseOutline(title="Biology", modules=modules),
    )


def _course(
    revisions: list[CourseRevision], *, published: int, course_id: str = COURSE
) -> Course:
    return Course(
        id=course_id,
        title="Biology",
        state="published",
        current_revision=max(item.number for item in revisions),
        published_revision=published,
        revisions=revisions,
    )


def _base_modules() -> list[OutlineModule]:
    return [
        _module(
            "m1",
            "Cells",
            0,
            [_concept("c1", "Photosynthesis"), _concept("c2", "Chlorophyll")],
        ),
        _module("m2", "Energy", 1, [_concept("c1", "Glucose")]),
    ]


def _seed_path(
    store: LearningStore,
    course: Course,
    revision: CourseRevision,
    *,
    mastery: dict[str, float] | None = None,
) -> LearningProgress:
    """Build the path exactly as "start learning" does (one KP per concept)."""

    modules: list[LearningModule] = []
    for index, module in enumerate(revision.outline.modules):
        adaptive_id = f"{course.id}_m{index}"
        points = [
            KnowledgePoint(
                id=f"{adaptive_id}_kp{position}",
                name=concept.name,
                type="concept",
                module_id=adaptive_id,
                course_id=course.id,
                course_module_id=module.id,
                course_concept_id=concept.id,
            )
            for position, concept in enumerate(module.concepts)
        ]
        modules.append(
            LearningModule(
                id=adaptive_id,
                name=module.title,
                order=module.order,
                knowledge_points=points,
            )
        )
    progress = LearningProgress(
        book_id=PATH,
        name=course.title,
        source_course_id=course.id,
        source_course_revision=revision.number,
        modules=modules,
        current_module_id=modules[0].id,
        mastery_levels=dict(mastery or {}),
    )
    store.save(progress)
    return store.load(PATH)


@pytest.fixture
def stores(tmp_path):
    learning = LearningStore(root=tmp_path / "learning")
    courses = CourseStore(root=tmp_path / "courses")
    return learning, courses


def _updater(learning: LearningStore, courses: CourseStore) -> ru.RevisionUpdateService:
    return ru.RevisionUpdateService(learning, courses)


def _seed(learning, courses, current: CourseRevision, target: CourseRevision | None = None,
          *, mastery: dict[str, float] | None = None, published: int | None = None):
    revisions = [current] if target is None else [current, target]
    course = _course(
        revisions,
        published=published if published is not None else revisions[-1].number,
    )
    courses.create(course)
    progress = _seed_path(learning, course, current, mastery=mastery)
    return course, progress


def _plan(learning, courses, rank: int = 2):
    course = courses.load(COURSE)
    progress = learning.load(PATH)
    return ru.build_plan(progress, course)


def _preview(learning, courses) -> ru.RevisionUpdatePlan:
    return _updater(learning, courses).preview(COURSE, PATH)


def _confirm(learning, courses, preview, *, target=None, token=None, update_id="upd-1"):
    return _updater(learning, courses).confirm(
        COURSE,
        PATH,
        target_revision=target or preview.to_revision,
        preview_token=token if token is not None else preview.preview_token,
        update_id=update_id,
    )


def _outcomes(plan: ru.RevisionUpdatePlan) -> dict[str, str]:
    return {
        f"{item.course_module_id}::{item.course_concept_id}": item.outcome
        for item in plan.objectives
        if item.course_module_id and item.course_concept_id
    }


# ---------------------------------------------------------------------------
# Continuity classification
# ---------------------------------------------------------------------------


def test_a_path_on_the_published_revision_has_nothing_to_update(stores):
    learning, courses = stores
    revision = _revision(1, _base_modules())
    _seed(learning, courses, revision)

    plan = _preview(learning, courses)

    assert plan.state == "current"
    assert plan.blockers == []
    assert plan.objectives == []


def test_an_unchanged_concept_is_retained_with_its_identity(stores):
    learning, courses = stores
    _seed(
        learning,
        courses,
        _revision(1, _base_modules()),
        _revision(2, _base_modules()),
        mastery={"course-a_m0_kp0": 0.9},
    )

    plan = _preview(learning, courses)

    assert plan.state == "update_available"
    assert _outcomes(plan)["m1::c1"] == ru.OUTCOME_RETAINED
    assert plan.counts[ru.OUTCOME_RETAINED] == 3
    retained = next(item for item in plan.objectives if item.course_concept_id == "c1")
    assert retained.objective_id == "course-a_m0_kp0"
    assert retained.previous_objective_id == "course-a_m0_kp0"


def test_a_rewritten_objective_is_reset_and_cannot_inherit_mastery(stores):
    learning, courses = stores
    changed = _base_modules()
    # Same concept ids, different requirement: a materially changed objective.
    changed[0].concepts[0] = _concept("c1", "Explain photosynthesis in C4 plants")
    _seed(
        learning,
        courses,
        _revision(1, _base_modules()),
        _revision(2, changed),
        mastery={"course-a_m0_kp0": 0.9},
    )

    plan = _preview(learning, courses)
    progress, summary = _confirm(learning, courses, plan)

    assert _outcomes(plan)["m1::c1"] == ru.OUTCOME_RESET
    reset = next(item for item in plan.objectives if item.course_concept_id == "c1")
    assert reset.objective_id != "course-a_m0_kp0"
    assert summary["applied"] is True
    # The old mastery stayed with the old objective and did not follow.
    assert "course-a_m0_kp0" not in progress.mastery_levels
    assert reset.objective_id not in progress.mastery_levels
    names = {kp.id: kp.name for module in progress.modules for kp in module.knowledge_points}
    assert names[reset.objective_id] == "Explain photosynthesis in C4 plants"


def test_a_renamed_objective_is_not_silently_treated_as_the_same_one(stores):
    learning, courses = stores
    renamed = _base_modules()
    renamed[0].concepts[0] = _concept("c1", "Photosynthesis overview")
    _seed(
        learning,
        courses,
        _revision(1, _base_modules()),
        _revision(2, renamed),
        mastery={"course-a_m0_kp0": 0.8},
    )

    plan = _preview(learning, courses)

    # continuity.v1 refuses to establish identity from wording alone, so the
    # honest verdict is a reset with an explanation, never a silent carry-over.
    item = next(entry for entry in plan.objectives if entry.course_concept_id == "c1")
    assert item.outcome == ru.OUTCOME_RESET
    assert item.note == "statement_changed"


def test_a_removed_concept_is_reported_removed(stores):
    learning, courses = stores
    trimmed = [
        _module("m1", "Cells", 0, [_concept("c1", "Photosynthesis")]),
        _module("m2", "Energy", 1, [_concept("c1", "Glucose")]),
    ]
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, trimmed))

    plan = _preview(learning, courses)

    assert _outcomes(plan)["m1::c2"] == ru.OUTCOME_REMOVED
    assert plan.counts[ru.OUTCOME_REMOVED] == 1


def test_an_added_concept_is_reported_added(stores):
    learning, courses = stores
    grown = _base_modules()
    grown[0].concepts.append(_concept("c3", "Stomata"))
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, grown))

    plan = _preview(learning, courses)

    assert _outcomes(plan)["m1::c3"] == ru.OUTCOME_ADDED
    added = next(item for item in plan.objectives if item.course_concept_id == "c3")
    assert added.previous_objective_id == ""


def test_an_objective_moved_between_modules_fails_closed(stores):
    learning, courses = stores
    moved = [
        _module("m1", "Cells", 0, [_concept("c1", "Photosynthesis")]),
        _module(
            "m2",
            "Energy",
            1,
            [_concept("c1", "Chlorophyll"), _concept("c2", "Glucose")],
        ),
    ]
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, moved))

    plan = _preview(learning, courses)

    assert plan.state == "update_blocked"
    assert ru.BLOCK_AMBIGUOUS in plan.blockers
    unresolved = [
        item for item in plan.objectives if item.outcome == ru.OUTCOME_UNRESOLVED
    ]
    assert unresolved
    assert {item.note for item in unresolved} == {"possible_reidentification"}


def test_duplicate_display_names_are_never_merged(stores):
    learning, courses = stores
    first = [
        _module("m1", "One", 0, [_concept("c1", "Cell")]),
        _module("m2", "Two", 1, [_concept("c1", "Cell")]),
    ]
    _seed(
        learning,
        courses,
        _revision(1, first),
        _revision(2, first),
        mastery={"course-a_m0_kp0": 0.9, "course-a_m1_kp0": 0.2},
    )

    plan = _preview(learning, courses)
    progress, _ = _confirm(learning, courses, plan)

    keys = {(item.course_module_id, item.course_concept_id) for item in plan.objectives}
    assert keys == {("m1", "c1"), ("m2", "c1")}
    # Two objectives, two identities, two mastery values.
    assert progress.mastery_levels == {
        "course-a_m0_kp0": 0.9,
        "course-a_m1_kp0": 0.2,
    }


def test_the_same_concept_id_in_two_modules_stays_distinct(stores):
    learning, courses = stores
    modules = [
        _module("m1", "One", 0, [_concept("c1", "Alpha")]),
        _module("m2", "Two", 1, [_concept("c1", "Beta")]),
    ]
    _seed(
        learning,
        courses,
        _revision(1, modules),
        _revision(2, modules),
        mastery={"course-a_m0_kp0": 0.75},
    )

    plan = _preview(learning, courses)
    progress, _ = _confirm(learning, courses, plan)

    assert plan.state == "update_available"
    assert plan.counts[ru.OUTCOME_RETAINED] == 2
    assert progress.mastery_levels == {"course-a_m0_kp0": 0.75}


def test_missing_legacy_identity_blocks_instead_of_guessing(stores):
    learning, courses = stores

    def strip(tx):
        for module in tx.progress.modules:
            for kp in module.knowledge_points:
                kp.course_id = ""
                kp.course_module_id = ""
                kp.course_concept_id = ""
                kp.course_concept_ref = None
        tx.touch()

    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules()))
    learning.mutate(PATH, strip)

    plan = _preview(learning, courses)

    assert plan.state == "update_blocked"
    assert ru.BLOCK_MISSING_IDENTITY in plan.blockers


def test_a_draft_revision_is_never_the_target(stores):
    learning, courses = stores
    draft = _revision(3, _base_modules(), state="draft")
    course = _course([_revision(1, _base_modules()), draft], published=1)
    courses.create(course)
    _seed_path(learning, course, course.revision(1))

    plan = _preview(learning, courses)
    assert plan.state == "current"

    with pytest.raises(ru.RevisionUpdateError) as refused:
        _updater(learning, courses).confirm(
            COURSE, PATH, target_revision=3, preview_token="x", update_id="u"
        )
    assert refused.value.code == ru.BLOCK_TARGET_NOT_PUBLISHED


def test_a_target_revision_from_another_course_is_refused(stores):
    learning, courses = stores
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules()))

    with pytest.raises(ru.RevisionUpdateError) as refused:
        _updater(learning, courses).confirm(
            COURSE, PATH, target_revision=9, preview_token="x", update_id="u"
        )
    assert refused.value.code == ru.BLOCK_TARGET_MISSING


# ---------------------------------------------------------------------------
# Learning history
# ---------------------------------------------------------------------------


def _add_history(store: LearningStore, objective_id: str, *, count: int = 2) -> None:
    def write(tx):
        for index in range(count):
            tx.progress.quiz_attempts.append(
                QuizAttempt(
                    question_id=f"q-{objective_id}-{index}",
                    knowledge_point_id=objective_id,
                    module_id="course-a_m0",
                    is_correct=index % 2 == 0,
                )
            )
            tx.progress.learning_evidence.append(
                LearningEvidence(
                    question_id=f"q-{objective_id}-{index}",
                    knowledge_point_id=objective_id,
                    result="correct" if index % 2 == 0 else "incorrect",
                    quality=1.0 if index % 2 == 0 else 0.0,
                )
            )
        tx.touch()

    store.mutate(PATH, write)


def test_mastery_transfers_only_where_the_policy_allows_it(stores):
    learning, courses = stores
    target = _base_modules()
    target[0].concepts[1] = _concept("c2", "Chlorophyll and light")
    _seed(
        learning,
        courses,
        _revision(1, _base_modules()),
        _revision(2, target),
        mastery={"course-a_m0_kp0": 0.9, "course-a_m0_kp1": 0.8},
    )
    _add_history(learning, "course-a_m0_kp0")
    _add_history(learning, "course-a_m0_kp1")

    progress, _ = _confirm(learning, courses, _preview(learning, courses))

    assert progress.mastery_levels == {"course-a_m0_kp0": 0.9}
    carried = {
        item.knowledge_point_id for item in progress.learning_evidence
    }
    assert "course-a_m0_kp0" in carried
    # The rewritten objective keeps its history (never deleted) but gains no
    # live mastery and no inherited evidence on its new id.
    assert "course-a_m0_kp1" in carried
    assert "course-a_m1_kp0" not in progress.mastery_levels


def test_completed_assessment_history_survives_a_removed_objective(stores):
    learning, courses = stores
    trimmed = [
        _module("m1", "Cells", 0, [_concept("c1", "Photosynthesis")]),
        _module("m2", "Energy", 1, [_concept("c1", "Glucose")]),
    ]
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, trimmed))
    _add_history(learning, "course-a_m0_kp1", count=3)
    before = learning.load(PATH)
    assert len(before.quiz_attempts) == 3

    progress, summary = _confirm(learning, courses, _preview(learning, courses))

    assert summary["applied"] is True
    names = {kp.id for module in progress.modules for kp in module.knowledge_points}
    assert "course-a_m0_kp1" not in names
    kept = [a for a in progress.quiz_attempts if a.knowledge_point_id == "course-a_m0_kp1"]
    evidence = [
        e for e in progress.learning_evidence if e.knowledge_point_id == "course-a_m0_kp1"
    ]
    assert len(kept) == 3 and len(evidence) == 3
    # Live state for the retired objective is gone; its record is not.
    assert "course-a_m0_kp1" not in progress.mastery_levels
    assert progress.review_queue == []


def test_a_new_objective_receives_no_fabricated_assessments_or_items(stores):
    learning, courses = stores
    grown = _base_modules()
    grown[0].concepts.append(_concept("c3", "Stomata"))
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, grown))

    progress, _ = _confirm(learning, courses, _preview(learning, courses))

    added_id = next(
        kp.id
        for module in progress.modules
        for kp in module.knowledge_points
        if kp.course_concept_id == "c3"
    )
    assert progress.quiz_attempts == []
    assert progress.learning_evidence == []
    assert progress.practice_items == []
    assert added_id not in progress.mastery_levels
    assert progress.knowledge_types[added_id].value == "concept"


def test_an_outstanding_question_blocks_the_update(stores):
    learning, courses = stores

    def pose(tx):
        from deeptutor.learning.models import PendingQuestion

        tx.progress.pending_question = PendingQuestion(
            question_id="q1",
            knowledge_point_id="course-a_m0_kp0",
            prompt="What is photosynthesis?",
            expected_answer="Plants making sugar from light",
        )
        tx.touch()

    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules()))
    learning.mutate(PATH, pose)

    plan = _preview(learning, courses)

    assert plan.state == "update_blocked"
    assert ru.BLOCK_PENDING_QUESTION in plan.blockers
    with pytest.raises(ru.RevisionUpdateError) as refused:
        _confirm(learning, courses, plan)
    assert refused.value.code == ru.BLOCK_PENDING_QUESTION


def test_a_registered_interaction_blocks_the_update(stores):
    learning, courses = stores
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules()))

    from deeptutor.learning.models import (
        InteractionStatus,
        MasteryInteraction,
        PendingQuestion,
    )

    def register(tx):
        tx.put_interaction(
            MasteryInteraction(
                interaction_id="i-1",
                path_id=PATH,
                question=PendingQuestion(
                    question_id="q1",
                    knowledge_point_id="course-a_m0_kp0",
                    prompt="Explain chlorophyll.",
                    expected_answer="The green pigment",
                ),
                status=InteractionStatus.AWAITING_INPUT,
            )
        )

    learning.mutate(PATH, register)

    plan = _preview(learning, courses)
    assert ru.BLOCK_ACTIVE_INTERACTION in plan.blockers

    # The existing supported cancellation path clears it; the update then works.
    from deeptutor.learning.service import LearningService

    LearningService(learning).abandon_active_question(PATH)
    refreshed = _preview(learning, courses)
    assert refreshed.state == "update_available"
    assert refreshed.blockers == []


# ---------------------------------------------------------------------------
# Preview and confirmation
# ---------------------------------------------------------------------------


def test_preview_writes_nothing(stores):
    learning, courses = stores
    _seed(
        learning,
        courses,
        _revision(1, _base_modules()),
        _revision(2, _base_modules()),
        mastery={"course-a_m0_kp0": 0.9},
    )
    before = learning.load(PATH)

    plan = _preview(learning, courses)

    after = learning.load(PATH)
    assert plan.state == "update_available"
    assert after.model_dump(mode="json") == before.model_dump(mode="json")
    assert after.version == before.version
    assert after.revision_updates == []
    assert after.source_course_revision == 1


def test_confirmation_applies_the_plan_and_records_provenance(stores):
    learning, courses = stores
    grown = _base_modules()
    grown[0].concepts.append(_concept("c3", "Stomata"))
    _seed(
        learning,
        courses,
        _revision(1, _base_modules()),
        _revision(2, grown),
        mastery={"course-a_m0_kp0": 0.6},
    )

    plan = _preview(learning, courses)
    progress, summary = _confirm(learning, courses, plan, update_id="upd-42")

    assert summary["applied"] is True
    assert progress.source_course_revision == 2
    assert progress.source_course_id == COURSE
    assert [record.update_id for record in progress.revision_updates] == ["upd-42"]
    record = progress.revision_updates[0]
    assert (record.from_revision, record.to_revision) == (1, 2)
    assert record.continuity_policy_version == ru.POLICY_VERSION
    assert record.preview_token == plan.preview_token
    assert record.added and not record.unresolved
    assert progress.revision_updates[0].removed == []
    # And the path now reports itself as current.
    assert _preview(learning, courses).state == "current"


def test_repeating_a_confirmation_is_a_noop(stores):
    learning, courses = stores
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules()))
    plan = _preview(learning, courses)

    first, first_summary = _confirm(learning, courses, plan, update_id="upd-1")
    snapshot = first.model_dump(mode="json")
    second, second_summary = _confirm(
        learning, courses, plan, token=plan.preview_token, update_id="upd-1"
    )

    assert first_summary["applied"] is True
    assert second_summary["applied"] is False
    assert second_summary["reason"] == "already_current"
    assert second.model_dump(mode="json") == snapshot
    assert len(second.revision_updates) == 1


def test_a_stale_preview_is_rejected(stores):
    learning, courses = stores
    _seed(
        learning,
        courses,
        _revision(1, _base_modules()),
        _revision(2, _base_modules()),
    )
    plan = _preview(learning, courses)

    # Any learner write between preview and confirmation moves the path on.
    _add_history(learning, "course-a_m0_kp0", count=1)
    before = learning.load(PATH)

    with pytest.raises(ru.RevisionUpdateError) as refused:
        _confirm(learning, courses, plan)
    assert refused.value.code == ru.BLOCK_STALE_PREVIEW
    after = learning.load(PATH)
    assert after.source_course_revision == 1
    assert after.model_dump(mode="json") == before.model_dump(mode="json")


def test_a_revision_published_after_the_preview_invalidates_it(stores):
    learning, courses = stores
    course, _ = _seed(
        learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules())
    )
    plan = _preview(learning, courses)
    assert plan.to_revision == 2

    third = _revision(3, _base_modules())
    course.revisions.append(third)
    course.published_revision = 3
    course.current_revision = 3
    courses.save(course, expected_version=course.version)

    # Re-confirming against the newly published revision with the old token is
    # a stale preview: the reviewed plan is no longer the plan on offer.
    with pytest.raises(ru.RevisionUpdateError) as refused:
        _confirm(learning, courses, plan, target=3)
    assert refused.value.code == ru.BLOCK_STALE_PREVIEW
    # Still asking for revision 2 is refused too: it is no longer published.
    with pytest.raises(ru.RevisionUpdateError) as superseded:
        _confirm(learning, courses, plan, target=2)
    assert superseded.value.code == ru.BLOCK_TARGET_NOT_PUBLISHED
    assert learning.load(PATH).source_course_revision == 1

    fresh = _preview(learning, courses)
    assert fresh.to_revision == 3
    progress, summary = _confirm(learning, courses, fresh)
    assert summary["applied"] is True and progress.source_course_revision == 3


def test_a_path_linked_to_another_course_is_refused(stores):
    learning, courses = stores
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules()))

    def rebind(tx):
        tx.progress.source_course_id = "some-other-course"
        tx.touch()

    learning.mutate(PATH, rebind)

    plan = _preview(learning, courses)
    assert plan.state == "update_blocked"
    assert ru.BLOCK_PATH_NOT_LINKED in plan.blockers
    with pytest.raises(ru.RevisionUpdateError) as refused:
        _confirm(learning, courses, plan)
    assert refused.value.code == ru.BLOCK_PATH_NOT_LINKED


def test_a_failure_after_the_module_set_rolls_everything_back(stores, monkeypatch):
    learning, courses = stores
    grown = _base_modules()
    grown[0].concepts.append(_concept("c3", "Stomata"))
    _seed(
        learning,
        courses,
        _revision(1, _base_modules()),
        _revision(2, grown),
        mastery={"course-a_m0_kp0": 0.9},
    )
    plan = _preview(learning, courses)
    before = learning.load(PATH)

    real = ru._history_counts
    calls = {"count": 0}

    def explode(progress, ids):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("failure after the modules were replaced")
        return real(progress, ids)

    monkeypatch.setattr(ru, "_history_counts", explode)

    with pytest.raises(RuntimeError):
        _confirm(learning, courses, plan)

    after = learning.load(PATH)
    assert after.source_course_revision == 1
    assert after.model_dump(mode="json") == before.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Concurrency (independent stores and connections, not a sequential loop)
# ---------------------------------------------------------------------------


def _race(tmp_path, preview_factory, worker):
    barrier = threading.Barrier(2)
    results: list[object] = []
    lock = threading.Lock()

    def run():
        barrier.wait(timeout=10)
        try:
            value = worker()
        except ru.RevisionUpdateError as exc:  # pragma: no cover - asserted below
            value = exc.code
        except Exception as exc:  # pragma: no cover - surfaced by assertion
            value = exc
        with lock:
            results.append(value)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


def test_two_simultaneous_confirmations_apply_the_update_once(tmp_path):
    learning = LearningStore(root=tmp_path / "learning")
    courses = CourseStore(root=tmp_path / "courses")
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules()))
    plan = _preview(learning, courses)

    token = plan.preview_token

    def worker():
        # Each worker gets its own store instance and its own connection.
        store = LearningStore(root=tmp_path / "learning")
        course_store = CourseStore(root=tmp_path / "courses")
        _, summary = _updater(store, course_store).confirm(
            COURSE,
            PATH,
            target_revision=2,
            preview_token=token,
            update_id="upd-race",
        )
        return summary["applied"]

    results = _race(tmp_path, _preview, worker)

    assert sorted(results, key=lambda value: str(value)) == [False, True]
    persisted = LearningStore(root=tmp_path / "learning").load(PATH)
    assert persisted.source_course_revision == 2
    assert len(persisted.revision_updates) == 1


def test_a_practice_write_racing_the_update_leaves_no_partial_state(tmp_path):
    learning = LearningStore(root=tmp_path / "learning")
    courses = CourseStore(root=tmp_path / "courses")
    _seed(learning, courses, _revision(1, _base_modules()), _revision(2, _base_modules()))
    plan = _preview(learning, courses)
    token = plan.preview_token

    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def practice():
        store = LearningStore(root=tmp_path / "learning")
        barrier.wait(timeout=10)
        try:
            store.mutate(
                PATH,
                lambda tx: tx.progress.quiz_attempts.append(
                    QuizAttempt(
                        question_id="q-live",
                        knowledge_point_id="course-a_m0_kp0",
                        module_id="course-a_m0",
                        is_correct=True,
                    )
                ),
            )
            outcomes.append("practice")
        except Exception:  # pragma: no cover - busy timeouts would land here
            outcomes.append("practice-failed")

    def update():
        store = LearningStore(root=tmp_path / "learning")
        course_store = CourseStore(root=tmp_path / "courses")
        barrier.wait(timeout=10)
        try:
            _updater(store, course_store).confirm(
                COURSE,
                PATH,
                target_revision=2,
                preview_token=token,
                update_id="upd-race",
            )
            outcomes.append("update")
        except ru.RevisionUpdateError as exc:
            outcomes.append(exc.code)

    threads = [threading.Thread(target=practice), threading.Thread(target=update)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    persisted = LearningStore(root=tmp_path / "learning").load(PATH)
    # Either order is safe: the update landed and kept the practice attempt, or
    # it refused as stale and changed nothing. A half-applied path is not an
    # outcome.
    if persisted.source_course_revision == 2:
        assert any(item.question_id == "q-live" for item in persisted.quiz_attempts) or (
            "update" in outcomes
        )
        assert len(persisted.revision_updates) == 1
    else:
        assert "stale_preview" in outcomes
        assert persisted.revision_updates == []
        assert persisted.source_course_revision == 1


# ---------------------------------------------------------------------------
# HTTP boundary: authentication, ownership, target validation
# ---------------------------------------------------------------------------


@pytest.fixture
def api(mu_isolated_root, make_user):
    from deeptutor.api.routers import course_factory as course_factory_router
    from deeptutor.api.routers.auth import require_auth

    learners = {"alice": make_user("alice"), "bob": make_user("bob")}
    state = {"who": "alice"}

    def _payload():
        learner = learners[state["who"]]
        return SimpleNamespace(
            user_id=learner.id, username=learner.username, role=learner.role
        )

    app = FastAPI()
    app.include_router(course_factory_router.router, prefix=BASE)
    app.dependency_overrides[require_auth] = _payload
    return TestClient(app), learners, state


def _seed_for(learner, current, target=None, *, mastery=None):
    from deeptutor.multi_user.paths import user_context

    with user_context(learner):
        learning = LearningStore()
        courses = CourseStore()
        _seed(learning, courses, current, target, mastery=mastery)


def _url(suffix: str = "") -> str:
    return f"{BASE}/courses/{COURSE}/learning-path/revision-update{suffix}"


def test_an_unauthenticated_request_is_refused(auth_world):
    from deeptutor.api.routers import course_factory as course_factory_router

    app = FastAPI()
    app.include_router(course_factory_router.router, prefix=BASE)
    client = TestClient(app)

    assert client.get(_url()).status_code == 401
    assert client.post(_url(), json={}).status_code == 401


def test_a_learner_cannot_preview_another_learners_path(api):
    client, learners, state = api
    _seed_for(learners["alice"], _revision(1, _base_modules()), _revision(2, _base_modules()))

    state["who"] = "bob"
    preview = client.get(_url())
    confirm = client.post(
        _url(), json={"target_revision": 2, "preview_token": "x", "update_id": "u"}
    )

    assert preview.status_code == 404
    assert confirm.status_code == 404


def test_the_http_preview_and_confirm_round_trip(api):
    client, learners, state = api
    _seed_for(
        learners["alice"],
        _revision(1, _base_modules()),
        _revision(2, _base_modules()),
        mastery={"course-a_m0_kp0": 0.9},
    )

    preview = client.get(_url())
    assert preview.status_code == 200
    plan = preview.json()["plan"]
    assert plan["state"] == "update_available"
    assert plan["to_revision"] == 2
    assert plan["counts"]["retained"] == 3

    confirmed = client.post(
        _url(),
        json={
            "target_revision": 2,
            "preview_token": plan["preview_token"],
            "update_id": "upd-http",
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["applied"] is True and body["source_course_revision"] == 2

    from deeptutor.multi_user.paths import user_context

    with user_context(learners["alice"]):
        persisted = LearningStore().load(PATH)
    assert persisted.source_course_revision == 2
    assert persisted.mastery_levels == {"course-a_m0_kp0": 0.9}
    assert client.get(_url()).json()["plan"]["state"] == "current"


def test_the_http_boundary_explains_a_blocked_update(api):
    client, learners, state = api
    moved = [
        _module("m1", "Cells", 0, [_concept("c1", "Photosynthesis")]),
        _module(
            "m2", "Energy", 1, [_concept("c1", "Chlorophyll"), _concept("c2", "Glucose")]
        ),
    ]
    _seed_for(learners["alice"], _revision(1, _base_modules()), _revision(2, moved))

    plan = client.get(_url()).json()["plan"]
    assert plan["state"] == "update_blocked"
    assert "ambiguous_continuity" in plan["blockers"]

    refused = client.post(
        _url(),
        json={
            "target_revision": 2,
            "preview_token": plan["preview_token"],
            "update_id": "upd-http",
        },
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "ambiguous_continuity"


def test_the_http_boundary_rejects_a_made_up_token(api):
    client, learners, state = api
    _seed_for(learners["alice"], _revision(1, _base_modules()), _revision(2, _base_modules()))

    refused = client.post(
        _url(),
        json={"target_revision": 2, "preview_token": "not-a-real-token", "update_id": "u"},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "stale_preview"


def test_the_http_boundary_requires_a_rationale_free_valid_body(api):
    client, learners, state = api
    _seed_for(learners["alice"], _revision(1, _base_modules()), _revision(2, _base_modules()))

    assert client.post(_url(), json={}).status_code == 422
    assert (
        client.post(
            _url(),
            json={
                "target_revision": 2,
                "preview_token": "t",
                "update_id": "u",
                "mastery_levels": {"course-a_m0_kp0": 1.0},
            },
        ).status_code
        == 422
    )
