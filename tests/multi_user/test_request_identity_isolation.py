"""Phase 4.4: identity context is request-local and never silently becomes admin.

Covers the fail-closed fallback policy, request/WebSocket context reset on both
success and exception paths, explicit system actors, and the identity that
background work carries.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from fastapi import Depends, FastAPI, HTTPException, WebSocket
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.multi_user import context as ctx
from deeptutor.multi_user.models import LOCAL_ADMIN_ID, CurrentUser
from deeptutor.multi_user.paths import admin_scope, scope_for_user
from deeptutor.services import auth as auth_service


def _strict(monkeypatch, *, production: bool = False, auth: bool = True) -> None:
    monkeypatch.setattr(auth_service, "AUTH_ENABLED", auth)
    if production:
        monkeypatch.setenv("ENVIRONMENT", "production")
    else:
        monkeypatch.delenv("ENVIRONMENT", raising=False)


def _lenient(monkeypatch) -> None:
    monkeypatch.setattr(auth_service, "AUTH_ENABLED", False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)


def _user(uid: str, role: str = "user") -> CurrentUser:
    return CurrentUser(
        id=uid,
        username=uid,
        role=role,  # type: ignore[arg-type]
        scope=scope_for_user(uid, is_admin=role == "admin"),
    )


# ---------------------------------------------------------------------------
# the fallback policy
# ---------------------------------------------------------------------------


def test_single_user_local_mode_keeps_the_local_admin_fallback(mu_isolated_root, monkeypatch):
    _lenient(monkeypatch)
    user = ctx.get_current_user()
    assert (user.id, user.role) == (LOCAL_ADMIN_ID, "admin")
    assert ctx.user_from_token_payload(None).id == LOCAL_ADMIN_ID


def test_auth_enabled_unset_identity_fails_closed(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    with pytest.raises(ctx.MissingIdentityError):
        ctx.get_current_user()
    with pytest.raises(ctx.MissingIdentityError):
        ctx.user_from_token_payload(None)


def test_production_unset_identity_fails_closed_even_with_auth_off(mu_isolated_root, monkeypatch):
    _strict(monkeypatch, production=True, auth=False)
    with pytest.raises(ctx.MissingIdentityError):
        ctx.get_current_user()


def test_missing_identity_error_is_a_permission_error(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    with pytest.raises(PermissionError):
        ctx.get_current_user()


def test_install_current_user_none_is_refused_when_auth_is_enabled(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    with pytest.raises(HTTPException) as caught:
        auth_router._install_current_user(None)
    assert caught.value.status_code == 401
    assert ctx.get_current_user_or_none() is None


def test_install_current_user_none_is_allowed_only_in_local_mode(mu_isolated_root, monkeypatch):
    _lenient(monkeypatch)
    token = auth_router._install_current_user(None)
    try:
        assert ctx.get_current_user().id == LOCAL_ADMIN_ID
    finally:
        ctx.reset_current_user(token)


def test_owner_secrets_and_paths_do_not_fall_back_to_admin_when_serving(
    mu_isolated_root, monkeypatch
):
    from deeptutor.multi_user import paths

    _strict(monkeypatch)
    with pytest.raises(ctx.MissingIdentityError):
        paths.current_owner_id()
    with pytest.raises(ctx.MissingIdentityError):
        paths.get_owner_secrets_dir()

    # Workspace routing is strict only once the server is serving; start-up
    # (settings bootstrap, logging) legitimately resolves deployment paths.
    assert paths.get_account_path_service() is not None
    ctx.mark_serving(True)
    try:
        with pytest.raises(ctx.MissingIdentityError):
            paths.get_account_path_service()
        with pytest.raises(ctx.MissingIdentityError):
            paths.get_current_path_service()
        token = ctx.set_current_user(_user("u_alice"))
        try:
            assert paths.get_account_path_service() is not None
        finally:
            ctx.reset_current_user(token)
    finally:
        ctx.mark_serving(False)


def test_path_resolution_stays_lenient_in_single_user_mode_even_when_serving(
    mu_isolated_root, monkeypatch
):
    from deeptutor.multi_user import paths

    _lenient(monkeypatch)
    ctx.mark_serving(True)
    try:
        assert paths.get_account_path_service() is not None
    finally:
        ctx.mark_serving(False)


# ---------------------------------------------------------------------------
# request-local identity: reset on success and on exception
# ---------------------------------------------------------------------------


def _isolation_app() -> FastAPI:
    app = FastAPI()

    @app.get("/who")
    async def who(_=Depends(auth_router.require_auth)) -> dict:
        return {"user": ctx.get_current_user().username}

    @app.get("/boom")
    async def boom(_=Depends(auth_router.require_auth)) -> dict:
        assert ctx.get_current_user_or_none() is not None
        raise RuntimeError("handler failed after authentication")

    @app.get("/public")
    async def public() -> dict:
        user = ctx.get_current_user_or_none()
        return {"seen": user.username if user else None}

    @app.get("/public-strict")
    async def public_strict() -> dict:
        try:
            ctx.get_current_user()
        except ctx.MissingIdentityError:
            return {"admin": False, "refused": True}
        return {"admin": True, "refused": False}

    @app.websocket("/ws")
    async def socket(ws: WebSocket) -> None:
        token = await auth_router.ws_require_auth(ws)
        if token is auth_router.ws_auth_failed:
            return
        await ws.accept()
        try:
            await ws.send_json({"user": ctx.get_current_user().username})
        finally:
            ctx.reset_current_user(token)  # type: ignore[arg-type]
            await ws.close()

    return app


def test_sequential_requests_of_two_users_never_see_each_other(auth_world):
    auth_world.create("alice")
    auth_world.create("bob")
    client = TestClient(_isolation_app(), raise_server_exceptions=False)

    seen = [
        client.get("/who", headers=auth_world.headers(name)).json()["user"]
        for name in ("alice", "bob", "alice", "bob", "bob", "alice")
    ]
    assert seen == ["alice", "bob", "alice", "bob", "bob", "alice"]


def test_identity_is_gone_after_success_and_after_exception(auth_world):
    auth_world.create("alice")
    client = TestClient(_isolation_app(), raise_server_exceptions=False)

    assert client.get("/who", headers=auth_world.headers("alice")).status_code == 200
    assert client.get("/public").json() == {"seen": None}

    assert client.get("/boom", headers=auth_world.headers("alice")).status_code == 500
    assert client.get("/public").json() == {"seen": None}
    # ... and in the test thread itself nothing was installed.
    assert ctx.get_current_user_or_none() is None


def test_request_with_missing_identity_cannot_inherit_the_previous_user_or_admin(auth_world):
    auth_world.create("alice")
    client = TestClient(_isolation_app(), raise_server_exceptions=False)

    assert client.get("/who", headers=auth_world.headers("root")).status_code == 200  # admin
    assert client.get("/who").status_code == 401
    # A route that forgot its auth dependency fails closed instead of acting as
    # the admin who made the previous request.
    assert client.get("/public-strict").json() == {"admin": False, "refused": True}
    assert client.get("/who", headers=auth_world.headers("alice")).json() == {"user": "alice"}


def test_failed_credentials_install_no_identity(auth_world):
    auth_world.create("alice")
    headers = auth_world.headers("alice")
    auth_world.delete("alice")
    client = TestClient(_isolation_app(), raise_server_exceptions=False)
    assert client.get("/who", headers=headers).status_code == 401
    assert client.get("/public").json() == {"seen": None}


def test_websocket_identity_is_reset_and_does_not_leak(auth_world):
    auth_world.create("alice")
    client = TestClient(_isolation_app(), raise_server_exceptions=False)

    token = auth_world.token("alice")
    with client.websocket_connect(f"/ws?token={token}") as socket:
        assert socket.receive_json() == {"user": "alice"}

    assert client.get("/public").json() == {"seen": None}
    assert ctx.get_current_user_or_none() is None


# ---------------------------------------------------------------------------
# explicit system actors
# ---------------------------------------------------------------------------


def test_system_actor_is_named_admin_scoped_and_reset(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    with ctx.system_actor("api-lifespan") as actor:
        current = ctx.get_current_user()
        assert current is actor
        assert current.username == "system:api-lifespan"
        assert current.scope == admin_scope()
        assert ctx.current_system_purpose() == "api-lifespan"
    assert ctx.get_current_user_or_none() is None
    assert ctx.current_system_purpose() == ""


def test_system_actor_is_reset_when_the_body_raises(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    with pytest.raises(RuntimeError):
        with ctx.system_actor("cli"):
            raise RuntimeError("job failed")
    assert ctx.get_current_user_or_none() is None
    assert ctx.current_system_purpose() == ""


def test_system_actor_rejects_unregistered_purposes(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    with pytest.raises(ValueError):
        with ctx.system_actor("anything-i-like"):
            pass
    assert ctx.SYSTEM_ACTOR_PURPOSES == frozenset({"api-lifespan", "bootstrap", "cli"})


def test_a_user_scoped_context_cannot_escalate_through_system_actor(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    token = ctx.set_current_user(_user("u_alice"))
    try:
        with pytest.raises(PermissionError):
            with ctx.system_actor("cli"):
                pass
        # The refused escalation changed nothing.
        assert ctx.get_current_user().id == "u_alice"
        assert ctx.current_system_purpose() == ""
    finally:
        ctx.reset_current_user(token)


def test_bootstrap_identity_defers_to_an_existing_identity(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    with ctx.bootstrap_identity():
        assert ctx.get_current_user().username == "system:bootstrap"
    token = ctx.set_current_user(_user("u_alice"))
    try:
        with ctx.bootstrap_identity():
            assert ctx.get_current_user().id == "u_alice"
    finally:
        ctx.reset_current_user(token)


def test_detached_identity_drops_the_cli_actor_before_serving(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)
    with ctx.system_actor("cli"):
        with ctx.detached_identity():
            assert ctx.get_current_user_or_none() is None
            with pytest.raises(ctx.MissingIdentityError):
                ctx.get_current_user()
        assert ctx.get_current_user().username == "system:cli"


def test_lifespan_runs_as_a_system_actor_and_requests_do_not_inherit_it(
    mu_isolated_root, monkeypatch
):
    """The API lifespan is explicit; request tasks never see its identity."""
    from deeptutor.api import main as api_main

    _strict(monkeypatch)
    observed: dict[str, object] = {}

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_inner(_app):
        observed["inside"] = ctx.get_current_user_or_none()
        yield

    monkeypatch.setattr(api_main, "_lifespan", fake_inner)

    async def run() -> None:
        async with api_main.lifespan(object()):
            observed["purpose"] = ctx.current_system_purpose()

    asyncio.run(run())
    assert observed["inside"].username == "system:api-lifespan"  # type: ignore[union-attr]
    assert observed["purpose"] == "api-lifespan"
    assert ctx.get_current_user_or_none() is None


# ---------------------------------------------------------------------------
# background work carries an explicit identity
# ---------------------------------------------------------------------------


def test_tasks_carry_their_creators_identity_not_the_latest_one(mu_isolated_root, monkeypatch):
    _strict(monkeypatch)

    async def read() -> str:
        await asyncio.sleep(0)
        return ctx.get_current_user().id

    async def run() -> list[str]:
        tasks: list[asyncio.Task[str]] = []
        for uid in ("u_alice", "u_bob"):
            token = ctx.set_current_user(_user(uid))
            try:
                tasks.append(asyncio.create_task(read()))
            finally:
                ctx.reset_current_user(token)
        # The most recent user is long gone; a task made now has no identity.
        orphan = asyncio.create_task(read())
        results = [await task for task in tasks]
        with pytest.raises(ctx.MissingIdentityError):
            await orphan
        return results

    assert asyncio.run(run()) == ["u_alice", "u_bob"]


def test_a_plain_thread_does_not_inherit_the_request_identity(mu_isolated_root, monkeypatch):
    import threading

    _strict(monkeypatch)
    seen: list[object] = []
    token = ctx.set_current_user(_user("u_alice"))
    try:
        thread = threading.Thread(target=lambda: seen.append(ctx.get_current_user_or_none()))
        thread.start()
        thread.join()
    finally:
        ctx.reset_current_user(token)
    assert seen == [None]


def test_revalidated_actor_refreshes_role_and_scope(auth_world):
    record = auth_world.create("boss", role="admin")
    captured = CurrentUser(
        id=record["id"], username="boss", role="admin", scope=admin_scope()
    )
    assert ctx.revalidated_actor(captured).is_admin

    auth_world.set_role("boss", "user")

    refreshed = ctx.revalidated_actor(captured)
    assert refreshed.role == "user"
    assert refreshed.scope.kind == "user"
    assert refreshed.scope.root != admin_scope().root


@pytest.mark.parametrize("how", ["deleted", "disabled"])
def test_revalidated_actor_refuses_unavailable_accounts(auth_world, how):
    record = auth_world.create("alice")
    captured = _user(record["id"])
    captured = CurrentUser(
        id=record["id"], username="alice", role="user", scope=captured.scope
    )
    if how == "deleted":
        auth_world.delete("alice")
    else:
        auth_world.set_disabled("alice")
    with pytest.raises(ctx.AccountUnavailableError):
        ctx.revalidated_actor(captured)
    assert ctx.account_active(record["id"]) is False


def test_revalidated_actor_refuses_when_the_store_is_unreadable(auth_world, monkeypatch):
    record = auth_world.create("alice")
    captured = CurrentUser(
        id=record["id"], username="alice", role="user", scope=_user(record["id"]).scope
    )
    monkeypatch.setattr(
        auth_service, "_load_users", lambda: (_ for _ in ()).throw(OSError("unavailable"))
    )
    with pytest.raises(ctx.AccountUnavailableError):
        ctx.revalidated_actor(captured)
    assert ctx.account_active(record["id"]) is False


def test_revalidated_actor_passes_system_actors_and_local_mode(auth_world, monkeypatch):
    with ctx.system_actor("cli") as actor:
        assert ctx.revalidated_actor(actor) is actor
    assert ctx.account_active(LOCAL_ADMIN_ID) is True

    _lenient(monkeypatch)
    ghost = _user("u_never_existed")
    assert ctx.revalidated_actor(ghost) is ghost
    assert ctx.account_active("u_never_existed") is True


def test_cron_job_of_a_deleted_owner_does_not_run(auth_world, monkeypatch):
    from deeptutor.services.cron import executor

    record = auth_world.create("alice")
    job = SimpleNamespace(
        owner=SimpleNamespace(is_admin=False, user_id=record["id"], session_id="s1"),
        message="remind me",
    )
    auth_world.delete("alice")

    def forbidden(*_a, **_k):  # the session store must never be reached
        raise AssertionError("a job for a deleted account reached the session store")

    import deeptutor.services.session as session_module

    monkeypatch.setattr(session_module, "get_sqlite_session_store", forbidden)

    status, error = asyncio.run(executor._execute_chat_job(job))
    assert status == "error"
    assert "no longer available" in str(error)


def test_system_actor_resolves_the_deployment_paths_and_owner(mu_isolated_root, monkeypatch):
    """Deployment-level work keeps using the deployment's own (re-homeable) paths."""
    from deeptutor.multi_user import paths
    from deeptutor.services.path_service import PathService

    _strict(monkeypatch)
    ctx.mark_serving(True)
    try:
        with ctx.system_actor("cli"):
            assert paths.get_account_path_service() is PathService.get_instance()
            assert paths.current_owner_id() == LOCAL_ADMIN_ID
    finally:
        ctx.mark_serving(False)


def test_web_source_scheduler_skips_accounts_that_no_longer_exist(auth_world, tmp_path):
    from deeptutor.multi_user import paths
    from deeptutor.services.web_source.repository import SQLiteWebSourceSyncRepository
    from deeptutor.services.web_source.scheduler import WebSourceSyncScheduler

    alice = auth_world.create("alice")
    bob = auth_world.create("bob")
    for record in (alice, bob):
        (paths.USERS_ROOT / record["id"]).mkdir(parents=True, exist_ok=True)
    auth_world.delete("bob")

    class _Manager:
        base_dir = tmp_path

        def get_all_web_sources(self):
            return [("kb", {"id": "src", "enabled": True, "auto_sync_enabled": True})]

    repository = SQLiteWebSourceSyncRepository(tmp_path / "jobs.sqlite")
    scheduler = WebSourceSyncScheduler(repository=repository, manager_factory=lambda: _Manager())

    asyncio.run(scheduler._synchronize_sources())

    owners = {owner for owner, _kb, _source in scheduler._sources}
    assert alice["id"] in owners
    assert bob["id"] not in owners
    assert repository.list_jobs(bob["id"], "kb") == []
