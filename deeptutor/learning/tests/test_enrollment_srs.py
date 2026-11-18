"""Enrollment-to-SRS regression (Phase 4.43.7).

The Phase 4.43.6 browser fixture scheduled no review until it wrote
``progress.knowledge_types`` by hand. That backfill was a fixture workaround,
not product behaviour: ``LearningService.replace_modules_for_path`` is the path
that enrolls a course and writes ``knowledge_types`` from the objective's own
type, and ``grade_and_record`` only advances the scheduler when that type is
present. A fixture that writes ``LearningProgress`` straight to the store skips
the first step and silently produces a graded-but-unscheduled learner.

This test pins the product chain — canonical enrollment, then grading — so the
fixture can rely on it and no future short-circuit can hide the gap.
"""

from __future__ import annotations

from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
)
from deeptutor.learning.scheduler import SpacedRepetitionScheduler
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore


def _module() -> LearningModule:
    return LearningModule(
        id="m1",
        name="Plant biology",
        order=0,
        knowledge_points=[
            KnowledgePoint(
                id="kp1",
                name="Chlorophyll",
                type="memory",
                module_id="m1",
                course_id="course-c1",
                course_module_id="m1",
                course_concept_id="c_chloro",
            )
        ],
    )


def test_canonical_enrollment_schedules_srs_after_grading(tmp_path):
    store = LearningStore(root=tmp_path)
    service = LearningService(store)

    progress = service.replace_modules_for_path(
        "course-c1", [_module()], name="Plant biology goal"
    )
    # Enrollment itself writes the knowledge type; nothing backfills it later.
    assert progress.knowledge_types["kp1"] == KnowledgeType.MEMORY
    assert progress.repetition_states == {}

    service.grade_and_record(
        progress,
        question_id="q1",
        knowledge_point_id="kp1",
        module_id="m1",
        user_answer="A",
        expected_answer="A",
        question_type="choice",
        scheduler=SpacedRepetitionScheduler(),
    )

    reloaded = store.load("course-c1")
    assert reloaded is not None
    state = reloaded.repetition_states["kp1"]
    assert state.review_count == 1
    assert state.next_review_at > 0
    assert [task.knowledge_point_id for task in reloaded.review_queue] == ["kp1"]


def test_grading_without_an_enrolled_type_does_not_fake_a_schedule(tmp_path):
    """The old fixture shape: a hand-written aggregate schedules nothing.

    This is not a product defect — it is why a fixture must enroll through the
    service. The assertion documents the failure mode the regression guards.
    """

    from deeptutor.learning.models import LearningProgress

    store = LearningStore(root=tmp_path)
    service = LearningService(store)
    store.save(
        LearningProgress(
            book_id="hand-written",
            name="Hand written",
            modules=[_module()],
            current_module_id="m1",
        )
    )
    progress = store.load("hand-written")
    assert progress is not None
    assert progress.knowledge_types == {}

    service.grade_and_record(
        progress,
        question_id="q1",
        knowledge_point_id="kp1",
        module_id="m1",
        user_answer="A",
        expected_answer="A",
        question_type="choice",
        scheduler=SpacedRepetitionScheduler(),
    )

    reloaded = store.load("hand-written")
    assert reloaded is not None
    assert reloaded.repetition_states == {}
    assert reloaded.review_queue == []
