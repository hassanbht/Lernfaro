"""Adaptive Learning 2.0 — recommendation engine and decision tests.

Tests the deterministic decision hierarchy, recommendation explainability,
and the learning dashboard summary.

The recommendation engine is pure and deterministic: no model call, no
randomness, no score invented to look intelligent. These tests verify that
the priority hierarchy respects:

1. Due spaced-repetition reviews (highest priority)
2. Unmet prerequisites
3. Guardian focus requests
4. Practice on objectives below the gate
5. Revisit objectives with teaching but no practice
6. Continue to the next untouched objective (lowest priority)
"""

from __future__ import annotations

import time

import pytest

from deeptutor.learning.adaptive import (
    POLICY_VERSION,
    STATE_ACTIVE,
    STATE_INSUFFICIENT,
    TYPE_CONTINUE,
    TYPE_PRACTICE,
    TYPE_PREREQUISITE,
    TYPE_REVIEW,
    TYPE_REVISIT,
    decide,
    dismissal_key,
    learning_dashboard,
)
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    QuizAttempt,
    ReviewTask,
)
from deeptutor.learning import policy


def _kp(kp_id: str, kp_type: KnowledgeType = KnowledgeType.MEMORY, prereqs: list[str] | None = None) -> KnowledgePoint:
    return KnowledgePoint(
        id=kp_id,
        name=f"Objective {kp_id}",
        type=kp_type,
        module_id="m1",
        prerequisite_ids=prereqs or [],
        topic_source_ids=[],
        required_visual_tasks=[],
    )


def _progress(kps: list[KnowledgePoint]) -> LearningProgress:
    return LearningProgress(
        book_id="test-book",
        modules=[
            LearningModule(
                id="m1",
                name="Module 1",
                order=0,
                pass_threshold=0.7,
                objective="Test",
                knowledge_points=kps,
            )
        ],
        mastery_levels={},
        qualitative_mastery={},
        knowledge_types={kp.id: kp.type for kp in kps},
        lesson_evidence={},
        assessment_evidence={},
        quiz_attempts=[],
        error_records=[],
        learning_evidence=[],
        repetition_states={},
        review_queue=[],
        learner_mastery_overrides={},
        deferred_objectives={},
        explained_objectives={},
        practice_items=[],
        question_drafts=[],
        feynman_retries={},
        feynman_explanations={},
    )


def _candidate(
    path_id: str = "p1",
    kp_id: str = "kp1",
    rec_type: str = TYPE_CONTINUE,
    path_name: str = "Test Path",
    **extra,
) -> dict:
    base = {
        "path_id": path_id,
        "path_name": path_name,
        "path_complete": False,
        "path_mastered": 0,
        "path_objectives": 3,
        "path_learning": 1,
        "path_not_started": 2,
        "due_reviews": 0,
        "path_updated_at": 0.0,
        "guardian_focus": False,
        "knowledge_gaps": [],
        "module_id": "m1",
        "module_name": "Module 1",
        "kp_id": kp_id,
        "kp_name": f"Objective {kp_id}",
        "kp_type": "memory",
        "status": "new",
        "gate": "quantitative",
        "mastery": 0.0,
        "threshold": 0.9,
        "attempts": 0,
        "incorrect_attempts": 0,
        "learning_evidence": 0,
        "open_errors": 0,
        "learning_stage": "not_yet_covered",
        "forgetting_risk": 0.0,
        "pending_question": False,
        "adaptive_state": "not_started",
        "prerequisite_for": "",
        "type": rec_type,
        "action": "continue",
        "route_mode": "study",
        "reason_key": "nextObjective",
        "reason_params": {"path": path_name, "objective": f"Objective {kp_id}"},
        "confidence": "limited",
        "sources": ["mastery_gate"],
    }
    base.update(extra)
    return base


# ---------------------------------------------------------------------------
# Decision hierarchy
# ---------------------------------------------------------------------------


def test_review_beats_practice():
    """A due review (priority 0) beats practice (priority 3)."""
    review = _candidate(rec_type=TYPE_REVIEW, kp_id="kp_review")
    practice = _candidate(rec_type=TYPE_PRACTICE, kp_id="kp_practice", path_id="p2")
    result = decide([review, practice])
    assert result["state"] == STATE_ACTIVE
    assert result["candidate"]["type"] == TYPE_REVIEW


def test_review_beats_prerequisite():
    """A due review (priority 0) beats an unmet prerequisite (priority 1)."""
    review = _candidate(rec_type=TYPE_REVIEW, kp_id="kp_review")
    prereq = _candidate(rec_type=TYPE_PREREQUISITE, kp_id="kp_prereq", path_id="p2")
    result = decide([review, prereq])
    assert result["candidate"]["type"] == TYPE_REVIEW


def test_prerequisite_beats_practice():
    """An unmet prerequisite (priority 1) beats practice (priority 3)."""
    prereq = _candidate(rec_type=TYPE_PREREQUISITE, kp_id="kp_prereq")
    practice = _candidate(rec_type=TYPE_PRACTICE, kp_id="kp_practice", path_id="p2")
    result = decide([prereq, practice])
    assert result["candidate"]["type"] == TYPE_PREREQUISITE


def test_practice_beats_continue():
    """Practice on a below-gate objective (priority 3) beats continue (priority 5)."""
    practice = _candidate(rec_type=TYPE_PRACTICE, kp_id="kp_practice")
    continue_ = _candidate(rec_type=TYPE_CONTINUE, kp_id="kp_next", path_id="p2")
    result = decide([practice, continue_])
    assert result["candidate"]["type"] == TYPE_PRACTICE


def test_continue_when_nothing_else_available():
    """When no review, prerequisite, or practice is needed, continue."""
    continue_ = _candidate(rec_type=TYPE_CONTINUE)
    result = decide([continue_])
    assert result["candidate"]["type"] == TYPE_CONTINUE


def test_insufficient_evidence_when_no_candidates():
    """With no paths and no finished paths, the state is insufficient."""
    result = decide([])
    assert result["state"] == STATE_INSUFFICIENT


# ---------------------------------------------------------------------------
# Dismissal behavior
# ---------------------------------------------------------------------------


def test_dismissed_recommendation_is_skipped():
    """A dismissed recommendation is not chosen again until cooldown ends."""
    practice = _candidate(rec_type=TYPE_PRACTICE, kp_id="kp1")
    key = dismissal_key(practice)
    result = decide([practice], dismissed=[key])
    assert result["state"] == STATE_INSUFFICIENT
    assert result["suppressed"] == 1


def test_dismissal_does_not_block_different_type():
    """Dismissing practice does not silence a review for the same objective."""
    practice = _candidate(rec_type=TYPE_PRACTICE, kp_id="kp1")
    review = _candidate(rec_type=TYPE_REVIEW, kp_id="kp1")
    key = dismissal_key(practice)
    result = decide([review, practice], dismissed=[key])
    assert result["candidate"]["type"] == TYPE_REVIEW


# ---------------------------------------------------------------------------
# Explainability
# ---------------------------------------------------------------------------


def test_recommendation_has_reason_key():
    """Every recommendation carries a reason_key the client translates."""
    candidate = _candidate(rec_type=TYPE_PRACTICE)
    result = decide([candidate])
    assert "reason_key" in result["candidate"]
    assert result["candidate"]["reason_key"]


def test_recommendation_has_sources():
    """Every recommendation names the evidence sources it used."""
    candidate = _candidate(rec_type=TYPE_REVIEW)
    result = decide([candidate])
    assert "sources" in result["candidate"]
    assert isinstance(result["candidate"]["sources"], list)


def test_policy_version_is_carried():
    """The policy version is in every recommendation for backward compatibility."""
    candidate = _candidate()
    result = decide([candidate])
    assert result["policy_version"] == POLICY_VERSION


# ---------------------------------------------------------------------------
# Knowledge gaps in path evidence
# ---------------------------------------------------------------------------


def test_knowledge_gaps_are_collected():
    """The path evidence carries knowledge gaps from the map summary."""
    # Create a progress with a learning objective (below gate)
    kp = _kp("kp1")
    progress = _progress([kp])
    progress.quiz_attempts.append(QuizAttempt(
        question_id="q1",
        knowledge_point_id="kp1",
        is_correct=False,
        result="incorrect",
        user_answer="",
        timestamp=time.time(),
        voided=False,
        independent=True,
    ))
    progress.mastery_levels["kp1"] = 0.0

    from deeptutor.learning.adaptive import path_evidence
    evidence = path_evidence(progress)
    assert evidence is not None
    assert "knowledge_gaps" in evidence
    gaps = evidence["knowledge_gaps"]
    assert len(gaps) >= 1
    assert gaps[0]["knowledge_point_id"] == "kp1"


# ---------------------------------------------------------------------------
# Learning dashboard
# ---------------------------------------------------------------------------


def test_learning_dashboard_returns_overall_progress():
    """The dashboard returns a derived overall progress number."""
    # This calls collect_paths which reads from the store; we test the
    # structure, not the values, since the store is empty in a test context.
    dashboard = learning_dashboard()
    assert "overall_progress" in dashboard
    assert "recommendation" in dashboard
    assert "knowledge_gaps" in dashboard
    assert "policy_version" in dashboard
    assert dashboard["policy_version"] == POLICY_VERSION


# ---------------------------------------------------------------------------
# Prerequisite-aware routing
# ---------------------------------------------------------------------------


def test_prerequisite_recommendation_names_what_it_blocks():
    """A prerequisite recommendation names the objective it is blocking."""
    prereq = _candidate(
        rec_type=TYPE_PREREQUISITE,
        kp_id="kp_prereq",
        prerequisite_for="Advanced Topic",
        reason_key="prerequisiteGap",
        reason_params={
            "path": "Test Path",
            "objective": "Objective kp_prereq",
            "blocks": "Advanced Topic",
            "mastery": 0,
            "threshold": 90,
        },
    )
    result = decide([prereq])
    assert result["candidate"]["type"] == TYPE_PREREQUISITE
    assert result["candidate"]["prerequisite_for"] == "Advanced Topic"
    assert result["candidate"]["reason_key"] == "prerequisiteGap"
