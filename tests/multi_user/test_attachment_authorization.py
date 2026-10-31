"""Phase 4.4: attachment URLs are bound to the owner's session on a shared root.

By default an account's attachments live inside its own workspace, so a URL can
only resolve files that account owns. An explicit ``chat_attachment_dir`` turns
that into one directory keyed only by session id; the route then requires the
session to exist in the caller's own session database.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import attachments
from deeptutor.api.routers import auth as auth_router
from deeptutor.multi_user import context as ctx
from deeptutor.services.session import get_sqlite_session_store
from deeptutor.services.storage import attachment_store
from deeptutor.services.storage.attachment_store import (
    LocalDiskAttachmentStore,
    reset_attachment_store,
)

CONTENT = b"alice-private-attachment"


@pytest.fixture
def shared_root(monkeypatch, tmp_path):
    root = tmp_path / "shared-attachments"
    monkeypatch.setattr(
        attachment_store,
        "load_system_settings",
        lambda: {"chat_attachment_dir": str(root)},
    )
    reset_attachment_store()
    yield root
    reset_attachment_store()


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(
        attachments.router,
        prefix="/files/attachments",
        dependencies=[Depends(auth_router.require_auth)],
    )
    return TestClient(app, raise_server_exceptions=False)


def _alice_session_with_attachment(auth_world, root: Path) -> str:
    from deeptutor.services.auth import TokenPayload

    record = auth_world.create("alice")
    payload = TokenPayload(username="alice", role="user", user_id=record["id"])
    token = ctx.set_current_user(ctx.user_from_token_payload(payload))
    try:
        session = asyncio.run(get_sqlite_session_store().create_session(title="alice chat"))
        url = asyncio.run(
            LocalDiskAttachmentStore(root=root).put(
                session_id=session["id"],
                attachment_id="att1",
                filename="notes.txt",
                data=CONTENT,
            )
        )
    finally:
        ctx.reset_current_user(token)
    return url


def test_shared_root_serves_the_owner_of_the_session(auth_world, shared_root) -> None:
    url = _alice_session_with_attachment(auth_world, shared_root)
    response = _client().get(url, headers=auth_world.headers("alice"))
    assert response.status_code == 200
    assert response.content == CONTENT


@pytest.mark.parametrize("who", ["bob", "root"])
def test_shared_root_refuses_another_account_that_knows_the_session_id(
    auth_world, shared_root, who
) -> None:
    url = _alice_session_with_attachment(auth_world, shared_root)
    auth_world.create("bob")
    response = _client().get(url, headers=auth_world.headers(who))
    assert response.status_code == 404
    assert CONTENT not in response.content


def test_shared_root_requires_authentication(auth_world, shared_root) -> None:
    url = _alice_session_with_attachment(auth_world, shared_root)
    assert _client().get(url).status_code == 401


def test_default_root_is_per_account_and_unaffected(auth_world, monkeypatch) -> None:
    monkeypatch.setattr(attachment_store, "load_system_settings", lambda: {})
    assert attachment_store.attachment_root_is_shared() is False


def test_a_configured_directory_is_what_marks_the_root_shared(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        attachment_store, "load_system_settings", lambda: {"chat_attachment_dir": str(tmp_path)}
    )
    assert attachment_store.attachment_root_is_shared() is True
