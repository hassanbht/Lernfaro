"""Authorization for the AI usage reporting surface.

The point of these tests is that the account is an *authorization decision*, not
a request parameter: a learner endpoint derives it from the request's
authenticated identity, and no query string can widen it. The admin surface is
gated twice — by the mount's ``require_admin`` dependency and again inside each
handler.

Ledgers are redirected to a temporary tree so nothing touches a real account.
"""

from __future__ import annotations

import sqlite3

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.services.llm import reservations, usage_reporting


@pytest.fixture
def homes(monkeypatch, tmp_path):
    """Isolated admin/user trees, and the ledger paths beneath them."""
    from deeptutor.multi_user import paths as mu_paths

    admin_root = tmp_path / "data"
    users_root = admin_root / "users"
    monkeypatch.setattr(mu_paths, "ADMIN_WORKSPACE_ROOT", admin_root)
    monkeypatch.setattr(mu_paths, "USERS_ROOT", users_root)
    monkeypatch.setattr(mu_paths, "_path_services", {})
    admin_ledger = admin_root / "user" / usage_reporting._ledger_filename()
    admin_ledger.parent.mkdir(parents=True, exist_ok=True)
    reservations.ensure_schema(admin_ledger)
    # Admissions must land in the same file the reporting surface reads, so the
    # deployment ledger path is redirected instead of being recomputed.
    from deeptutor.services.llm import usage_ledger

    monkeypatch.setattr(usage_ledger, "ledger_path", lambda: admin_ledger)
    return {"admin": admin_ledger, "users": users_root, "root": admin_root}


ADMIN_OWNER = "local-admin"


def _seed(ledger, *, owner: str, key: str) -> str:
    """One settled, provider-reported reservation for *owner* in *ledger*."""
    from datetime import datetime, timezone

    reservations.ensure_schema(ledger)
    with sqlite3.connect(ledger) as conn:
        conn.execute(
            "INSERT INTO ai_reservations (reservation_id, created_at, settled_at,"
            " installation_scope, user_id, parent_id, capability, gateway_type,"
            " provider, requested_model, actual_model, status, reservation_state,"
            " reserved_input_tokens, reserved_output_tokens, reserved_total_tokens,"
            " reported_input_tokens, reported_output_tokens, reported_total_tokens,"
            " cached_input_tokens, reasoning_tokens, settled_tokens, estimated,"
            " usage_source, usage_confidence, bound_kind, dispatch_proven,"
            " idempotency_key, external_id, attempt_index, detail_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                key,
                datetime.now(timezone.utc).timestamp(),
                datetime.now(timezone.utc).timestamp(),
                "inst",
                owner,
                "turn-1",
                "chat",
                "gateway",
                "openai",
                "m-1",
                "m-1",
                "completed",
                "settled",
                10,
                20,
                30,
                10,
                20,
                30,
                None,
                None,
                30,
                0,
                "provider_reported",
                "reported",
                "requested_output_cap",
                1,
                f"idem-{key}",
                "",
                0,
                "{}",
            ),
        )
    return key


def _client(monkeypatch):
    from deeptutor.api.routers import ai_usage
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.services.auth import TokenPayload

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    payloads = {
        "alice": TokenPayload(username="alice", role="user", user_id="u_alice"),
        "bob": TokenPayload(username="bob", role="user", user_id="u_bob"),
        "root": TokenPayload(username="root", role="admin", user_id="admin"),
    }
    monkeypatch.setattr(auth_router, "decode_token", lambda token: payloads.get(token))

    app = FastAPI(redirect_slashes=False)
    app.include_router(
        ai_usage.router,
        prefix="/api/ai/usage",
        dependencies=[Depends(auth_router.require_auth)],
    )
    app.include_router(
        ai_usage.admin_router,
        prefix="/api/admin/ai/usage",
        dependencies=[Depends(auth_router.require_admin)],
    )
    return TestClient(app), payloads


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_learner_sees_only_their_own_consumption(homes, monkeypatch) -> None:
    admin_ledger = homes["admin"]
    _seed(admin_ledger, owner=ADMIN_OWNER, key="res_a")
    bob_dir = homes["users"] / "u_bob" / "user"
    bob_dir.mkdir(parents=True, exist_ok=True)
    _seed(bob_dir / usage_reporting._ledger_filename(), owner="u_bob", key="res_b")

    client, _ = _client(monkeypatch)
    alice = client.get("/api/ai/usage/me", headers=_headers("alice"), params={"period": "last7"})
    assert alice.status_code == 200

    bob = client.get("/api/ai/usage/me", headers=_headers("bob"), params={"period": "last7"})
    assert bob.status_code == 200
    assert bob.json()["totals"]["confirmed"]["requests"] == 1
    assert bob.json()["totals"]["confirmed"]["total_tokens"] == 30

    # Alice owns no ledger, so she must not see Bob's or the admin's dispatch.
    assert alice.json()["totals"]["confirmed"]["requests"] == 0


def test_learner_response_never_contains_account_ids(homes, monkeypatch) -> None:
    admin_ledger = homes["admin"]
    _seed(admin_ledger, owner="u_alice", key="res_a")
    alice_ledger = homes["users"] / "u_alice" / "user"
    alice_ledger.mkdir(parents=True, exist_ok=True)
    _seed(alice_ledger / usage_reporting._ledger_filename(), owner="u_alice", key="res_a2")

    client, _ = _client(monkeypatch)
    response = client.get("/api/ai/usage/me", headers=_headers("alice"))
    assert response.status_code == 200
    assert "by_user" not in response.json()

    page = client.get("/api/ai/usage/me/requests", headers=_headers("alice"))
    assert page.status_code == 200
    body = page.json()
    assert body["scope"]["kind"] == "user"
    assert all("user_id" not in row for row in body["requests"])


def test_a_learner_cannot_reach_the_installation_report(homes, monkeypatch) -> None:
    client, _ = _client(monkeypatch)
    for path in (
        "/api/admin/ai/usage/summary",
        "/api/admin/ai/usage/users",
        "/api/admin/ai/usage/capabilities",
        "/api/admin/ai/usage/models",
        "/api/admin/ai/usage/requests",
        "/api/admin/ai/usage/diagnostics",
        "/api/admin/ai/usage/reconciliation",
    ):
        assert client.get(path, headers=_headers("alice")).status_code == 403, path

    assert (
        client.post(
            "/api/admin/ai/usage/reconciliation/res_1",
            headers=_headers("alice"),
            json={"action": "release_proven_non_dispatched", "owner_id": "admin", "idempotency_key": "k"},
        ).status_code
        == 403
    )


def test_an_administrator_sees_every_owner(homes, monkeypatch) -> None:
    _seed(homes["admin"], owner=ADMIN_OWNER, key="res_admin")
    bob_dir = homes["users"] / "u_bob" / "user"
    bob_dir.mkdir(parents=True, exist_ok=True)
    _seed(bob_dir / usage_reporting._ledger_filename(), owner="u_bob", key="res_bob")

    client, _ = _client(monkeypatch)
    summary = client.get(
        "/api/admin/ai/usage/summary", headers=_headers("root"), params={"period": "last7"}
    )
    assert summary.status_code == 200
    assert summary.json()["totals"]["confirmed"]["requests"] == 2
    assert set(summary.json()["by_user"]) == {ADMIN_OWNER, "u_bob"}

    users = client.get(
        "/api/admin/ai/usage/users", headers=_headers("root"), params={"period": "last7"}
    )
    assert set(users.json()["users"]) == {ADMIN_OWNER, "u_bob"}


def test_reporting_creates_no_ledger_file(homes, monkeypatch) -> None:
    client, _ = _client(monkeypatch)
    ledger = homes["users"] / "u_new" / "user" / usage_reporting._ledger_filename()
    assert not ledger.exists()
    response = client.get("/api/ai/usage/me", headers=_headers("alice"))
    assert response.status_code == 200
    assert response.json()["totals"]["confirmed"]["requests"] == 0
    assert not ledger.exists()


def test_reconciliation_replay_is_idempotent(homes, monkeypatch) -> None:
    admission = reservations.reserve(
        reservations.ReservationRequest(
            capability="chat",
            provider="openai",
            model="m-1",
            bound=reservations.TokenBound(10, 20, "requested_output_cap"),
        )
    )
    client, _ = _client(monkeypatch)
    body = {
        "action": "release_proven_non_dispatched",
        "owner_id": ADMIN_OWNER,
        "reason_code": "undispatched_verified",
        "idempotency_key": "dec-api-1",
    }
    first = client.post(
        f"/api/admin/ai/usage/reconciliation/{admission.reservation_id}",
        headers=_headers("root"),
        json=body,
    )
    assert first.status_code == 200, first.text
    assert first.json()["applied"] is True

    replay = client.post(
        f"/api/admin/ai/usage/reconciliation/{admission.reservation_id}",
        headers=_headers("root"),
        json=body,
    )
    assert replay.status_code == 200
    assert replay.json()["duplicate"] is True
    assert replay.json()["applied"] is False
