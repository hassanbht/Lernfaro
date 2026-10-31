"""Phase 4.4: a token is honoured only for the account's *current* state.

The signed token proves the service once issued it. Role and enablement come
from the account store on every protected operation, so a deleted, disabled or
demoted account loses access on its very next call, and an unreadable account
store fails closed (503), never open.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.multi_user.context import get_current_user_or_none
from deeptutor.services import auth as auth_service


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/whoami")
    async def whoami(_=Depends(auth_router.require_auth)) -> dict:
        user = get_current_user_or_none()
        return {"username": user.username, "role": user.role, "scope": user.scope.kind}

    @app.get("/admin")
    async def admin(payload=Depends(auth_router.require_admin)) -> dict:
        return {"username": payload.username, "role": payload.role}

    return app


@pytest.fixture
def client(auth_world) -> TestClient:
    return TestClient(_app())


# ---------------------------------------------------------------------------
# valid / missing / malformed / forged / expired credentials
# ---------------------------------------------------------------------------


def test_valid_active_user_is_authenticated_with_current_role(auth_world, client) -> None:
    auth_world.create("alice")
    response = client.get("/whoami", headers=auth_world.headers("alice"))
    assert response.status_code == 200
    assert response.json() == {"username": "alice", "role": "user", "scope": "user"}


def test_missing_token_is_401(auth_world, client) -> None:
    response = client.get("/whoami")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("token", ["not-a-jwt", "a.b.c", "Bearer", " "])
def test_malformed_token_is_401(auth_world, client, token) -> None:
    response = client.get("/whoami", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_token_signed_with_another_secret_is_401(auth_world, client) -> None:
    auth_world.create("alice")
    forged = auth_world.raw_token(
        {"sub": "alice", "role": "admin", "uid": "u_forged", "exp": 4102444800},
        secret="attacker-secret",
    )
    assert client.get("/admin", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_expired_token_is_401(auth_world, client) -> None:
    record = auth_world.create("alice")
    expired = auth_world.raw_token(
        {
            "sub": "alice",
            "role": "user",
            "uid": record["id"],
            "exp": datetime.now(timezone.utc) - timedelta(hours=1),
        }
    )
    assert client.get("/whoami", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_token_without_subject_is_401(auth_world, client) -> None:
    token = auth_world.raw_token({"role": "admin", "uid": "u_x", "exp": 4102444800})
    assert client.get("/whoami", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# ---------------------------------------------------------------------------
# deleted / disabled / demoted / re-created accounts
# ---------------------------------------------------------------------------


def test_deleted_user_with_valid_token_is_refused_on_next_call(auth_world, client) -> None:
    auth_world.create("alice")
    headers = auth_world.headers("alice")
    assert client.get("/whoami", headers=headers).status_code == 200

    auth_world.delete("alice")

    assert client.get("/whoami", headers=headers).status_code == 401


def test_disabled_user_with_valid_token_is_refused_on_next_call(auth_world, client) -> None:
    auth_world.create("alice")
    headers = auth_world.headers("alice")
    assert client.get("/whoami", headers=headers).status_code == 200

    auth_world.set_disabled("alice")

    assert client.get("/whoami", headers=headers).status_code == 401
    auth_world.set_disabled("alice", False)
    # Re-enabling does not restore a token issued before the disable.
    assert client.get("/whoami", headers=headers).status_code == 401


def test_demoted_admin_loses_admin_with_the_old_token(auth_world, client) -> None:
    auth_world.create("boss", role="admin")
    headers = auth_world.headers("boss")  # token carries role=admin
    assert client.get("/admin", headers=headers).status_code == 200

    auth_world.set_role("boss", "user")

    # Same token, role claim still "admin": the stored role is authoritative.
    assert client.get("/admin", headers=headers).status_code == 403
    me = client.get("/whoami", headers=headers).json()
    assert me["role"] == "user"
    # ... and the request is scoped to a private workspace, not the shared admin one.
    assert me["scope"] == "user"


def test_role_claims_in_the_token_never_grant_privilege(auth_world, client) -> None:
    record = auth_world.create("alice")
    inflated = auth_world.raw_token(
        {"sub": "alice", "role": "admin", "uid": record["id"], "exp": 4102444800}
    )
    headers = {"Authorization": f"Bearer {inflated}"}
    assert client.get("/admin", headers=headers).status_code == 403
    assert client.get("/whoami", headers=headers).json()["role"] == "user"


@pytest.mark.parametrize("claim", ["", "superuser", "ADMIN", None])
def test_stale_or_unknown_role_claims_resolve_to_the_stored_role(
    auth_world, client, claim
) -> None:
    record = auth_world.create("alice")
    payload = {"sub": "alice", "uid": record["id"], "exp": 4102444800}
    if claim is not None:
        payload["role"] = claim
    headers = {"Authorization": f"Bearer {auth_world.raw_token(payload)}"}
    assert client.get("/whoami", headers=headers).json()["role"] == "user"


def test_promotion_takes_effect_without_a_new_token(auth_world, client) -> None:
    auth_world.create("alice")
    headers = auth_world.headers("alice")
    assert client.get("/admin", headers=headers).status_code == 403
    auth_world.set_role("alice", "admin")
    assert client.get("/admin", headers=headers).status_code == 200


def test_recreated_username_does_not_inherit_an_old_token(auth_world, client) -> None:
    auth_world.create("alice")
    old_headers = auth_world.headers("alice")
    auth_world.delete("alice")
    auth_world.create("alice")  # same name, a different account (new id)

    assert client.get("/whoami", headers=old_headers).status_code == 401
    assert client.get("/whoami", headers=auth_world.headers("alice")).status_code == 200


def test_token_whose_uid_does_not_match_the_stored_account_is_refused(auth_world, client) -> None:
    auth_world.create("alice")
    headers = auth_world.headers("alice", user_id="u_someone_else")
    assert client.get("/whoami", headers=headers).status_code == 401


def test_disabled_user_cannot_log_in(auth_world) -> None:
    auth_world.create("alice")
    assert auth_service.authenticate("alice", "alice-password") is not None
    auth_world.set_disabled("alice")
    # Indistinguishable from a wrong password.
    assert auth_service.authenticate("alice", "alice-password") is None
    assert auth_service.authenticate("alice", "wrong") is None


# ---------------------------------------------------------------------------
# account store failure: fail closed
# ---------------------------------------------------------------------------


def test_account_store_failure_is_503_never_authorized(auth_world, client, monkeypatch) -> None:
    auth_world.create("boss", role="admin")
    headers = auth_world.headers("boss")

    def boom():
        raise OSError("disk unavailable")

    monkeypatch.setattr(auth_service, "_load_users", boom)

    for path in ("/whoami", "/admin"):
        response = client.get(path, headers=headers)
        assert response.status_code == 503
        assert response.headers["retry-after"]
        assert "disk unavailable" not in response.text


def test_current_account_raises_for_an_unreadable_store(auth_world, monkeypatch) -> None:
    def boom():
        raise PermissionError("denied")

    monkeypatch.setattr(auth_service, "_load_users", boom)
    with pytest.raises(auth_service.AuthBackendUnavailable):
        auth_service.current_account("u_x", "alice")


# ---------------------------------------------------------------------------
# no leakage
# ---------------------------------------------------------------------------


def test_errors_and_logs_never_contain_the_token_or_secret(auth_world, client, caplog) -> None:
    auth_world.create("alice")
    token = auth_world.token("alice")
    auth_world.delete("alice")

    with caplog.at_level(logging.DEBUG):
        response = client.get("/whoami", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert token not in response.text
    assert auth_world.SECRET not in response.text
    assert token not in caplog.text
    assert auth_world.SECRET not in caplog.text
    assert "alice-password" not in caplog.text


def test_unavailable_store_is_logged_without_account_fields(
    auth_world, client, monkeypatch, caplog
) -> None:
    token = auth_world.token("root")

    def boom():
        raise OSError("secret-path-fragment")

    monkeypatch.setattr(auth_service, "_load_users", boom)
    with caplog.at_level(logging.DEBUG):
        client.get("/whoami", headers={"Authorization": f"Bearer {token}"})
    assert token not in caplog.text
    assert "secret-path-fragment" not in caplog.text


# ---------------------------------------------------------------------------
# status endpoint and handoff use the same resolution
# ---------------------------------------------------------------------------


def _status_client() -> TestClient:
    app = FastAPI()
    app.include_router(auth_router.router, prefix="/api/auth")
    return TestClient(app)


def test_auth_status_reports_the_current_role_not_the_token_claim(auth_world) -> None:
    auth_world.create("boss", role="admin")
    headers = auth_world.headers("boss")
    client = _status_client()
    assert client.get("/api/auth/status", headers=headers).json()["is_admin"] is True

    auth_world.set_role("boss", "user")

    body = client.get("/api/auth/status", headers=headers).json()
    assert body["authenticated"] is True
    assert body["is_admin"] is False
    assert body["role"] == "user"


def test_auth_status_deleted_user_is_unauthenticated(auth_world) -> None:
    auth_world.create("alice")
    headers = auth_world.headers("alice")
    auth_world.delete("alice")
    body = _status_client().get("/api/auth/status", headers=headers).json()
    assert body["authenticated"] is False


def test_auth_status_store_failure_is_503(auth_world, monkeypatch) -> None:
    headers = auth_world.headers("root")
    monkeypatch.setattr(
        auth_service, "_load_users", lambda: (_ for _ in ()).throw(OSError("unavailable"))
    )
    assert _status_client().get("/api/auth/status", headers=headers).status_code == 503


def test_revalidate_payload_rejects_a_ticket_for_a_deleted_account(auth_world) -> None:
    record = auth_world.create("alice")
    claims = auth_service.TokenPayload(username="alice", role="user", user_id=record["id"])
    assert auth_service.revalidate_payload(claims) is not None
    auth_world.delete("alice")
    assert auth_service.revalidate_payload(claims) is None


# ---------------------------------------------------------------------------
# PocketBase validation: rejected token vs unavailable backend
# ---------------------------------------------------------------------------


class _Rejected(Exception):
    status = 401


def _fake_pocketbase(monkeypatch, exc: Exception) -> None:
    import sys
    import types

    from deeptutor.services import pocketbase_client

    class _Collection:
        def auth_refresh(self):
            raise exc

    class _PocketBase:
        def __init__(self, _url):
            self.auth_store = types.SimpleNamespace(save=lambda *_a: None)

        def collection(self, _name):
            return _Collection()

    module = types.ModuleType("pocketbase")
    module.PocketBase = _PocketBase  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pocketbase", module)
    monkeypatch.setattr(pocketbase_client, "_pocketbase_settings", lambda: {"url": "http://pb"})
    monkeypatch.setattr(pocketbase_client, "_TOKEN_CACHE", {})


def test_pocketbase_rejected_token_is_invalid(monkeypatch) -> None:
    from deeptutor.services.pocketbase_client import validate_pb_token

    _fake_pocketbase(monkeypatch, _Rejected("rejected"))
    assert validate_pb_token("tok") is None


def test_pocketbase_outage_is_unavailable_not_invalid(monkeypatch) -> None:
    from deeptutor.services.pocketbase_client import validate_pb_token

    _fake_pocketbase(monkeypatch, ConnectionError("refused"))
    with pytest.raises(auth_service.AuthBackendUnavailable):
        validate_pb_token("tok")


# ---------------------------------------------------------------------------
# single-user local mode is unchanged
# ---------------------------------------------------------------------------


def test_auth_disabled_local_mode_still_resolves_the_local_admin(monkeypatch) -> None:
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", False)
    monkeypatch.setattr(auth_service, "AUTH_ENABLED", False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    response = TestClient(_app()).get("/whoami")
    assert response.status_code == 200
    assert response.json()["role"] == "admin"
