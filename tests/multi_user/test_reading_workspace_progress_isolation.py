"""The hub's collection progress is account-scoped end to end.

A reading position is stored per material inside one account's learning
records, and a collection lives inside one account's reading catalogue. This
module checks the figure that now joins the two never crosses that boundary:
not through the position, not through the collection list, and not through the
title a collection happens to carry.
"""

from __future__ import annotations

import io

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import reading

pymupdf = pytest.importorskip("pymupdf")


def _pdf_bytes(pages: int) -> bytes:
    doc = pymupdf.open()
    for index in range(pages):
        page = doc.new_page()
        page.insert_textbox(
            pymupdf.Rect(50, 50, 545, 780), f"Synthetic page {index + 1}.", fontsize=11
        )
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


def _upload(client: TestClient, headers: dict, pages: int = 3) -> str:
    response = client.post(
        "/api/reading/materials",
        files={"file": ("alice.pdf", io.BytesIO(_pdf_bytes(pages)), "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["material_id"]


def test_one_accounts_progress_never_appears_in_anothers_hub(client, auth_world) -> None:
    auth_world.create("alice")
    auth_world.create("bob")
    alice, bob = auth_world.headers("alice"), auth_world.headers("bob")

    material_id = _upload(client, alice)
    created = client.post(
        "/api/reading/workspaces",
        json={"title": "Alice private collection", "material_ids": [material_id]},
        headers=alice,
    )
    assert created.status_code == 201, created.text
    workspace_id = created.json()["workspace"]["workspace_id"]
    saved = client.put(
        f"/api/reading/materials/{material_id}/position",
        json={"locator": 3, "percentage": 1.0},
        headers=alice,
    )
    assert saved.status_code == 200, saved.text

    alice_rows = client.get("/api/reading/workspaces", headers=alice).json()["workspaces"]
    bob_response = client.get("/api/reading/workspaces", headers=bob)

    assert [row["workspace_id"] for row in alice_rows] == [workspace_id]
    assert alice_rows[0]["reading_progress"]["percent"] == 1.0
    assert bob_response.json()["workspaces"] == []
    # Not even the collection's title crosses over.
    assert "Alice private collection" not in bob_response.text
    # Nor can Bob read her saved position through the collection route.
    assert (
        client.get(f"/api/reading/workspaces/{workspace_id}", headers=bob).status_code
        == 404
    )
    # And the owner's own figure is unchanged by every refused attempt.
    assert (
        client.get("/api/reading/workspaces", headers=alice).json()["workspaces"][0][
            "reading_progress"
        ]["percent"]
        == 1.0
    )


def test_unauthenticated_hub_requests_are_refused(client, auth_world) -> None:
    auth_world.create("alice")
    assert client.get("/api/reading/workspaces").status_code == 401
