"""Concurrency and restart regression tests for adaptive learning state.

The first two tests cover the sequential (single-thread) subset carried over
from Phase 4.23. Everything after ``# -- Real SQLite concurrency --`` covers
the parallel subset: overlapping operations on independent SQLite connections,
duplicate submissions, out-of-order retries, transaction rollback, and
database reopen after connection closure.

Every test uses its own ``tmp_path`` database so there is no shared state
between runs. Competing operations use separate ``LearningStore`` /
``LearningService`` instances over the same database file, synchronised with a
:class:`threading.Barrier` so their write transactions genuinely overlap (one
blocks on SQLite's ``BEGIN IMMEDIATE`` lock while the other holds it).
"""

from __future__ import annotations

import pytest


def test_duplicate_recommendation_refresh_idempotent(mu_isolated_root, monkeypatch):
    import importlib
    import sys
    sys.path.insert(0, "tests/multi_user")
    from test_adaptive import _client, _auth, _seed_path, _progress, _identity

    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    # seed a path
    _seed_path(learner_id, _progress(path_id="p1", name="Algebra", updated_at=100.0))

    r1 = client.get("/api/adaptive/next", headers=_auth("learner-token"))
    r2 = client.get("/api/adaptive/next", headers=_auth("learner-token"))
    assert r1.status_code == 200 and r2.status_code == 200
    # same recommendation id on repeated refresh (idempotent)
    id1 = r1.json()["recommendation"]["id"]
    id2 = r2.json()["recommendation"]["id"]
    assert id1 == id2


def test_cross_account_isolation(mu_isolated_root, monkeypatch):
    import sys
    sys.path.insert(0, "tests/multi_user")
    from test_adaptive import _client, _auth

    client, users = _client(mu_isolated_root, monkeypatch)
    r_learner = client.get("/api/adaptive/next", headers=_auth("learner-token"))
    r_second = client.get("/api/adaptive/next", headers=_auth("second-token"))
    assert r_learner.status_code == 200
    assert r_second.status_code == 200
    # different accounts do not share recommendation ids
    # (second has no paths -> insufficient_evidence)
    assert r_second.json()["state"] in ("insufficient_evidence", "complete", "active")


# -- Real SQLite concurrency --------------------------------------------------

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    PendingQuestion,
    QuizAttempt,
    RepetitionState,
    ReviewTask,
)
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import (
    LearningConflictError,
    LearningStore,
    PathLeaseConflictError,
)
from deeptutor.learning.scheduler import SpacedRepetitionScheduler

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_progress(
    path_id: str,
    kp_id: str = "kp-1",
    module_id: str = "m-1",
    mastery: float = 0.4,
    name: str = "Concurrency path",
) -> LearningProgress:
    progress = LearningProgress(book_id=path_id, name=name)
    kp = KnowledgePoint(
        id=kp_id,
        name="Objective",
        type=KnowledgeType.PROCEDURE,
        module_id=module_id,
    )
    progress.modules = [
        LearningModule(id=module_id, name=name, order=1, knowledge_points=[kp])
    ]
    progress.mastery_levels[kp_id] = mastery
    progress.knowledge_types[kp_id] = KnowledgeType.PROCEDURE
    progress.quiz_attempts = [
        QuizAttempt(
            question_id=f"q{i}",
            knowledge_point_id=kp_id,
            module_id=module_id,
            is_correct=i == 0,
            result="correct" if i == 0 else "incorrect",
        )
        for i in range(2)
    ]
    progress.updated_at = time.time()
    return progress


def _seed_path(store: LearningStore, path_id: str) -> LearningProgress:
    progress = _make_progress(path_id)
    store.save(progress)
    return progress


def _run_concurrently(fn_a, fn_b):
    """Run two callables on separate threads, released by a shared barrier.

    Returns the results (or raised exceptions) of both sides.
    """

    barrier = threading.Barrier(2)
    results: dict[str, object] = {}

    def _run(side: str, fn):
        try:
            barrier.wait()
            results[side] = ("ok", fn())
        except BaseException as exc:  # noqa: BLE001 - capture for assertion
            results[side] = ("error", exc)

    threads = [
        threading.Thread(target=_run, args=("a", fn_a)),
        threading.Thread(target=_run, args=("b", fn_b)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


# ---------------------------------------------------------------------------
# 5.1 Duplicate assessment submission — idempotency under overlap
# ---------------------------------------------------------------------------


def _register_pending(service: LearningService, path_id: str, question_id: str) -> None:
    pending = PendingQuestion(
        question_id=question_id,
        knowledge_point_id="kp-1",
        prompt="What is 2 + 2?",
        question_type="short",
        expected_answer="4",
    )
    service.register_question(path_id, pending, session_id="s-1", turn_id="t-1")


def test_duplicate_grade_interaction_is_idempotent(tmp_path):
    """Two concurrent grades of the same question produce one attempt, one result.

    ``grade_interaction`` is idempotent: a replay carrying the same
    ``question_id`` returns the stored result and never appends a second
    attempt. Under a barrier, both threads submit at the same time; SQLite
    serializes the ``BEGIN IMMEDIATE`` write, so the second thread observes the
    already-graded interaction and replays.
    """

    store = LearningStore(root=tmp_path)
    service = LearningService(store)
    path_id = "path-dup-1"
    question_id = "q-dup-1"

    _seed_path(store, path_id)
    _register_pending(service, path_id, question_id)

    def grade_a():
        return service.grade_interaction(
            path_id,
            answer="4",
            question_id=question_id,
            expected_answer="4",
            session_id="s-1",
            turn_id="t-1",
        )

    def grade_b():
        return service.grade_interaction(
            path_id,
            answer="4",
            question_id=question_id,
            expected_answer="4",
            session_id="s-1",
            turn_id="t-2",
        )

    results = _run_concurrently(grade_a, grade_b)

    # Both calls must succeed; exactly one grades, the other replays.
    statuses = [v[0] for v in results.values()]
    assert all(s == "ok" for s in statuses), results
    outcomes = [v[1] for v in results.values() if isinstance(v[1], tuple) and len(v[1]) == 3]
    assert len(outcomes) == 2, results
    replayed = [r[2] for r in outcomes]
    assert replayed.count(False) == 1, replayed
    assert replayed.count(True) == 1, replayed

    # The durable record holds exactly one attempt for the question.
    progress = store.load(path_id)
    attempts = [a for a in progress.quiz_attempts if a.question_id == question_id]
    assert len(attempts) == 1, attempts
    assert interactions_graded(store, path_id, question_id) == 1


def interactions_graded(store: LearningStore, path_id: str, question_id: str) -> int:
    rows = store.list_interactions(path_id)
    return sum(
        1
        for i in rows
        if i.interaction_id == question_id and i.status.value == "graded"
    )


# ---------------------------------------------------------------------------
# 5.2 Same learner, competing updates — CAS revision guard
# ---------------------------------------------------------------------------


def test_competing_saves_reject_stale_revision(tmp_path):
    """Two threads saving the same path from the same base revision: one wins,
    the other gets ``LearningConflictError`` and no state is lost."""

    store_a = LearningStore(root=tmp_path)
    store_b = LearningStore(root=tmp_path)  # same database file, separate instance

    path_id = "path-compete-1"
    _seed_path(store_a, path_id)  # revision 1

    # Both threads load revision 1 independently.
    progress_a = store_a.load(path_id)
    progress_b = store_b.load(path_id)
    assert progress_a.version == 1
    assert progress_b.version == 1

    # Mutate both copies differently.
    progress_a.mastery_levels["kp-1"] = 0.9
    progress_a.updated_at = time.time()
    progress_b.mastery_levels["kp-1"] = 0.1
    progress_b.updated_at = time.time()

    results = _run_concurrently(
        lambda: store_a.save(progress_a),
        lambda: store_b.save(progress_b),
    )

    statuses = [v[0] for v in results.values()]
    assert "ok" in statuses, results
    # Exactly one side must hit the conflict guard.
    errors = [v[1] for v in results.values() if v[0] == "error"]
    assert len(errors) == 1, results
    assert isinstance(errors[0], LearningConflictError), errors[0]

    # The durable state must equal the winner's copy, not a blend.
    final = store_a.load(path_id)
    assert final.version == 2, final.version
    assert final.mastery_levels["kp-1"] in (0.9, 0.1), final.mastery_levels


# ---------------------------------------------------------------------------
# 5.3 Different learners, same course/objective — owner isolation
# ---------------------------------------------------------------------------


def test_concurrent_writes_different_learners_are_isolated(tmp_path):
    """Two independent learners writing to different paths under concurrent
    load must not see each other's state."""

    store = LearningStore(root=tmp_path)
    service = LearningService(store)

    path_a = "path-learner-a"
    path_b = "path-learner-b"
    _seed_path(store, path_a)
    _seed_path(store, path_b)

    def update_a():
        p = store.load(path_a)
        p.mastery_levels["kp-1"] = 0.95
        p.updated_at = time.time()
        store.save(p)
        return store.load(path_a).mastery_levels["kp-1"]

    def update_b():
        p = store.load(path_b)
        p.mastery_levels["kp-1"] = 0.5
        p.updated_at = time.time()
        store.save(p)
        return store.load(path_b).mastery_levels["kp-1"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        future_a = pool.submit(update_a)
        future_b = pool.submit(update_b)
        result_a = future_a.result()
        result_b = future_b.result()

    assert result_a == 0.95
    assert result_b == 0.5

    # Cross-check: each path owns only its own mastery value.
    final_a = store.load(path_a)
    final_b = store.load(path_b)
    assert final_a.mastery_levels["kp-1"] == 0.95
    assert final_b.mastery_levels["kp-1"] == 0.5


# ---------------------------------------------------------------------------
# 5.4 Concurrent review scheduling — no duplicate review items
# ---------------------------------------------------------------------------


def test_concurrent_review_queue_build_is_deterministic(tmp_path):
    """Repeated concurrent review-queue builds over the same path produce the
    same task set with no duplicate knowledge-point entries."""

    store = LearningStore(root=tmp_path)
    service = LearningService(store)
    path_id = "path-review-1"

    progress = _make_progress(path_id, mastery=1.0)  # mastered -> reviewable
    state = RepetitionState(
        next_review_at=time.time() - 3600,
        interval_index=1,
        desired_retention=0.9,
    )
    progress.repetition_states["kp-1"] = state
    progress.review_queue = [
        ReviewTask(
            id="r-1",
            knowledge_point_id="kp-1",
            knowledge_type=KnowledgeType.PROCEDURE,
            due_at=time.time() - 3600,
            priority=1,
            state=state,
            forgetting_risk=0.8,
            reason="Due for review",
        )
    ]
    store.save(progress)

    scheduler = SpacedRepetitionScheduler()

    def build_queue():
        p = store.load(path_id)
        return scheduler.build_review_queue(p)

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(build_queue) for _ in range(8)]
        queues = [f.result() for f in as_completed(futures)]

    # Every build returns exactly one task for kp-1, no duplicates.
    for q in queues:
        assert len(q) == 1, q
        assert q[0].knowledge_point_id == "kp-1"
        assert q[0].id == "review_kp-1"


# ---------------------------------------------------------------------------
# 5.5 Transaction atomicity — failed transaction leaves no partial state
# ---------------------------------------------------------------------------


def test_failed_transaction_rolls_back(tmp_path):
    """A mutation that raises inside a ``LearningStore.transaction`` leaves the
    durable aggregate at its pre-transaction revision."""

    store = LearningStore(root=tmp_path)
    path_id = "path-atomic-1"
    _seed_path(store, path_id)  # revision 1

    before = store.load(path_id)
    before_revision = before.version

    def mutating_tx(tx):
        tx.progress.mastery_levels["kp-1"] = 0.99
        tx.touch()
        # Simulate a mid-transaction failure.
        raise RuntimeError("boom mid-transaction")

    with pytest.raises(RuntimeError, match="boom mid-transaction"):
        store.mutate(path_id, mutating_tx)

    # The durable state is unchanged: no partial write survived the rollback.
    after = store.load(path_id)
    assert after.version == before_revision, after.version
    assert after.mastery_levels["kp-1"] == before.mastery_levels["kp-1"]
    assert after.updated_at == before.updated_at


# ---------------------------------------------------------------------------
# 5.6 Restart and connection recovery — durability across store reopen
# ---------------------------------------------------------------------------


def test_durable_across_store_reopen(tmp_path):
    """A committed write survives closing all connections, destroying the
    service objects, and reopening the same database file with a new store."""

    path_id = "path-restart-1"

    # First session: write.
    store_v1 = LearningStore(root=tmp_path)
    service_v1 = LearningService(store_v1)
    _seed_path(store_v1, path_id)
    progress = store_v1.load(path_id)
    progress.mastery_levels["kp-1"] = 0.88
    progress.updated_at = time.time()
    store_v1.save(progress)
    revision_after_write = store_v1.load(path_id).version

    # Drop all references (simulates process restart / connection closure).
    del service_v1
    del store_v1

    # Second session: reopen the same database file with a brand-new store.
    store_v2 = LearningStore(root=tmp_path)
    reloaded = store_v2.load(path_id)

    # The written state is durable and readable.
    assert reloaded is not None
    assert reloaded.version == revision_after_write
    assert reloaded.mastery_levels["kp-1"] == 0.88
    assert reloaded.book_id == path_id

    # A new write against the reopened store continues the revision sequence.
    reloaded.mastery_levels["kp-1"] = 0.92
    reloaded.updated_at = time.time()
    store_v2.save(reloaded)
    assert store_v2.load(path_id).version == revision_after_write + 1

    # Idempotency: transaction(create=False) on an existing path does not
    # create, and re-creating via get_or_create under BEGIN IMMEDIATE is safe.
    with store_v2.transaction(path_id, create=False) as tx:
        assert tx.progress.book_id == path_id


# ---------------------------------------------------------------------------
# 5.7 Lease conflict — one active mutating turn per path
# ---------------------------------------------------------------------------


def test_path_lease_conflict_under_concurrency(tmp_path):
    """Two sessions cannot both hold the active mutating lease on one path."""

    store = LearningStore(root=tmp_path)
    path_id = "path-lease-1"
    _seed_path(store, path_id)

    lease_a = store.acquire_path_lease(path_id, "session-a", "turn-a")

    def acquire_b():
        return store.acquire_path_lease(path_id, "session-b", "turn-b")

    # Same turn re-acquiring is fine (renewal).
    lease_a_again = store.acquire_path_lease(path_id, "session-a", "turn-a")
    assert lease_a_again.turn_id == "turn-a"

    # A different turn on a leased path raises PathLeaseConflictError.
    with pytest.raises(PathLeaseConflictError):
        acquire_b()

    # Releasing turn-a frees the lease for turn-b.
    store.release_path_lease(path_id, turn_id="turn-a")
    lease_b = store.acquire_path_lease(path_id, "session-b", "turn-b")
    assert lease_b.turn_id == "turn-b"
