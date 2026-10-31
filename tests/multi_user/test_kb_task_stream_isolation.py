"""Phase 4.4: knowledge-base task streams, progress channels and background tasks.

A task ID is not a capability. Logs, events and status of a task belong to the
account that created it, a progress channel is keyed by the account's own
catalog (never a bare KB name two accounts can share), and a queued task
re-resolves its owner when it runs.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
import uuid

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import knowledge
from deeptutor.api.utils.progress_broadcaster import ProgressBroadcaster
from deeptutor.api.utils.task_id_manager import TaskIDManager
from deeptutor.api.utils.task_log_stream import (
    KnowledgeTaskStreamManager,
    get_task_stream_manager,
)
from deeptutor.knowledge.progress_events import install_progress_ports, progress_channel
from deeptutor.knowledge.progress_tracker import ProgressStage, ProgressTracker
from deeptutor.multi_user import context as ctx
from deeptutor.services import auth as auth_service


@pytest.fixture(autouse=True)
def _fresh_task_state(monkeypatch):
    """Task registries are process singletons; give every test its own."""
    monkeypatch.setattr(TaskIDManager, "_task_ids", {})
    monkeypatch.setattr(TaskIDManager, "_task_metadata", {})
    monkeypatch.setattr(TaskIDManager, "_instance", None)
    monkeypatch.setattr(KnowledgeTaskStreamManager, "_instance", None)
    monkeypatch.setattr(ProgressBroadcaster, "_connections", {})
    install_progress_ports(broadcast=None, emit_task_event=None)
    yield
    install_progress_ports(broadcast=None, emit_task_event=None)


def _kb_app() -> FastAPI:
    from fastapi import Request
    from fastapi.responses import JSONResponse

    from deeptutor.core.errors import AccessError

    app = FastAPI()

    # Same translation main.py installs: since v1.7.0 the resolver raises the
    # transport-independent AccessError instead of an HTTP exception.
    @app.exception_handler(AccessError)
    async def _access_error(_request: Request, exc: AccessError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    app.include_router(
        knowledge.router, prefix="/api", dependencies=[Depends(auth_router.require_auth)]
    )
    app.include_router(knowledge.ws_router, prefix="/ws")
    return app


def _as(auth_world, username: str):
    """Context manager that binds the account the way ``require_auth`` would."""
    from contextlib import contextmanager

    record = auth_world.create(username)

    @contextmanager
    def bound():
        payload = auth_service.TokenPayload(username=username, role="user", user_id=record["id"])
        token = ctx.set_current_user(ctx.user_from_token_payload(payload))
        try:
            yield record["id"]
        finally:
            ctx.reset_current_user(token)

    return bound


def _new_task(bound, *, kb: str = "notes") -> str:
    with bound():
        return knowledge._build_unique_task_id("kb_upload", kb)


# ---------------------------------------------------------------------------
# task IDs are bound to their owner
# ---------------------------------------------------------------------------


def test_task_ids_record_the_owner_and_never_collide_across_owners(auth_world):
    manager = TaskIDManager.get_instance()
    alice = manager.generate_task_id("question_gen", "same-key", owner_id="u_alice")
    bob = manager.generate_task_id("question_gen", "same-key", owner_id="u_bob")
    again = manager.generate_task_id("question_gen", "same-key", owner_id="u_alice")

    assert alice != bob
    assert again == alice  # the dedup behaviour holds within one owner
    assert manager.task_owner(alice) == "u_alice"
    assert manager.task_owner(bob) == "u_bob"
    assert manager.task_owner("kb_unknown") == ""


def test_build_unique_task_id_binds_the_creating_account(auth_world):
    alice = _as(auth_world, "alice")
    task_id = _new_task(alice)
    with alice() as alice_id:
        assert TaskIDManager.get_instance().task_owner(task_id) == alice_id


# ---------------------------------------------------------------------------
# SSE log stream
# ---------------------------------------------------------------------------


def test_owner_can_stream_their_task_logs(auth_world):
    alice = _as(auth_world, "alice")
    task_id = _new_task(alice)
    get_task_stream_manager().emit_complete(task_id, "done")

    response = TestClient(_kb_app()).get(
        f"/api/knowledge-bases/tasks/{task_id}/stream", headers=auth_world.headers("alice")
    )
    assert response.status_code == 200
    assert "event: complete" in response.text


def test_another_user_cannot_stream_someone_elses_task(auth_world):
    alice = _as(auth_world, "alice")
    auth_world.create("bob")
    task_id = _new_task(alice)
    manager = get_task_stream_manager()
    manager.emit_log(task_id, "indexing private-thesis-draft.pdf")
    # Terminal event: were the owner check ever lost, the stream would end (and the
    # assertions below would fail) instead of hanging the test run.
    manager.emit_complete(task_id, "done")

    response = TestClient(_kb_app()).get(
        f"/api/knowledge-bases/tasks/{task_id}/stream", headers=auth_world.headers("bob")
    )
    assert response.status_code == 404
    assert "private-thesis-draft" not in response.text


def test_an_administrator_has_no_implicit_access_to_a_users_task(auth_world):
    alice = _as(auth_world, "alice")
    task_id = _new_task(alice)
    get_task_stream_manager().emit_log(task_id, "indexing private-thesis-draft.pdf")
    get_task_stream_manager().emit_complete(task_id, "done")

    response = TestClient(_kb_app()).get(
        f"/api/knowledge-bases/tasks/{task_id}/stream", headers=auth_world.headers("root")
    )
    assert response.status_code == 404
    assert "private-thesis-draft" not in response.text


def test_unknown_or_guessed_task_ids_are_refused_and_create_nothing(auth_world):
    auth_world.create("bob")
    manager = get_task_stream_manager()
    guessed = "kb_upload_20260101_000000_deadbeef"
    # Events exist for the id but no task is registered under it (a guess, or a
    # leftover after a restart). Without the terminal event a missing check would hang.
    manager.emit_complete(guessed, "done")

    response = TestClient(_kb_app()).get(
        f"/api/knowledge-bases/tasks/{guessed}/stream", headers=auth_world.headers("bob")
    )
    assert response.status_code == 404
    assert "complete" not in response.text
    # The old route registered a subscription slot for any id it was asked about.
    assert guessed not in manager._subscribers


def test_unauthenticated_stream_is_401(auth_world):
    alice = _as(auth_world, "alice")
    task_id = _new_task(alice)
    assert (
        TestClient(_kb_app()).get(f"/api/knowledge-bases/tasks/{task_id}/stream").status_code
        == 401
    )


def test_ownerless_task_is_not_visible_to_anyone(auth_world):
    """A task with no recorded owner fails closed rather than open."""
    auth_world.create("bob")
    task_id = TaskIDManager.get_instance().generate_task_id("kb_upload", "legacy-key")
    get_task_stream_manager().emit_complete(task_id, "done")
    response = TestClient(_kb_app()).get(
        f"/api/knowledge-bases/tasks/{task_id}/stream", headers=auth_world.headers("bob")
    )
    assert response.status_code == 404


def test_task_events_are_never_delivered_to_another_users_subscription(auth_world):
    alice = _as(auth_world, "alice")
    task_a = _new_task(alice)
    bob = _as(auth_world, "bob")
    task_b = _new_task(bob)
    manager = get_task_stream_manager()
    manager.emit_log(task_a, "alice-only-line")
    manager.emit_log(task_b, "bob-only-line")
    manager.emit_complete(task_b, "done")

    response = TestClient(_kb_app()).get(
        f"/api/knowledge-bases/tasks/{task_b}/stream", headers=auth_world.headers("bob")
    )
    assert response.status_code == 200
    assert "bob-only-line" in response.text
    assert "alice-only-line" not in response.text


# ---------------------------------------------------------------------------
# progress WebSocket + broadcaster channels
# ---------------------------------------------------------------------------


def test_progress_channel_is_scoped_to_the_catalog_not_the_kb_name(tmp_path):
    first = progress_channel(tmp_path / "alice" / "knowledge_bases", "notes")
    second = progress_channel(tmp_path / "bob" / "knowledge_bases", "notes")
    assert first != second
    assert first != "notes" and second != "notes"
    assert first == progress_channel(tmp_path / "alice" / "knowledge_bases", "notes")


def test_progress_tracker_broadcasts_on_the_scoped_channel(tmp_path, monkeypatch):
    from deeptutor.runtime import mode

    monkeypatch.setattr(mode, "is_server", lambda: True)
    keys: list[str] = []

    async def record(key: str, _progress: dict) -> None:
        keys.append(key)

    install_progress_ports(broadcast=record, emit_task_event=None)
    base = tmp_path / "alice" / "knowledge_bases"
    base.mkdir(parents=True)
    (base / "notes").mkdir()

    async def run() -> None:
        tracker = ProgressTracker("notes", base)
        tracker._notify({"stage": ProgressStage.INITIALIZING.value})
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert keys == [progress_channel(base, "notes")]
    assert keys != ["notes"]


def test_two_accounts_with_the_same_kb_name_do_not_share_progress(tmp_path):
    class _Socket:
        def __init__(self) -> None:
            self.received: list[dict] = []

        async def send_json(self, payload: dict) -> None:
            self.received.append(payload)

    async def run() -> tuple[list, list]:
        broadcaster = ProgressBroadcaster()
        alice_ws, bob_ws = _Socket(), _Socket()
        alice_key = progress_channel(tmp_path / "alice", "notes")
        bob_key = progress_channel(tmp_path / "bob", "notes")
        await broadcaster.connect(alice_key, alice_ws)  # type: ignore[arg-type]
        await broadcaster.connect(bob_key, bob_ws)  # type: ignore[arg-type]
        await broadcaster.broadcast(alice_key, {"message": "alice-private-file.pdf"})
        return alice_ws.received, bob_ws.received

    alice_frames, bob_frames = asyncio.run(run())
    assert len(alice_frames) == 1
    assert bob_frames == []


def test_progress_websocket_subscribes_each_account_to_its_own_channel(auth_world, monkeypatch):
    auth_world.create("alice")
    auth_world.create("bob")
    keys: dict[str, str] = {}

    broadcaster = ProgressBroadcaster.get_instance()

    async def connect(key, _websocket):
        keys[ctx.get_current_user().username] = key

    async def disconnect(_key, _websocket):
        return None

    monkeypatch.setattr(broadcaster, "connect", connect)
    monkeypatch.setattr(broadcaster, "disconnect", disconnect)
    client = TestClient(_kb_app())
    for name in ("alice", "bob"):
        token = auth_world.token(name)
        with client.websocket_connect(f"/ws/knowledge-bases/notes/progress?token={token}") as sock:
            sock.receive_json()

    assert set(keys) == {"alice", "bob"}
    assert keys["alice"] != keys["bob"]
    assert "notes" not in {keys["alice"], keys["bob"]}


def test_progress_websocket_refuses_another_users_task_id(auth_world, monkeypatch):
    alice = _as(auth_world, "alice")
    auth_world.create("bob")
    task_id = _new_task(alice)
    TaskIDManager.get_instance().update_task_status(task_id, "error", error="alice-private-error")
    connected: list[str] = []

    broadcaster = ProgressBroadcaster.get_instance()

    async def connect(key, _websocket):
        connected.append(key)

    monkeypatch.setattr(broadcaster, "connect", connect)
    client = TestClient(_kb_app())
    token = auth_world.token("bob")
    with client.websocket_connect(
        f"/ws/knowledge-bases/notes/progress?task_id={task_id}&token={token}"
    ) as sock:
        frame = sock.receive_json()

    assert frame["type"] == "error"
    assert "alice-private-error" not in str(frame)
    assert connected == []  # never subscribed


def test_progress_websocket_still_serves_the_owner_their_own_task(auth_world, monkeypatch):
    alice = _as(auth_world, "alice")
    task_id = _new_task(alice)
    TaskIDManager.get_instance().update_task_status(task_id, "completed")

    broadcaster = ProgressBroadcaster.get_instance()

    async def noop(_key, _websocket):
        return None

    monkeypatch.setattr(broadcaster, "connect", noop)
    monkeypatch.setattr(broadcaster, "disconnect", noop)
    client = TestClient(_kb_app())
    token = auth_world.token("alice")
    with client.websocket_connect(
        f"/ws/knowledge-bases/notes/progress?task_id={task_id}&token={token}"
    ) as sock:
        frame = sock.receive_json()
    assert frame["type"] == "progress"
    assert frame["data"]["stage"] == "completed"


# ---------------------------------------------------------------------------
# cancellation / status / retry are scoped to the account's own catalog
# ---------------------------------------------------------------------------


def test_cancel_and_status_routes_resolve_inside_the_callers_own_catalog(auth_world, monkeypatch):
    """Same KB name, two accounts: each address space is private to its owner."""
    auth_world.create("alice")
    auth_world.create("bob")
    seen: dict[str, Path] = {}

    def request_cancel(kb_dir, task_id):
        seen["cancel"] = Path(kb_dir)
        return True

    import deeptutor.knowledge.indexing_run as indexing_run

    monkeypatch.setattr(indexing_run, "request_cancel", request_cancel)
    client = TestClient(_kb_app(), raise_server_exceptions=False)

    for name in ("alice", "bob"):
        response = client.post(
            "/api/knowledge-bases/notes/indexing-run/task_x/cancel",
            headers=auth_world.headers(name),
        )
        # "notes" exists for neither account: refused, and nothing was cancelled.
        assert response.status_code in (403, 404)
    assert "cancel" not in seen


# ---------------------------------------------------------------------------
# background tasks re-resolve their owner at run time
# ---------------------------------------------------------------------------


def _captured_owner(auth_world, username: str):
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user

    record = auth_world.create(username)
    return CurrentUser(
        id=record["id"],
        username=username,
        role="user",
        scope=scope_for_user(record["id"], is_admin=False),
    )


def test_revalidated_task_owner_fails_the_task_for_a_deleted_account(auth_world):
    owner = _captured_owner(auth_world, "alice")
    task_id = TaskIDManager.get_instance().generate_task_id("kb_upload", "k", owner_id=owner.id)
    auth_world.delete("alice")

    assert knowledge._revalidated_task_owner(owner, task_id) is None

    metadata = TaskIDManager.get_instance().get_task_metadata(task_id)
    assert metadata["status"] == "error"
    last = list(get_task_stream_manager()._buffers[task_id])[-1]
    assert last["event"] == "failed"
    assert last["payload"]["error_code"] == "account_unavailable"


def test_revalidated_task_owner_returns_the_current_role_for_a_demoted_account(auth_world):
    record = auth_world.create("boss", role="admin")
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import admin_scope

    owner = CurrentUser(id=record["id"], username="boss", role="admin", scope=admin_scope())
    auth_world.set_role("boss", "user")
    fresh = knowledge._revalidated_task_owner(owner, "kb_upload_x")
    assert fresh is not None and fresh.role == "user" and fresh.scope.kind == "user"


@pytest.mark.parametrize("how", ["deleted", "disabled"])
def test_upload_task_for_an_unavailable_owner_never_touches_the_files(
    auth_world, tmp_path, how
):
    owner = _captured_owner(auth_world, "alice")
    task_id = TaskIDManager.get_instance().generate_task_id("kb_upload", "k", owner_id=owner.id)
    staged = tmp_path / "upload.txt"
    staged.write_text("private lecture notes")
    if how == "deleted":
        auth_world.delete("alice")
    else:
        auth_world.set_disabled("alice")

    result = asyncio.run(
        knowledge.run_upload_processing_task(
            kb_name="notes",
            base_dir=str(tmp_path),
            uploaded_file_paths=[str(staged)],
            task_id=task_id,
            owner=owner,
        )
    )

    assert result is None
    assert TaskIDManager.get_instance().get_task_metadata(task_id)["status"] == "error"
    assert staged.read_text() == "private lecture notes"  # nothing was processed or moved


def test_reindex_task_for_a_deleted_owner_does_not_run(auth_world, tmp_path):
    owner = _captured_owner(auth_world, "alice")
    task_id = TaskIDManager.get_instance().generate_task_id("kb_reindex", "k", owner_id=owner.id)
    auth_world.delete("alice")

    result = asyncio.run(
        knowledge.run_reindex_task(
            kb_name="notes",
            base_dir=str(tmp_path),
            task_id=task_id,
            signature_hash="sig",
            owner=owner,
        )
    )
    assert result is None
    assert TaskIDManager.get_instance().get_task_metadata(task_id)["status"] == "error"


def test_initialization_task_for_a_deleted_owner_does_not_run(auth_world, tmp_path):
    owner = _captured_owner(auth_world, "alice")
    task_id = TaskIDManager.get_instance().generate_task_id("kb_init", "k", owner_id=owner.id)
    auth_world.delete("alice")
    # No tracker or provider on purpose: any attempt to do real work would raise.
    initializer = SimpleNamespace(owner=owner, kb_name="notes", progress_tracker=None)

    result = asyncio.run(knowledge.run_initialization_task(initializer, task_id))
    assert result is None
    assert TaskIDManager.get_instance().get_task_metadata(task_id)["status"] == "error"


def test_task_ids_cannot_be_redirected_by_guessing(auth_world):
    """The task a stream/status call names is checked against its creator."""
    alice = _as(auth_world, "alice")
    bob = _as(auth_world, "bob")
    mine = _new_task(alice, kb=f"notes-{uuid.uuid4().hex[:6]}")
    with bob():
        assert knowledge._task_owned_by_current_user(mine) is False
    with alice():
        assert knowledge._task_owned_by_current_user(mine) is True
        assert knowledge._task_owned_by_current_user("kb_upload_unknown") is False
