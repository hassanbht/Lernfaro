"""Phase 4.15.2: a refused reading upload answers ``{code, message}`` and names no location.

The client phrases each ``detail.code`` in the learner's language
(``web/lib/reading-upload-errors.ts``); the message is the server's own sentence,
cleaned of paths. These tests pin the codes for the refusals the upload route
can produce and keep them inside the set the client has wording for.
"""

from __future__ import annotations

import io
import mimetypes
from pathlib import Path
import re

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import reading
from deeptutor.reading.models import ReadingError
from deeptutor.reading.store import _guess_mime
from deeptutor.services.path_service import PathService

pymupdf = pytest.importorskip("pymupdf")

ROOT = Path(__file__).resolve().parents[2]
CLIENT_CODES = set(
    re.findall(
        r"^\s{2}([a-z_]+):",
        (ROOT / "web" / "lib" / "reading-upload-errors.ts").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
)
LOCATION_MARKERS = ("dt-reading", "AppData", "Users", "/tmp", "Temp", "Traceback")


@pytest.fixture
def client(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    PathService.reset_instance()
    app = FastAPI()
    app.include_router(reading.router, prefix="/api/reading")
    with TestClient(app) as test_client:
        yield test_client
    PathService.reset_instance()


def _post(client: TestClient, name: str, data: bytes):
    return client.post(
        "/api/reading/materials",
        files={"file": (name, io.BytesIO(data), "application/octet-stream")},
    )


def _assert_coded(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail["code"] == code
    assert code in CLIENT_CODES
    assert detail["message"].strip()
    for marker in LOCATION_MARKERS:
        assert marker not in detail["message"], (marker, detail["message"])
    return detail


def _encrypted_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Locked text.")
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
    doc.close()
    return data


def test_the_client_has_wording_for_every_code_the_server_maps_to() -> None:
    assert set(reading._UPLOAD_REASON_CODES.values()) <= CLIENT_CODES
    assert {"empty_file", "file_too_large", "missing_filename", "not_permitted"} <= CLIENT_CODES


def test_an_empty_file_is_coded(client: TestClient) -> None:
    _assert_coded(_post(client, "empty.pdf", b""), 400, "empty_file")


def test_an_oversized_file_is_coded_before_it_is_buffered(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(reading, "MAX_MATERIAL_BYTES", 10)
    _assert_coded(_post(client, "big.pdf", b"x" * 64), 413, "file_too_large")


def test_an_encrypted_pdf_is_coded(client: TestClient) -> None:
    _assert_coded(_post(client, "locked.pdf", _encrypted_pdf()), 400, "encrypted_document")


def test_a_file_that_is_not_what_its_name_says_is_coded(client: TestClient) -> None:
    response = _post(client, "fake.pdf", b"<html><body>not a pdf</body></html>")
    assert response.json()["detail"]["code"] in {"not_a_document", "corrupt_document"}
    _assert_coded(response, 400, response.json()["detail"]["code"])


def test_an_engine_sentence_with_a_path_reaches_the_client_without_it(
    client: TestClient, monkeypatch
) -> None:
    def failing(*_args, **_kwargs):
        raise ReadingError(
            r"Failed to open file 'C:\Users\ana\AppData\Local\Temp\dt-reading-1\x.pdf'",
            reason="corrupt",
        )

    monkeypatch.setattr(reading.ReadingStore, "ingest", failing)
    detail = _assert_coded(_post(client, "x.pdf", b"%PDF-1.4"), 400, "corrupt_document")
    assert "[path]" in detail["message"]


def test_an_unexpected_failure_is_the_generic_code_and_sentence(
    client: TestClient, monkeypatch
) -> None:
    def failing(*_args, **_kwargs):
        raise RuntimeError("/srv/deeptutor/tmp/dt-reading-2/x.pdf exploded")

    monkeypatch.setattr(reading.ReadingStore, "ingest", failing)
    detail = _assert_coded(_post(client, "x.pdf", b"%PDF-1.4"), 500, "ingest_failed")
    assert detail["message"] == "The reader could not complete that request."


def test_a_successful_upload_is_unchanged(client: TestClient) -> None:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Readable text.")
    data = doc.tobytes()
    doc.close()

    response = _post(client, "fine.pdf", data)

    assert response.status_code == 200, response.text
    assert response.json()["render_mode"] == "pdf"


def test_an_epub_is_labelled_by_its_spec_type_whatever_the_host_registry_says(
    monkeypatch,
) -> None:
    # Windows answers from the registry, where ``.epub`` is often ``application/epub``.
    monkeypatch.setattr(mimetypes, "guess_type", lambda *_a, **_k: ("application/epub", None))

    assert _guess_mime("book.epub") == "application/epub+zip"
    assert _guess_mime("BOOK.EPUB") == "application/epub+zip"
