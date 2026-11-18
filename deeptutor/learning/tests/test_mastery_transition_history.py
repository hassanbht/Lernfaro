"""Mastery-state transition history (Phase 4.18.3).

``policy.mastery_transition_history`` derives an inspectable history of *when*
and *why* each objective's adaptive state changed, from the authoritative
accepted-evidence records (``quiz_attempts``, qualitative
``learning_evidence``, ``learner_mastery_overrides``). It is deterministic,
side-effect-free and introduces no second mastery store: the LIVE state is
still computed by :func:`policy.adaptive_state` over the same records.

The tests here prove the properties the phase requires of the history:

* it exists only as a derivation of real accepted evidence (no fabricated
  transitions, no state without an event);
* the replay reconstructs the same states the live derivation computes;
* repeated evaluation over unchanged evidence returns the same history
  (no fake "repeat" transitions beyond what the evidence itself says);
* a correction to a state is distinguishable from a new achievement
  (``onset`` / ``advance`` / ``regress`` / ``review_due`` / ``restored``);
* every entry carries the policy version that produced it;
* the parent progress object is not mutated by a call.
"""

from __future__ import annotations

import time

import pytest

from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearnerMasteryOverride,
    LearningEvidence,
    LearningModule,
    LearningProgress,
    QuizAttempt,
    RepetitionState,
    ReviewTask,
)
from deeptutor.learning import policy


def _progress(book_id: str = "test-book", kps: list[KnowledgePoint] | None = None) -> LearningProgress:
    if kps is None:
        kps = [_kp()]
    return LearningProgress(
        book_id=book_id,
        name=book_id,
        modules=[
            LearningModule(
                id="m1",
                name="Module 1",
                order=0,
                pass_threshold=0.7,
                objective="Test module",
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


def _kp(kp_id: str = "kp1", kp_type: KnowledgeType = KnowledgeType.MEMORY) -> KnowledgePoint:
    return KnowledgePoint(
        id=kp_id,
        name=f"Objective {kp_id}",
        type=kp_type,
        module_id="m1",
        prerequisite_ids=[],
        topic_source_ids=[],
        required_visual_tasks=[],
    )


def _attempt(
    kp_id: str,
    correct: bool,
    *,
    result: str = "",
    independent: bool = True,
    timestamp: float,
) -> QuizAttempt:
    return QuizAttempt(
        question_id=f"q_{kp_id}_{int(timestamp * 1000)}",
        knowledge_point_id=kp_id,
        is_correct=correct,
        result=result or ("correct" if correct else "incorrect"),
        user_answer="",
        independent=independent,
        timestamp=timestamp,
        voided=False,
    )


def _qualitative(kp_id: str, passed: bool, timestamp: float) -> LearningEvidence:
    return LearningEvidence(
        knowledge_point_id=kp_id,
        assessment_type="qualitative",
        result="correct" if passed else "incorrect",
        timestamp=timestamp,
    )


# ---------------------------------------------------------------------------
# Existence and determinism
# ---------------------------------------------------------------------------


def test_no_evidence_yields_no_transition_history():
    progress = _progress()
    assert policy.mastery_transition_history(progress, learner_id="u1") == []


def test_no_evidence_for_one_objective_while_another_has_evidence_is_one_stream():
    second = _kp("kp2")
    progress = _progress(kps=[_kp(), second])
    progress.quiz_attempts.append(_attempt("kp2", True, timestamp=time.time()))

    history = policy.mastery_transition_history(progress, learner_id="u1")

    # Only the objectives with accepted evidence appear; an untouched
    # objective has no transitions to explain.
    assert {entry["knowledge_point_id"] for entry in history} == {"kp2"}


def test_history_is_deterministic_and_does_not_mutate_the_progress():
    moment = time.time()
    progress = _progress()
    progress.quiz_attempts.extend(
        [
            _attempt("kp1", True, timestamp=moment),
            _attempt("kp1", True, timestamp=moment + 10),
            _attempt("kp1", True, timestamp=moment + 20),
        ]
    )
    progress.mastery_levels["kp1"] = 1.0

    attempt_list = list(progress.quiz_attempts)
    mastery = dict(progress.mastery_levels)

    first = policy.mastery_transition_history(progress, learner_id="u1")
    second = policy.mastery_transition_history(progress, learner_id="u1")

    assert first == second
    assert progress.quiz_attempts == attempt_list
    assert progress.mastery_levels == mastery


# ---------------------------------------------------------------------------
# The learning arc: onset, advance, stable
# ---------------------------------------------------------------------------


def test_first_evidence_is_onset_and_stronger_evidence_advances():
    t0 = time.time()
    progress = _progress()
    # One correct attempt: below the 0.9 gate, but not "not started".
    progress.quiz_attempts.append(_attempt("kp1", True, timestamp=t0))
    progress.mastery_levels["kp1"] = 1.0

    history = policy.mastery_transition_history(progress, learner_id="u1")

    assert [entry["transition_kind"] for entry in history] == ["onset"]
    first = history[0]
    assert first["previous_state"] is None
    assert first["trigger"] == "quiz_attempt"
    assert first["result"] == "correct"
    assert first["independent"] is True
    assert first["learner_id"] == "u1"
    assert first["path_id"] == "test-book"
    assert first["adaptive_state_after"] in {"learning", "developing", "introduced"}
    assert first["policy_version"] == policy.ADAPTIVE_STATE_POLICY_VERSION
    assert first["timestamp"] == t0

    # Two more correct attempts move the state up the ladder one entry per
    # accepted event: every transition is caused by exactly one event.
    progress.quiz_attempts.append(_attempt("kp1", True, timestamp=t0 + 10))
    progress.mastery_levels["kp1"] = 1.0
    history = policy.mastery_transition_history(progress, learner_id="u1")
    kinds = [entry["transition_kind"] for entry in history]
    assert kinds[0] == "onset"
    assert all(kind in {"advance", "stable"} for kind in kinds[1:])
    # Mastery monotonicity is honoured by the ranking: nothing regresses.
    states = [entry["adaptive_state_after"] for entry in history]
    rank = policy._STATE_RANK
    assert [rank[state] for state in states] == sorted(rank[s] for s in states)


def test_repeated_stable_evaluation_does_not_fabricate_transitions():
    """Each accepted event produces exactly one entry; unchanged evidence
    re-evaluated produces the same entries, not extra ones."""
    t0 = time.time()
    progress = _progress()
    events = [
        _attempt("kp1", True, timestamp=t0),
        _attempt("kp1", False, timestamp=t0 + 1),
        _attempt("kp1", True, timestamp=t0 + 2),
    ]
    progress.quiz_attempts.extend(events)

    history = policy.mastery_transition_history(progress, learner_id="u1")
    assert len(history) == 3
    again = policy.mastery_transition_history(progress, learner_id="u1")
    assert history == again


# ---------------------------------------------------------------------------
# Regress, review_due, restored
# ---------------------------------------------------------------------------


def test_wrong_answers_below_the_gate_regress_the_state():
    t0 = time.time()
    progress = _progress()
    # Clear the gate first (six independents at 1.0), then fail repeatedly:
    # losing the gate rank is the opposite direction of achievement and must
    # be classified as a regress, not an advance.
    for offset in range(6):
        progress.quiz_attempts.append(_attempt("kp1", True, timestamp=t0 + offset))
        progress.mastery_levels["kp1"] = 1.0
    progress.quiz_attempts.append(_attempt("kp1", False, timestamp=t0 + 60))
    progress.mastery_levels["kp1"] = 0.85
    progress.quiz_attempts.append(_attempt("kp1", False, timestamp=t0 + 70))
    progress.mastery_levels["kp1"] = 0.7

    history = policy.mastery_transition_history(progress, learner_id="u1")
    kinds = [entry["transition_kind"] for entry in history]
    assert kinds[0] == "onset"
    # The gate rank was lost on the first failed answer and never re-gained.
    assert "regress" in kinds
    regress_index = kinds.index("regress")
    before = policy._STATE_RANK[history[regress_index]["previous_state"]]
    after = policy._STATE_RANK[history[regress_index]["adaptive_state_after"]]
    assert after < before
    assert history[regress_index]["previous_state"] == "mastered"
    # The live state agrees with the last transition entry.
    assert history[-1]["adaptive_state_after"] == policy.adaptive_state(
        progress, progress.modules[0].knowledge_points[0]
    )


def test_mastered_then_review_due_is_a_flip_within_the_replay():
    t0 = time.time()
    progress = _progress()
    # Clear the gate early and stay there, then let a review come due in the
    # middle of the attempt window (``due_at`` after the gate is cleared but
    # before the last accepted attempt).
    for offset in range(10):
        progress.quiz_attempts.append(_attempt("kp1", True, timestamp=t0 + offset))
    progress.mastery_levels["kp1"] = 1.0
    state = RepetitionState(next_review_at=t0 + 100)
    progress.repetition_states["kp1"] = state
    progress.review_queue = [
        ReviewTask(
            id="r1",
            knowledge_point_id="kp1",
            knowledge_type=KnowledgeType.MEMORY,
            due_at=t0 + 4,
            priority=1,
            state=state,
            forgetting_risk=0.9,
        )
    ]

    history = policy.mastery_transition_history(progress, learner_id="u1")
    kinds = [entry["transition_kind"] for entry in history]
    # The history explains the flip instead of hiding it: mastered first, the
    # review came due mid-replay, and the live state agrees with the tail.
    assert "mastered" in [entry["adaptive_state_after"] for entry in history]
    assert "needs_review" in [entry["adaptive_state_after"] for entry in history]
    due_index = kinds.index("review_due")
    assert history[due_index]["previous_state"] == "mastered"
    assert history[due_index]["adaptive_state_after"] == "needs_review"
    assert history[-1]["adaptive_state_after"] == policy.adaptive_state(
        progress, progress.modules[0].knowledge_points[0]
    )
    # No "restored" transition may appear: the review has not been paid yet.
    assert "restored" not in kinds


def test_learner_claim_is_a_trigger_with_its_own_stream():
    t0 = time.time()
    progress = _progress()
    override = LearnerMasteryOverride(
        knowledge_point_id="kp1", note="Self-assessed: confident.", created_at=t0 + 5
    )
    progress.learner_mastery_overrides["kp1"] = override

    history = policy.mastery_transition_history(progress, learner_id="u1")

    assert len(history) == 1
    assert history[0]["trigger"] == "learner_claim"
    assert history[0]["result"] == "claimed"
    assert history[0]["adaptive_state_after"] in {"developing", "proficient", "mastered"}


# ---------------------------------------------------------------------------
# Provenance limits
# ---------------------------------------------------------------------------


def test_courseless_paths_carry_empty_course_and_revision_ids():
    progress = _progress()
    progress.quiz_attempts.append(_attempt("kp1", True, timestamp=time.time()))

    history = policy.mastery_transition_history(progress, learner_id="u1")
    assert history[0]["learner_id"] == "u1"
    # Nothing in this product keys a path to a course; inventing a link would
    # be a false claim of provenance.
    assert history[0]["course_id"] == ""
    assert history[0]["revision_id"] == ""


def test_evidence_for_an_objective_no_longer_on_the_path_is_skipped():
    progress = _progress()
    progress.modules[0].knowledge_points = [_kp("other")]
    progress.knowledge_types["other"] = KnowledgeType.MEMORY
    progress.quiz_attempts.append(_attempt("ghost", True, timestamp=time.time()))
    progress.mastery_levels["ghost"] = 1.0

    history = policy.mastery_transition_history(progress, learner_id="u1")
    # The attempt stays in the authoritative records; the map simply has no
    # place to hang a transition for it.
    assert history == []
    assert len(progress.quiz_attempts) == 1


# ---------------------------------------------------------------------------
# Dashboard wiring
# ---------------------------------------------------------------------------


def test_learning_dashboard_surfaces_objective_and_history(monkeypatch, tmp_path):
    """The dashboard projection exposes the enumerated objective list and the
    derived transition history together, and can be called twice."""
    from deeptutor.learning import adaptive

    moment = time.time()
    progress = _progress(book_id="p1")
    progress.quiz_attempts.append(_attempt("kp1", True, timestamp=moment))
    progress.quiz_attempts.append(_attempt("kp1", True, timestamp=moment + 1))
    progress.quiz_attempts.append(_attempt("kp1", True, timestamp=moment + 2))
    progress.mastery_levels["kp1"] = 1.0

    real_store = type(
        "FakeStore",
        (),
        {"list_all": staticmethod(lambda: ["p1"]), "load": staticmethod(lambda path_id: progress)},
    )()
    from deeptutor.learning import storage as storage_module

    monkeypatch.setattr(storage_module, "LearningStore", lambda: real_store)

    dashboard = adaptive.learning_dashboard(learner_id="u1")
    assert dashboard["objectives"], "the objective list must be enumerated"
    objective = dashboard["objectives"][0]
    assert objective["objective_id"] == "kp1"
    assert objective["objective_name"] == "Objective kp1"
    assert objective["module_id"] == "m1"
    assert objective["adaptive_state"]
    assert "threshold" in objective
    assert objective["unmet_prerequisite_ids"] == []

    assert dashboard["mastery_history"], "the transition history must be surfaced"
    entry = dashboard["mastery_history"][0]
    assert entry["path_id"] == "p1"
    assert entry["learner_id"] == "u1"
    assert entry["transition_kind"]
    assert entry["policy_version"]

    # The projection owns no state: regenerating it returns the same story.
    again = adaptive.learning_dashboard(learner_id="u1")
    assert again["objectives"] == dashboard["objectives"]
    assert again["mastery_history"] == dashboard["mastery_history"]
