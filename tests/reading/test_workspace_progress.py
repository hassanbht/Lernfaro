"""Collection progress on the learning hub, derived from per-material positions.

The hub lists collections; positions are stored per material. These tests pin
the projection that bridges them: units, not percentages, are what can be added
across documents of different lengths, an unopened collection is not "0%", and
a material whose length is not known yet contributes nothing at all.

Account isolation for the same figure lives with the rest of the reading
authorization tests in ``tests/multi_user``.
"""

from __future__ import annotations

import io
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import reading
from deeptutor.reading import ReadingCatalogStore
from deeptutor.reading.progress import (
    MaterialReadingFact,
    units_read,
    workspace_reading_progress,
)
from deeptutor.services.path_service import PathService

pymupdf = pytest.importorskip("pymupdf")


# ---------------------------------------------------------------------------
# the projection itself
# ---------------------------------------------------------------------------


def test_a_collection_nothing_was_opened_in_has_no_percentage() -> None:
    """An unread book is not a book read zero percent of the way through."""

    summary = workspace_reading_progress([MaterialReadingFact("rm_a", unit_count=12)])

    assert summary["percent"] is None
    assert summary["materials_ready"] == 1
    assert summary["materials_opened"] == 0
    assert summary["units_read"] == 0
    assert summary["last_read_at"] is None


def test_lengths_weight_the_figure_instead_of_averaging_percentages() -> None:
    """Two thirds of a long book outweighs a whole short one."""

    summary = workspace_reading_progress(
        [
            MaterialReadingFact("rm_long", unit_count=10, furthest_percentage=1.0),
            MaterialReadingFact("rm_short", unit_count=2, furthest_percentage=0.5),
        ]
    )

    # 11 units of 12. The mean of the two percentages would be 0.75, which
    # would let a two-page note speak for a long document.
    assert summary["units_read"] == 11
    assert summary["unit_count"] == 12
    assert summary["percent"] == 0.9167
    assert summary["materials_opened"] == 2


def test_a_material_without_a_known_length_contributes_nothing() -> None:
    """Still processing, failed, or content gone: no units held, none read."""

    summary = workspace_reading_progress(
        [
            MaterialReadingFact("rm_ready", unit_count=4, furthest_percentage=0.5),
            MaterialReadingFact("rm_processing", unit_count=0),
            MaterialReadingFact("rm_failed", unit_count=0, furthest_percentage=1.0),
        ]
    )

    assert summary["unit_count"] == 4
    assert summary["units_read"] == 2
    assert summary["percent"] == 0.5
    assert summary["materials_ready"] == 1


def test_nothing_measurable_yields_no_percentage() -> None:
    assert workspace_reading_progress([])["percent"] is None
    assert (
        workspace_reading_progress(
            [MaterialReadingFact("rm_processing", unit_count=0)]
        )["percent"]
        is None
    )


def test_a_stored_share_outside_the_range_cannot_exceed_the_material() -> None:
    """One stale client row must not push a collection past 100%."""

    over = MaterialReadingFact("rm_over", unit_count=5, furthest_percentage=1.4)
    under = MaterialReadingFact("rm_under", unit_count=5, furthest_percentage=-0.2)

    assert units_read(over) == 5
    assert units_read(under) == 0
    summary = workspace_reading_progress([over, under])
    assert summary["percent"] == 0.5


# ---------------------------------------------------------------------------
# the route the hub reads
# ---------------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    PathService.reset_instance()
    app = FastAPI()
    app.include_router(reading.router, prefix="/api/reading")
    with TestClient(app) as test_client:
        yield test_client
    PathService.reset_instance()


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


def _upload(client: TestClient, pages: int, name: str = "synthetic.pdf") -> dict:
    response = client.post(
        "/api/reading/materials",
        files={"file": (name, io.BytesIO(_pdf_bytes(pages)), "application/pdf")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _workspace(client: TestClient, title: str, material_ids: list[str]) -> dict:
    response = client.post(
        "/api/reading/workspaces", json={"title": title, "material_ids": material_ids}
    )
    assert response.status_code == 201, response.text
    return response.json()["workspace"]


def _read(client: TestClient, material_id: str, *, locator: int, percentage: float) -> None:
    response = client.put(
        f"/api/reading/materials/{material_id}/position",
        json={"locator": locator, "percentage": percentage},
    )
    assert response.status_code == 200, response.text


def _workspaces(client: TestClient) -> dict[str, dict]:
    response = client.get("/api/reading/workspaces")
    assert response.status_code == 200, response.text
    return {row["workspace_id"]: row for row in response.json()["workspaces"]}


def test_the_hub_payload_carries_the_collections_real_progress(client: TestClient) -> None:
    long_material = _upload(client, 4, name="long.pdf")
    short_material = _upload(client, 1, name="short.pdf")
    workspace = _workspace(
        client, "Attention", [long_material["material_id"], short_material["material_id"]]
    )
    _read(client, long_material["material_id"], locator=4, percentage=1.0)

    progress = _workspaces(client)[workspace["workspace_id"]]["reading_progress"]

    assert progress["unit_count"] == 5
    assert progress["units_read"] == 4
    assert progress["percent"] == 0.8
    assert progress["materials_opened"] == 1
    assert progress["materials_ready"] == 2
    assert progress["last_read_at"] > 0


def test_the_hub_and_the_library_agree_about_the_same_material(client: TestClient) -> None:
    """One authoritative record, two surfaces — they cannot disagree."""

    material = _upload(client, 4, name="shared.pdf")
    workspace = _workspace(client, "Close reading", [material["material_id"]])
    _read(client, material["material_id"], locator=3, percentage=0.75)

    rows = {
        row["material_id"]: row
        for row in client.get("/api/reading/library/materials").json()["materials"]
    }
    row = rows[material["material_id"]]
    hub = _workspaces(client)[workspace["workspace_id"]]["reading_progress"]

    library_units = round(
        row["reading_progress"]["furthest_percentage"] * row["unit_count"]
    )
    assert row["unit_count"] == hub["unit_count"] == 4
    assert library_units == hub["units_read"] == 3
    assert hub["percent"] == 0.75


def test_reading_back_into_the_text_does_not_lower_the_figure(client: TestClient) -> None:
    """The saved position is the furthest one, so re-reading costs no credit."""

    material = _upload(client, 4, name="reread.pdf")
    workspace = _workspace(client, "Reread", [material["material_id"]])
    _read(client, material["material_id"], locator=4, percentage=1.0)
    _read(client, material["material_id"], locator=1, percentage=0.25)

    progress = _workspaces(client)[workspace["workspace_id"]]["reading_progress"]

    assert progress["percent"] == 1.0
    assert progress["units_read"] == 4


def test_an_unopened_collection_reports_no_percentage(client: TestClient) -> None:
    material = _upload(client, 3, name="untouched.pdf")
    workspace = _workspace(client, "Untouched", [material["material_id"]])

    progress = _workspaces(client)[workspace["workspace_id"]]["reading_progress"]

    assert progress["percent"] is None
    assert progress["materials_ready"] == 1
    assert progress["materials_opened"] == 0


def test_an_empty_collection_is_not_an_error(client: TestClient) -> None:
    workspace = _workspace(client, "Empty", [])

    progress = _workspaces(client)[workspace["workspace_id"]]["reading_progress"]

    assert progress["percent"] is None
    assert progress["unit_count"] == 0
    assert progress["materials_ready"] == 0


def test_a_material_still_processing_is_not_counted_as_read(client: TestClient) -> None:
    processed = _upload(client, 2, name="ready.pdf")
    pending = _upload(client, 2, name="pending.pdf")
    workspace = _workspace(
        client, "Mixed", [processed["material_id"], pending["material_id"]]
    )
    # A re-ingest puts the material back behind the queue: it cannot be read
    # until it is ready again, so its pages are not part of the denominator.
    ReadingCatalogStore().update_material_status(pending["material_id"], "processing", progress=10)
    _read(client, processed["material_id"], locator=2, percentage=1.0)

    progress = _workspaces(client)[workspace["workspace_id"]]["reading_progress"]

    assert progress["unit_count"] == 2
    assert progress["materials_ready"] == 1
    assert progress["percent"] == 1.0


def test_a_removed_material_leaves_no_stale_figure(client: TestClient) -> None:
    """A position for a material the collection no longer holds is ignored."""

    kept = _upload(client, 2, name="kept.pdf")
    gone = _upload(client, 2, name="gone.pdf")
    workspace = _workspace(client, "Stale", [kept["material_id"], gone["material_id"]])
    _read(client, gone["material_id"], locator=2, percentage=1.0)
    assert (
        client.delete(f"/api/reading/materials/{gone['material_id']}").status_code == 200
    )

    progress = _workspaces(client)[workspace["workspace_id"]]["reading_progress"]

    assert progress["materials_ready"] == 1
    assert progress["materials_opened"] == 0
    assert progress["percent"] is None


def test_a_single_workspace_read_reports_the_same_figure(client: TestClient) -> None:
    material = _upload(client, 2, name="single.pdf")
    workspace = _workspace(client, "Single", [material["material_id"]])
    _read(client, material["material_id"], locator=1, percentage=0.5)

    payload = client.get(f"/api/reading/workspaces/{workspace['workspace_id']}").json()

    assert payload["workspace"]["reading_progress"]["percent"] == 0.5


def test_progress_survives_a_restart(client: TestClient) -> None:
    material = _upload(client, 3, name="durable.pdf")
    workspace = _workspace(client, "Durable", [material["material_id"]])
    _read(client, material["material_id"], locator=3, percentage=1.0)

    # A second app over the same home is a fresh process reading the same disk.
    PathService.reset_instance()
    app = FastAPI()
    app.include_router(reading.router, prefix="/api/reading")
    with TestClient(app) as restarted:
        rows = {
            row["workspace_id"]: row
            for row in restarted.get("/api/reading/workspaces").json()["workspaces"]
        }

    assert rows[workspace["workspace_id"]]["reading_progress"]["percent"] == 1.0
