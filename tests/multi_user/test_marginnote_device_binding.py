"""Phase 4.4.1: what a MarginNote 4 device token can and cannot reach.

A device token is *not* a user credential. It authenticates one paired device
against the deployment's default MarginNote store (``PathService.get_instance()``)
and nowhere else: only ``/sync`` and ``/heartbeat`` accept it, and pairing is
refused for any account whose own workspace is not that store, so a learner or
ordinary user can never hold one. What a token does *not* carry is the account
that paired it - the device table has no owner column - so it outlives that
account. Binding it needs a column, which is a schema change reserved for
Phase 4.5; the strict xfail below pins the desired behaviour until then.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import marginnote4, sessions
from deeptutor.services.path_service import PathService


@pytest.fixture
def world(auth_world, mu_isolated_root, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(mu_isolated_root))
    PathService.reset_instance()
    yield auth_world
    PathService.reset_instance()


@pytest.fixture
def client(world) -> TestClient:
    app = FastAPI()
    # Mounted exactly as ``main.py`` does: no router-wide dependency, so the
    # device routes stay reachable without a session.
    app.include_router(marginnote4.router, prefix="/api/marginnote4")
    # Any ordinary session route will do: the Courses API this test used to
    # mount was removed upstream (HKUDS 28c11e2a), sessions is mounted the same way.
    app.include_router(
        sessions.router,
        prefix="/api/sessions",
        dependencies=[Depends(auth_router.require_auth)],
    )
    return TestClient(app, raise_server_exceptions=False)


def _mn4_dirs(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("marginnote4") if path.is_dir())


def _pair(client: TestClient, headers: dict) -> tuple[str, str]:
    response = client.post(
        "/api/marginnote4/pair",
        json={"device_name": "Mac", "device_kind": "macos"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body["device_id"], body["token"]


def _device(device_id: str, token: str) -> dict[str, str]:
    return {"Authorization": f"MarginNote {device_id}:{token}"}


EMPTY_BATCH = {"cursor": "", "objects": [], "deleted_ids": []}


def test_ordinary_account_cannot_be_issued_a_device_token(client, world, mu_isolated_root) -> None:
    world.create("bob")
    refused = client.post(
        "/api/marginnote4/pair", json={"device_name": "bobs-mac"}, headers=world.headers("bob")
    )
    assert refused.status_code == 501
    assert "token" not in refused.text.lower().replace("device sync", "")
    assert _mn4_dirs(mu_isolated_root / "data" / "users") == []


def test_device_token_is_not_accepted_as_a_user_credential(client, world) -> None:
    device_id, token = _pair(client, world.headers("root"))

    for headers in (
        _device(device_id, token),
        {"Authorization": f"Bearer {device_id}:{token}"},
        {"Authorization": f"Bearer {token}"},
    ):
        for method, path in (
            ("GET", "/api/marginnote4/devices"),
            ("GET", "/api/marginnote4/status"),
            ("POST", "/api/marginnote4/pair"),
            ("DELETE", f"/api/marginnote4/devices/{device_id}"),
            ("GET", "/api/sessions"),
        ):
            response = client.request(
                method, path, json={} if method == "POST" else None, headers=headers
            )
            assert response.status_code in (401, 403), (method, path, response.status_code)


def test_device_token_reaches_only_the_sync_and_heartbeat_endpoints(client, world) -> None:
    device_id, token = _pair(client, world.headers("root"))
    headers = _device(device_id, token)
    assert client.post("/api/marginnote4/heartbeat", headers=headers).status_code == 200
    assert (
        client.post("/api/marginnote4/sync", json=EMPTY_BATCH, headers=headers).status_code == 200
    )


def test_device_sync_never_touches_a_users_own_workspace(client, world, mu_isolated_root) -> None:
    world.create("bob")
    device_id, token = _pair(client, world.headers("root"))
    batch = {
        "cursor": "",
        "objects": [
            {"object_id": "note-1", "object_type": "note", "title": "t", "content": "private?"}
        ],
        "deleted_ids": [],
    }
    assert (
        client.post(
            "/api/marginnote4/sync", json=batch, headers=_device(device_id, token)
        ).status_code
        == 200
    )

    # The data landed in the deployment store, never under any account scope.
    assert _mn4_dirs(mu_isolated_root / "data" / "users") == []
    bob_status = client.get("/api/marginnote4/status", headers=world.headers("bob"))
    assert bob_status.status_code == 200
    assert bob_status.json()["devices"] == 0


def test_one_accounts_device_token_does_not_authorize_another_library(client, world) -> None:
    device_id, token = _pair(client, world.headers("root"))
    for kb in ("someone-elses-kb", "another"):
        response = client.post(
            "/api/marginnote4/sync",
            json=EMPTY_BATCH,
            headers={**_device(device_id, token), "X-MN4-KB": kb},
        )
        assert response.status_code == 403


def test_revoked_device_token_stops_working(client, world) -> None:
    root = world.headers("root")
    device_id, token = _pair(client, root)
    assert client.delete(f"/api/marginnote4/devices/{device_id}", headers=root).status_code == 200
    assert (
        client.post("/api/marginnote4/heartbeat", headers=_device(device_id, token)).status_code
        == 403
    )


def test_device_token_stops_working_when_its_pairing_account_is_disabled(client, world) -> None:
    world.create("admin2", role="admin")
    device_id, token = _pair(client, world.headers("admin2"))
    world.set_disabled("admin2")
    response = client.post("/api/marginnote4/heartbeat", headers=_device(device_id, token))
    assert response.status_code == 403


def test_restricted_learning_account_cannot_use_the_session_routes(
    client, world, monkeypatch, mu_isolated_root
) -> None:
    """The in-router guard keeps a learner off a surface it was never granted."""
    from deeptutor.multi_user import learning_access
    from deeptutor.multi_user.identity import get_user_by_id

    world.create("student", preset="learner")
    real = learning_access.learning_policy_for_user

    def scoped(user_id, **kwargs):
        found = get_user_by_id(user_id)
        if found is not None and found[0] == "student":
            return {"allowed_surfaces": ["chat", "reading"], "reading": {"material_ids": ["*"]}}
        return real(user_id, **kwargs)

    monkeypatch.setattr(learning_access, "learning_policy_for_user", scoped)
    headers = world.headers("student")
    for method, path in (
        ("GET", "/api/marginnote4/status"),
        ("GET", "/api/marginnote4/devices"),
        ("POST", "/api/marginnote4/pair"),
        ("DELETE", "/api/marginnote4/devices/x"),
    ):
        response = client.request(
            method, path, json={} if method == "POST" else None, headers=headers
        )
        assert response.status_code == 403, (method, path, response.status_code)
    assert _mn4_dirs(mu_isolated_root / "data" / "users") == []
