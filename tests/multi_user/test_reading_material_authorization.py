"""Phase 4.4: reading materials are authorized per resource, not per route.

Two independent accounts upload into their own libraries; neither can reach the
other's originals, renders, exports, annotations or derived state by changing an
ID. A restricted learner may open only administrator-assigned materials on
*every* material route, including revisions, media and EPUB pairings.
"""

from __future__ import annotations

import ast
import io
import json
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import reading
from deeptutor.multi_user import learning_access

pymupdf = pytest.importorskip("pymupdf")

READING_ROUTER = Path(reading.__file__)
GUARDS = (
    "assert_learning_material",
    "_enforce_learning_materials",
    "_material_file_response",
    "_material_allowed",
)


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 545, 780), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(
        reading.router,
        prefix="/api/reading",
        dependencies=[Depends(auth_router.require_learning_surface)],
    )
    return app


@pytest.fixture
def client(auth_world) -> TestClient:
    return TestClient(_app(), raise_server_exceptions=False)


def _upload(client: TestClient, headers: dict, text: str, name: str = "notes.pdf") -> str:
    response = client.post(
        "/api/reading/materials",
        files={"file": (name, io.BytesIO(_pdf(text)), "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["material_id"]


# ---------------------------------------------------------------------------
# structure: no material route may lack the assigned-material rule
# ---------------------------------------------------------------------------


def _route_functions() -> list[tuple[ast.AsyncFunctionDef, str, str]]:
    source = READING_ROUTER.read_text(encoding="utf-8")
    found = []
    for node in ast.parse(source).body:
        if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        decorators = [ast.unparse(item) for item in node.decorator_list]
        route = next((item for item in decorators if item.startswith("router.")), None)
        if route is not None:
            found.append((node, route, ast.get_source_segment(source, node) or ""))
    return found


def test_every_material_route_applies_the_assigned_material_rule() -> None:
    unguarded = []
    for node, route, body in _route_functions():
        names = {arg.arg for arg in node.args.args}
        takes_material = "material_id" in names or "/epub-pairings" in route
        if takes_material and not any(guard in body for guard in GUARDS):
            unguarded.append(f"{node.name} {route}")
    assert unguarded == []


@pytest.mark.parametrize(
    "function",
    [
        "list_material_revisions",
        "get_revision_unit",
        "list_material_media",
        "get_material_media",
        "epub_pairings",
        "remove_epub_pairing",
    ],
)
def test_the_six_previously_unchecked_routes_are_guarded(function: str) -> None:
    body = next(body for node, _route, body in _route_functions() if node.name == function)
    assert any(guard in body for guard in GUARDS)


def test_the_file_response_helper_itself_checks_the_assignment() -> None:
    source = READING_ROUTER.read_text(encoding="utf-8")
    helper = next(
        ast.get_source_segment(source, node)
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_material_file_response"
    )
    assert "assert_learning_material" in helper


# ---------------------------------------------------------------------------
# restricted learner: assigned materials only, on every route
# ---------------------------------------------------------------------------

LEARNER_PATHS = [
    ("GET", "/materials/{m}/revisions"),
    ("GET", "/materials/{m}/revisions/1/units/1"),
    ("GET", "/materials/{m}/media"),
    ("GET", "/materials/{m}/media/figure.png"),
    ("GET", "/materials/{m}"),
    ("GET", "/materials/{m}/raw"),
    ("GET", "/materials/{m}/render"),
    ("GET", "/materials/{m}/units/1"),
    ("GET", "/materials/{m}/annotations"),
    ("GET", "/materials/{m}/position"),
    ("GET", "/materials/{m}/bookmarks"),
    ("GET", "/materials/{m}/export"),
    ("GET", "/materials/{m}/transcript"),
    ("GET", "/materials/{m}/assets/a.png"),
    ("GET", "/materials/{m}/epub-pairing-candidates"),
    ("DELETE", "/materials/{m}"),
]


@pytest.fixture
def learner(auth_world, monkeypatch):
    auth_world.create("student", preset="learner")
    policy = {
        "allowed_surfaces": ["reading"],
        "reading": {"material_ids": ["assigned-material"], "allow_upload": False},
    }
    real = learning_access.learning_policy_for_user

    def scoped(user_id, **kwargs):
        from deeptutor.multi_user.identity import get_user_by_id

        found = get_user_by_id(user_id)
        if found is not None and found[0] == "student":
            return policy
        return real(user_id, **kwargs)

    monkeypatch.setattr(learning_access, "learning_policy_for_user", scoped)
    return auth_world.headers("student")


@pytest.mark.parametrize("method,template", LEARNER_PATHS)
def test_unassigned_material_is_refused_on_every_route(client, learner, method, template) -> None:
    response = client.request(
        method, "/api/reading" + template.format(m="someone-elses-material"), headers=learner
    )
    assert response.status_code == 403, (method, template, response.text)
    assert (
        "not assigned" in response.json()["detail"] or "cannot modify" in response.json()["detail"]
    )


@pytest.mark.parametrize(
    "method,template",
    [item for item in LEARNER_PATHS if item[0] == "GET"],
)
def test_assigned_material_passes_the_assignment_rule(client, learner, method, template) -> None:
    response = client.request(
        method, "/api/reading" + template.format(m="assigned-material"), headers=learner
    )
    # The material does not exist in this library, so anything but a 403 shows the
    # assignment rule let the request through to the store.
    assert response.status_code != 403, (template, response.text)


def _write_pairings(auth_world, username: str, rows: list[dict]) -> None:
    from deeptutor.multi_user.context import reset_current_user, set_current_user
    from deeptutor.multi_user.identity import get_user
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user
    from deeptutor.reading import epub_bilingual

    record = get_user(username)
    user = CurrentUser(
        id=record["id"],
        username=username,
        role="user",
        scope=scope_for_user(record["id"], is_admin=False),
    )
    token = set_current_user(user)
    try:
        store = reading._store()
        path = epub_bilingual._pairing_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows), encoding="utf-8")
    finally:
        reset_current_user(token)


def test_epub_pairings_are_filtered_to_assigned_materials(client, auth_world, learner) -> None:
    rows = [
        {
            "pairing_id": "p-assigned",
            "english_material_id": "assigned-material",
            "chinese_material_id": "assigned-material",
        },
        {
            "pairing_id": "p-secret",
            "english_material_id": "assigned-material",
            "chinese_material_id": "unassigned-material",
        },
    ]
    _write_pairings(auth_world, "student", rows)

    listed = client.get("/api/reading/epub-pairings", headers=learner)
    assert listed.status_code == 200
    assert [row["pairing_id"] for row in listed.json()] == ["p-assigned"]
    assert "unassigned-material" not in listed.text


def test_epub_pairing_delete_checks_the_materials_it_names(client, auth_world, learner) -> None:
    _write_pairings(
        auth_world,
        "student",
        [
            {
                "pairing_id": "p-secret",
                "english_material_id": "assigned-material",
                "chinese_material_id": "unassigned-material",
            }
        ],
    )
    refused = client.delete("/api/reading/epub-pairings/p-secret", headers=learner)
    assert refused.status_code == 403
    # Still there: the refused delete changed nothing.
    assert client.get("/api/reading/epub-pairings", headers=learner).json() == []
    _write_pairings(auth_world, "student", [])


def test_unrestricted_accounts_are_unaffected_by_the_assignment_rule(client, auth_world) -> None:
    auth_world.create("alice")
    headers = auth_world.headers("alice")
    for template in ("/materials/m/revisions", "/materials/m/media", "/epub-pairings"):
        assert client.get("/api/reading" + template, headers=headers).status_code != 403


# ---------------------------------------------------------------------------
# two independent accounts: ownership isolation by substituted IDs
# ---------------------------------------------------------------------------


def test_each_user_reads_only_their_own_materials(client, auth_world) -> None:
    auth_world.create("alice")
    auth_world.create("bob")
    alice, bob = auth_world.headers("alice"), auth_world.headers("bob")
    alice_material = _upload(client, alice, "Alice private thesis chapter one.")
    bob_material = _upload(client, bob, "Bob private lab notes.")

    own = client.get(f"/api/reading/materials/{alice_material}", headers=alice)
    assert own.status_code == 200
    assert [
        row["material_id"] for row in client.get("/api/reading/materials", headers=alice).json()
    ] == [alice_material]
    assert [
        row["material_id"] for row in client.get("/api/reading/materials", headers=bob).json()
    ] == [bob_material]
    # An administrator's library is the admin workspace, not a view of users' files.
    assert client.get("/api/reading/materials", headers=auth_world.headers("root")).json() == []


@pytest.mark.parametrize(
    "method,template,body",
    [
        ("GET", "/materials/{m}", None),
        ("GET", "/materials/{m}/raw", None),
        ("GET", "/materials/{m}/render", None),
        ("GET", "/materials/{m}/units/1", None),
        ("GET", "/materials/{m}/export", None),
        ("GET", "/materials/{m}/annotations", None),
        ("GET", "/materials/{m}/position", None),
        ("GET", "/materials/{m}/bookmarks", None),
        ("GET", "/materials/{m}/revisions", None),
        ("PUT", "/materials/{m}/position", {"locator": 1}),
        ("POST", "/materials/{m}/bookmarks", {"locator": 1, "label": "x"}),
        ("DELETE", "/materials/{m}", None),
    ],
)
def test_another_users_material_id_is_not_found_for_read_write_export_and_delete(
    client, auth_world, method, template, body
) -> None:
    auth_world.create("alice")
    auth_world.create("bob")
    alice, bob = auth_world.headers("alice"), auth_world.headers("bob")
    material = _upload(client, alice, "Alice private thesis chapter one.")

    attempt = client.request(
        method,
        "/api/reading" + template.format(m=material),
        headers=bob,
        json=body,
    )
    assert attempt.status_code == 404, (method, template, attempt.text)
    assert "Alice private" not in attempt.text

    # The owner's data is intact after every refused attempt.
    assert client.get(f"/api/reading/materials/{material}", headers=alice).status_code == 200
    assert (
        client.get(f"/api/reading/materials/{material}/units/1", headers=alice).status_code == 200
    )


def test_another_users_media_index_is_empty_and_files_are_not_served(client, auth_world) -> None:
    """The media index is documented as "empty if none", so a foreign ID reveals nothing."""
    auth_world.create("alice")
    auth_world.create("bob")
    material = _upload(client, auth_world.headers("alice"), "Alice private thesis chapter one.")
    bob = auth_world.headers("bob")

    listing = client.get(f"/api/reading/materials/{material}/media", headers=bob)
    assert listing.status_code == 200 and listing.json() == []
    served = client.get(f"/api/reading/materials/{material}/media/figure.png", headers=bob)
    assert served.status_code in (404, 400)


def test_owner_can_read_render_and_export_their_material(client, auth_world) -> None:
    auth_world.create("alice")
    alice = auth_world.headers("alice")
    material = _upload(client, alice, "Alice private thesis chapter one.")
    assert client.get(f"/api/reading/materials/{material}/raw", headers=alice).status_code == 200
    assert client.get(f"/api/reading/materials/{material}/render", headers=alice).status_code == 200
    assert client.get(f"/api/reading/materials/{material}/export", headers=alice).status_code == 200
    unit = client.get(f"/api/reading/materials/{material}/units/1", headers=alice).json()
    assert "Alice private" in unit["text"]


def test_unauthenticated_reading_requests_are_401(client, auth_world) -> None:
    auth_world.create("alice")
    material = _upload(client, auth_world.headers("alice"), "Alice private thesis.")
    assert client.get(f"/api/reading/materials/{material}/raw").status_code == 401
    assert client.get("/api/reading/materials").status_code == 401


def test_a_deleted_account_cannot_keep_reading_with_its_token(client, auth_world) -> None:
    auth_world.create("alice")
    alice = auth_world.headers("alice")
    material = _upload(client, alice, "Alice private thesis chapter one.")
    auth_world.delete("alice")
    assert client.get(f"/api/reading/materials/{material}/raw", headers=alice).status_code == 401
