"""Phases 3.3 and 3.4: when the KB loader may fall back to OCR for a PDF.

Phase 3.3: a terminal native PDF failure must not trigger the OCR fallback.
Phase 3.4: no failure of any kind may; only a *successful* parse that found no
usable text (generated ``--- Page N ---`` lines do not count) is eligible.

These tests drive the real ``LlamaIndexDocumentLoader.load`` through the real
``ParseService`` and ``TextOnlyParser`` with synthetic in-memory PDFs.

What is real and what is a stand-in is stated per test:

* The worker boundary is real (a ``python -m`` subprocess) in the tests marked
  *subprocess*.  Elsewhere ``_in_process_worker`` runs the worker's own
  ``_execute`` / ``_unwrap`` and a pickle round trip in this process, so a patched
  PDF backend applies; the envelope code is the real code.
* The automatic fallback engine is never LiteParse.  ``_spy_on_dispatch`` records
  every ``_parse_document`` call and answers the LiteParse call with a marker text,
  so "the fallback ran" is observable without LiteParse installed.  LiteParse's
  own parsing behavior is not tested here.
"""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
import pickle

import pytest

pytest.importorskip("llama_index.core")
fitz = pytest.importorskip("fitz")

_VISIBLE = "VISIBLESENTINEL"
_OFF_PAGE = "OFFPAGESENTINEL"
_FALLBACK_TEXT = "FALLBACKENGINETEXT"


def _sentinel_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 100), _VISIBLE, fontsize=12)
    page.insert_text((50, 700), _OFF_PAGE, fontsize=12)
    page.set_cropbox(fitz.Rect(0, 0, 595, 400))
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def _blank_pdf(pages: int = 1) -> bytes:
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page()
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def _pdf_with_text_and_a_blank_page(text: str) -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text, fontsize=12)
    doc.new_page()
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def _noise_png(seed: int, side: int = 120) -> bytes:
    """A deterministic picture that is large enough to count as a figure (>1.2 KB)."""
    import random

    rng = random.Random(seed)
    samples = bytes(rng.randrange(256) for _ in range(side * side * 3))
    return fitz.Pixmap(fitz.csRGB, side, side, samples, False).tobytes("png")


def _image_only_pdf(pages: int = 1) -> bytes:
    """Pages that are only a picture and have no text layer (what a scan looks like)."""
    doc = fitz.open()
    for index in range(pages):
        doc.new_page().insert_image(fitz.Rect(30, 30, 560, 800), stream=_noise_png(index))
    return doc.tobytes()


def _oversize_image_pdf() -> bytes:
    """One page picture too big for the image budget: no marker is generated for it."""
    import os

    side = 1500
    png = fitz.Pixmap(fitz.csRGB, side, side, os.urandom(side * side * 3), False).tobytes("png")
    doc = fitz.open()
    doc.new_page().insert_image(fitz.Rect(30, 30, 560, 800), stream=png)
    return doc.tobytes()


def _pdf_with_text_and_image(text: str = "Hello") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=12)
    page.insert_image(fitz.Rect(30, 100, 500, 700), stream=_noise_png(1))
    return doc.tobytes()


def _pdf_with_authored_text(*lines: str, with_image: bool = False) -> bytes:
    """Text typed into the page; ``china-s`` is PyMuPDF's built-in CJK font."""
    doc = fitz.open()
    page = doc.new_page()
    for index, line in enumerate(lines):
        page.insert_text((72, 72 + 20 * index), line, fontname="china-s", fontsize=12)
    if with_image:
        page.insert_image(fitz.Rect(30, 300, 500, 700), stream=_noise_png(1))
    return doc.tobytes()


def _extractor_text(data: bytes) -> str:
    """What the real text-only extraction writes for ``data``."""
    from deeptutor.utils.document_extractor import extract_text_from_bytes

    return extract_text_from_bytes("x.pdf", data, max_bytes=None, max_chars=None)


# A structurally valid PDF whose page tree is empty: the backend succeeds with no pages.
_ZERO_PAGE_PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R/Size 3>>\n%%EOF\n"
)


def _encrypted_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), _VISIBLE)
    buf = io.BytesIO()
    doc.save(buf, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")
    doc.close()
    return buf.getvalue()


def _in_process_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the worker task in this process, through the real envelope code."""
    from deeptutor.runtime import isolated_worker, worker_process
    from deeptutor.services.parsing.engines.text_only import engine as text_only
    from deeptutor.services.rag.pipelines.llamaindex import document_loader as loader

    def run(callable_path, *args, timeout=0, kwargs=None):  # noqa: ANN001
        envelope = worker_process._execute(
            {"callable_path": callable_path, "args": args, "kwargs": kwargs or {}}
        )
        envelope = pickle.loads(pickle.dumps(envelope))
        return isolated_worker._unwrap(envelope, callable_path)

    monkeypatch.setattr(text_only, "run_in_isolated_process_sync", run)
    # The loader's own image-inspection worker call goes through the same stand-in.
    monkeypatch.setattr(loader, "run_in_isolated_process_sync", run)


def _real_text_only_service(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import deeptutor.services.parsing as parsing
    from deeptutor.services.parsing.service import ParseService

    service = ParseService(cache_root=tmp_path / "parse_cache")
    monkeypatch.setattr(service, "active_engine", lambda: "text_only")
    monkeypatch.setattr(parsing, "get_parse_service", lambda: service)


def _spy_on_dispatch(
    monkeypatch: pytest.MonkeyPatch, fallback_text: str = _FALLBACK_TEXT
) -> list[str | None]:
    """Record the engine of every ``_parse_document`` call; stand in for LiteParse."""
    from deeptutor.services.rag.pipelines.llamaindex.document_loader import (
        LlamaIndexDocumentLoader,
    )

    engines: list[str | None] = []
    real = LlamaIndexDocumentLoader._parse_document

    def spy(self, file_path, parse_service=None, engine=None, *, kb_dir=None):  # noqa: ANN001
        engines.append(engine)
        if engine == "liteparse":
            return fallback_text, [], "liteparse"  # stub: the real LiteParse is not run
        return real(self, file_path, parse_service, engine, kb_dir=kb_dir)

    monkeypatch.setattr(LlamaIndexDocumentLoader, "_parse_document", spy)
    return engines


def _load(path: Path) -> list:
    from deeptutor.services.rag.pipelines.llamaindex.document_loader import (
        LlamaIndexDocumentLoader,
    )

    return asyncio.run(LlamaIndexDocumentLoader().load([str(path)]))


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _geometry_failing_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.utils import pdf_text

    def unavailable(page: object) -> None:
        raise pdf_text.PdfTextExtractionError(
            "the visible page box is unavailable", reason="geometry"
        )

    monkeypatch.setattr(pdf_text, "_visible_region", unavailable)
    monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: pdf_text.Pypdfium2TextBackend())


class TestSuccessAndEmptyResultKeepTheirPaths:
    def test_a_text_pdf_is_indexed_without_any_fallback(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "text.pdf", _sentinel_pdf()))

        assert engines == [None]
        assert len(documents) == 1
        assert _VISIBLE in documents[0].text
        assert _OFF_PAGE not in documents[0].text
        assert _FALLBACK_TEXT not in documents[0].text


class TestTerminalFailuresNeverFallBack:
    def test_encrypted_pdf_through_a_real_worker_subprocess(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        # subprocess: the real isolated worker; no patching of the PDF backend.
        _real_text_only_service(monkeypatch, tmp_path)
        engines = _spy_on_dispatch(monkeypatch)

        with caplog.at_level("DEBUG"):
            documents = _load(_write(tmp_path, "locked.pdf", _encrypted_pdf()))

        assert engines == [None]
        assert documents == []
        assert _FALLBACK_TEXT not in caplog.text
        assert "(encrypted)" in caplog.text

    def test_malformed_pdf_through_a_real_worker_subprocess(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # subprocess: the real isolated worker.
        _real_text_only_service(monkeypatch, tmp_path)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "broken.pdf", b"%PDF-1.4 garbage garbage garbage"))

        assert engines == [None]
        assert documents == []

    def test_geometry_failure_does_not_fall_back_and_leaks_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        _geometry_failing_backend(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        with caplog.at_level("DEBUG"):
            documents = _load(_write(tmp_path, "crop.pdf", _sentinel_pdf()))

        assert engines == [None]
        assert documents == []
        assert "(geometry)" in caplog.text
        for sentinel in (_VISIBLE, _OFF_PAGE, _FALLBACK_TEXT):
            assert sentinel not in caplog.text

    def test_an_unexpected_backend_exception_is_internal_and_does_not_fall_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.utils import pdf_text

        class Exploding:
            name = "exploding"

            def extract_text(self, data: bytes, *, filename: str = ""):
                raise RuntimeError("boom")

        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: Exploding())
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "boom.pdf", _sentinel_pdf()))

        assert engines == [None]
        assert documents == []

    def test_a_worker_crash_on_a_pdf_does_not_fall_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.runtime.isolated_worker import IsolatedWorkerCrashed
        from deeptutor.services.parsing.engines.text_only import engine as text_only

        def crash(*args: object, **kwargs: object) -> None:
            raise IsolatedWorkerCrashed("worker exited without a result")

        _real_text_only_service(monkeypatch, tmp_path)
        monkeypatch.setattr(text_only, "run_in_isolated_process_sync", crash)
        engines = _spy_on_dispatch(monkeypatch)

        assert _load(_write(tmp_path, "crash.pdf", _sentinel_pdf())) == []
        assert engines == [None]

    def test_a_worker_timeout_on_a_pdf_does_not_fall_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # IsolatedWorkerTimeout is a TimeoutError (an OSError), not an IsolatedWorkerError.
        from deeptutor.runtime.isolated_worker import IsolatedWorkerTimeout
        from deeptutor.services.parsing.engines.text_only import engine as text_only

        def hang(*args: object, **kwargs: object) -> None:
            raise IsolatedWorkerTimeout("exceeded 120 seconds")

        _real_text_only_service(monkeypatch, tmp_path)
        monkeypatch.setattr(text_only, "run_in_isolated_process_sync", hang)
        engines = _spy_on_dispatch(monkeypatch)

        assert _load(_write(tmp_path, "slow.pdf", _sentinel_pdf())) == []
        assert engines == [None]

    def test_other_documents_in_the_batch_are_still_indexed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.services.rag.pipelines.llamaindex.document_loader import (
            LlamaIndexDocumentLoader,
        )

        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)
        locked = _write(tmp_path, "a-locked.pdf", _encrypted_pdf())
        good = _write(tmp_path, "b-good.pdf", _sentinel_pdf())

        documents = asyncio.run(LlamaIndexDocumentLoader().load([str(locked), str(good)]))

        assert engines == [None, None]
        assert len(documents) == 1
        assert _VISIBLE in documents[0].text


class TestReasonSurvivesTheBoundaries:
    @pytest.mark.parametrize(
        ("name", "make_data", "reason"),
        [
            ("locked.pdf", _encrypted_pdf, "encrypted"),
            ("broken.pdf", lambda: b"%PDF-1.4 garbage garbage garbage", "unreadable"),
            ("fake.pdf", lambda: b"this is not a pdf", "unreadable"),
        ],
    )
    def test_reason_codes_cross_a_real_worker_subprocess(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, make_data, reason: str
    ) -> None:
        # subprocess: the real worker, TextOnlyParser and ParseService.
        from deeptutor.services.parsing import ParserError
        from deeptutor.services.rag.pipelines.llamaindex.document_loader import (
            LlamaIndexDocumentLoader,
        )

        _real_text_only_service(monkeypatch, tmp_path)
        path = _write(tmp_path, name, make_data())

        with pytest.raises(ParserError) as info:
            LlamaIndexDocumentLoader()._parse_document(path)

        assert info.value.reason == reason

    def test_the_geometry_reason_crosses_the_worker_envelope(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.services.parsing import ParserError
        from deeptutor.services.rag.pipelines.llamaindex.document_loader import (
            LlamaIndexDocumentLoader,
        )

        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        _geometry_failing_backend(monkeypatch)

        with pytest.raises(ParserError) as info:
            LlamaIndexDocumentLoader()._parse_document(_write(tmp_path, "c.pdf", _sentinel_pdf()))

        assert info.value.reason == "geometry"
        assert _OFF_PAGE not in str(info.value)

    def test_the_isolated_extract_helper_keeps_the_reason(self, tmp_path: Path) -> None:
        # subprocess: the real worker behind extract_text_from_path_isolated.
        from deeptutor.utils.document_extractor import (
            CorruptDocumentError,
            extract_text_from_path_isolated,
        )

        path = _write(tmp_path, "locked.pdf", _encrypted_pdf())
        with pytest.raises(CorruptDocumentError) as info:
            asyncio.run(extract_text_from_path_isolated(path))

        assert info.value.reason == "encrypted"
        assert info.value.filename == "locked.pdf"

    @pytest.mark.parametrize(
        ("remote_type", "reason", "expected"),
        [
            ("DocumentTooLargeError", "", "too_large"),
            ("CorruptDocumentError", "", "internal"),
            ("UnboundLocalError", "", "internal"),
            ("EmptyDocumentError", "", ""),
            ("UnsupportedDocumentError", "", ""),
            ("CorruptDocumentError", "geometry", "geometry"),
            ("CorruptDocumentError", "not-a-known-code", "internal"),
        ],
    )
    def test_text_only_parser_maps_worker_failures_to_stable_reasons(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        remote_type: str,
        reason: str,
        expected: str,
    ) -> None:
        from deeptutor.runtime.isolated_worker import IsolatedWorkerError
        from deeptutor.services.parsing.engines.text_only import engine as text_only
        from deeptutor.services.parsing.types import ParserError

        def fail(*args: object, **kwargs: object) -> None:
            raise IsolatedWorkerError(
                "failed",
                remote_type=remote_type,
                remote_attrs={"reason": reason} if reason else {},
            )

        monkeypatch.setattr(text_only, "run_in_isolated_process_sync", fail)
        source = _write(tmp_path, "x.pdf", b"%PDF-1.4")
        (tmp_path / "work").mkdir()

        with pytest.raises(ParserError) as info:
            text_only.TextOnlyParser().parse(source, tmp_path / "work", config={})

        assert info.value.reason == expected

    def test_a_non_pdf_failure_stays_an_ordinary_parser_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.runtime.isolated_worker import IsolatedWorkerError
        from deeptutor.services.parsing.engines.text_only import engine as text_only
        from deeptutor.services.parsing.types import ParserError

        def fail(*args: object, **kwargs: object) -> None:
            raise IsolatedWorkerError("failed", remote_type="CorruptDocumentError")

        monkeypatch.setattr(text_only, "run_in_isolated_process_sync", fail)
        source = _write(tmp_path, "x.docx", b"PK")
        (tmp_path / "work").mkdir()

        with pytest.raises(ParserError) as info:
            text_only.TextOnlyParser().parse(source, tmp_path / "work", config={})

        assert info.value.reason == ""


def _stub_service_returning(monkeypatch: pytest.MonkeyPatch, outcome: object) -> None:
    """A parse service that returns (or raises) ``outcome`` for every file."""
    import deeptutor.services.parsing as parsing

    class Stub:
        def parse(self, source_path, **kwargs):  # noqa: ANN001
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    monkeypatch.setattr(parsing, "get_parse_service", lambda: Stub())


class TestImageOnlyPdfsReachOcr:
    """Eligible: the parse *succeeded*, no text is left, and the file really holds images."""

    @pytest.mark.parametrize("pages", [1, 3])
    def test_an_image_only_pdf_runs_the_fallback_exactly_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pages: int
    ) -> None:
        data = _image_only_pdf(pages)
        # The marker is the real extractor output, not a line written for this test.
        assert "[图片 1: image-01.png]" in _extractor_text(data)
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "scan.pdf", data))

        assert engines == [None, "liteparse"]
        assert [document.text for document in documents] == [_FALLBACK_TEXT]

    def test_an_image_only_pdf_through_real_subprocess_workers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # subprocess: both the text extraction and the image inspection run in real workers.
        _real_text_only_service(monkeypatch, tmp_path)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "scan.pdf", _image_only_pdf()))

        assert engines == [None, "liteparse"]
        assert [document.text for document in documents] == [_FALLBACK_TEXT]

    def test_a_long_scan_whose_extra_images_are_noted_is_still_image_only(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # 14 page images exceed the 12-image budget: the extractor adds a generated
        # "images left out" note after the markers.  It is verified like a marker.
        data = _image_only_pdf(14)
        assert "张图片超出数量/大小上限未提取" in _extractor_text(data)
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "long-scan.pdf", data))

        assert engines == [None, "liteparse"]
        assert [document.text for document in documents] == [_FALLBACK_TEXT]

    def test_a_scan_whose_only_image_is_over_budget_is_still_image_only(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The picture is too large to extract, so the text is only a page marker; the
        # image count still shows the file is not blank.
        data = _oversize_image_pdf()
        assert "[图片" not in _extractor_text(data)
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "huge.pdf", data))

        assert engines == [None, "liteparse"]
        assert [document.text for document in documents] == [_FALLBACK_TEXT]

    def test_an_image_only_pdf_whose_ocr_finds_nothing_is_skipped_and_journaled(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        from deeptutor.knowledge.indexing_run import IndexingRun
        from deeptutor.services.rag.pipelines.llamaindex.document_loader import (
            LlamaIndexDocumentLoader,
        )

        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch, fallback_text="")
        scan = _write(tmp_path, "scan.pdf", _image_only_pdf())

        with IndexingRun(tmp_path, [str(scan)]) as run, caplog.at_level("WARNING"):
            documents = asyncio.run(LlamaIndexDocumentLoader().load([str(scan)]))
            entry = run.data["documents"][run.source_key(scan)]

        assert engines == [None, "liteparse"]  # one attempt, never retried
        assert documents == []
        assert "Skipped image-only PDF: scan.pdf" in caplog.text
        assert "1 embedded image(s)" in caplog.text
        assert entry["status"] == "failed"
        assert entry["reason"] == "invalid_output"
        assert entry["detail"] == "Image-only PDF: automatic OCR produced no text."

    def test_image_evidence_that_cannot_be_obtained_never_enables_ocr(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.runtime.isolated_worker import IsolatedWorkerCrashed
        from deeptutor.services.rag.pipelines.llamaindex import document_loader as loader

        def crash(*args: object, **kwargs: object) -> None:
            raise IsolatedWorkerCrashed("worker exited without a result")

        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        monkeypatch.setattr(loader, "run_in_isolated_process_sync", crash)
        engines = _spy_on_dispatch(monkeypatch)

        scan_documents = _load(_write(tmp_path, "scan.pdf", _image_only_pdf()))
        blank_documents = _load(_write(tmp_path, "blank.pdf", _blank_pdf()))

        assert engines == [None, None]
        assert [document.text for document in scan_documents] == [
            _extractor_text(_image_only_pdf())
        ]
        assert blank_documents == []

    @pytest.mark.parametrize(
        ("name", "make_data", "lines", "images"),
        [
            ("blank.pdf", _blank_pdf, [], 0),
            ("scan.pdf", _image_only_pdf, ["[图片 1: image-01.png]"], 1),
            ("huge.pdf", _oversize_image_pdf, [], 1),
            ("text.pdf", _sentinel_pdf, [], 0),
        ],
    )
    def test_the_image_inspection_result_crosses_a_real_worker(
        self, tmp_path: Path, name: str, make_data, lines: list[str], images: int
    ) -> None:
        # subprocess: the loader's own worker task, with its primitives-only result.
        from deeptutor.runtime.isolated_worker import run_in_isolated_process_sync

        path = _write(tmp_path, name, make_data())

        result = run_in_isolated_process_sync(
            "deeptutor.runtime.worker_tasks:inspect_pdf_images", str(path)
        )

        assert result == {"lines": lines, "images": images}

    def test_the_inspected_lines_include_the_note_for_images_left_out(self, tmp_path: Path) -> None:
        from deeptutor.runtime.worker_tasks import inspect_pdf_images

        result = inspect_pdf_images(str(_write(tmp_path, "long.pdf", _image_only_pdf(14))))

        assert result["images"] == 14
        assert len(result["lines"]) == 13  # 12 markers and the generated note
        assert result["lines"][-1] == "[2 张图片超出数量/大小上限未提取]"


class TestBlankAndTextPdfsDoNotReachOcr:
    @pytest.mark.parametrize("pages", [1, 3])
    def test_a_blank_pdf_does_not_call_the_fallback_and_is_not_called_scanned(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        pages: int,
    ) -> None:
        from deeptutor.knowledge.indexing_run import IndexingRun
        from deeptutor.services.rag.pipelines.llamaindex.document_loader import (
            LlamaIndexDocumentLoader,
        )

        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)
        blank = _write(tmp_path, "blank.pdf", _blank_pdf(pages))

        with IndexingRun(tmp_path, [str(blank)]) as run, caplog.at_level("WARNING"):
            documents = asyncio.run(LlamaIndexDocumentLoader().load([str(blank)]))
            entry = run.data["documents"][run.source_key(blank)]

        assert engines == [None]
        assert documents == []  # page markers alone are not a document
        assert "no extractable text and no embedded images" in caplog.text
        assert "scanned" not in caplog.text
        assert entry["status"] == "failed"
        assert entry["reason"] == "invalid_output"  # not runtime_failure
        assert entry["detail"] == "PDF has no extractable text and no embedded images."

    def test_text_that_looks_like_an_image_marker_is_not_image_evidence(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Authored text can be byte-identical to a generated marker; without an image
        # in the file it is ordinary text and the PDF is indexed, not OCR'd.
        marker = "[图片 1: image-01.png]"
        data = _pdf_with_authored_text(marker)
        assert marker in _extractor_text(data)
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "authored.pdf", data))

        assert engines == [None]
        assert len(documents) == 1
        assert marker in documents[0].text

    def test_an_authored_marker_next_to_a_real_image_is_still_text(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The real image yields "image-01.png"; the typed "image-02.png" line was never
        # generated, so it is substantive text.
        authored = "[图片 2: image-02.png]"
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(
            _write(tmp_path, "mixed.pdf", _pdf_with_authored_text(authored, with_image=True))
        )

        assert engines == [None]
        assert authored in documents[0].text

    def test_a_mixed_text_and_image_pdf_stays_on_the_normal_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Whole-document OCR is deliberately not run; the native text is indexed with
        # its page and image markers.
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "mixed.pdf", _pdf_with_text_and_image("Hello")))

        assert engines == [None]
        assert len(documents) == 1
        assert "Hello" in documents[0].text
        assert "[图片 1: image-01.png]" in documents[0].text
        assert _FALLBACK_TEXT not in documents[0].text

    def test_a_pdf_already_parsed_by_liteparse_is_never_sent_to_it_again(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.services.parsing.types import ParsedDocument

        _stub_service_returning(monkeypatch, ParsedDocument(markdown="", engine="liteparse"))
        engines = _spy_on_dispatch(monkeypatch)

        assert _load(_write(tmp_path, "scan.pdf", _image_only_pdf())) == []
        assert engines == [None]

    @pytest.mark.parametrize("content", ["0", "7", "E=mc2", "---", "[1]"])
    def test_short_or_symbolic_text_is_not_treated_as_empty(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str
    ) -> None:
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "short.pdf", _pdf_with_text_and_a_blank_page(content)))

        assert engines == [None]
        assert len(documents) == 1
        assert content in documents[0].text
        assert _FALLBACK_TEXT not in documents[0].text

    def test_the_indexed_text_keeps_its_page_markers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The eligibility check ignores the markers; it never removes them.
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "t.pdf", _pdf_with_text_and_a_blank_page("0")))

        assert "--- Page 1 ---" in documents[0].text
        assert "--- Page 2 ---" in documents[0].text

    def test_page_marker_lines_are_only_ignored_for_the_text_only_engine(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Another engine's identical-looking line is that engine's own output.
        from deeptutor.services.parsing.types import ParsedDocument

        _stub_service_returning(
            monkeypatch, ParsedDocument(markdown="--- Page 1 ---", engine="mineru")
        )
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "other.pdf", _blank_pdf()))

        assert engines == [None]
        assert [document.text for document in documents] == ["--- Page 1 ---"]


class TestNoFailureIsANoTextResult:
    """Not eligible: a parser failure, whatever its class or reason."""

    def test_an_empty_document_error_is_a_failure_not_a_no_text_result(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # EmptyDocumentError is raised for a zero-byte file and for a PDF with no
        # pages; neither is a parsed page that lacks text.  Phase 3.3 let it fall back.
        from deeptutor.runtime.isolated_worker import IsolatedWorkerError
        from deeptutor.services.parsing.engines.text_only import engine as text_only

        def empty(*args: object, **kwargs: object) -> None:
            raise IsolatedWorkerError("scan.pdf: is empty", remote_type="EmptyDocumentError")

        _real_text_only_service(monkeypatch, tmp_path)
        monkeypatch.setattr(text_only, "run_in_isolated_process_sync", empty)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "scan.pdf", _sentinel_pdf()))

        assert engines == [None]
        assert documents == []

    def test_a_zero_byte_pdf_does_not_fall_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # subprocess: the real worker raises the real EmptyDocumentError.
        _real_text_only_service(monkeypatch, tmp_path)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "zero.pdf", b""))

        assert engines == [None]
        assert documents == []

    def test_a_pdf_without_pages_does_not_fall_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "nopages.pdf", _ZERO_PAGE_PDF))

        assert engines == [None]
        assert documents == []

    def test_an_ordinary_parser_failure_without_a_reason_does_not_fall_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        # An optional engine that is not ready: before Phase 3.4 this reached LiteParse.
        from deeptutor.services.parsing.types import ParserError

        _stub_service_returning(monkeypatch, ParserError("the 'mineru' engine is not ready"))
        engines = _spy_on_dispatch(monkeypatch)

        with caplog.at_level("DEBUG"):
            documents = _load(_write(tmp_path, "scan.pdf", _sentinel_pdf()))

        assert engines == [None]
        assert documents == []
        assert "No OCR or parser fallback is attempted" in caplog.text
        for text in (_FALLBACK_TEXT, _VISIBLE, _OFF_PAGE):
            assert text not in caplog.text

    def test_a_failure_of_the_ocr_engine_itself_is_not_retried(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.services.parsing.types import ParserError

        _stub_service_returning(monkeypatch, ParserError("the 'liteparse' engine is not ready"))
        engines = _spy_on_dispatch(monkeypatch)

        assert _load(_write(tmp_path, "scan.pdf", _sentinel_pdf())) == []
        assert engines == [None]

    def test_a_non_pdf_failure_keeps_its_existing_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # subprocess: a corrupt .docx fails in the real worker; it is skipped, never OCR'd.
        _real_text_only_service(monkeypatch, tmp_path)
        engines = _spy_on_dispatch(monkeypatch)

        documents = _load(_write(tmp_path, "broken.docx", b"PK\x03\x04 not really a docx"))

        assert engines == [None]
        assert documents == []

    def test_an_unsupported_file_never_reaches_a_parser(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _real_text_only_service(monkeypatch, tmp_path)
        engines = _spy_on_dispatch(monkeypatch)

        assert _load(_write(tmp_path, "data.xyz", b"")) == []
        assert engines == []

    def test_the_indexing_journal_records_the_failure_reason(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.knowledge.indexing_run import IndexingRun
        from deeptutor.services.parsing.types import ParserError
        from deeptutor.services.rag.pipelines.llamaindex.document_loader import (
            LlamaIndexDocumentLoader,
        )

        _real_text_only_service(monkeypatch, tmp_path)
        _in_process_worker(monkeypatch)
        _geometry_failing_backend(monkeypatch)
        geometry = _write(tmp_path, "a-crop.pdf", _sentinel_pdf())
        plain = _write(tmp_path, "b-plain.pdf", _sentinel_pdf())

        with IndexingRun(tmp_path, [str(geometry), str(plain)]) as run:
            _spy_on_dispatch(monkeypatch)
            asyncio.run(LlamaIndexDocumentLoader().load([str(geometry)]))
            assert run.data["documents"][run.source_key(geometry)]["status"] == "failed"
            assert run.data["documents"][run.source_key(geometry)]["reason"] == "geometry"

            _stub_service_returning(monkeypatch, ParserError("the 'mineru' engine is not ready"))
            asyncio.run(LlamaIndexDocumentLoader().load([str(plain)]))
            assert run.data["documents"][run.source_key(plain)]["status"] == "failed"
            assert run.data["documents"][run.source_key(plain)]["reason"] == "runtime_failure"
