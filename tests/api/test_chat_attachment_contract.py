"""The homepage composer's file upload, pinned as it already behaves.

The composer attaches files to a *message*: the browser reads the picked bytes
into base64, the turn runtime stores the original under the session's attachment
directory, extracts text for the model, and records the public URL on the
message. That is a different lifetime and a different owner from a private
library material, which is uploaded to the reading store and never enters a
conversation.

These tests exist because the two paths look alike from the composer and must
not be merged by accident: a chat attachment has to remain servable after the
turn, and it must not start appearing in the learner's library.
"""

from __future__ import annotations

import asyncio
import base64
import io
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import attachments as attachments_router
from deeptutor.api.routers import reading
from deeptutor.services.path_service import PathService
from deeptutor.services.storage import get_attachment_store
from deeptutor.utils.document_extractor import extract_documents_from_records

pymupdf = pytest.importorskip("pymupdf")

PAGES = [
    "Chat attachment page one. Private study notes.",
    "Chat attachment page two. Still private.",
]


@pytest.fixture
def client(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    PathService.reset_instance()
    app = FastAPI()
    app.include_router(attachments_router.router, prefix="/files/attachments")
    app.include_router(reading.router, prefix="/api/reading")
    with TestClient(app) as test_client:
        yield test_client
    PathService.reset_instance()


def _pdf_bytes() -> bytes:
    doc = pymupdf.open()
    for body in PAGES:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 780), body, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def _uploaded_record(session_id: str = "chat_1", attachment_id: str = "pdf_1") -> tuple[str, bytes]:
    """What the turn runtime does with one uploaded file, before extraction."""

    data = _pdf_bytes()
    url = asyncio.run(
        get_attachment_store().put(
            session_id=session_id,
            attachment_id=attachment_id,
            filename="synthetic.pdf",
            data=data,
            mime_type="application/pdf",
        )
    )
    return url, data


def _record(url: str, data: bytes) -> dict:
    return {
        "type": "file",
        "url": url,
        "base64": base64.b64encode(data).decode("ascii"),
        "filename": "synthetic.pdf",
        "mime_type": "application/pdf",
        "id": "pdf_1",
    }


def test_an_uploaded_pdf_is_stored_under_its_session_and_read(client: TestClient) -> None:
    url, data = _uploaded_record()

    texts, records = extract_documents_from_records([_record(url, data)])

    assert texts and "Chat attachment page one" in texts[0]
    assert records[0]["url"] == url
    # The row keeps the URL; the bytes live in the store rather than the message.
    assert records[0]["base64"] == ""
    assert records[0]["extracted_chars"] > 0

    served = client.get(url)
    assert served.status_code == 200
    assert served.content == data
    assert served.headers["cache-control"].startswith("private")


def test_a_chat_attachment_is_not_a_library_material(client: TestClient) -> None:
    """Attaching a file to a message must not quietly add it to the library."""

    url, data = _uploaded_record()
    extract_documents_from_records([_record(url, data)])

    library = client.get("/api/reading/library/materials")
    assert library.status_code == 200
    assert library.json()["materials"] == []
    assert client.get("/api/reading/workspaces").json()["workspaces"] == []
    # And the attachment is still reachable where the message points to it.
    assert client.get(url).status_code == 200


def test_the_same_file_can_be_a_library_material_without_joining_the_chat(
    client: TestClient,
) -> None:
    """Both paths accept a PDF; each keeps its own copy and its own owner."""

    url, data = _uploaded_record()
    uploaded = client.post(
        "/api/reading/materials",
        files={"file": ("synthetic.pdf", io.BytesIO(data), "application/pdf")},
    )
    assert uploaded.status_code == 200, uploaded.text
    material_id = uploaded.json()["material_id"]

    library = client.get("/api/reading/library/materials").json()["materials"]
    assert [row["material_id"] for row in library] == [material_id]
    # The chat attachment is not duplicated into the reading store.
    assert url.split("/")[-2] not in {row["material_id"] for row in library}
    assert client.get(url).status_code == 200


def test_an_attachment_url_for_another_session_is_not_served(client: TestClient) -> None:
    url, _data = _uploaded_record(session_id="chat_1")

    assert client.get(url).status_code == 200
    assert client.get(url.replace("/chat_1/", "/chat_2/")).status_code == 404


def test_a_non_document_attachment_passes_through_untouched(client: TestClient) -> None:
    """The composer refuses unsupported types; the runtime must not invent text."""

    record = {
        "type": "file",
        "url": "",
        "base64": base64.b64encode(b"not a document").decode("ascii"),
        "filename": "payload.exe",
        "mime_type": "application/x-msdownload",
        "id": "exe_1",
    }

    texts, records = extract_documents_from_records([record])

    assert texts == []
    assert records == [record]


def test_a_truncated_pdf_is_reported_rather_than_silently_empty(client: TestClient) -> None:
    """A picked file the parser cannot read says so, in the message it becomes."""

    broken = b"%PDF-1.4 not really a pdf"
    url = asyncio.run(
        get_attachment_store().put(
            session_id="chat_1",
            attachment_id="broken",
            filename="broken.pdf",
            data=broken,
            mime_type="application/pdf",
        )
    )

    texts, records = extract_documents_from_records([_record(url, broken)])

    assert texts and "could not be read" in texts[0]
    assert records[0]["base64"] == ""
    assert records[0]["extracted_chars"] == 0
    # The upload itself survives: a failed parse must not drop the user's file.
    assert client.get(url).status_code == 200
