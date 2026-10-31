"""Guardian dashboard: consent, scoping, feedback and audit behavior.

The tests drive the HTTP surface with four accounts — an administrator, two
guardians, two learners — because every interesting failure here is a
cross-account one. They run against the same isolated system tree as the rest of
the multi-user suite.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _client(mu_isolated_root, monkeypatch) -> tuple[TestClient, dict]:
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.api.routers import guardian as guardian_router
    from deeptutor.api.routers import multi_user as multi_user_router
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import TokenPayload, hash_password

    root = save_user("root", hash_password("root-password"), role="admin")
    guardian = save_user("guardian", hash_password("guardian-password"))
    other = save_user("other", hash_password("other-password"))
    learner = save_user("learner", hash_password("learner-password"), preset="learner")
    second = save_user("learner2", hash_password("learner2-password"), preset="learner")
    tokens = {
        "root-token": TokenPayload(username="root", role="admin", user_id=root["id"]),
        "guardian-token": TokenPayload(
            username="guardian", role="user", user_id=guardian["id"]
        ),
        "other-token": TokenPayload(username="other", role="user", user_id=other["id"]),
        "learner-token": TokenPayload(username="learner", role="user", user_id=learner["id"]),
        "second-token": TokenPayload(username="learner2", role="user", user_id=second["id"]),
    }
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))
    monkeypatch.setattr(multi_user_router, "POCKETBASE_ENABLED", False)

    app = FastAPI()
    app.include_router(multi_user_router.router, prefix="/api/multi-user")
    app.include_router(guardian_router.router, prefix="/api/multi-user")
    return TestClient(app), {
        "root": root,
        "guardian": guardian,
        "other": other,
        "learner": learner,
        "second": second,
    }


def _request_link(client: TestClient, learner_id: str, permissions=None) -> dict:
    response = client.post(
        "/api/multi-user/guardian-links",
        headers=_auth("guardian-token"),
        json={
            "learner_user_id": learner_id,
            **({"permissions": permissions} if permissions is not None else {}),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _accept(client: TestClient, relationship_id: str, code: str):
    return client.post(
        f"/api/multi-user/guardian-links/{relationship_id}/accept",
        headers=_auth("learner-token"),
        json={"code": code},
    )


def _active_link(client: TestClient, learner_id: str, permissions=None) -> dict:
    created = _request_link(client, learner_id, permissions)
    accepted = _accept(client, created["relationship"]["id"], created["code"])
    assert accepted.status_code == 200, accepted.text
    return accepted.json()["relationship"]


def test_a_request_authorizes_nothing_until_the_learner_accepts(
    mu_isolated_root, monkeypatch
):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    created = _request_link(client, learner_id)
    relationship = created["relationship"]
    assert relationship["status"] == "pending"
    assert "invite_hash" not in relationship
    assert relationship["has_invite"] is True
    assert created["code"]

    # Pending is not access: no progress, no feedback, no report.
    progress_url = f"/api/multi-user/learners/{learner_id}/progress"
    assert client.get(progress_url, headers=_auth("guardian-token")).status_code == 403
    assert (
        client.post(
            f"/api/multi-user/learners/{learner_id}/feedback",
            headers=_auth("guardian-token"),
            json={"message": "Keep going"},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/multi-user/learners/{learner_id}/guardian-report",
            headers=_auth("guardian-token"),
        ).status_code
        == 403
    )

    # The learner sees the request and who made it.
    mine = client.get("/api/multi-user/me/guardian-links", headers=_auth("learner-token"))
    assert mine.status_code == 200
    assert mine.json()["guardians"] == []
    assert [item["guardian"]["username"] for item in mine.json()["requests"]] == ["guardian"]

    accepted = _accept(client, relationship["id"], created["code"])
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["relationship"]["status"] == "active"

    assert client.get(progress_url, headers=_auth("guardian-token")).status_code == 200
    guardians = client.get(
        "/api/multi-user/me/guardian-links", headers=_auth("learner-token")
    ).json()
    assert [item["guardian"]["username"] for item in guardians["guardians"]] == ["guardian"]
    assert guardians["requests"] == []


def test_the_code_is_single_use_and_only_the_learner_can_accept(
    mu_isolated_root, monkeypatch
):
    client, users = _client(mu_isolated_root, monkeypatch)
    created = _request_link(client, users["learner"]["id"])
    relationship_id = created["relationship"]["id"]
    code = created["code"]

    # Another account cannot accept a request addressed to someone else.
    assert (
        client.post(
            f"/api/multi-user/guardian-links/{relationship_id}/accept",
            headers=_auth("second-token"),
            json={"code": code},
        ).status_code
        == 400
    )
    assert _accept(client, relationship_id, code).status_code == 200
    # Replaying the same code finds no pending record.
    assert _accept(client, relationship_id, code).status_code == 400


def test_wrong_codes_are_rejected_and_destroy_the_invitation(
    mu_isolated_root, monkeypatch
):
    client, users = _client(mu_isolated_root, monkeypatch)
    created = _request_link(client, users["learner"]["id"])
    relationship_id = created["relationship"]["id"]

    for _ in range(4):
        assert _accept(client, relationship_id, "not-the-code").status_code == 400
    # The fifth wrong attempt removes the invitation outright, so even the
    # correct code no longer works.
    assert _accept(client, relationship_id, "not-the-code").status_code == 400
    assert _accept(client, relationship_id, created["code"]).status_code == 400
    assert (
        client.get("/api/multi-user/me/guardian-links", headers=_auth("learner-token")).json()[
            "requests"
        ]
        == []
    )


def test_an_expired_request_is_refused_and_cleaned_up(mu_isolated_root, monkeypatch):
    from deeptutor.multi_user import guardians

    client, users = _client(mu_isolated_root, monkeypatch)
    created = _request_link(client, users["learner"]["id"])
    relationship_id = created["relationship"]["id"]

    records = json.loads(guardians.GUARDIANS_FILE.read_text(encoding="utf-8"))
    expired = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    for record in records:
        if record["id"] == relationship_id:
            record["invite_expires_at"] = expired
    guardians.GUARDIANS_FILE.write_text(json.dumps(records), encoding="utf-8")

    # An expired invitation is not even listed as actionable.
    assert (
        client.get("/api/multi-user/me/guardian-links", headers=_auth("learner-token")).json()[
            "requests"
        ]
        == []
    )
    assert _accept(client, relationship_id, created["code"]).status_code == 400


def test_self_links_and_non_learning_targets_are_refused(mu_isolated_root, monkeypatch):
    client, users = _client(mu_isolated_root, monkeypatch)

    self_link = client.post(
        "/api/multi-user/guardian-links",
        headers=_auth("guardian-token"),
        json={"learner_user_id": users["guardian"]["id"]},
    )
    assert self_link.status_code == 400

    # An ordinary (non-learning) account, an admin, and an unknown id all get
    # the same answer, so the endpoint cannot be used to probe accounts.
    for target in (users["other"]["id"], users["root"]["id"], "u_does_not_exist"):
        response = client.post(
            "/api/multi-user/guardian-links",
            headers=_auth("guardian-token"),
            json={"learner_user_id": target},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "That account cannot be linked as a learner"

    # A learner cannot be the requesting guardian, and credential reset cannot
    # be self-requested.
    as_guardian = client.post(
        "/api/multi-user/guardian-links",
        headers=_auth("learner-token"),
        json={"learner_user_id": users["second"]["id"]},
    )
    assert as_guardian.status_code == 400
    assert "cannot be guardians" in as_guardian.json()["detail"]
    reset = client.post(
        "/api/multi-user/guardian-links",
        headers=_auth("guardian-token"),
        json={
            "learner_user_id": users["learner"]["id"],
            "permissions": ["reset_credentials"],
        },
    )
    assert reset.status_code == 400
    assert "administrator" in reset.json()["detail"]


def test_revocation_removes_access_immediately(mu_isolated_root, monkeypatch):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    relationship = _active_link(client, learner_id, ["view_reports"])

    progress_url = f"/api/multi-user/learners/{learner_id}/progress"
    assert client.get(progress_url, headers=_auth("guardian-token")).status_code == 200

    ended = client.delete(
        f"/api/multi-user/guardian-links/{relationship['id']}",
        headers=_auth("learner-token"),
    )
    assert ended.status_code == 200
    assert ended.json()["relationship"]["revocation_reason"] == "learner_declined"
    assert client.get(progress_url, headers=_auth("guardian-token")).status_code == 403

    mine = client.get("/api/multi-user/me/guardian-links", headers=_auth("learner-token"))
    assert mine.json()["guardians"] == []

    # The guardian's own list is empty too, and the role cannot be re-established
    # by re-activating the old record.
    assert (
        client.get("/api/multi-user/me/learners", headers=_auth("guardian-token")).json()[
            "learners"
        ]
        == []
    )
    assert _accept(client, relationship["id"], "anything").status_code == 400


def test_a_guardian_cannot_reach_another_learners_data(mu_isolated_root, monkeypatch):
    client, users = _client(mu_isolated_root, monkeypatch)
    linked_id = users["learner"]["id"]
    unlinked_id = users["second"]["id"]
    _active_link(client, linked_id, ["view_reports"])

    assert (
        client.get(
            f"/api/multi-user/learners/{unlinked_id}/progress",
            headers=_auth("guardian-token"),
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/multi-user/learners/{unlinked_id}/feedback",
            headers=_auth("guardian-token"),
            json={"message": "Hello"},
        ).status_code
        == 403
    )
    # A stranger cannot touch the linked learner either.
    assert (
        client.get(
            f"/api/multi-user/learners/{linked_id}/progress",
            headers=_auth("other-token"),
        ).status_code
        == 403
    )
    # Nor can a second learner read the first learner's inbox.
    assert (
        client.get("/api/multi-user/me/feedback", headers=_auth("second-token")).json()[
            "feedback"
        ]
        == []
    )


def test_an_administrator_has_no_guardian_bypass(mu_isolated_root, monkeypatch):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    assert (
        client.get(
            f"/api/multi-user/learners/{learner_id}/progress", headers=_auth("root-token")
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/multi-user/learners/{learner_id}/feedback",
            headers=_auth("root-token"),
            json={"message": "From the operator"},
        ).status_code
        == 403
    )
    # The administrator keeps the existing account report, which is a different
    # capability with its own audit trail.
    assert (
        client.get(
            f"/api/multi-user/learners/{learner_id}/guardian-report",
            headers=_auth("root-token"),
        ).status_code
        == 200
    )


def test_progress_reports_real_state_without_private_text(mu_isolated_root, monkeypatch):
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user, user_context

    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    learner_identity = CurrentUser(
        id=learner_id,
        username="learner",
        role="user",
        scope=scope_for_user(learner_id, is_admin=False),
    )
    with user_context(learner_identity):
        from deeptutor.services.learning_journal import get_learning_journal_store

        store = get_learning_journal_store()
        store.set_mission(
            topic="Fractions",
            why="I want to bake without a recipe",
            level="grade 5",
        )
        store.note_session(summary="Worked through equivalent fractions.")

    _active_link(client, learner_id, ["view_reports"])
    response = client.get(
        f"/api/multi-user/learners/{learner_id}/progress", headers=_auth("guardian-token")
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["learner"]["username"] == "learner"
    assert body["journal"]["mission_topic"] == "Fractions"
    assert body["journal"]["mission_level"] == "grade 5"
    assert "journal" not in body["unavailable"]

    # The learner's own words never leave the endpoint.
    text = json.dumps(body)
    assert "bake without a recipe" not in text
    assert "equivalent fractions" not in text

    # Mastery is either reported with real counts or declared unavailable; it is
    # never replaced by a zero.
    if "mastery" in body:
        for topic in body["mastery"]["topics"]:
            assert topic["total"] == topic["mastered"] + topic["learning"] + topic["not_started"]
    else:
        assert "mastery" in body["unavailable"]


def test_feedback_belongs_to_the_link_and_the_learner_acknowledges_it(
    mu_isolated_root, monkeypatch
):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _active_link(client, learner_id, ["view_reports"])

    sent = client.post(
        f"/api/multi-user/learners/{learner_id}/feedback",
        headers=_auth("guardian-token"),
        json={"message": "Try the review queue before the next quiz."},
    )
    assert sent.status_code == 201, sent.text
    feedback = sent.json()["feedback"]
    assert feedback["acknowledged_at"] is None

    inbox = client.get("/api/multi-user/me/feedback", headers=_auth("learner-token")).json()
    assert inbox["unacknowledged"] == 1
    assert inbox["feedback"][0]["guardian_username"] == "guardian"
    assert "review queue" in inbox["feedback"][0]["message"]

    acknowledged = client.post(
        f"/api/multi-user/me/feedback/{feedback['id']}/acknowledge",
        headers=_auth("learner-token"),
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["feedback"]["acknowledged_at"]
    # Idempotent: acknowledging twice keeps the first timestamp.
    again = client.post(
        f"/api/multi-user/me/feedback/{feedback['id']}/acknowledge",
        headers=_auth("learner-token"),
    )
    assert again.status_code == 200
    assert again.json()["feedback"]["acknowledged_at"] == acknowledged.json()["feedback"][
        "acknowledged_at"
    ]

    # Another learner cannot acknowledge someone else's feedback.
    assert (
        client.post(
            f"/api/multi-user/me/feedback/{feedback['id']}/acknowledge",
            headers=_auth("second-token"),
        ).status_code
        == 404
    )

    # A guardian never reads another guardian's notes.
    from deeptutor.multi_user.guardians import authorize_guardian

    authorize_guardian(users["other"]["id"], learner_id, ["view_reports"])
    other_view = client.get(
        f"/api/multi-user/learners/{learner_id}/feedback", headers=_auth("other-token")
    )
    assert other_view.status_code == 200
    assert other_view.json()["feedback"] == []

    # Ending the link stops new notes but keeps what was already delivered.
    mine = client.get("/api/multi-user/me/guardian-links", headers=_auth("learner-token"))
    for item in mine.json()["guardians"]:
        if item["guardian"]["username"] == "guardian":
            client.delete(
                f"/api/multi-user/guardian-links/{item['relationship']['id']}",
                headers=_auth("learner-token"),
            )
    assert (
        client.post(
            f"/api/multi-user/learners/{learner_id}/feedback",
            headers=_auth("guardian-token"),
            json={"message": "One more thing"},
        ).status_code
        == 403
    )
    retained = client.get("/api/multi-user/me/feedback", headers=_auth("learner-token")).json()
    assert len(retained["feedback"]) == 1


def test_feedback_validation_and_storage_failures(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers import guardian as guardian_router
    from deeptutor.multi_user.guardian_feedback import FeedbackStorageError

    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _active_link(client, learner_id, ["view_reports"])
    url = f"/api/multi-user/learners/{learner_id}/feedback"

    assert (
        client.post(url, headers=_auth("guardian-token"), json={"message": "   "}).status_code
        == 400
    )
    too_long = client.post(
        url, headers=_auth("guardian-token"), json={"message": "x" * 2001}
    )
    assert too_long.status_code in {400, 422}

    def _boom(**_kwargs):
        raise FeedbackStorageError("Guardian feedback could not be saved.")

    monkeypatch.setattr(guardian_router, "create_feedback", _boom)
    unavailable = client.post(
        url, headers=_auth("guardian-token"), json={"message": "Healthy practice"}
    )
    assert unavailable.status_code == 503


def test_a_disabled_learner_is_reported_as_unavailable_not_empty(
    mu_isolated_root, monkeypatch
):
    from deeptutor.multi_user.identity import set_disabled

    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _active_link(client, learner_id, ["view_reports"])
    assert set_disabled("learner", True)

    assert (
        client.get(
            f"/api/multi-user/learners/{learner_id}/progress",
            headers=_auth("guardian-token"),
        ).status_code
        == 409
    )
    # A stranger still gets the authorization answer, never the account state.
    assert (
        client.get(
            f"/api/multi-user/learners/{learner_id}/progress",
            headers=_auth("other-token"),
        ).status_code
        == 403
    )


def test_deleting_an_account_revokes_the_link_and_clears_its_notes(
    mu_isolated_root, monkeypatch
):
    from deeptutor.multi_user.identity import delete_user

    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    _active_link(client, learner_id, ["view_reports"])
    client.post(
        f"/api/multi-user/learners/{learner_id}/feedback",
        headers=_auth("guardian-token"),
        json={"message": "A note that outlives the link"},
    )

    assert delete_user("guardian") is True
    mine = client.get("/api/multi-user/me/guardian-links", headers=_auth("learner-token")).json()
    assert mine["guardians"] == []
    # The author is gone, so the note is removed with the account.
    assert (
        client.get("/api/multi-user/me/feedback", headers=_auth("learner-token")).json()[
            "feedback"
        ]
        == []
    )


def test_codes_and_note_text_never_reach_the_audit_log(mu_isolated_root, monkeypatch):
    client, users = _client(mu_isolated_root, monkeypatch)
    created = _request_link(client, users["learner"]["id"])
    assert _accept(client, created["relationship"]["id"], created["code"]).status_code == 200
    assert (
        client.get(
            f"/api/multi-user/learners/{users['learner']['id']}/progress",
            headers=_auth("guardian-token"),
        ).status_code
        == 200
    )
    client.post(
        f"/api/multi-user/learners/{users['learner']['id']}/feedback",
        headers=_auth("guardian-token"),
        json={"message": "Private educational note"},
    )

    audit_path = mu_isolated_root / "data" / "system" / "audit" / "usage.jsonl"
    text = audit_path.read_text(encoding="utf-8")
    actions = [json.loads(line)["action"] for line in text.splitlines()]
    for expected in (
        "guardian_link_request",
        "guardian_link_accept",
        "guardian_progress_view",
        "guardian_feedback_send",
    ):
        assert expected in actions
    assert created["code"] not in text
    assert "Private educational note" not in text
