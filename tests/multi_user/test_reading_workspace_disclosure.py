"""Phase 4.15.2: collection routes never name or read a material the learner may not open.

A collection lives in one account and can outlive an assignment: the administrator
revokes a material that is still a tab, still the active tab, and still the
material a reading conversation was attached to. The material routes already
refuse it; these tests pin the collection routes that answer *about* it — the
workspace payload every mutation returns, the conversation list, and the ask hint
that is written from the active material's text.
"""

from __future__ import annotations

import io

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import reading
from deeptutor.multi_user import learning_access
from deeptutor.services import reading_hints

pymupdf = pytest.importorskip("pymupdf")


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 545, 780), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def client(auth_world) -> TestClient:
    app = FastAPI()
    app.include_router(
        reading.router,
        prefix="/api/reading",
        dependencies=[Depends(auth_router.require_learning_surface)],
    )
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def world(client, auth_world, monkeypatch):
    """A learner whose collection holds one assigned and one revoked material.

    Both are uploaded and arranged while the account is unrestricted, the
    revoked one is left active with a conversation attached, and only then is
    the assignment narrowed — the order an administrator's revocation happens in.
    """
    auth_world.create("student", preset="learner")
    headers = auth_world.headers("student")
    policy: dict = {
        "allowed_surfaces": ["reading"],
        "reading": {"material_ids": ["*"], "allow_upload": True},
    }
    real = learning_access.learning_policy_for_user

    def scoped(user_id, **kwargs):
        from deeptutor.multi_user.identity import get_user_by_id

        found = get_user_by_id(user_id)
        if found is not None and found[0] == "student":
            return policy
        return real(user_id, **kwargs)

    monkeypatch.setattr(learning_access, "learning_policy_for_user", scoped)

    def upload(name: str, text: str) -> str:
        response = client.post(
            "/api/reading/materials",
            files={"file": (name, io.BytesIO(_pdf(text)), "application/pdf")},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()["material_id"]

    kept = upload("kept.pdf", "Assigned reading about photosynthesis.")
    revoked = upload("revoked.pdf", "Revoked reading about the secret syllabus.")
    created = client.post(
        "/api/reading/workspaces",
        json={"title": "Biology", "material_ids": [kept, revoked]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    workspace_id = created.json()["workspace"]["workspace_id"]
    activated = client.put(
        f"/api/reading/workspaces/{workspace_id}/materials/{revoked}/active", headers=headers
    )
    assert activated.status_code == 200, activated.text
    session = client.post(
        f"/api/reading/workspaces/{workspace_id}/sessions",
        json={"title": "About the revoked one", "active_material_id": revoked},
        headers=headers,
    )
    assert session.status_code == 201, session.text

    policy["reading"] = {"material_ids": [kept], "allow_upload": False}
    return {
        "headers": headers,
        "kept": kept,
        "revoked": revoked,
        "workspace_id": workspace_id,
        "session_id": session.json()["session"]["session_id"],
    }


def test_every_workspace_mutation_answers_without_the_revoked_material(client, world) -> None:
    headers, workspace_id = world["headers"], world["workspace_id"]
    base = f"/api/reading/workspaces/{workspace_id}"
    responses = [
        client.patch(base, json={"title": "Biology II"}, headers=headers),
        client.put(f"{base}/materials/{world['kept']}/active", headers=headers),
        client.get(base, headers=headers),
        client.get("/api/reading/workspaces", headers=headers),
    ]

    for response in responses:
        assert response.status_code == 200, response.text
        assert world["revoked"] not in response.text


def test_the_workspace_payload_reports_progress_only_for_visible_tabs(client, world) -> None:
    payload = client.get(
        f"/api/reading/workspaces/{world['workspace_id']}", headers=world["headers"]
    ).json()["workspace"]

    assert [tab["material"]["material_id"] for tab in payload["tabs"]] == [world["kept"]]
    # The revoked material's page is not part of the figure.
    assert payload["reading_progress"]["unit_count"] == 1
    assert payload["reading_progress"]["materials_ready"] == 1


def test_the_conversation_list_does_not_name_the_revoked_material(client, world) -> None:
    base = f"/api/reading/workspaces/{world['workspace_id']}"
    listed = client.get(f"{base}/sessions", headers=world["headers"])
    detail = client.get(base, headers=world["headers"])
    renamed = client.patch(
        f"{base}/sessions/{world['session_id']}",
        json={"title": "Renamed"},
        headers=world["headers"],
    )

    for response in (listed, detail, renamed):
        assert response.status_code == 200, response.text
        assert world["revoked"] not in response.text
    assert listed.json()["sessions"][0]["active_material_id"] is None


def test_the_ask_hint_is_not_written_from_a_revoked_active_material(
    client, world, monkeypatch
) -> None:
    calls: list[str] = []

    async def generating(workspace_id, *args, **kwargs):
        calls.append(workspace_id)
        return {"hint": "generated", "material_id": "x", "generated_at": 1.0}

    monkeypatch.setattr(reading_hints, "get_ask_hint", generating)

    response = client.get(
        f"/api/reading/workspaces/{world['workspace_id']}/ask-hint", headers=world["headers"]
    )

    assert response.status_code == 200
    assert response.json()["hint"] == ""
    assert response.json()["material_id"] == ""
    assert world["revoked"] not in response.text
    assert calls == []


def test_the_ask_hint_still_runs_for_an_assigned_active_material(
    client, world, monkeypatch
) -> None:
    calls: list[str] = []

    async def generating(workspace_id, *args, **kwargs):
        calls.append(workspace_id)
        return {"hint": "generated", "material_id": world["kept"], "generated_at": 1.0}

    monkeypatch.setattr(reading_hints, "get_ask_hint", generating)
    base = f"/api/reading/workspaces/{world['workspace_id']}"
    assert (
        client.put(f"{base}/materials/{world['kept']}/active", headers=world["headers"]).status_code
        == 200
    )

    response = client.get(f"{base}/ask-hint", headers=world["headers"])

    assert response.json()["hint"] == "generated"
    assert calls == [world["workspace_id"]]


def test_the_revoked_material_itself_stays_refused(client, world) -> None:
    for suffix in ("", "/raw", "/units/1", "/revisions", "/media"):
        response = client.get(
            f"/api/reading/materials/{world['revoked']}{suffix}", headers=world["headers"]
        )
        assert response.status_code == 403, (suffix, response.text)
