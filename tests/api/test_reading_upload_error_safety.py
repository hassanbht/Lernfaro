"""The upload's refusals are written for the learner, not about the server.

A chat attachment a learner promotes into their library is parsed on this
machine, by libraries whose failures name the file they could not open. PyMuPDF
answers ``Failed to open file 'C:\\...\\dt-reading-9f1c0d7e\\broken.pdf'``, and
that sentence used to be serialized into the upload's ``detail`` — a temporary
directory on the server, shown to the learner who chose the document.

These tests pin both halves of the correction: the message no longer carries a
location, and the refusal still says what kind of thing went wrong, under a
stable ``code`` the interface can translate. Paths are synthetic and the
documents are generated here, so nothing depends on the machine running them.
"""

from __future__ import annotations

import io
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import reading
from deeptutor.reading import ReadingError, ReadingStore
from deeptutor.services.path_service import PathService
from deeptutor.utils.public_error import public_error_message, redact_paths

pymupdf = pytest.importorskip("pymupdf")

#: Synthetic locations in both path styles, so neither platform's shape can
#: quietly stop being scrubbed on the other.
UNIX_TEMP = "/tmp/dt-reading-9f1c0d7e/notes.pdf"
WINDOWS_TEMP = "C:\\Users\\ana\\AppData\\Local\\Temp\\dt-reading-9f1c0d7e\\notes.pdf"
UNC_TEMP = "\\\\fileserver\\share\\dt-reading-9f1c0d7e\\notes.pdf"

UPLOAD = "/api/reading/materials"


@pytest.fixture
def client(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    PathService.reset_instance()
    app = FastAPI()
    app.include_router(reading.router, prefix="/api/reading")
    with TestClient(app) as test_client:
        yield test_client
    PathService.reset_instance()


def _pdf(pages: int = 2) -> bytes:
    doc = pymupdf.open()
    for index in range(pages):
        page = doc.new_page()
        page.insert_textbox(
            pymupdf.Rect(50, 50, 545, 780),
            f"Page {index + 1}. Attention is all you need.",
            fontsize=11,
        )
    data = doc.tobytes()
    doc.close()
    return data


def _upload(client: TestClient, name: str, data: bytes):
    return client.post(UPLOAD, files={"file": (name, io.BytesIO(data), "application/pdf")})


def _assert_no_location(text: str) -> None:
    """No absolute path of either style survived into the response."""

    for fragment in (
        "dt-reading-",
        "AppData",
        "Temp\\",
        "/tmp/",
        "C:\\",
        "Users\\ana",
        "fileserver",
    ):
        assert fragment not in text, f"{fragment!r} reached the learner: {text}"


# ---------------------------------------------------------------------------
# the real failure a learner hit
# ---------------------------------------------------------------------------


def test_a_damaged_pdf_is_refused_without_naming_the_server_temp_file(
    client: TestClient,
) -> None:
    response = _upload(client, "broken.pdf", b"%PDF-1.4\nthis is not really a pdf\n")

    assert response.status_code == 400
    body = response.json()
    detail = body["detail"]
    # Actionable: the file they chose, what happened, and what it might be.
    assert detail["code"] == "corrupt_document"
    assert "broken.pdf" in detail["message"]
    assert "failed to read PDF" in detail["message"]
    assert "damaged" in detail["message"]
    # Safe: nothing about where the file was written.
    _assert_no_location(response.text)


def test_a_pdf_with_no_text_layer_is_a_classified_refusal(client: TestClient) -> None:
    doc = pymupdf.open()
    doc.new_page()
    blank = doc.tobytes()
    doc.close()

    response = _upload(client, "scan.pdf", blank)

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "no_readable_text"
    assert "OCR" in response.json()["detail"]["message"]


# ---------------------------------------------------------------------------
# the boundary, not the raise site
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("location", [UNIX_TEMP, WINDOWS_TEMP, UNC_TEMP])
def test_an_extractor_message_that_names_a_path_is_scrubbed_before_it_leaves(
    client: TestClient, monkeypatch, location: str
) -> None:
    """Every raise site, including ones added later, is covered by one scrubber."""

    def explode(self, source, *, filename=None):
        raise ReadingError(
            f"notes.pdf: could not be read ([Errno 13] Permission denied: '{location}')",
            reason="unreadable",
        )

    monkeypatch.setattr(ReadingStore, "ingest", explode)
    response = _upload(client, "notes.pdf", _pdf())

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "unreadable_document"
    assert "[path]" in response.json()["detail"]["message"]
    _assert_no_location(response.text)


def test_an_unexplained_failure_answers_the_safe_fallback(client: TestClient, monkeypatch) -> None:
    """An unknown error must not be relabelled "your file is invalid"."""

    def explode(self, source, *, filename=None):
        raise RuntimeError(f"staging copy failed under {UNIX_TEMP}")

    monkeypatch.setattr(ReadingStore, "ingest", explode)
    response = _upload(client, "notes.pdf", _pdf())

    assert response.status_code == 500
    assert response.json()["detail"] == {
        "code": "ingest_failed",
        "message": "The reader could not complete that request.",
    }
    _assert_no_location(response.text)


def test_a_refused_account_gets_a_code_and_no_path(client: TestClient, monkeypatch) -> None:
    def refuse(*_args, **_kwargs):
        raise PermissionError("This learner cannot upload to this library.")

    monkeypatch.setattr(reading, "assert_learning_material", refuse)
    response = _upload(client, "notes.pdf", _pdf())

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "not_permitted"
    _assert_no_location(response.text)


def test_an_empty_upload_and_an_oversized_one_are_classified(
    client: TestClient, monkeypatch
) -> None:
    empty = _upload(client, "empty.pdf", b"")
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "empty_file"

    monkeypatch.setattr(reading, "MAX_MATERIAL_BYTES", 1024)
    oversized = _upload(client, "big.pdf", b"%PDF-1.4\n" + b"x" * 4096)
    assert oversized.status_code == 413
    assert oversized.json()["detail"]["code"] == "file_too_large"


# ---------------------------------------------------------------------------
# the scrubber itself
# ---------------------------------------------------------------------------


def test_the_scrubber_keeps_what_a_learner_can_act_on() -> None:
    message = public_error_message(
        f"chapter.pdf: failed to read PDF (Failed to open file '{WINDOWS_TEMP}' as type pdf.)"
    )

    assert message == "chapter.pdf: failed to read PDF (Failed to open file '[path]' as type pdf.)"
    assert redact_paths(UNIX_TEMP) == "[path]"
    assert redact_paths(UNC_TEMP) == "[path]"


def test_the_scrubber_drops_tracebacks_and_punctuation_eating_paths() -> None:
    message = public_error_message(
        "broken.pdf: failed (file:///home/ana/upload/broken.pdf)\n"
        'Traceback (most recent call last):\n  File "/srv/app/store.py", line 3\nOSError: x'
    )

    assert message == "broken.pdf: failed ([path])"
    assert "/srv/app" not in message


def test_a_message_that_is_only_a_location_becomes_the_fallback() -> None:
    assert public_error_message("/tmp/dt-reading-9f1c0d7e/notes.pdf") == (
        "The reader could not complete that request."
    )
    assert public_error_message(Path(WINDOWS_TEMP)) == "The reader could not complete that request."


# ---------------------------------------------------------------------------
# the successful path is untouched
# ---------------------------------------------------------------------------


def test_a_valid_upload_still_becomes_a_readable_material(client: TestClient) -> None:
    response = _upload(client, "attention.pdf", _pdf())

    assert response.status_code == 200
    body = response.json()
    assert body["unit"] == "page"
    assert body["unit_count"] == 2
    assert body["material_id"]
    listed = client.get("/api/reading/materials").json()
    assert [row["material_id"] for row in listed] == [body["material_id"]]


def test_identical_bytes_still_reuse_one_material(client: TestClient) -> None:
    data = _pdf()
    first = _upload(client, "attention.pdf", data).json()
    second = _upload(client, "attention.pdf", data).json()

    assert second["material_id"] == first["material_id"]
    assert len(client.get("/api/reading/materials").json()) == 1


def test_the_supported_format_list_is_unchanged(client: TestClient) -> None:
    formats = client.get("/api/reading/supported-formats").json()

    assert ".pdf" in formats["extensions"]
    assert ".epub" in formats["extensions"]
    # A phone photo is a chat attachment, not a library document.
    assert ".png" not in formats["extensions"]
    assert formats["max_bytes"] == reading.MAX_MATERIAL_BYTES
