"""Route-level HTTP concurrency for Guided Practice answers.

The service-layer idempotency of ``grade_interaction`` was verified in Phase
4.25.1. This file drives the real answer route instead: several independent
HTTP connections submit for the same session at the same moment, over one
SQLite database, and the committed result must be single.

The route is mounted exactly as production mounts it
(``/api/mastery-paths/practice``) and resolves its store through
``mastery_path.get_learning_service()``. Authentication is applied by the
application's middleware (covered by the cross-user tests elsewhere); this file
exercises the route's transaction behaviour, which is what the concurrency
requirement targets.
"""

from __future__ import annotations

import random
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _app() -> tuple[FastAPI, str, str]:
    from deeptutor.api.routers import mastery_practice
    from deeptutor.learning.models import (
        KnowledgePoint,
        LearningModule,
        LearningProgress,
        PendingOption,
        PracticeItem,
    )
    from deeptutor.learning.practice import _fresh_pending, _item_template
    from deeptutor.learning.service import LearningService
    from deeptutor.learning.storage import LearningStore

    item = PracticeItem(
        item_id="item-1",
        knowledge_point_id="kp1",
        prompt="Which statement is correct?",
        options=[
            PendingOption(label="A", body="The leaf stores glucose."),
            PendingOption(label="B", body="The leaf stores nitrogen."),
        ],
        expected_label="A",
        explanation="Photosynthesis stores sugar.",
    )
    import uuid

    path_id = f"concurrent-{uuid.uuid4().hex[:8]}"
    progress = LearningProgress(
        book_id=path_id,
        name="Concurrency goal",
        modules=[
            LearningModule(
                id="m1",
                name="Plants",
                order=0,
                knowledge_points=[
                    KnowledgePoint(
                        id="kp1", name="Photosynthesis", type="memory", module_id="m1"
                    )
                ],
            )
        ],
        current_module_id="m1",
        practice_items=[item],
    )
    store = LearningStore()
    store.save(progress)
    service = LearningService(store)
    _progress, interaction, _created = service.register_question(
        path_id,
        _fresh_pending(_item_template(progress, item), random.Random(7)),
        session_id="practice:concurrent",
    )

    app = FastAPI()
    app.include_router(mastery_practice.router, prefix="/api/mastery-paths/practice")
    return app, path_id, interaction.interaction_id


def _answer(client: TestClient, path_id: str, session_id: str, answer: str):
    return client.post(
        f"/api/mastery-paths/practice/sessions/{path_id}/{session_id}/answer",
        json={"answer": answer},
    )


def _graded_attempts(path_id: str):
    from deeptutor.learning.storage import LearningStore

    progress = LearningStore().load(path_id)
    assert progress is not None
    return progress, [attempt for attempt in progress.quiz_attempts if not attempt.voided]


def test_concurrent_answers_commit_once(mu_isolated_root, monkeypatch):
    app, path_id, session_id = _app()

    responses: dict[int, object] = {}
    errors: list[BaseException] = []
    barrier = threading.Barrier(4)
    clients = [TestClient(app) for _ in range(4)]
    answers = ["A", "A", "B", "A"]

    def worker(index: int) -> None:
        try:
            barrier.wait(timeout=20)
            responses[index] = _answer(clients[index], path_id, session_id, answers[index])
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not errors, errors
    assert len(responses) == 4
    statuses = sorted(response.status_code for response in responses.values())  # type: ignore[attr-defined]
    assert all(status in (200, 409) for status in statuses), statuses
    assert any(status == 200 for status in statuses), statuses

    # Exactly one logical attempt and one evidence row, whatever the timing.
    progress, graded = _graded_attempts(path_id)
    assert len(graded) == 1, graded
    assert len(progress.learning_evidence) == 1, progress.learning_evidence

    labels = [
        response.json()["feedback"]["learner_label"]  # type: ignore[attr-defined]
        for response in responses.values()
        if response.status_code == 200  # type: ignore[attr-defined]
    ]
    assert labels and all(label == labels[0] for label in labels), labels


def test_losing_requests_never_overwrite_the_commit(mu_isolated_root, monkeypatch):
    """A late conflicting submission cannot change the stored outcome."""

    app, path_id, session_id = _app()
    client = TestClient(app)

    first = _answer(client, path_id, session_id, "A")
    assert first.status_code == 200
    committed = first.json()["feedback"]

    late = _answer(client, path_id, session_id, "B")
    assert late.status_code in (200, 409)
    if late.status_code == 200:
        payload = late.json()["feedback"]
        assert payload["learner_label"] == committed["learner_label"]
        assert payload["outcome"] == committed["outcome"]
        assert payload["mastery"]["attempts"] == committed["mastery"]["attempts"]

    progress, graded = _graded_attempts(path_id)
    assert len(graded) == 1, graded
    assert progress.mastery_levels.get("kp1") is not None

    # Reopening a fresh store sees the same committed result.
    from deeptutor.learning.storage import LearningStore

    again = LearningStore().load(path_id)
    assert again is not None
    assert again.repetition_states.keys() == progress.repetition_states.keys()
    assert [attempt.question_id for attempt in again.quiz_attempts] == [
        attempt.question_id for attempt in progress.quiz_attempts
    ]
