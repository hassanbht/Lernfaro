"""Document errors on the other surfaces are as quiet about the server as uploads.

Phase 4.13.4 stopped the *reading upload* from serializing an extractor's
sentence into its ``detail``. The same sentences reach learners by other roads:

* the chat attachment parser, whose failure text becomes a streamed progress
  line and the model's own note about the file;
* the knowledge router, whose validation prose is mostly ours but occasionally
  a worker process's ``OSError``;
* the reading catalog, which stores ``error_detail`` at ingestion time and
  renders it in the library long after the request is gone;
* a reader error raised while opening an EPUB.

Each of those is asserted here with a synthetic location — Unix, Windows and
UNC — so neither platform's shape can quietly stop being scrubbed on the other.
Nothing here depends on a real temporary directory, a real document, or a
provider.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.api.routers import knowledge as knowledge_router
from deeptutor.api.routers import reading as reading_router
from deeptutor.reading.catalog_store import ReadingCatalogStore
from deeptutor.reading.extract import ReadingError
from deeptutor.reading.ingestion import ReadingIngestionService
from deeptutor.services.session import attachment_parsing
from deeptutor.utils.public_error import redact_paths

UNIX_TEMP = "/tmp/dt-reading-9f1c0d7e/notes.pdf"
WINDOWS_TEMP = "C:\\Users\\ana\\AppData\\Local\\Temp\\dt-reading-9f1c0d7e\\notes.pdf"
UNC_TEMP = "\\\\fileserver\\share\\dt-reading-9f1c0d7e\\notes.pdf"
FILE_URL = "file:///C:/Users/ana/AppData/Local/Temp/dt-reading-9f1c0d7e/notes.pdf"

#: Every shape a leaked location takes in this suite. ``dt-reading`` is the
#: temporary-directory prefix the reading pipeline writes into, so its presence
#: anywhere in learner-facing text is the failure being tested.
LOCATION_MARKERS = ("dt-reading", "AppData", "Users", "fileserver", "/tmp", "Temp")


def assert_no_location(text: str) -> None:
    """Assert *text* carries no part of any synthetic location."""

    for marker in LOCATION_MARKERS:
        assert marker not in text, f"{marker!r} reached the learner in {text!r}"
    assert "Traceback" not in text


def failing_parser(message: str):
    """A parse service whose ``parse`` raises *message*, like an extractor does."""

    def parse(*_args, **_kwargs):
        raise OSError(message)

    return SimpleNamespace(parse=parse)


def test_the_chat_parser_error_never_names_the_file_it_opened(monkeypatch, tmp_path) -> None:
    """A damaged PDF's chat failure is a sentence about the file, not the disk."""

    class Store:
        def resolve_path(self, **_kwargs):
            return tmp_path / "notes.pdf"

    progress: list[tuple[str, str, str]] = []
    # Imported inside the function since the v1.7.0 modular install, so patch
    # it where it is defined.
    monkeypatch.setattr(
        "deeptutor.services.parsing.get_parse_service",
        lambda: failing_parser(f"Failed to open file '{WINDOWS_TEMP}' as type pdf."),
    )

    updated, contexts = asyncio.run(
        attachment_parsing.parse_chat_pdf_attachments(
            [{"id": "a1", "filename": "notes.pdf", "extracted_text": "", "extracted_chars": 0}],
            attachment_store=Store(),
            session_id="session-a",
            document_texts=["[File: notes.pdf]"],
            on_progress=lambda attachment_id, phase, detail: progress.append(
                (attachment_id, phase, detail)
            ),
        )
    )

    failure = str(updated[0].get("extraction_error") or "")
    # The classification survives: the learner is told the file could not be
    # opened, which is the actionable part.
    assert "Failed to open file" in failure
    assert_no_location(failure)
    # The model's note about the attachment is the same sentence, so it is held
    # to the same standard.
    assert contexts and "could not be read" in contexts[-1]
    assert_no_location(contexts[-1])
    # And so is every line the interface streamed while it happened.
    assert progress
    for _attachment_id, _phase, detail in progress:
        assert_no_location(detail)


def test_the_knowledge_router_detail_never_names_a_location() -> None:
    """Knowledge-base refusals keep their prose and lose their file locations."""

    cases = [
        OSError(f"[Errno 13] Permission denied: '{UNIX_TEMP}'"),
        OSError(f"cannot access '{WINDOWS_TEMP}'"),
        OSError(f"network path not found: {UNC_TEMP}"),
        OSError(f"could not open {FILE_URL}"),
        OSError(
            'Traceback (most recent call last):\n  File "/srv/app/x.py", line 3\n' + WINDOWS_TEMP
        ),
    ]
    for error in cases:
        detail = knowledge_router._safe_detail(error)
        assert_no_location(detail)
        # A refusal is still a refusal: the learner is not handed silence.
        assert detail.strip()

    # Prose that carries no location is left exactly as it was.
    assert (
        knowledge_router._safe_detail(ValueError("Knowledge base 'notes' already exists"))
        == "Knowledge base 'notes' already exists"
    )


def test_an_unknown_knowledge_failure_uses_the_safe_fallback() -> None:
    detail = knowledge_router._safe_detail(OSError(WINDOWS_TEMP))
    assert detail == "The knowledge base could not complete that request."


def test_an_epub_reader_error_never_names_a_location(monkeypatch) -> None:
    """The reader's own EPUB failure is scrubbed where it is raised."""

    from deeptutor.utils import document_extractor

    def raise_from_extractor(*_args, **_kwargs):
        raise document_extractor.DocumentExtractionError(
            f"notes.epub: failed to open Office ZIP package (cannot read '{WINDOWS_TEMP}')"
        )

    monkeypatch.setattr(document_extractor, "extract_epub_spine", raise_from_extractor)

    from deeptutor.reading import extract as reading_extract

    with pytest.raises(ReadingError) as captured:
        reading_extract._extract_epub(b"not-an-epub", "notes.epub")

    assert_no_location(str(captured.value))
    assert "failed to read EPUB" in str(captured.value)


def test_a_failed_web_ingestion_records_no_location(monkeypatch, tmp_path) -> None:
    """The catalog's stored failure is written scrubbed, not cleaned on read."""

    async def failing_fetch(*_args, **_kwargs):
        raise OSError(f"[Errno 2] No such file or directory: '{UNIX_TEMP}'")

    service = ReadingIngestionService(catalog=ReadingCatalogStore(tmp_path / "reading"))
    monkeypatch.setattr(
        "deeptutor.services.security.egress.require_provider", lambda *_a, **_k: None
    )
    service._web_fetcher = failing_fetch  # noqa: SLF001 - the injection point the tests use

    queued = service.queue_url("https://example.com/notes")
    record = asyncio.run(service.process_url(queued.material_id))

    assert record.status.value == "failed"
    assert record.error_code == "web_fetch_failed"
    assert_no_location(record.error_detail)
    assert record.error_detail.strip()
    # The rendered catalog row is the surface the library actually shows.
    assert_no_location(str(record.to_dict()))


def test_unauthorized_reading_access_keeps_its_sentence_without_a_location() -> None:
    error = PermissionError(f"this account may not read {WINDOWS_TEMP}")
    mapped = reading_router._http_error(error)

    assert mapped.status_code == 403
    assert_no_location(str(mapped.detail))
    assert "may not read" in str(mapped.detail)


def test_a_location_on_its_own_is_never_the_whole_message() -> None:
    """A message that was only a path becomes the caller's fallback sentence."""

    assert redact_paths(UNIX_TEMP) == "[path]"
    assert redact_paths(WINDOWS_TEMP) == "[path]"
    assert redact_paths(UNC_TEMP) == "[path]"
    assert Path(UNIX_TEMP).name in UNIX_TEMP  # the synthetic value is what we think it is
