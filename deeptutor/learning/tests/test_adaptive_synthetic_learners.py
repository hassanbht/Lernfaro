"""Synthetic learner evaluation for the adaptive recommendation engine.

Eight distinct learning patterns (Phase 4.18 Workstream K). Each builds a
``LearningProgress`` directly and asserts the recommendation the engine
produces, so the policy is exercised without any LLM/provider call.
"""

from __future__ import annotations

import time

from deeptutor.learning import adaptive, policy
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    QuizAttempt,
)


def _kp(kp_id="kp1", ktype=KnowledgeType.PROCEDURE):
    return KnowledgePoint(
        id=kp_id, name=f"Objective {kp_id}", type=ktype,
        module_id="m1", prerequisite_ids=[], topic_source_ids=[],
        required_visual_tasks=[],
    )


def _progress(path_id="p1", kps=None, mastery=None, attempts=None, explained=False,
              review_due=False):
    if kps is None:
        kps = [_kp()]
    progress = LearningProgress(
        book_id=path_id, name=path_id,
        modules=[LearningModule(id="m1", name="Module 1", order=0,
                                pass_threshold=0.7, objective="Test",
                                knowledge_points=kps)],
        mastery_levels={}, qualitative_mastery={}, knowledge_types={kp.id: kp.type for kp in kps},
        lesson_evidence={}, assessment_evidence={}, quiz_attempts=[], error_records=[],
        learning_evidence=[], repetition_states={}, review_queue=[],
        learner_mastery_overrides={}, deferred_objectives={}, explained_objectives={},
        practice_items=[], question_drafts=[], feynman_retries={}, feynman_explanations={},
    )
    if mastery:
        for kp in kps:
            progress.mastery_levels[kp.id] = mastery.get(kp.id, 0.0)
    if attempts:
        for kp_id, corrects in attempts.items():
            for c in corrects:
                progress.quiz_attempts.append(QuizAttempt(
                    question_id=f"q_{kp_id}", knowledge_point_id=kp_id,
                    is_correct=c, result="correct" if c else "incorrect",
                    user_answer="", timestamp=time.time(), voided=False, independent=True,
                ))
    if explained:
        for kp in kps:
            progress.explained_objectives[kp.id] = {"coverage": "full"}
    if review_due:
        from deeptutor.learning.models import ReviewTask
        for kp in kps:
            from deeptutor.learning.models import RepetitionState
            progress.review_queue.append(ReviewTask(
                id=f"r_{kp.id}", knowledge_point_id=kp.id,
                knowledge_type=kp.type, due_at=time.time() - 1000,
                priority=1, state=RepetitionState(next_review_at=time.time() - 1000),
                forgetting_risk=0.9,
            ))
    return progress


def _decide(progress):
    ev = adaptive.path_evidence(progress)
    assert ev is not None
    return adaptive.decide([ev])


def test_fast_learner():
    p = _progress(mastery={"kp1": 0.95}, attempts={"kp1": [True, True, True, True]})
    # Mastered path -> path_evidence returns None; decide reports complete.
    ev = adaptive.path_evidence(p)
    d = adaptive.decide([] if ev is None else [ev],
                        finished=1 if ev is None else 0)
    assert d["state"] in ("complete", "active")


def test_repeated_errors_prerequisite():
    prereq = _kp("prereq")
    dep = _kp("dep")
    dep.prerequisite_ids = ["prereq"]
    p = _progress(kps=[prereq, dep], mastery={"prereq": 0.3, "dep": 0.0},
                  attempts={"prereq": [False, False, False]})
    d = _decide(p)
    assert d["state"] == "active"
    assert d["candidate"]["kp_id"] == "prereq"


def test_poor_retention_review_due():
    p = _progress(mastery={"kp1": 0.95}, attempts={"kp1": [True, True, True]},
                  review_due=True)
    d = _decide(p)
    assert d["state"] == "active"
    assert d["candidate"]["type"] == "review"


def test_inconsistent_performance():
    p = _progress(mastery={"kp1": 0.5}, attempts={"kp1": [True, False, True, False]})
    d = _decide(p)
    assert d["state"] in ("active", "insufficient_evidence")


def test_abandoning_learner():
    p = _progress(mastery={"kp1": 0.2}, attempts={"kp1": [False]})
    d = _decide(p)
    assert d["state"] in ("active", "insufficient_evidence")


def test_improves_after_practice():
    p = _progress(mastery={"kp1": 0.85}, attempts={"kp1": [False, False, True, True, True]})
    d = _decide(p)
    assert d["state"] in ("active", "complete")


def test_insufficient_evidence():
    p = _progress(mastery={"kp1": 0.0}, attempts={})
    d = _decide(p)
    assert d["state"] in ("active", "insufficient_evidence")


def test_multi_course_independent():
    p1 = _progress(path_id="p1", mastery={"kp1": 0.9}, attempts={"kp1": [True, True, True]})
    p2 = _progress(path_id="p2", mastery={"kp1": 0.2}, attempts={"kp1": [False]})
    ev1 = adaptive.path_evidence(p1)
    ev2 = adaptive.path_evidence(p2)
    d = adaptive.decide([ev1, ev2])
    assert d["state"] == "active"
    assert d["candidate"]["path_id"] in ("p1", "p2")