"""HTTP contract of Adaptive Practice & Review (single-learner store)."""

from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers.mastery_practice import router
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.learning.tests.test_practice import (
    EXPLANATION,
    PATH,
    _make_due,
    _make_path,
    _question,
    _seed_bank,
)

BASE = "/api/mastery-paths/practice"


@pytest.fixture
def service(tmp_path):
    return LearningService(LearningStore(root=tmp_path))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "deeptutor.api.routers.mastery_path.LearningStore",
        lambda root=None: LearningStore(root=tmp_path),
    )
    app = FastAPI()
    app.include_router(router, prefix=BASE)
    return TestClient(app)


def _wrong_label(session: dict) -> str:
    # The seeded questions' key is whichever label carries "x = 2".
    return next(o["label"] for o in session["question"]["options"] if o["body"] != "x = 2")


def _right_label(session: dict) -> str:
    return next(o["label"] for o in session["question"]["options"] if o["body"] == "x = 2")


def test_empty_queue_is_a_200_with_no_session(client, service):
    _make_path(service)
    overview = client.get(f"{BASE}/overview").json()
    assert overview["due_count"] == 0 and overview["recommended"] is None

    started = client.post(f"{BASE}/start", json={})
    assert started.status_code == 200
    assert started.json() == {
        "session": None,
        "empty_reason": "nothingToPractice",
        "due_count": 0,
    }


def test_due_review_start_answer_feedback_and_schedule(client, service):
    _make_path(service)
    _seed_bank(service, results=(True,))
    _make_due(service)

    overview = client.get(f"{BASE}/overview").json()
    assert overview["due_count"] == 1 and overview["due"][0]["objective_id"] == "kp1"

    session = client.post(f"{BASE}/start", json={}).json()["session"]
    assert session["kind"] == "due_review"
    assert session["status"] == "awaiting_answer"
    raw = json.dumps(session)
    assert EXPLANATION not in raw and "expected_answer" not in raw

    # Reloading the page resumes the same unanswered question without a key.
    fetched = client.get(f"{BASE}/sessions/{PATH}/{session['session_id']}").json()
    assert fetched["question"] == session["question"]
    assert "feedback" not in fetched

    wrong = client.post(
        f"{BASE}/sessions/{PATH}/{session['session_id']}/answer",
        json={"answer": _wrong_label(session)},
    )
    assert wrong.status_code == 200
    feedback = wrong.json()["feedback"]
    assert feedback["outcome"] == "incorrect"
    assert feedback["explanation"] == EXPLANATION
    assert feedback["review"]["next_review_at"] is not None

    # The result is retrievable, identical, afterwards (and a retry is a replay).
    again = client.post(
        f"{BASE}/sessions/{PATH}/{session['session_id']}/answer",
        json={"answer": _right_label(session)},
    ).json()["feedback"]
    assert again["replayed"] is True and again["outcome"] == "incorrect"
    stored = client.get(f"{BASE}/sessions/{PATH}/{session['session_id']}").json()
    assert stored["feedback"]["outcome"] == "incorrect"

    # Retry the objective: a fresh question, now at the smaller step.
    retry = client.post(
        f"{BASE}/start",
        json={
            "path_id": PATH,
            "objective_id": "kp1",
            "previous_path_id": PATH,
            "previous_session_id": session["session_id"],
        },
    ).json()["session"]
    assert retry["session_id"] != session["session_id"]
    assert retry["difficulty"]["requested"] == "foundation"
    right = client.post(
        f"{BASE}/sessions/{PATH}/{retry['session_id']}/answer",
        json={"answer": _right_label(retry)},
    ).json()
    assert right["feedback"]["outcome"] == "correct"
    assert right["feedback"]["mastery"]["attempts"] == 3


def test_validation_errors_and_missing_sessions(client, service):
    _make_path(service)
    _seed_bank(service, results=(False,))
    session = client.post(f"{BASE}/start", json={}).json()["session"]
    answer_url = f"{BASE}/sessions/{PATH}/{session['session_id']}/answer"

    assert client.post(answer_url, json={}).status_code == 422
    assert client.post(answer_url, json={"answer": ""}).status_code == 422
    assert client.post(answer_url, json={"answer": "x" * 2001}).status_code == 422
    assert client.post(answer_url, json={"answer": "which one?"}).status_code == 422
    assert client.post(f"{BASE}/start", json={"path_id": PATH}).status_code == 422

    assert client.get(f"{BASE}/sessions/{PATH}/practice:nope").status_code == 404
    assert client.get(f"{BASE}/sessions/{PATH}/bad id!").status_code == 404
    assert (
        client.post(f"{BASE}/start", json={"path_id": PATH, "objective_id": "missing"}).status_code
        == 404
    )


def test_expired_session_is_gone(client, service):
    _make_path(service)
    _seed_bank(service, results=(False,))
    session = client.post(f"{BASE}/start", json={}).json()["session"]
    service.abandon_active_question(PATH)

    assert client.get(f"{BASE}/sessions/{PATH}/{session['session_id']}").status_code == 410
    assert (
        client.post(
            f"{BASE}/sessions/{PATH}/{session['session_id']}/answer", json={"answer": "A"}
        ).status_code
        == 410
    )


def test_a_tutor_question_blocks_selected_practice_with_409(client, service):
    _make_path(service)
    _seed_bank(service, results=(False,))
    service.register_question(PATH, _question(prompt="tutor"), session_id="chat-1")

    blocked = client.post(f"{BASE}/start", json={"path_id": PATH, "objective_id": "kp1"})
    assert blocked.status_code == 409
    assert client.post(f"{BASE}/start", json={}).json()["empty_reason"] == "pendingElsewhere"


def test_changed_source_blocks_grading_without_saving(client, service, monkeypatch):
    _make_path(service)
    _seed_bank(service, results=(False,))
    session = client.post(f"{BASE}/start", json={}).json()["session"]
    count = len(service.store.load(PATH).quiz_attempts)

    from deeptutor.learning.lesson_evidence import LessonUnavailable

    def changed(*_args, **_kwargs):
        raise LessonUnavailable("The selected sources or their index changed.")

    monkeypatch.setattr("deeptutor.learning.semantic_assessment.validate_question", changed)
    response = client.post(
        f"{BASE}/sessions/{PATH}/{session['session_id']}/answer",
        json={"answer": _wrong_label(session)},
    )
    assert response.status_code == 409
    assert "No grade was saved" in response.json()["detail"]["message"]
    assert response.json()["detail"]["code"] == "unavailable"
    assert len(service.store.load(PATH).quiz_attempts) == count
