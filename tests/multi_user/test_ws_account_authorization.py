"""Phase 4.4: WebSocket admission and in-session revalidation.

A WebSocket outlives the handshake that authenticated it. Admission uses the
same current-account resolution as HTTP (and keeps the Phase 4.3 Origin check),
and long-lived message loops re-check the account before acting on each message.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import partner_groups, partners, unified_ws
from deeptutor.multi_user import context as ctx
from deeptutor.services import auth as auth_service


def _app() -> FastAPI:
    app = FastAPI()

    @app.websocket("/ws/echo")
    async def echo(ws: WebSocket) -> None:
        token = await auth_router.ws_require_auth(ws)
        if token is auth_router.ws_auth_failed:
            return
        await ws.accept()
        try:
            await ws.send_json({"user": ctx.get_current_user().username})
            try:
                await ws.receive_text()
            except WebSocketDisconnect:
                return
            if not auth_router.ws_session_valid(ws):
                await ws.close(code=4001)
                return
            await ws.send_json({"ok": True})
        finally:
            ctx.reset_current_user(token)  # type: ignore[arg-type]

    return app


def _closed_with(client: TestClient, url: str) -> int:
    with pytest.raises(WebSocketDisconnect) as caught:
        with client.websocket_connect(url) as socket:
            socket.receive_json()
    return caught.value.code


# ---------------------------------------------------------------------------
# admission
# ---------------------------------------------------------------------------


def test_valid_account_is_admitted(auth_world) -> None:
    auth_world.create("alice")
    client = TestClient(_app())
    with client.websocket_connect(f"/ws/echo?token={auth_world.token('alice')}") as socket:
        assert socket.receive_json() == {"user": "alice"}


def test_cookie_credential_is_admitted_like_a_query_token(auth_world) -> None:
    auth_world.create("alice")
    client = TestClient(_app())
    client.cookies.set("dt_token", auth_world.token("alice"))
    with client.websocket_connect("/ws/echo") as socket:
        assert socket.receive_json() == {"user": "alice"}


def test_unauthenticated_connection_is_rejected(auth_world) -> None:
    assert _closed_with(TestClient(_app()), "/ws/echo") == 4001


@pytest.mark.parametrize("token", ["not-a-jwt", "a.b.c"])
def test_invalid_token_is_rejected(auth_world, token) -> None:
    assert _closed_with(TestClient(_app()), f"/ws/echo?token={token}") == 4001


def test_forged_token_is_rejected(auth_world) -> None:
    auth_world.create("alice")
    forged = auth_world.raw_token({"sub": "alice", "role": "admin", "exp": 4102444800}, secret="x")
    assert _closed_with(TestClient(_app()), f"/ws/echo?token={forged}") == 4001


def test_deleted_user_cannot_connect(auth_world) -> None:
    auth_world.create("alice")
    token = auth_world.token("alice")
    auth_world.delete("alice")
    assert _closed_with(TestClient(_app()), f"/ws/echo?token={token}") == 4001


def test_disabled_user_cannot_connect(auth_world) -> None:
    auth_world.create("alice")
    token = auth_world.token("alice")
    auth_world.set_disabled("alice")
    assert _closed_with(TestClient(_app()), f"/ws/echo?token={token}") == 4001


def test_demoted_admin_connects_with_user_privileges(auth_world) -> None:
    auth_world.create("boss", role="admin")
    token = auth_world.token("boss")
    auth_world.set_role("boss", "user")
    seen: dict[str, str] = {}

    app = FastAPI()

    @app.websocket("/ws/role")
    async def role(ws: WebSocket) -> None:
        reset = await auth_router.ws_require_auth(ws)
        if reset is auth_router.ws_auth_failed:
            return
        await ws.accept()
        user = ctx.get_current_user()
        seen["role"], seen["scope"] = user.role, user.scope.kind
        ctx.reset_current_user(reset)  # type: ignore[arg-type]
        await ws.close()

    with TestClient(app).websocket_connect(f"/ws/role?token={token}") as socket:
        with pytest.raises(WebSocketDisconnect):
            socket.receive_json()
    assert seen == {"role": "user", "scope": "user"}


def test_account_store_failure_refuses_admission_with_try_again_later(
    auth_world, monkeypatch
) -> None:
    token = auth_world.token("root")
    monkeypatch.setattr(
        auth_service, "_load_users", lambda: (_ for _ in ()).throw(OSError("unavailable"))
    )
    assert _closed_with(TestClient(_app()), f"/ws/echo?token={token}") == 1013


# ---------------------------------------------------------------------------
# Phase 4.3 Origin control is intact
# ---------------------------------------------------------------------------


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setattr(auth_router, "production_mode", lambda: True)
    monkeypatch.setattr(auth_router, "production_origins", lambda: ["https://app.example.test"])


def test_foreign_origin_is_still_rejected_in_production(auth_world, production) -> None:
    auth_world.create("alice")
    client = TestClient(_app())
    with pytest.raises(WebSocketDisconnect) as caught:
        with client.websocket_connect(
            f"/ws/echo?token={auth_world.token('alice')}",
            headers={"origin": "https://evil.example.test"},
        ) as socket:
            socket.receive_json()
    assert caught.value.code == 4003


def test_allowed_origin_with_a_valid_account_is_admitted_in_production(
    auth_world, production
) -> None:
    auth_world.create("alice")
    client = TestClient(_app())
    with client.websocket_connect(
        f"/ws/echo?token={auth_world.token('alice')}",
        headers={"origin": "https://app.example.test"},
    ) as socket:
        assert socket.receive_json() == {"user": "alice"}


def test_allowed_origin_does_not_admit_a_deleted_account(auth_world, production) -> None:
    auth_world.create("alice")
    token = auth_world.token("alice")
    auth_world.delete("alice")
    client = TestClient(_app())
    with pytest.raises(WebSocketDisconnect) as caught:
        with client.websocket_connect(
            f"/ws/echo?token={token}", headers={"origin": "https://app.example.test"}
        ) as socket:
            socket.receive_json()
    assert caught.value.code == 4001


# ---------------------------------------------------------------------------
# in-session revalidation
# ---------------------------------------------------------------------------


def _fake_socket(token: str | None) -> SimpleNamespace:
    return SimpleNamespace(query_params={"token": token} if token else {}, cookies={})


def test_session_validity_tracks_the_current_account(auth_world) -> None:
    auth_world.create("alice")
    socket = _fake_socket(auth_world.token("alice"))
    assert auth_router.ws_session_valid(socket) is True  # type: ignore[arg-type]

    auth_world.set_disabled("alice")
    assert auth_router.ws_session_valid(socket) is False  # type: ignore[arg-type]
    auth_world.set_disabled("alice", False)
    assert auth_router.ws_session_valid(socket) is False  # type: ignore[arg-type]

    auth_world.delete("alice")
    assert auth_router.ws_session_valid(socket) is False  # type: ignore[arg-type]


def test_session_without_a_token_or_with_a_failing_store_is_invalid(
    auth_world, monkeypatch
) -> None:
    assert auth_router.ws_session_valid(_fake_socket(None)) is False  # type: ignore[arg-type]
    socket = _fake_socket(auth_world.token("root"))
    monkeypatch.setattr(
        auth_service, "_load_users", lambda: (_ for _ in ()).throw(OSError("unavailable"))
    )
    assert auth_router.ws_session_valid(socket) is False  # type: ignore[arg-type]


def test_session_validity_is_not_enforced_when_auth_is_disabled(monkeypatch) -> None:
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", False)
    assert auth_router.ws_session_valid(_fake_socket(None)) is True  # type: ignore[arg-type]


def test_account_deleted_mid_session_is_closed_on_the_next_message(auth_world) -> None:
    auth_world.create("alice")
    client = TestClient(_app())
    with client.websocket_connect(f"/ws/echo?token={auth_world.token('alice')}") as socket:
        assert socket.receive_json() == {"user": "alice"}
        auth_world.delete("alice")
        socket.send_text("hello")
        with pytest.raises(WebSocketDisconnect) as caught:
            socket.receive_json()
    assert caught.value.code == 4001


def test_unified_websocket_closes_a_session_whose_account_was_deleted(auth_world) -> None:
    """The real chat socket re-checks the account before acting on a command."""
    auth_world.create("alice")
    app = FastAPI()
    app.include_router(unified_ws.router)
    app.state.application_container = SimpleNamespace(turns=SimpleNamespace())
    client = TestClient(app)

    with client.websocket_connect(f"/ws?token={auth_world.token('alice')}") as socket:
        auth_world.delete("alice")
        socket.send_text('{"type": "ping"}')
        with pytest.raises(WebSocketDisconnect) as caught:
            socket.receive_json()
    assert caught.value.code == 4001


@pytest.mark.parametrize("module", [unified_ws, partners, partner_groups])
def test_every_message_driven_socket_revalidates_its_account(module) -> None:
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "ws_session_valid(ws)" in source
    # ... and keeps going through the shared admission helper (Origin + account).
    assert "ws_require_auth" in source
