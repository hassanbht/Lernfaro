"""Submission ordering and concurrency for the assessment adapter.

The contract these hold: an older delayed request, or a retry of one already
accepted, must never become the learner's current answer. Ordering is decided
from the submission's own ``occurred_at`` and, for equal timestamps, from the
order in which the attempt log accepted it - never from the lexical accident of
an opaque id.

Every scenario is deterministic: timestamps are explicit and no test sleeps or
depends on scheduling luck. Assertions read the persisted Question Bank card and
the immutable attempt history, not an HTTP status.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

import deeptutor.services.session as session_module
from deeptutor.learning.assessment import (
    AssessmentRecord,
    RecordAssessmentError,
    record_assessment,
)
from deeptutor.services.session.sqlite_store import SQLiteSessionStore

SESSION = "session-1"
TURN = "turn-1"
QUESTION = "q-1"


def _record(**overrides) -> AssessmentRecord:
    values: dict = {
        "session_id": SESSION,
        "turn_id": TURN,
        "question_id": QUESTION,
        "question": "What is 2+2?",
        "result": "correct",
        "is_correct": True,
        "user_answer": "4",
        # No mastery linkage: this file is about ordering, not retention.
        "source": "deep_question",
        "assessment_type": "quiz",
    }
    values.update(overrides)
    return AssessmentRecord(**values)


def _store(tmp_path: Path, name: str = "ordering.db") -> SQLiteSessionStore:
    return SQLiteSessionStore(db_path=tmp_path / name)


def _use(monkeypatch: pytest.MonkeyPatch, store: SQLiteSessionStore) -> None:
    monkeypatch.setattr(session_module, "get_sqlite_session_store", lambda: store)


def _seed(store: SQLiteSessionStore, *, session_id: str = SESSION) -> None:
    asyncio.run(store.create_session(title="S", session_id=session_id))


def _card(store: SQLiteSessionStore, *, session_id: str = SESSION):
    return asyncio.run(store.find_notebook_entry(session_id, QUESTION, turn_id=TURN))


def _attempts(store: SQLiteSessionStore, *, session_id: str = SESSION):
    return asyncio.run(store.list_assessment_attempts(session_id, question_id=QUESTION))


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SQLiteSessionStore:
    instance = _store(tmp_path)
    _use(monkeypatch, instance)
    _seed(instance)
    return instance


def test_old_request_that_completes_last_cannot_overwrite_the_newer_answer(store, monkeypatch):
    """The older submission starts first but its commit lands after the newer one."""

    _use(monkeypatch, store)
    older = _record(
        attempt_id="old", user_answer="3", result="incorrect", is_correct=False, created_at=100.0
    )
    newer = _record(attempt_id="new", user_answer="4", created_at=200.0)

    async def run() -> None:
        await record_assessment(newer)
        # The delayed request arrives and completes only afterwards.
        await record_assessment(older)

    asyncio.run(run())

    card = _card(store)
    assert card["user_answer"] == "4"
    assert card["result"] == "correct"
    assert [item["attempt_id"] for item in _attempts(store)] == ["old", "new"]


def test_newer_answer_is_accepted_while_the_older_request_is_pending(store, monkeypatch):
    """Both requests are in flight; the newer one must win whatever the order."""

    _use(monkeypatch, store)
    older = _record(
        attempt_id="old", user_answer="3", result="incorrect", is_correct=False, created_at=100.0
    )
    newer = _record(attempt_id="new", user_answer="4", created_at=200.0)

    async def run() -> None:
        await asyncio.gather(record_assessment(newer), record_assessment(older))

    asyncio.run(run())

    card = _card(store)
    assert card["user_answer"] == "4"
    assert len(_attempts(store)) == 2


def test_equal_timestamps_resolve_by_acceptance_order_not_by_id(store):
    """A tie must not be decided by an opaque id.

    ``"zzz"`` sorts after ``"aaa"``, but it was accepted first, so the later
    accepted submission is the current one. Before the fix the id decided this,
    which meant an id could rewind the card.
    """

    first = _record(
        attempt_id="zzz", user_answer="3", result="incorrect", is_correct=False, created_at=100.0
    )
    second = _record(attempt_id="aaa", user_answer="4", created_at=100.0)

    asyncio.run(record_assessment(first))
    asyncio.run(record_assessment(second))

    card = _card(store)
    assert card["user_answer"] == "4", "the later accepted submission is the current answer"


def test_retry_of_an_accepted_submission_is_idempotent(store):
    record = _record(attempt_id="same", user_answer="4", created_at=100.0)
    first = asyncio.run(record_assessment(record))
    retry = asyncio.run(record_assessment(record))

    assert first.attempt_recorded is True
    assert retry.attempt_recorded is False
    assert retry.upserted is False
    assert len(_attempts(store)) == 1
    assert _card(store)["user_answer"] == "4"


def test_duplicate_delivery_does_not_duplicate_history_or_rewind(store):
    older = _record(
        attempt_id="old", user_answer="3", result="incorrect", is_correct=False, created_at=100.0
    )
    newer = _record(attempt_id="new", user_answer="4", created_at=200.0)

    asyncio.run(record_assessment(older))
    asyncio.run(record_assessment(newer))
    asyncio.run(record_assessment(older))
    asyncio.run(record_assessment(newer))

    assert [item["attempt_id"] for item in _attempts(store)] == ["old", "new"]
    assert _card(store)["user_answer"] == "4"


def test_explicit_correction_after_an_older_answer_becomes_current(store):
    wrong = _record(
        attempt_id="a1", user_answer="3", result="incorrect", is_correct=False, created_at=100.0
    )
    correction = _record(attempt_id="a2", user_answer="4", created_at=300.0)

    asyncio.run(record_assessment(wrong))
    asyncio.run(record_assessment(correction))

    card = _card(store)
    assert card["user_answer"] == "4"
    assert [item["user_answer"] for item in _attempts(store)] == ["3", "4"]


def test_concurrent_submissions_for_the_same_question_converge_on_the_newest(store):
    submissions = [
        _record(
            attempt_id=f"a{index}",
            user_answer=str(10 + index),
            created_at=100.0 + index,
        )
        for index in range(4)
    ]

    async def run() -> None:
        await asyncio.gather(*(record_assessment(item) for item in reversed(submissions)))

    asyncio.run(run())

    assert _card(store)["user_answer"] == "13"
    assert len(_attempts(store)) == 4


def test_concurrent_submissions_for_separate_questions_stay_separate(store):
    async def run() -> None:
        await asyncio.gather(
            record_assessment(_record(attempt_id="q1", question_id="q-1", user_answer="1")),
            record_assessment(_record(attempt_id="q2", question_id="q-2", user_answer="2")),
        )

    asyncio.run(run())

    first = asyncio.run(store.find_notebook_entry(SESSION, "q-1", turn_id=TURN))
    second = asyncio.run(store.find_notebook_entry(SESSION, "q-2", turn_id=TURN))
    assert first["user_answer"] == "1"
    assert second["user_answer"] == "2"


def test_concurrent_submissions_from_separate_owners_do_not_cross(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    mine = _store(tmp_path, "mine.db")
    theirs = _store(tmp_path, "theirs.db")
    _seed(mine)
    _seed(theirs)

    async def run() -> None:
        _use(monkeypatch, mine)
        await record_assessment(_record(attempt_id="mine", user_answer="4"))
        _use(monkeypatch, theirs)
        await record_assessment(_record(attempt_id="theirs", user_answer="5"))

    asyncio.run(run())

    assert _card(mine)["user_answer"] == "4"
    assert _card(theirs)["user_answer"] == "5"
    assert [item["attempt_id"] for item in _attempts(mine)] == ["mine"]
    assert [item["attempt_id"] for item in _attempts(theirs)] == ["theirs"]


def test_an_interrupted_projection_leaves_no_attempt_behind(store, monkeypatch):
    def fail_projection(*_args, **_kwargs):
        raise RuntimeError("projection failed")

    healthy = store._upsert_notebook_entries_in_conn
    monkeypatch.setattr(store, "_upsert_notebook_entries_in_conn", fail_projection)
    with pytest.raises(RecordAssessmentError):
        asyncio.run(record_assessment(_record(attempt_id="interrupted")))

    monkeypatch.setattr(store, "_upsert_notebook_entries_in_conn", healthy)
    assert _attempts(store) == []
    assert asyncio.run(store.list_notebook_entries(session_id=SESSION))["total"] == 0

    # A retry after the failed write is a first write, not a duplicate.
    outcome = asyncio.run(record_assessment(_record(attempt_id="interrupted")))
    assert outcome.attempt_recorded is True
    assert _card(store)["user_answer"] == "4"


def test_a_stale_retry_after_a_restart_cannot_rewind_the_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Durability decides this: a new process reads the accepted history."""

    first_process = _store(tmp_path, "restart.db")
    _seed(first_process)
    _use(monkeypatch, first_process)
    older = _record(
        attempt_id="old", user_answer="3", result="incorrect", is_correct=False, created_at=100.0
    )
    newer = _record(attempt_id="new", user_answer="4", created_at=200.0)
    asyncio.run(record_assessment(older))
    asyncio.run(record_assessment(newer))

    # A second store over the same file is what a restarted worker sees.
    restarted = SQLiteSessionStore(db_path=tmp_path / "restart.db")
    _use(monkeypatch, restarted)
    retry = asyncio.run(record_assessment(older))

    assert retry.attempt_recorded is False
    card = asyncio.run(restarted.find_notebook_entry(SESSION, QUESTION, turn_id=TURN))
    assert card["user_answer"] == "4"
    assert [item["attempt_id"] for item in _attempts(restarted)] == ["old", "new"]
