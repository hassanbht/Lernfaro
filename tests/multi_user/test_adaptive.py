"""Adaptive learning: rules, lifecycle, persistence and authorization.

Two layers are exercised here. The rule layer is pure: a ``LearningProgress``
goes in, one candidate comes out, and the same evidence must always produce the
same advice. The service layer runs over HTTP with real accounts, a real
per-learner mastery store and real guardian relationships, because every
interesting failure there is a cross-account or stale-evidence one.
"""

from __future__ import annotations

import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.learning import adaptive
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    QuizAttempt,
    RepetitionState,
    ReviewTask,
)


# --------------------------------------------------------------------------
# Rule layer
# --------------------------------------------------------------------------


def _progress(
    *,
    path_id: str = "p1",
    name: str = "Algebra",
    mastery: float = 0.4,
    attempts: int = 3,
    modules: bool = True,
    due_review: bool = False,
    updated_at: float = 100.0,
) -> LearningProgress:
    progress = LearningProgress(book_id=path_id, name=name)
    if modules:
        kp = KnowledgePoint(
            id="kp1",
            name="Linear equations",
            type=KnowledgeType.PROCEDURE,
            module_id="m1",
        )
        progress.modules = [
            LearningModule(id="m1", name=name, order=1, knowledge_points=[kp])
        ]
        progress.mastery_levels["kp1"] = mastery
        progress.quiz_attempts = [
            QuizAttempt(
                question_id=f"q{index}",
                knowledge_point_id="kp1",
                is_correct=index == 0,
                mastery_estimate=mastery,
            )
            for index in range(attempts)
        ]
        if due_review:
            # Since upstream v1.7.0 (HKUDS 3ce2937c) only an objective that cleared
            # its mastery gate is reviewable.
            progress.mastery_levels["kp1"] = 1.0
            state = RepetitionState(next_review_at=time.time() - 3600, interval_index=1)
            progress.repetition_states["kp1"] = state
            progress.review_queue = [
                ReviewTask(
                    id="r1",
                    knowledge_point_id="kp1",
                    knowledge_type=KnowledgeType.PROCEDURE,
                    due_at=time.time() - 3600,
                    priority=1,
                    state=state,
                    forgetting_risk=0.8,
                    reason="Due for review",
                )
            ]
    progress.updated_at = updated_at
    return progress


def test_practice_advice_is_grounded_in_the_gate_and_counts_attempts():
    evidence = adaptive.path_evidence(_progress(mastery=0.4, attempts=3))

    assert evidence is not None
    assert evidence["type"] == adaptive.TYPE_PRACTICE
    assert evidence["reason_key"] == "practiceAfterMistakes"
    assert evidence["confidence"] == "supported"
    assert evidence["mastery"] == 0.4
    assert evidence["threshold"] == 0.9
    assert evidence["attempts"] == 3
    assert evidence["incorrect_attempts"] == 2
    assert "mastery_gate" in evidence["sources"]
    assert "quiz_attempts" in evidence["sources"]
    # The advice names a real objective from the path, not a fabricated topic.
    assert evidence["kp_id"] == "kp1"
    assert evidence["path_id"] == "p1"


def test_a_single_attempt_is_reported_as_limited_evidence():
    evidence = adaptive.path_evidence(_progress(mastery=0.4, attempts=1))

    assert evidence is not None
    assert evidence["reason_key"] == "practiceBelowGate"
    # One observation is not a pattern: the wording and the confidence say so.
    assert evidence["confidence"] == "limited"
    assert evidence["attempts"] == 1


def test_a_finished_path_yields_no_advice_and_the_complete_state_is_explicit():
    assert adaptive.path_evidence(_progress(mastery=0.95)) is None

    finished = adaptive.decide([], finished=1)
    assert finished["state"] == adaptive.STATE_COMPLETE
    assert finished["candidate"]["reason_key"] == "allPathsComplete"

    empty = adaptive.decide([])
    assert empty["state"] == adaptive.STATE_INSUFFICIENT
    assert empty["reason_key"] == "noActivePaths"


def test_due_review_outranks_other_work():
    reviewing = adaptive.path_evidence(_progress(path_id="review", due_review=True))
    practising = adaptive.path_evidence(_progress(path_id="practice", updated_at=10_000.0))

    decision = adaptive.decide([practising, reviewing])
    assert decision["candidate"]["path_id"] == "review"
    assert decision["candidate"]["type"] == adaptive.TYPE_REVIEW
    assert decision["candidate"]["reason_key"] == "reviewDue"


def test_guardian_focus_changes_which_path_is_first_not_the_evidence():
    plain = adaptive.path_evidence(_progress(path_id="a", updated_at=10_000.0))
    focused = adaptive.path_evidence(
        _progress(path_id="b", updated_at=1.0), guardian_focus=True
    )

    decision = adaptive.decide([plain, focused])
    chosen = decision["candidate"]

    assert chosen["path_id"] == "b"
    assert "guardian_focus" in chosen["sources"]
    # The focus moved the ranking and nothing else: the same measured mastery
    # and the same threshold as the identical, unfocused path.
    assert chosen["mastery"] == plain["mastery"] == 0.4
    assert chosen["threshold"] == plain["threshold"] == 0.9
    assert chosen["kp_id"] == plain["kp_id"] == "kp1"


def test_identical_evidence_produces_identical_advice():
    first = adaptive.decide([adaptive.path_evidence(_progress(path_id="x"))])
    second = adaptive.decide([adaptive.path_evidence(_progress(path_id="x"))])
    assert first == second

    # Equal timestamps are broken by id, so two identical requests cannot swap
    # order between page loads.
    left = adaptive.path_evidence(_progress(path_id="left", updated_at=5.0))
    right = adaptive.path_evidence(_progress(path_id="right", updated_at=5.0))
    assert adaptive.decide([right, left])["candidate"]["path_id"] == "left"


def test_dismissal_silences_one_objective_and_one_kind_only():
    practising = adaptive.path_evidence(_progress(path_id="p1", due_review=False))
    key = adaptive.dismissal_key(practising)

    suppressed = adaptive.decide([practising], dismissed=[key])
    assert suppressed["state"] == adaptive.STATE_INSUFFICIENT
    assert suppressed["reason_key"] == "dismissedRecently"
    assert suppressed["candidate"] is None

    # The spaced-repetition review for the same objective is a different kind of
    # advice and must survive the dismissal.
    reviewing = adaptive.path_evidence(_progress(path_id="p1", due_review=True))
    assert adaptive.dismissal_key(reviewing) != key
    assert adaptive.decide([reviewing], dismissed=[key])["candidate"]["type"] == (
        adaptive.TYPE_REVIEW
    )


def test_missing_evidence_is_reported_not_scored_as_zero():
    decision = adaptive.decide([], unavailable=["mastery"])
    assert decision["state"] == adaptive.STATE_INSUFFICIENT
    assert decision["reason_key"] == "evidenceUnavailable"
    # No candidate means no mastery number was invented, not a zero.
    assert decision["candidate"] is None


def test_outline_without_objectives_asks_for_the_outline():
    evidence = adaptive.path_evidence(_progress(modules=False))
    assert evidence is not None
    assert evidence["type"] == adaptive.TYPE_CONTINUE
    assert evidence["reason_key"] == "outlineMissing"
    assert evidence["route_mode"] == "outline"


def test_outcome_reflects_measured_mastery_change():
    record = {
        "path_id": "p1",
        "kp_id": "kp1",
        "evidence": {"mastery": 0.4, "attempts": 2},
    }
    improved = adaptive.outcome_for(
        record, [{"path_id": "p1", "kp_id": "kp1", "mastery": 0.7, "attempts": 5}]
    )
    assert improved["change"] == "improved"
    assert improved["attempts_added"] == 3

    unchanged = adaptive.outcome_for(
        record, [{"path_id": "p1", "kp_id": "kp1", "mastery": 0.42, "attempts": 2}]
    )
    assert unchanged["change"] == "unchanged"

    declined = adaptive.outcome_for(
        record, [{"path_id": "p1", "kp_id": "kp1", "mastery": 0.1, "attempts": 4}]
    )
    assert declined["change"] == "declined"

    # The learner moved to a different objective: that is supersession, not a
    # measurable outcome for the advice that was given.
    assert (
        adaptive.outcome_for(
            record, [{"path_id": "p1", "kp_id": "kp2", "mastery": 0.2, "attempts": 1}]
        )
        is None
    )


def test_a_dismissed_before_any_evidence_advice_carries_no_private_content():
    evidence = adaptive.path_evidence(_progress())
    assert evidence is not None
    decision = adaptive.decide([evidence])
    record_text = json.dumps(decision)

    # Only identifiers, names and numbers: never an answer, a model message or
    # a stored feedback note.
    assert "Linear equations" in record_text
    assert "answer" not in record_text
    assert "Correct option" not in record_text
    for field in ("user_answer", "feedback", "explanation"):
        assert field not in decision["candidate"]


# --------------------------------------------------------------------------
# Service layer
# --------------------------------------------------------------------------


def _identity(user_id: str, username: str):
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user

    return CurrentUser(
        id=user_id,
        username=username,
        role="user",
        scope=scope_for_user(user_id, is_admin=False),
    )


def _seed_path(user_id: str, progress: LearningProgress) -> None:
    from deeptutor.learning.storage import LearningStore
    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(user_id, user_id)):
        LearningStore().save(progress)


def _clear_objective(user_id: str, path_id: str = "p1", mastery: float = 1.0) -> None:
    """Record real progress on an existing path, as the learning service does.

    Goes through load-modify-save so the store's revision check stays honest;
    writing a freshly built aggregate would be a different path, not an update.
    """

    from deeptutor.learning.storage import LearningStore
    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(user_id, user_id)):
        store = LearningStore()
        progress = store.load(path_id)
        progress.mastery_levels["kp1"] = mastery
        progress.quiz_attempts.append(
            QuizAttempt(
                question_id="q-cleared",
                knowledge_point_id="kp1",
                is_correct=True,
                mastery_estimate=mastery,
            )
        )
        progress.updated_at = time.time()
        store.save(progress)


def _client(mu_isolated_root, monkeypatch) -> tuple[TestClient, dict]:
    from deeptutor.api.routers import adaptive as adaptive_router
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.api.routers import guardian as guardian_router
    from deeptutor.api.routers import multi_user as multi_user_router
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import TokenPayload, hash_password

    # The first stored account is promoted to administrator, so the operator is
    # created first and the guardian afterwards stays an ordinary account.
    save_user("root", hash_password("root-password"), role="admin")
    guardian = save_user("guardian", hash_password("guardian-password"))
    learner = save_user("learner", hash_password("learner-password"), preset="learner")
    second = save_user("learner2", hash_password("learner2-password"), preset="learner")
    tokens = {
        "guardian-token": TokenPayload(
            username="guardian", role="user", user_id=guardian["id"]
        ),
        "learner-token": TokenPayload(username="learner", role="user", user_id=learner["id"]),
        "second-token": TokenPayload(
            username="learner2", role="user", user_id=second["id"]
        ),
    }
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))
    monkeypatch.setattr(multi_user_router, "POCKETBASE_ENABLED", False)

    app = FastAPI()
    app.include_router(adaptive_router.router, prefix="/api/adaptive")
    app.include_router(guardian_router.router, prefix="/api/multi-user")
    return TestClient(app), {"guardian": guardian, "learner": learner, "second": second}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_one_stable_recommendation_per_learner_with_no_cross_account_access(
    mu_isolated_root, monkeypatch
):
    client, users = _client(mu_isolated_root, monkeypatch)
    _seed_path(users["learner"]["id"], _progress(attempts=3))

    first = client.get("/api/adaptive/next", headers=_auth("learner-token"))
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["state"] == "active"
    assert body["policy_version"] == adaptive.POLICY_VERSION
    assert body["recommendation"]["status"] == "presented"
    assert body["recommendation"]["reason_key"] == "practiceAfterMistakes"
    assert body["learner"]["id"] == users["learner"]["id"]

    # Presenting again keeps one record: no duplicate prompt on a refresh.
    again = client.get("/api/adaptive/next", headers=_auth("learner-token"))
    assert again.status_code == 200
    assert again.json()["recommendation"]["id"] == body["recommendation"]["id"]
    assert again.json()["recommendation"]["created_at"] == body["recommendation"]["created_at"]

    # A learner with no goal gets an honest state, not somebody else's advice.
    empty = client.get("/api/adaptive/next", headers=_auth("second-token"))
    assert empty.status_code == 200
    assert empty.json()["state"] == "insufficient_evidence"
    assert empty.json()["recommendation"] is None
    assert empty.json()["reason_key"] == "noActivePaths"

    # Another account's recommendation id is indistinguishable from a missing one.
    stolen = body["recommendation"]["id"]
    assert (
        client.post(
            f"/api/adaptive/recommendations/{stolen}/accept", headers=_auth("second-token")
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/adaptive/recommendations/{stolen}/dismiss", headers=_auth("second-token")
        ).status_code
        == 404
    )
    assert client.get("/api/adaptive/next", headers=_auth("anonymous-token")).status_code == 401


def test_accept_then_dismiss_and_invalid_transitions(mu_isolated_root, monkeypatch):
    client, users = _client(mu_isolated_root, monkeypatch)
    _seed_path(users["learner"]["id"], _progress(attempts=3))
    recommendation = client.get(
        "/api/adaptive/next", headers=_auth("learner-token")
    ).json()["recommendation"]

    accepted = client.post(
        f"/api/adaptive/recommendations/{recommendation['id']}/accept",
        headers=_auth("learner-token"),
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["recommendation"]["status"] == "accepted"
    assert accepted.json()["recommendation"]["responded_at"]

    # Idempotent, not a second transition.
    repeated = client.post(
        f"/api/adaptive/recommendations/{recommendation['id']}/accept",
        headers=_auth("learner-token"),
    )
    assert repeated.status_code == 200
    assert repeated.json()["recommendation"]["status"] == "accepted"

    dismissed = client.post(
        f"/api/adaptive/recommendations/{recommendation['id']}/dismiss",
        headers=_auth("learner-token"),
    )
    assert dismissed.status_code == 200
    assert dismissed.json()["recommendation"]["status"] == "dismissed"

    # A closed record cannot be reopened.
    assert (
        client.post(
            f"/api/adaptive/recommendations/{recommendation['id']}/accept",
            headers=_auth("learner-token"),
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/adaptive/recommendations/rec_doesnotexist/accept",
            headers=_auth("learner-token"),
        ).status_code
        == 404
    )

    # The dismissal survives the refresh as a cooldown, not as silence.
    suppressed = client.get("/api/adaptive/next", headers=_auth("learner-token")).json()
    assert suppressed["state"] == "insufficient_evidence"
    assert suppressed["reason_key"] == "dismissedRecently"
    assert suppressed["suppressed"] == 1

    history = client.get(
        "/api/adaptive/recommendations", headers=_auth("learner-token")
    ).json()["recommendations"]
    assert history[0]["status"] == "dismissed"


def test_accepting_advice_still_loads_the_next_visit(mu_isolated_root, monkeypatch):
    """Press Start, come back: the page must load, not 500.

    Refresh used to re-present the active record unconditionally, and
    ``accepted`` has no transition to ``presented`` — so the GET that follows
    the page's own primary action raised ``TransitionError`` and every later
    visit to the study plan failed with a 500 until the record expired.
    """

    client, users = _client(mu_isolated_root, monkeypatch)
    _seed_path(users["learner"]["id"], _progress(attempts=3))
    recommendation = client.get(
        "/api/adaptive/next", headers=_auth("learner-token")
    ).json()["recommendation"]

    accepted = client.post(
        f"/api/adaptive/recommendations/{recommendation['id']}/accept",
        headers=_auth("learner-token"),
    )
    assert accepted.status_code == 200, accepted.text

    again = client.get("/api/adaptive/next", headers=_auth("learner-token"))
    assert again.status_code == 200, again.text
    record = again.json()["recommendation"]
    assert record["id"] == recommendation["id"]
    # Started, not un-started: arriving at the page again does not rewrite it.
    assert record["status"] == "accepted"
    assert again.json()["state"] == "active"

    # And the decision is still drivable after that refresh.
    dismissed = client.post(
        f"/api/adaptive/recommendations/{recommendation['id']}/dismiss",
        headers=_auth("learner-token"),
    )
    assert dismissed.status_code == 200, dismissed.text
    assert dismissed.json()["recommendation"]["status"] == "dismissed"


def test_completion_requires_evidence_and_records_the_outcome(
    mu_isolated_root, monkeypatch
):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _seed_path(learner_id, _progress(mastery=0.4, attempts=3))

    recommendation = client.get(
        "/api/adaptive/next", headers=_auth("learner-token")
    ).json()["recommendation"]
    assert recommendation["evidence"]["mastery"] == 0.4

    # Opening the page again proves nothing: the advice stays open.
    still_open = client.get("/api/adaptive/next", headers=_auth("learner-token")).json()
    assert still_open["recommendation"]["id"] == recommendation["id"]
    assert still_open["recommendation"]["status"] == "presented"

    # The learner actually clears the objective's gate in the learning store.
    _clear_objective(learner_id)

    after = client.get("/api/adaptive/next", headers=_auth("learner-token")).json()
    assert after["state"] == "complete"
    assert after["recommendation"] is None

    history = client.get(
        "/api/adaptive/recommendations", headers=_auth("learner-token")
    ).json()["recommendations"]
    closed = next(item for item in history if item["id"] == recommendation["id"])
    assert closed["status"] == "completed"
    assert closed["closed_at"]
    assert closed["outcome"]["change"] == "improved"
    assert closed["outcome"]["mastery_before"] == 0.4
    assert closed["outcome"]["mastery_after"] == 1.0
    assert closed["outcome"]["attempts_added"] == 1


def test_guardian_focus_applies_only_while_the_relationship_is_active(
    mu_isolated_root, monkeypatch
):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _seed_path(learner_id, _progress(path_id="p1", name="Algebra", updated_at=100.0))
    _seed_path(
        learner_id,
        _progress(path_id="p2", name="Geometry", updated_at=9_000.0, mastery=0.5),
    )

    # Without guardian input the most recently touched path wins.
    baseline = client.get("/api/adaptive/next", headers=_auth("learner-token")).json()
    assert baseline["recommendation"]["path_id"] == "p2"

    created = client.post(
        "/api/multi-user/guardian-links",
        headers=_auth("guardian-token"),
        json={"learner_user_id": learner_id, "permissions": ["view_reports"]},
    )
    assert created.status_code == 201, created.text
    relationship_id = created.json()["relationship"]["id"]
    accepted = client.post(
        f"/api/multi-user/guardian-links/{relationship_id}/accept",
        headers=_auth("learner-token"),
        json={"code": created.json()["code"]},
    )
    assert accepted.status_code == 200, accepted.text

    sent = client.post(
        f"/api/multi-user/learners/{learner_id}/feedback",
        headers=_auth("guardian-token"),
        json={
            "message": "Please spend some time on equations this week.",
            "focus_path_id": "p1",
        },
    )
    assert sent.status_code == 201, sent.text
    assert sent.json()["feedback"]["kind"] == "practice_focus"
    assert sent.json()["feedback"]["focus_path_id"] == "p1"

    # The new advice follows the authorized request instead of recency, and
    # says so in its sources — never as evidence about the learner.
    focused = client.get("/api/adaptive/next", headers=_auth("learner-token")).json()
    assert focused["recommendation"]["path_id"] == "p1"
    assert "guardian_focus" in focused["recommendation"]["sources"]
    assert focused["recommendation"]["evidence"]["mastery"] == 0.4

    # The note is learner-facing text and still reaches the learner's inbox.
    inbox = client.get("/api/multi-user/me/feedback", headers=_auth("learner-token")).json()
    assert "equations this week" in inbox["feedback"][0]["message"]

    # Revocation drops the signal at the authorization boundary, even though the
    # note stays in the learner's inbox.
    assert (
        client.delete(
            f"/api/multi-user/guardian-links/{relationship_id}",
            headers=_auth("learner-token"),
        ).status_code
        == 200
    )
    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(learner_id, "learner")):
        assert adaptive.guardian_focus_path_ids(learner_id, ["p1", "p2"]) == set()

    inbox_after = client.get(
        "/api/multi-user/me/feedback", headers=_auth("learner-token")
    ).json()
    assert len(inbox_after["feedback"]) == 1


def test_a_guardian_focus_pointing_at_a_foreign_path_is_ignored(
    mu_isolated_root, monkeypatch
):
    from deeptutor.multi_user.guardians import authorize_guardian
    from deeptutor.multi_user.paths import user_context

    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _seed_path(learner_id, _progress(path_id="p1", name="Algebra"))

    relationship = authorize_guardian(
        users["guardian"]["id"], learner_id, ["view_reports"]
    )
    assert relationship["status"] == "active"

    sent = client.post(
        f"/api/multi-user/learners/{learner_id}/feedback",
        headers=_auth("guardian-token"),
        json={"message": "More practice please.", "focus_path_id": "not-a-real-path"},
    )
    assert sent.status_code == 201, sent.text

    with user_context(_identity(learner_id, "learner")):
        # The path is not one of this learner's paths: no signal is produced.
        assert adaptive.guardian_focus_path_ids(learner_id, ["p1"]) == set()

    body = client.get("/api/adaptive/next", headers=_auth("learner-token")).json()
    assert body["recommendation"]["path_id"] == "p1"
    assert "guardian_focus" not in body["recommendation"]["sources"]


def test_responding_to_advice_never_touches_the_learning_store(
    mu_isolated_root, monkeypatch
):
    """Accepting or dismissing advice is not a learning event.

    The recommendation service reads the mastery store; it must never write to
    it. Compared here on the four fields a rewrite would disturb: the revision,
    the mastery value, the attempt count and the update stamp.
    """

    from deeptutor.learning.storage import LearningStore
    from deeptutor.multi_user.paths import user_context

    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _seed_path(learner_id, _progress(mastery=0.4, attempts=3))

    def snapshot() -> tuple:
        with user_context(_identity(learner_id, "learner")):
            progress = LearningStore().load("p1")
        return (
            progress.version,
            progress.mastery_levels.get("kp1"),
            len(progress.quiz_attempts),
            progress.updated_at,
            len(progress.learning_evidence),
        )

    before = snapshot()
    recommendation = client.get(
        "/api/adaptive/next", headers=_auth("learner-token")
    ).json()["recommendation"]
    assert (
        client.post(
            f"/api/adaptive/recommendations/{recommendation['id']}/accept",
            headers=_auth("learner-token"),
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/adaptive/recommendations/{recommendation['id']}/dismiss",
            headers=_auth("learner-token"),
        ).status_code
        == 200
    )
    client.get("/api/adaptive/next", headers=_auth("learner-token"))
    assert snapshot() == before


def test_a_corrupt_store_fails_closed(mu_isolated_root, monkeypatch):
    from deeptutor.multi_user import adaptive_store

    client, users = _client(mu_isolated_root, monkeypatch)
    _seed_path(users["learner"]["id"], _progress())
    adaptive_store.adaptive_dir().mkdir(parents=True, exist_ok=True)
    adaptive_store.adaptive_file(users["learner"]["id"]).write_text(
        "{not json", encoding="utf-8"
    )

    response = client.get("/api/adaptive/next", headers=_auth("learner-token"))
    assert response.status_code == 503
    assert "could not be read" in response.json()["detail"]
    # Another learner's store is unaffected by the corruption.
    assert client.get("/api/adaptive/next", headers=_auth("second-token")).status_code == 200


def test_a_deleted_account_loses_its_recommendations(mu_isolated_root, monkeypatch):
    from deeptutor.multi_user import adaptive_store
    from deeptutor.multi_user.identity import delete_user

    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _seed_path(learner_id, _progress())
    assert client.get("/api/adaptive/next", headers=_auth("learner-token")).status_code == 200
    path = adaptive_store.adaptive_file(learner_id)
    assert path.exists()

    assert delete_user("learner") is True
    assert not path.exists()
