"""Phase 4.4.1: study courses are private per account and obey the learner policy.

Courses live in the caller's own workspace (path scoped), so another account can
neither list nor open them by id. On top of that a *learning* account may attach
only resources its policy lets it use: a reading workspace is offered only when
every material in it is assigned, and kinds that sit on a surface the account
does not hold (books) or that learners never use (partners) are not offered.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import courses
from deeptutor.multi_user import learning_access
from deeptutor.multi_user.identity import get_user, get_user_by_id


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(
        courses.router,
        prefix="/api/courses",
        dependencies=[Depends(auth_router.require_learning_surface)],
    )
    return app


@pytest.fixture
def client(auth_world) -> TestClient:
    return TestClient(_app(), raise_server_exceptions=False)


def _seed_workspace(as_user, username: str, *, material_ids: list[str], title: str) -> str:
    """Create a reading workspace (with materials) inside the named account's own scope."""
    from deeptutor.reading.catalog_store import ReadingCatalogStore

    record = get_user(username)
    assert record is not None
    with as_user(record["id"], role=record["role"], username=username):
        store = ReadingCatalogStore()
        for material_id in material_ids:
            store.upsert_material(
                content_id=material_id,
                material_id=material_id,
                filename=f"{material_id}.txt",
                title=material_id,
                source_kind="file",
                status="ready",
            )
        return store.create_workspace(title, material_ids).workspace_id


def _seed_notebook(as_user, username: str, name: str) -> str:
    from deeptutor.services.notebook.service import get_notebook_manager

    record = get_user(username)
    assert record is not None
    with as_user(record["id"], role=record["role"], username=username):
        return str(get_notebook_manager().create_notebook(name)["id"])


def _make_course(client, headers, name="Biology") -> str:
    response = client.post("/api/courses", json={"name": name}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["course"]["id"]


def _install_policy(monkeypatch, username: str, policy: dict) -> None:
    real = learning_access.learning_policy_for_user

    def scoped(user_id, **kwargs):
        found = get_user_by_id(user_id)
        if found is not None and found[0] == username:
            return policy
        return real(user_id, **kwargs)

    monkeypatch.setattr(learning_access, "learning_policy_for_user", scoped)


@pytest.fixture
def learner(auth_world, monkeypatch) -> dict:
    auth_world.create("student", preset="learner")
    _install_policy(
        monkeypatch,
        "student",
        {
            "allowed_surfaces": ["chat", "reading"],
            "reading": {"material_ids": ["assigned-doc"], "allow_upload": False},
        },
    )
    return auth_world.headers("student")


# ---------------------------------------------------------------------------
# two independent accounts: courses are private
# ---------------------------------------------------------------------------


def test_courses_are_private_to_the_creating_account(client, auth_world) -> None:
    auth_world.create("alice")
    auth_world.create("bob")
    alice = auth_world.headers("alice")
    bob = auth_world.headers("bob")
    course_id = _make_course(client, alice, "Alice only")

    listed = client.get("/api/courses", headers=alice).json()["courses"]
    assert [c["id"] for c in listed] == [course_id]
    assert client.get("/api/courses", headers=bob).json()["courses"] == []

    probes = [
        ("GET", f"/api/courses/{course_id}/state", None),
        ("PATCH", f"/api/courses/{course_id}", {"name": "stolen"}),
        ("PUT", f"/api/courses/{course_id}/syllabus", {"units": []}),
        ("POST", f"/api/courses/{course_id}/resources", {"kind": "notebook", "ref_id": "n1"}),
        ("DELETE", f"/api/courses/{course_id}/resources/r1", None),
        ("DELETE", f"/api/courses/{course_id}", None),
    ]
    for method, path, body in probes:
        response = client.request(method, path, json=body, headers=bob)
        assert response.status_code == 404, (method, path, response.status_code)

    surviving = client.get("/api/courses", headers=alice).json()["courses"]
    assert [c["name"] for c in surviving] == ["Alice only"]


def test_administrator_role_does_not_expose_a_users_courses(client, auth_world) -> None:
    auth_world.create("alice")
    alice = auth_world.headers("alice")
    root = auth_world.headers("root")
    course_id = _make_course(client, alice, "Private")

    assert client.get("/api/courses", headers=root).json()["courses"] == []
    assert client.get(f"/api/courses/{course_id}/state", headers=root).status_code == 404
    assert client.delete(f"/api/courses/{course_id}", headers=root).status_code == 404
    assert client.get("/api/courses", headers=alice).json()["courses"][0]["id"] == course_id


def test_resource_candidates_never_list_another_accounts_resources(
    client, auth_world, as_user
) -> None:
    auth_world.create("alice")
    auth_world.create("bob")
    alice_nb = _seed_notebook(as_user, "alice", "alice-notes")
    alice_ws = _seed_workspace(as_user, "alice", material_ids=["a-doc"], title="alice-ws")

    bob = client.get("/api/courses/resource-candidates", headers=auth_world.headers("bob"))
    assert bob.status_code == 200
    body = bob.json()["candidates"]
    assert all(row["ref_id"] != alice_nb for row in body["notebook"])
    assert all(row["ref_id"] != alice_ws for row in body["reading_workspace"])

    mine = client.get("/api/courses/resource-candidates", headers=auth_world.headers("alice"))
    mine_body = mine.json()["candidates"]
    assert alice_nb in {row["ref_id"] for row in mine_body["notebook"]}
    assert alice_ws in {row["ref_id"] for row in mine_body["reading_workspace"]}


# ---------------------------------------------------------------------------
# learning account: assigned vs unassigned resources
# ---------------------------------------------------------------------------


def test_learner_is_offered_only_workspaces_whose_materials_are_all_assigned(
    client, auth_world, as_user, learner
) -> None:
    good = _seed_workspace(as_user, "student", material_ids=["assigned-doc"], title="assigned")
    mixed = _seed_workspace(
        as_user, "student", material_ids=["assigned-doc", "other-doc"], title="mixed"
    )
    bad = _seed_workspace(as_user, "student", material_ids=["other-doc"], title="unassigned")

    listed = client.get("/api/courses/resource-candidates", headers=learner).json()["candidates"]
    offered = {row["ref_id"] for row in listed["reading_workspace"]}
    assert good in offered
    assert mixed not in offered
    assert bad not in offered


def test_learner_can_attach_an_assigned_workspace(client, auth_world, as_user, learner) -> None:
    good = _seed_workspace(as_user, "student", material_ids=["assigned-doc"], title="assigned")
    course_id = _make_course(client, learner)

    response = client.post(
        f"/api/courses/{course_id}/resources",
        json={"kind": "reading_workspace", "ref_id": good},
        headers=learner,
    )
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("which", ["unassigned", "mixed", "unknown-id"])
def test_learner_cannot_attach_an_unassigned_workspace_by_changing_the_id(
    client, auth_world, as_user, learner, which
) -> None:
    if which == "unassigned":
        ref = _seed_workspace(as_user, "student", material_ids=["other-doc"], title="x")
    elif which == "mixed":
        ref = _seed_workspace(
            as_user, "student", material_ids=["assigned-doc", "other-doc"], title="x"
        )
    else:
        ref = "rw_does_not_exist"
    course_id = _make_course(client, learner)

    response = client.post(
        f"/api/courses/{course_id}/resources",
        json={"kind": "reading_workspace", "ref_id": ref},
        headers=learner,
    )
    assert response.status_code == 403
    state = client.get(f"/api/courses/{course_id}/state", headers=learner).json()
    assert state["resources"] == []


@pytest.mark.parametrize("kind", ["partner", "partner_group", "book"])
def test_learner_cannot_attach_kinds_outside_its_policy(client, auth_world, learner, kind) -> None:
    # ``book`` needs the books surface and partners are never offered to learners.
    course_id = _make_course(client, learner)
    response = client.post(
        f"/api/courses/{course_id}/resources",
        json={"kind": kind, "ref_id": "anything"},
        headers=learner,
    )
    assert response.status_code == 403


def test_learner_candidates_exclude_partner_and_book_kinds(client, auth_world, learner) -> None:
    listed = client.get("/api/courses/resource-candidates", headers=learner).json()["candidates"]
    assert listed["partner"] == []
    assert listed["partner_group"] == []
    assert listed["book"] == []


def test_existing_unassigned_attachment_is_reported_unavailable(
    client, auth_world, as_user, monkeypatch
) -> None:
    """A reference made before an assignment was narrowed no longer discloses detail."""
    auth_world.create("student", preset="learner")
    headers = auth_world.headers("student")
    ws = _seed_workspace(as_user, "student", material_ids=["doc-1"], title="was-allowed")
    _install_policy(
        monkeypatch,
        "student",
        {"allowed_surfaces": ["chat", "reading"], "reading": {"material_ids": ["doc-1"]}},
    )
    course_id = _make_course(client, headers)
    attached = client.post(
        f"/api/courses/{course_id}/resources",
        json={"kind": "reading_workspace", "ref_id": ws},
        headers=headers,
    )
    assert attached.status_code == 200
    before = client.get(f"/api/courses/{course_id}/state", headers=headers).json()
    assert before["resources"][0]["available"] is True

    _install_policy(
        monkeypatch,
        "student",
        {"allowed_surfaces": ["chat", "reading"], "reading": {"material_ids": ["other"]}},
    )
    after = client.get(f"/api/courses/{course_id}/state", headers=headers).json()
    assert after["resources"][0]["available"] is False
    assert after["resources"][0]["detail"] == {}


def test_unrestricted_account_keeps_the_existing_attach_behaviour(
    client, auth_world, as_user
) -> None:
    auth_world.create("alice")
    headers = auth_world.headers("alice")
    nb = _seed_notebook(as_user, "alice", "mine")
    course_id = _make_course(client, headers)
    response = client.post(
        f"/api/courses/{course_id}/resources",
        json={"kind": "notebook", "ref_id": nb},
        headers=headers,
    )
    assert response.status_code == 200


def test_learner_cannot_use_a_course_to_reach_a_surface_it_does_not_hold(
    client, auth_world, as_user, monkeypatch
) -> None:
    """Notebooks sit on the chat surface: a reading-only learner gets no route to them."""
    auth_world.create("student", preset="learner")
    headers = auth_world.headers("student")
    notebook = _seed_notebook(as_user, "student", "hidden-notes")
    _install_policy(
        monkeypatch,
        "student",
        {"allowed_surfaces": ["reading"], "reading": {"material_ids": ["*"]}},
    )
    course_id = _make_course(client, headers)

    listed = client.get("/api/courses/resource-candidates", headers=headers).json()["candidates"]
    assert listed["notebook"] == []
    refused = client.post(
        f"/api/courses/{course_id}/resources",
        json={"kind": "notebook", "ref_id": notebook},
        headers=headers,
    )
    assert refused.status_code == 403

    _install_policy(
        monkeypatch,
        "student",
        {"allowed_surfaces": ["chat", "reading"], "reading": {"material_ids": ["*"]}},
    )
    allowed = client.post(
        f"/api/courses/{course_id}/resources",
        json={"kind": "notebook", "ref_id": notebook},
        headers=headers,
    )
    assert allowed.status_code == 200


@pytest.mark.parametrize("kind", ["partner", "book"])
def test_learner_never_receives_kinds_it_has_no_surface_for_even_when_they_exist(
    client, auth_world, learner, monkeypatch, kind
) -> None:
    from deeptutor.services import courses_state

    async def existing() -> dict:
        return {"present-1": {"name": "present"}}

    monkeypatch.setitem(courses_state._INDEX_LOADERS, kind, existing)
    course_id = _make_course(client, learner)

    listed = client.get("/api/courses/resource-candidates", headers=learner).json()["candidates"]
    assert listed[kind] == []
    refused = client.post(
        f"/api/courses/{course_id}/resources",
        json={"kind": kind, "ref_id": "present-1"},
        headers=learner,
    )
    assert refused.status_code == 403


def test_unrestricted_account_still_receives_those_kinds(
    client, auth_world, monkeypatch
) -> None:
    from deeptutor.services import courses_state

    async def existing() -> dict:
        return {"present-1": {"name": "present"}}

    auth_world.create("alice")
    headers = auth_world.headers("alice")
    monkeypatch.setitem(courses_state._INDEX_LOADERS, "partner", existing)
    listed = client.get("/api/courses/resource-candidates", headers=headers).json()["candidates"]
    assert [row["ref_id"] for row in listed["partner"]] == ["present-1"]
