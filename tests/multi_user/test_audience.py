"""The adult-only product boundary: policy, acceptance, gate and guardian scope.

The product decision recorded for this release is that SmartBookTutor serves
adults. Three things have to hold for that to be a boundary rather than a banner:

* an undeclared or unrecognised audience is **not** adult-only, so a deployment
  that forgot to declare anything gains nothing;
* an account that has not accepted the declaration is refused by the *server*, on
  every route except the ones that let it read why and agree;
* guardian and child-supervision features are unavailable in that mode while their
  records survive, so choosing a wider product scope later needs no migration.

Just as importantly, none of this approves a narration provider. That separation is
tested in ``tests/services/test_narration_eligibility.py``; the last test here keeps
the two apart from the other direction — declaring an audience must not write a
determination that nobody obtained.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from deeptutor.multi_user import audience, audience_acceptance

ADULTS = {audience.AUDIENCE_ENV: audience.MODE_ADULTS_ONLY}


# --- the declaration --------------------------------------------------------


def test_an_absent_declaration_is_unresolved_not_adult_only():
    policy = audience.resolve({})
    assert policy.mode == audience.MODE_UNRESOLVED
    assert policy.configured is False
    assert policy.adults_only is False
    # Unresolved still treats minors as possibly present.
    assert policy.minors_are_in_audience is True
    assert audience.MODE_ADULTS_ONLY in policy.detail


@pytest.mark.parametrize("raw", ["true", "1", "yes", "on", "18", "minors", "ADULT"])
def test_a_value_that_is_not_a_declared_audience_is_unresolved(raw):
    """A boolean-looking value must never be read as "yes, adults only"."""

    policy = audience.resolve({audience.AUDIENCE_ENV: raw})
    assert policy.mode == audience.MODE_UNRESOLVED
    assert policy.adults_only is False


@pytest.mark.parametrize("raw", ["adults_only", "Adults-Only", "  adults only  ", "18+"])
def test_the_declaration_is_recognised_across_spellings(raw):
    policy = audience.resolve({audience.AUDIENCE_ENV: raw})
    assert policy.adults_only is True
    assert policy.minors_are_in_audience is False
    assert str(audience.ADULT_MIN_AGE) in policy.detail


def test_the_declaration_carries_the_text_an_account_accepts():
    payload = audience.state(ADULTS)
    assert payload["min_age"] == 18
    assert payload["policy_version"] == audience.POLICY_VERSION
    assert "18" in payload["declaration"]
    # The declaration says what it is not, so nobody reads it as verification.
    assert "not age verification" in payload["declaration"]


def test_the_declaration_is_served_as_a_key_its_translations_can_be_found_by():
    """The sentence is the i18n key, and the canonical text is the same sentence.

    The interface renders the key through the catalogs, so a reader sees the
    declaration in their language. The two must describe one statement: if the
    key and the canonical text diverged, a translated reader would be agreeing to
    something the record does not name.
    """

    payload = audience.state(ADULTS)
    assert payload["declaration_key"] == audience.DECLARATION_KEY
    assert "{{age}}" in payload["declaration_key"]
    assert payload["declaration"] == audience.declaration_text(18)
    assert payload["declaration"] == payload["declaration_key"].replace("{{age}}", "18")


# --- recording an acceptance ------------------------------------------------


def test_acceptance_cannot_be_recorded_without_a_declared_audience(mu_isolated_root):
    """No declaration is in force, so there is no consent to obtain."""

    with pytest.raises(ValueError, match="No age declaration is in force"):
        audience_acceptance.record_acceptance("u_1", policy=audience.resolve({}))
    assert audience_acceptance.acceptance_for("u_1") is None


def test_an_acceptance_satisfies_the_requirement_it_was_recorded_against(mu_isolated_root):
    policy = audience.resolve(ADULTS)
    assert audience_acceptance.eligibility("u_1", policy=policy)["satisfied"] is False

    record = audience_acceptance.record_acceptance("u_1", username="ada", policy=policy)

    assert record["policy_version"] == audience.POLICY_VERSION
    assert record["min_age"] == 18
    assert record["method"] == audience_acceptance.METHOD_SELF_ATTESTATION
    # No date of birth is collected: the assertion is all that is stored.
    assert "date_of_birth" not in record
    state = audience_acceptance.eligibility("u_1", policy=policy, username="ada")
    assert state["satisfied"] is True
    assert state["reason_key"] == ""


def test_an_acceptance_of_an_older_declaration_does_not_count(mu_isolated_root):
    policy = audience.resolve(ADULTS)
    audience_acceptance.record_acceptance("u_1", policy=policy)
    path = mu_isolated_root / "data" / "system" / "audience_acceptance.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["accounts"]["u_1"]["policy_version"] = "2025-01-older-declaration"
    path.write_text(json.dumps(stored), encoding="utf-8")

    state = audience_acceptance.eligibility("u_1", policy=policy)
    assert state["satisfied"] is False
    assert state["reason_key"] == "audienceAgeDeclarationStale"


def test_one_accounts_acceptance_does_not_cover_another(mu_isolated_root):
    policy = audience.resolve(ADULTS)
    audience_acceptance.record_acceptance("u_1", policy=policy)
    assert audience_acceptance.eligibility("u_1", policy=policy)["satisfied"] is True
    assert audience_acceptance.eligibility("u_2", policy=policy)["satisfied"] is False


def test_an_unreadable_store_blocks_rather_than_approves(mu_isolated_root):
    policy = audience.resolve(ADULTS)
    path = mu_isolated_root / "data" / "system" / "audience_acceptance.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")

    state = audience_acceptance.eligibility("u_1", policy=policy)
    assert state["satisfied"] is False
    assert state["reason_key"] == "audienceRecordUnavailable"


# --- the server gate --------------------------------------------------------


def _app() -> FastAPI:
    from deeptutor.api.routers import audience as audience_router
    from deeptutor.api.routers import auth as auth_router

    app = FastAPI()
    app.include_router(auth_router.router, prefix="/api/auth")
    app.include_router(audience_router.router, prefix="/api/audience")

    @app.get("/api/protected", dependencies=[Depends(auth_router.require_auth)])
    async def protected() -> dict:
        return {"ok": True}

    return app


def _client() -> TestClient:
    return TestClient(_app())


def test_undeclared_audience_does_not_gate_a_normal_route(auth_world, monkeypatch):
    monkeypatch.delenv(audience.AUDIENCE_ENV, raising=False)
    client = _client()
    response = client.get("/api/protected", headers=auth_world.headers("root"))
    assert response.status_code == 200


def test_an_unacknowledged_account_is_refused_before_it_reaches_a_page(
    auth_world, monkeypatch
):
    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client = _client()

    refused = client.get("/api/protected", headers=auth_world.headers("root"))
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert detail["reason_key"] == "audienceAgeDeclarationRequired"
    assert detail["audience_mode"] == audience.MODE_ADULTS_ONLY
    assert detail["min_age"] == 18


def test_the_account_can_read_the_reason_and_then_accept_it(auth_world, monkeypatch):
    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client = _client()
    headers = auth_world.headers("root")

    # Both remain reachable while gated — otherwise the account could never agree.
    status = client.get("/api/auth/status", headers=headers)
    assert status.status_code == 200
    body = status.json()
    assert body["authenticated"] is True
    assert body["audience"]["policy"]["adults_only"] is True
    assert body["audience"]["account"]["satisfied"] is False
    # The status block and ``GET /api/audience`` are the same two-key contract.
    audited = client.get("/api/audience", headers=headers).json()
    assert audited["policy"] == body["audience"]["policy"]
    assert audited["account"] == body["audience"]["account"]

    audience_view = client.get("/api/audience", headers=headers)
    assert audience_view.status_code == 200
    assert audience_view.json()["policy"]["mode"] == audience.MODE_ADULTS_ONLY

    accepted = client.post(
        "/api/audience/acknowledge",
        headers=headers,
        json={"accept": True, "policy_version": audience.POLICY_VERSION},
    )
    assert accepted.status_code == 200
    assert accepted.json()["account"]["satisfied"] is True

    assert client.get("/api/protected", headers=headers).status_code == 200


def test_declining_the_declaration_records_nothing(auth_world, monkeypatch):
    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client = _client()
    headers = auth_world.headers("root")

    refused = client.post("/api/audience/acknowledge", headers=headers, json={"accept": False})
    assert refused.status_code == 400
    assert refused.json()["detail"]["reason_key"] == "audienceDeclarationDeclined"
    assert client.get("/api/protected", headers=headers).status_code == 403


def test_accepting_a_different_version_is_refused(auth_world, monkeypatch):
    """Consent is for words that were read, not for whatever is current."""

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client = _client()
    response = client.post(
        "/api/audience/acknowledge",
        headers=auth_world.headers("root"),
        json={"accept": True, "policy_version": "2020-01-something-else"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["reason_key"] == "audienceDeclarationVersionMismatch"


def test_a_client_cannot_name_the_account_or_forge_an_acceptance(auth_world, monkeypatch):
    """The body may say "I accept". It may not say who accepted, or that anyone did."""

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client = _client()
    root_headers = auth_world.headers("root")
    other_headers = auth_world.headers("root")

    response = client.post(
        "/api/audience/acknowledge",
        headers=root_headers,
        json={
            "accept": True,
            "policy_version": audience.POLICY_VERSION,
            "user_id": "u_someone_else",
            "accepted_at": "1999-01-01T00:00:00+00:00",
        },
    )
    assert response.status_code == 200
    record = audience_acceptance.acceptance_for(auth_world.root["id"])
    assert record is not None
    # Unknown body fields are ignored; the server stamps its own time.
    assert record["accepted_at"] != "1999-01-01T00:00:00+00:00"
    assert audience_acceptance.acceptance_for("u_someone_else") is None
    # And the token, not the body, decided whose standing changed.
    assert client.get("/api/protected", headers=other_headers).status_code == 200


def test_an_admin_is_not_exempt_from_the_declaration(auth_world, monkeypatch):
    """An administrator bypass would be an undocumented way past the boundary."""

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client = _client()
    assert auth_world.root["role"] == "admin"
    assert client.get("/api/protected", headers=auth_world.headers("root")).status_code == 403


def test_a_websocket_session_is_not_more_trusted_than_a_request(auth_world, monkeypatch):
    """The socket re-checks the same gate on every message it is asked about."""

    from deeptutor.api.routers import auth as auth_router

    class _Url:
        path = "/ws/chat"

    class _Socket:
        url = _Url()

        def __init__(self, token: str) -> None:
            self.query_params = {"token": token}
            self.cookies: dict[str, str] = {}

    token = auth_world.token("root")

    monkeypatch.delenv(audience.AUDIENCE_ENV, raising=False)
    assert auth_router.ws_session_valid(_Socket(token)) is True

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    assert auth_router.ws_session_valid(_Socket(token)) is False

    audience_acceptance.record_acceptance(
        auth_world.root["id"], policy=audience.resolve()
    )
    assert auth_router.ws_session_valid(_Socket(token)) is True


# --- a deployment that runs without accounts --------------------------------
#
# `AUTH_ENABLED=false` is the default local install: one person, no account store.
# It still declares an audience, so it still has to accept the declaration —
# otherwise "run without accounts" would be an undocumented way past the gate.


def _single_user_client(monkeypatch):
    from deeptutor.api.routers import audience as audience_router
    from deeptutor.api.routers import auth as auth_router

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", False)
    monkeypatch.setattr(audience_router, "AUTH_ENABLED", False)
    return _client()


def test_a_single_user_install_is_gated_by_its_own_acceptance(mu_isolated_root, monkeypatch):
    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client = _single_user_client(monkeypatch)

    refused = client.get("/api/protected")
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert detail["reason_key"] == "audienceAgeDeclarationRequired"
    # The refusal says which consent it is asking for, so the interface shows the
    # install's sentence rather than telling a local user about "your account".
    assert detail["scope"] == "local_install"

    status = client.get("/api/auth/status")
    assert status.status_code == 200
    standing = status.json()["audience"]["account"]
    assert standing["scope"] == "local_install"
    assert standing["required"] is True
    assert standing["satisfied"] is False

    accepted = client.post("/api/audience/acknowledge", json={"accept": True})
    assert accepted.status_code == 200
    assert accepted.json()["account"]["satisfied"] is True

    assert client.get("/api/protected").status_code == 200


def test_an_undeclared_audience_asks_nothing_of_a_single_user_install(
    mu_isolated_root, monkeypatch
):
    monkeypatch.delenv(audience.AUDIENCE_ENV, raising=False)
    client = _single_user_client(monkeypatch)
    assert client.get("/api/protected").status_code == 200
    assert client.get("/api/auth/status").json()["audience"]["account"]["required"] is False


def test_the_install_record_and_an_account_record_are_not_interchangeable(mu_isolated_root):
    """Turning accounts on later must not inherit whoever used the local install."""

    policy = audience.resolve(ADULTS)
    audience_acceptance.record_local_acceptance(policy=policy)

    assert audience_acceptance.local_eligibility(policy=policy)["satisfied"] is True
    # No account inherited it, and no account record was conjured up.
    assert audience_acceptance.eligibility("u_1", policy=policy)["satisfied"] is False
    assert audience_acceptance.acceptance_for("u_1") is None


def test_an_accounts_acceptance_never_satisfies_the_install(mu_isolated_root):
    policy = audience.resolve(ADULTS)
    audience_acceptance.record_acceptance("u_1", policy=policy)
    assert audience_acceptance.eligibility("u_1", policy=policy)["satisfied"] is True
    assert audience_acceptance.local_eligibility(policy=policy)["satisfied"] is False


def test_recording_one_scope_does_not_erase_the_other(mu_isolated_root):
    policy = audience.resolve(ADULTS)
    audience_acceptance.record_local_acceptance(policy=policy)
    audience_acceptance.record_acceptance("u_1", policy=policy)

    assert audience_acceptance.local_eligibility(policy=policy)["satisfied"] is True
    assert audience_acceptance.eligibility("u_1", policy=policy)["satisfied"] is True


def test_an_install_acceptance_of_an_older_declaration_does_not_count(mu_isolated_root):
    policy = audience.resolve(ADULTS)
    audience_acceptance.record_local_acceptance(policy=policy)
    path = mu_isolated_root / "data" / "system" / "audience_acceptance.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored[audience_acceptance.LOCAL_SCOPE]["policy_version"] = "2025-01-older-declaration"
    path.write_text(json.dumps(stored), encoding="utf-8")

    state = audience_acceptance.local_eligibility(policy=policy)
    assert state["satisfied"] is False
    assert state["reason_key"] == "audienceAgeDeclarationStale"


def test_an_unreadable_store_names_its_failure_category_for_the_operator(
    mu_isolated_root,
):
    """The refusal must stay generic to a learner and become actionable to us.

    A person sees one translated sentence; the operator needs the category and
    the file, because a truncated write and a permissions fault are repaired
    differently. Neither may include record contents or an account id.
    """

    import logging

    from deeptutor.multi_user import audience_acceptance as subject

    path = mu_isolated_root / "data" / "system" / "audience_acceptance.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"accounts": {"u_1": ', encoding="utf-8")

    # A local handler rather than a runner-provided one: this assertion has to
    # hold under the local substitute runner too, which has no `caplog`.
    captured: list[str] = []

    class _Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record.getMessage())

    logger = logging.getLogger(subject.__name__)
    handler = _Collect()
    logger.addHandler(handler)
    try:
        state = audience_acceptance.eligibility("u_1", policy=audience.resolve(ADULTS))
    finally:
        logger.removeHandler(handler)

    assert state["satisfied"] is False
    assert state["reason_key"] == "audienceRecordUnavailable"
    # The learner-facing sentence names no path and no category vocabulary.
    assert str(path) not in state["detail"]
    assert "u_1" not in state["detail"]

    logged = " \n".join(captured)
    assert "category=invalid_json" in logged
    # The fixture resolves the system root, so compare the resolved path: on
    # Windows the same directory can be spelled two ways.
    assert str(path.resolve()) in logged
    assert "u_1" not in logged
    # Nothing from the file's own bytes leaks into the log.
    assert '"accounts"' not in logged


def test_a_corrupt_store_blocks_a_single_user_install_too(mu_isolated_root):
    """An unreadable file must not read as "nothing to accept"."""

    path = mu_isolated_root / "data" / "system" / "audience_acceptance.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")

    state = audience_acceptance.local_eligibility(policy=audience.resolve(ADULTS))
    assert state["satisfied"] is False
    assert state["reason_key"] == "audienceRecordUnavailable"


def test_a_single_user_socket_is_not_more_trusted_than_a_request(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers import auth as auth_router

    class _Url:
        path = "/ws/chat"

    class _Socket:
        url = _Url()
        query_params: dict[str, str] = {}
        cookies: dict[str, str] = {}

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", False)
    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    assert auth_router.ws_session_valid(_Socket()) is False

    audience_acceptance.record_local_acceptance(policy=audience.resolve())
    assert auth_router.ws_session_valid(_Socket()) is True


# --- child-oriented account provisioning ------------------------------------


def test_child_oriented_accounts_cannot_be_provisioned_in_adult_only_mode(monkeypatch):
    from deeptutor.api.routers import auth as auth_router

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    for preset in sorted(auth_router.CHILD_ORIENTED_PRESETS):
        with pytest.raises(Exception) as error:
            auth_router._refuse_child_oriented_preset(preset)
        assert getattr(error.value, "status_code", None) == 409
        assert error.value.detail["reason_key"] == "childAccountUnavailable"

    # An ordinary adult account is unaffected.
    auth_router._refuse_child_oriented_preset("standard")
    auth_router._refuse_child_oriented_preset("custom")


def test_provisioning_a_learner_account_is_refused_by_the_endpoint(auth_world, monkeypatch):
    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    # The administrator must clear the age gate first, so a 409 here is the
    # provisioning refusal rather than the gate in front of it.
    audience_acceptance.record_acceptance(auth_world.root["id"], policy=audience.resolve())
    client = _client()
    response = client.post(
        "/api/auth/users",
        headers=auth_world.headers("root"),
        json={"username": "child01", "password": "password1234", "preset": "learner"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["reason_key"] == "childAccountUnavailable"

    from deeptutor.multi_user.identity import get_user

    assert get_user("child01") is None


def test_provisioning_a_learner_account_still_works_without_the_declaration(
    auth_world, monkeypatch
):
    monkeypatch.delenv(audience.AUDIENCE_ENV, raising=False)
    client = _client()
    response = client.post(
        "/api/auth/users",
        headers=auth_world.headers("root"),
        json={"username": "learner01", "password": "password1234", "preset": "learner"},
    )
    assert response.status_code == 201
    assert response.json()["preset"] == "learner"


# --- guardian scope ---------------------------------------------------------


def _seed_accounts():
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import hash_password

    # The first account in an empty store is promoted to admin, and admins cannot
    # be guardians, so the deployment's administrator is seeded first.
    save_user("root", hash_password("root-password"), role="admin")
    adult = save_user("adult", hash_password("adult-password"))
    child = save_user("child", hash_password("child-password"), preset="learner")
    return adult, child


def test_guardian_authority_cannot_be_created_in_adult_only_mode(mu_isolated_root, monkeypatch):
    from deeptutor.multi_user import guardians

    adult, child = _seed_accounts()
    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)

    with pytest.raises(guardians.GuardianUnavailable):
        guardians.request_guardian_link(adult["id"], child["id"])
    with pytest.raises(guardians.GuardianUnavailable):
        guardians.authorize_guardian(adult["id"], child["id"], ["view_reports"])

    assert guardians.list_relationships() == []


def test_existing_relationships_go_dormant_and_come_back_without_a_migration(
    mu_isolated_root, monkeypatch
):
    """The boundary must be switchable without deleting anybody's history."""

    from deeptutor.multi_user import guardians

    adult, child = _seed_accounts()
    monkeypatch.delenv(audience.AUDIENCE_ENV, raising=False)
    relationship = guardians.authorize_guardian(adult["id"], child["id"], ["view_reports"])
    assert guardians.guardian_can_access(adult["id"], child["id"], "view_reports") is True

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    assert guardians.guardian_can_access(adult["id"], child["id"], "view_reports") is False
    # Dormant, not destroyed: the record is still there, and still authorizes
    # nothing while the adult-only product scope is active.
    stored = guardians.list_relationships(include_revoked=True)
    assert [record["id"] for record in stored] == [relationship["id"]]
    assert stored[0]["revoked_at"] is None

    monkeypatch.delenv(audience.AUDIENCE_ENV, raising=False)
    assert guardians.guardian_can_access(adult["id"], child["id"], "view_reports") is True


def test_the_guardian_dashboard_is_refused_with_a_reason(auth_world, monkeypatch):
    from deeptutor.api.routers import guardian as guardian_router

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    # The account must first satisfy the age gate, so this test isolates the
    # guardian refusal rather than tripping over the gate in front of it.
    audience_acceptance.record_acceptance(auth_world.root["id"], policy=audience.resolve())

    app = FastAPI()
    from deeptutor.api.routers.audience import require_guardian_audience

    app.include_router(
        guardian_router.router,
        prefix="/api/multi-user",
        dependencies=[Depends(require_guardian_audience)],
    )
    client = TestClient(app)
    response = client.get("/api/multi-user/me/learners", headers=auth_world.headers("root"))
    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["reason_key"] == "guardianUnavailableAdultsOnly"
    assert detail["audience_mode"] == audience.MODE_ADULTS_ONLY


# --- the two decisions stay apart -------------------------------------------


def test_declaring_an_audience_writes_no_provider_determination(mu_isolated_root, monkeypatch):
    """The product boundary is not a contractual finding, and must not leave one."""

    from deeptutor.services.narration import eligibility

    audience_acceptance.record_acceptance("u_1", policy=audience.resolve(ADULTS))
    decision = eligibility.determination_for("google_gemini_tts", ADULTS)
    assert decision.eligible is False
    assert decision.reference == ""
    assert decision.reason_key == "providerEligibilityUnresolved"

    # Nothing was written to a file that could be mistaken for a determination.
    system_root = Path(mu_isolated_root) / "data" / "system"
    written = {path.name for path in system_root.rglob("*") if path.is_file()}
    assert "audience_acceptance.json" in written
    assert not any("eligib" in name for name in written)
