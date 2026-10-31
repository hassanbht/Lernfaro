"""Phase 4.4: knowledge-base and derived-content authorization across accounts.

Two independent accounts own distinct (and same-named) resources. Neither can
reach the other's documents, previews, derived pages or task controls by
changing a name or an ID; an administrator has no implicit access to a user's
private library; and explicit sharing (an administrator assigning an admin KB)
grants exactly read access.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import knowledge
from deeptutor.core.errors import AccessError
from deeptutor.knowledge.manager import KnowledgeBaseManager
from deeptutor.multi_user import context as ctx
from deeptutor.multi_user.knowledge_access import (
    admin_kb_manager,
    current_kb_manager,
    resolve_kb,
)
from deeptutor.services import auth as auth_service

pymupdf = pytest.importorskip("pymupdf")

SECRET = "private-syllabus-contents"


def _make_kb(manager: KnowledgeBaseManager, name: str, files: dict[str, bytes] | None = None):
    raw = Path(manager.base_dir) / name / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for filename, data in (files or {}).items():
        (raw / filename).write_bytes(data)
    manager.register_knowledge_base(name, description=f"test KB {name}")


@pytest.fixture
def world(auth_world):
    """Three accounts (root admin, alice, bob) plus a binder for each."""

    class World:
        def __init__(self) -> None:
            self.auth = auth_world
            self.alice = auth_world.create("alice")
            self.bob = auth_world.create("bob")

        def bind(self, username: str):
            record = auth_service._load_users()[username]
            payload = auth_service.TokenPayload(
                username=username, role=str(record["role"]), user_id=str(record["id"])
            )

            @contextmanager
            def bound():
                token = ctx.set_current_user(ctx.user_from_token_payload(payload))
                try:
                    yield
                finally:
                    ctx.reset_current_user(token)

            return bound()

    return World()


# Since the v1.7.0 integration the resolver raises the transport-independent
# AccessError (main.py translates it to its status); either form is a refusal.
_REFUSED = (HTTPException, AccessError)


def _kb_client() -> TestClient:
    app = FastAPI()

    # Same translation main.py installs for the application.
    @app.exception_handler(AccessError)
    async def _access_error(_request: Request, exc: AccessError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    app.include_router(
        knowledge.router, prefix="/api", dependencies=[Depends(auth_router.require_auth)]
    )
    return TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# resolution: names are scoped to the account
# ---------------------------------------------------------------------------


def test_same_named_kbs_of_two_accounts_are_distinct_resources(world) -> None:
    with world.bind("alice"):
        _make_kb(current_kb_manager(), "notes", {"a.txt": b"alice"})
        alice_dir = resolve_kb("notes").base_dir
    with world.bind("bob"):
        _make_kb(current_kb_manager(), "notes", {"b.txt": b"bob"})
        bob_dir = resolve_kb("notes").base_dir

    assert alice_dir != bob_dir
    assert (alice_dir / "notes" / "raw" / "a.txt").exists()
    assert not (alice_dir / "notes" / "raw" / "b.txt").exists()


def test_a_users_private_kb_is_invisible_to_another_user_and_to_admins(world) -> None:
    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-only")

    for who in ("bob", "root"):
        with world.bind(who):
            with pytest.raises(_REFUSED) as caught:
                resolve_kb("alice-only")
            assert caught.value.status_code == 404
            with pytest.raises(_REFUSED):
                resolve_kb("user:kb:alice-only")


def test_admin_kb_requires_an_explicit_grant_and_is_read_only(world) -> None:
    from deeptutor.multi_user.grants import save_grant

    with world.bind("root"):
        _make_kb(admin_kb_manager(), "course-pack")

    with world.bind("alice"):
        with pytest.raises(_REFUSED) as denied:
            resolve_kb("admin:kb:course-pack")
        assert denied.value.status_code == 403

    save_grant(
        world.alice["id"],
        {"knowledge_bases": [{"resource_id": "admin:kb:course-pack", "name": "course-pack"}]},
    )

    with world.bind("alice"):
        shared = resolve_kb("admin:kb:course-pack")
        assert shared.assigned and shared.read_only
        with pytest.raises(_REFUSED) as write:
            resolve_kb("admin:kb:course-pack", require_write=True)
        assert write.value.status_code == 403
    # The grant is per user: bob still has no access.
    with world.bind("bob"):
        with pytest.raises(_REFUSED) as other:
            resolve_kb("admin:kb:course-pack")
        assert other.value.status_code == 403


def test_a_directory_without_a_registration_is_not_adopted_by_guessing(world) -> None:
    """Ownership is never inferred from where files happen to sit."""
    with world.bind("bob"):
        base = current_kb_manager().base_dir
    orphan = Path(base) / "orphan" / "raw"
    orphan.mkdir(parents=True)
    (orphan / "found-on-disk.txt").write_text(SECRET)

    with world.bind("bob"):
        with pytest.raises(_REFUSED) as caught:
            resolve_kb("orphan")
        assert caught.value.status_code == 404
    with world.bind("alice"):
        with pytest.raises(_REFUSED):
            resolve_kb("orphan")


# ---------------------------------------------------------------------------
# HTTP: another account cannot reach, change or control the owner's KB
# ---------------------------------------------------------------------------

FOREIGN_KB_ROUTES = [
    ("GET", "/knowledge-bases/alice-kb"),
    ("GET", "/knowledge-bases/alice-kb/files"),
    ("GET", "/knowledge-bases/alice-kb/files/secret.txt"),
    ("GET", "/knowledge-bases/alice-kb/file-preview-text/secret.txt"),
    ("GET", "/knowledge-bases/alice-kb/visual-assets/abc123"),
    ("GET", "/knowledge-bases/alice-kb/visual-coverage"),
    ("GET", "/knowledge-bases/alice-kb/source-page?source_path=secret.txt&page=1"),
    ("GET", "/knowledge-bases/alice-kb/indexing-run"),
    ("GET", "/knowledge-bases/alice-kb/indexing-readiness"),
    ("GET", "/knowledge-bases/alice-kb/progress"),
    ("DELETE", "/knowledge-bases/alice-kb/files/secret.txt"),
    ("DELETE", "/knowledge-bases/alice-kb"),
    ("POST", "/knowledge-bases/alice-kb/retry"),
    ("POST", "/knowledge-bases/alice-kb/progress/clear"),
    ("POST", "/knowledge-bases/alice-kb/indexing-run/task_1/cancel"),
]


@pytest.mark.parametrize("who", ["bob", "root"])
@pytest.mark.parametrize("method,path", FOREIGN_KB_ROUTES)
def test_foreign_kb_routes_are_refused_and_reveal_nothing(world, who, method, path) -> None:
    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-kb", {"secret.txt": SECRET.encode()})
        alice_file = Path(current_kb_manager().base_dir) / "alice-kb" / "raw" / "secret.txt"

    response = _kb_client().request(method, "/api" + path, headers=world.auth.headers(who))

    assert response.status_code in (403, 404), (who, method, path, response.status_code)
    assert SECRET not in response.text
    assert alice_file.read_text() == SECRET  # nothing was deleted or altered


@pytest.mark.parametrize("who", ["bob", "root"])
def test_kb_config_is_read_from_the_callers_own_catalog_never_the_owners(world, who) -> None:
    """``/config`` is caller-scoped: a foreign KB name yields the caller's own (empty) config."""
    from deeptutor.services.config import get_kb_config_service

    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-kb")
        get_kb_config_service().set_kb_config("alice-kb", {"description": SECRET})

    response = _kb_client().get(
        "/api/knowledge-bases/alice-kb/config", headers=world.auth.headers(who)
    )
    assert response.status_code == 200
    assert SECRET not in response.text

    with world.bind("alice"):
        assert SECRET in str(get_kb_config_service().get_kb_config("alice-kb"))


def test_owner_still_reaches_their_own_kb_through_the_same_routes(world) -> None:
    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-kb", {"secret.txt": SECRET.encode()})

    client = _kb_client()
    headers = world.auth.headers("alice")
    listing = client.get("/api/knowledge-bases/alice-kb/files", headers=headers)
    assert listing.status_code == 200
    assert "secret.txt" in listing.text
    raw = client.get("/api/knowledge-bases/alice-kb/files/secret.txt", headers=headers)
    assert raw.status_code == 200 and SECRET in raw.text


def test_unauthenticated_kb_requests_are_401(world) -> None:
    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-kb", {"secret.txt": SECRET.encode()})
    response = _kb_client().get("/api/knowledge-bases/alice-kb/files/secret.txt")
    assert response.status_code == 401
    assert SECRET not in response.text


def test_a_deleted_owner_loses_access_to_their_own_kb_routes(world) -> None:
    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-kb", {"secret.txt": SECRET.encode()})
    headers = world.auth.headers("alice")
    world.auth.delete("alice")
    response = _kb_client().get("/api/knowledge-bases/alice-kb/files/secret.txt", headers=headers)
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# derived content: source pages / lesson evidence authorize through the KB
# ---------------------------------------------------------------------------


def _pdf_bytes() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 545, 780), "Lesson page text.", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def _source_ref(data: bytes):
    from deeptutor.services.rag.source_pages import SourceRef

    return SourceRef(
        kb_ref="alice-kb",
        document_key="lesson.pdf",
        source_digest=hashlib.sha256(data).hexdigest(),
        page_index=0,
    )


def test_a_source_ref_resolves_only_for_the_account_that_owns_the_kb(world) -> None:
    from deeptutor.services.rag.source_pages import SourcePageError, resolve_source

    data = _pdf_bytes()
    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-kb", {"lesson.pdf": data})
        assert resolve_source(_source_ref(data)).name == "lesson.pdf"

    # A copied, perfectly valid reference (right digest) is not a capability.
    for who in ("bob", "root"):
        with world.bind(who):
            with pytest.raises(SourcePageError) as caught:
                resolve_source(_source_ref(data))
            assert "lesson" not in str(caught.value).lower()


def test_rendering_a_source_page_is_refused_for_another_account(world) -> None:
    from deeptutor.services.rag.source_pages import SourcePageError, render_source_page

    data = _pdf_bytes()
    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-kb", {"lesson.pdf": data})
    with world.bind("bob"):
        with pytest.raises(SourcePageError):
            render_source_page(_source_ref(data))


def test_lesson_source_access_does_not_widen_to_other_accounts_kbs(world) -> None:
    """``learning_source_access`` names refs the *current* account may read, nothing more."""
    from deeptutor.services.workspace.knowledge import learning_source_access

    with world.bind("alice"):
        _make_kb(current_kb_manager(), "alice-kb")
    with world.bind("bob"):
        with learning_source_access(["alice-kb"]):
            with pytest.raises(Exception):
                resolve_kb("alice-kb")


def test_learning_state_roots_are_account_scoped(world) -> None:
    from deeptutor.services.path_service import get_path_service

    roots = {}
    for who in ("alice", "bob", "root"):
        with world.bind(who):
            roots[who] = get_path_service().get_workspace_dir() / "learning"
    assert len({str(root) for root in roots.values()}) == 3
    assert world.alice["id"] in str(roots["alice"])
    assert world.bob["id"] in str(roots["bob"])
    assert world.alice["id"] not in str(roots["bob"])
    assert world.bob["id"] not in str(roots["alice"])
