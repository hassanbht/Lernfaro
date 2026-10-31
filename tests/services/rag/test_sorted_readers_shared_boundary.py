"""Phase 3.9: ``source_pages`` and ``lesson_evidence`` read native page text through one boundary.

Both readers used to call ``Page.get_text(sort=True)`` themselves.  They now share
``source_pages.native_page_texts``, which asks the shared PDF text boundary for
``PdfTextOrder.LAYOUT_SORTED`` text of exactly the pages it needs.  They must migrate together:
``lesson_evidence._enrich_pages`` finds an indexed chunk with ``parsed in native``, so the index
text and the enrichment text have to be the same definition of "native page text".

The oracles ``_legacy_build_pdf_documents`` and ``_legacy_enrich_pages`` are verbatim copies of
the two functions as they were at ``v1.6.15`` (the direct PyMuPDF code path); the parity tests run
them and the migrated functions on the same bytes.  Parity is shown for the production PyMuPDF
backend only.  The PDFs are synthetic and generated in memory; nothing here says anything about
real-world documents, right-to-left reading order or rotated pages beyond what is observed.
"""

from __future__ import annotations

import ast
import copy
import inspect
import io
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("llama_index.core")
fitz = pytest.importorskip("fitz")

from llama_index.core import Document  # noqa: E402
from llama_index.core.node_parser import SentenceSplitter  # noqa: E402
import pymupdf  # noqa: E402

from deeptutor.learning import lesson_evidence as lessons  # noqa: E402
from deeptutor.services.rag import source_pages  # noqa: E402
from deeptutor.services.rag.source_pages import (  # noqa: E402
    SOURCE_SCHEMA_VERSION,
    SourcePageError,
    SourceRef,
    build_pdf_documents,
    source_digest,
)
from deeptutor.utils import pdf_text  # noqa: E402
from deeptutor.utils.document_extractor import CorruptDocumentError  # noqa: E402
from deeptutor.utils.pdf_text import (  # noqa: E402
    PdfTextExtractionError,
    PdfTextOrder,
    PyMuPDFTextBackend,
    Pypdfium2TextBackend,
)

_PERSIAN_FIXTURE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "pdf_text" / "persian_mixed.pdf"
)

# ---------------------------------------------------------------- legacy oracles (v1.6.15, verbatim)


def _legacy_build_pdf_documents(path: Path, parsed, kb_dir: Path) -> list:
    """``source_pages.build_pdf_documents`` before Phase 3.9 (direct ``get_text(sort=True)``)."""
    resolved = path.resolve()
    raw = (kb_dir / "raw").resolve()
    if not resolved.is_relative_to(raw):
        return []
    key = resolved.relative_to(raw).as_posix()
    digest = source_digest(path)
    grouped: dict[int, list[str]] = {}
    unlocated: list[str] = []
    for block in parsed.blocks or []:
        if not isinstance(block, dict):
            continue
        pieces = [str(block.get(k) or "") for k in ("text", "content", "table_body")]
        for name in ("image_caption", "table_caption", "table_footnote"):
            value = block.get(name) or []
            if isinstance(value, list):
                pieces.extend(str(v) for v in value)
            else:
                pieces.append(str(value))
        text = "\n".join(p for p in pieces if p.strip())
        index = block.get("page_idx", block.get("page_index"))
        if type(index) is int and index >= 0:
            grouped.setdefault(index, []).append(text)
        elif text:
            unlocated.append(text)
    documents = []
    with pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            raise SourcePageError("Password protected PDFs cannot supply teaching evidence.")
        for index, page in enumerate(pdf):
            located = "\n\n".join(grouped.get(index, []))
            native = page.get_text(sort=True).strip()
            text = located.strip() or native
            metadata = {
                "file_name": path.name,
                "file_path": str(path),
                "document_key": key,
                "source_digest": digest,
                "source_schema_version": SOURCE_SCHEMA_VERSION,
                "page_index": index,
                "page": index + 1,
                "page_label": page.get_label() or "",
                "page_count": pdf.page_count,
                "parser_signature": parsed.parser_signature,
                "parse_engine": parsed.engine if located.strip() else "native_pdf",
                "page_status": "searchable" if text else "needs_ocr",
                "visual_status": "present"
                if page.get_images() or page.get_drawings()
                else "unknown",
            }
            documents.append(
                Document(
                    id_=f"pdf-{digest}-{index}",
                    text=text or f"[Unsearchable PDF page {index + 1}]",
                    metadata=metadata,
                    excluded_embed_metadata_keys=list(metadata),
                    excluded_llm_metadata_keys=["file_path"],
                )
            )
    for index in grouped:
        if index >= len(documents):
            unlocated.extend(grouped[index])
    if unlocated or (not grouped and parsed.engine not in {"text_only", "native_pdf"}):
        extra = "\n\n".join(unlocated) or parsed.markdown.strip()
        if extra:
            documents.append(
                Document(
                    text=extra,
                    metadata={
                        "file_name": path.name,
                        "file_path": str(path),
                        "document_key": key,
                        "source_digest": digest,
                        "source_schema_version": SOURCE_SCHEMA_VERSION,
                        "page_status": "unlocated",
                        "parse_engine": parsed.engine,
                    },
                )
            )
    return documents


def _legacy_enrich_pages(candidates: list[dict]) -> list[dict]:
    """``lesson_evidence._enrich_pages`` before Phase 3.9 (direct ``get_text(sort=True)``)."""
    for candidate in candidates:
        ref = SourceRef.model_validate(candidate["ref"])
        try:
            path = lessons.resolve_source(ref)
            with pymupdf.open(path) as pdf:
                if not 0 <= ref.page_index < len(pdf):
                    raise SourcePageError("The retrieved physical page is unavailable.")
                native = pdf[ref.page_index].get_text(sort=True).strip()
        except SourcePageError as exc:
            raise lessons.LessonUnavailable(str(exc)) from exc
        except (RuntimeError, ValueError) as exc:
            raise lessons.LessonUnavailable("The retrieved PDF page could not be read.") from exc
        parsed = candidate["text"]
        if not native:
            candidate["text"] = parsed[:8000]
        elif parsed in native:
            start = max(0, native.find(parsed) - max(0, 8000 - len(parsed)) // 2)
            candidate["text"] = native[start : start + 8000]
        else:
            parsed = parsed[:8000]
            remaining = 8000 - len(parsed)
            candidate["text"] = parsed + ("\n" + native[: remaining - 1] if remaining > 1 else "")
    return candidates


# ---------------------------------------------------------------------------------- fixtures

PAGES = (
    "single-column",
    "shuffled-stream",
    "detached-heading",
    "two-columns",
    "persian-mixed",
    "blank",
    "line-end-hyphen",
    "rotate-90",
    "long-page",
)
_LONG_LINE = "Filler sentence number {n} about unrelated cellular transport and diffusion."


def _page_items() -> dict[str, list[tuple[tuple[int, int], str, int]]]:
    return {
        "single-column": [
            ((72, 80), "Chapter One Heading", 18),
            ((72, 120), "Membrane lipids form a bilayer.", 11),
            ((72, 136), "The bilayer is selectively permeable.", 11),
        ],
        "shuffled-stream": [
            ((72, 300), "Block C third", 11),
            ((72, 100), "Block A first", 11),
            ((72, 400), "Block D fourth", 11),
            ((72, 200), "Block B second", 11),
        ],
        "detached-heading": [
            ((72, 420), "Paragraph body text that explains the heading.", 11),
            ((72, 80), "DETACHED HEADING", 18),
        ],
        "two-columns": [
            ((320, 96), "RIGHT HEADING", 11),
            ((320, 136), "Right paragraph line two.", 11),
            ((72, 96), "LEFT HEADING", 11),
            ((72, 136), "Left paragraph line two.", 11),
            ((320, 120), "Right paragraph line one.", 11),
            ((72, 120), "Left paragraph line one.", 11),
        ],
        "line-end-hyphen": [((72, 100), "inter-", 12), ((72, 120), "national trade", 12)],
        "rotate-90": [((100, 100), "LINE ONE", 12), ((100, 120), "LINE TWO", 12)],
    }


def _pdf_bytes() -> bytes:
    items = _page_items()
    document = fitz.open()
    for name in PAGES:
        if name == "persian-mixed":
            with fitz.open(_PERSIAN_FIXTURE) as persian:
                document.insert_pdf(persian)
            continue
        if name == "long-page":
            page = document.new_page(width=595, height=3000)
            for n in range(200):
                page.insert_text((20, 14 + 14 * n), _LONG_LINE.format(n=n), fontsize=7)
            continue
        page = document.new_page(width=595, height=842)
        for position, text, size in items.get(name, []):
            page.insert_text(position, text, fontsize=size)
        if name == "rotate-90":
            page.set_rotation(90)
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def _parsed(blocks=None, engine="native_pdf", markdown=""):
    return SimpleNamespace(
        markdown=markdown, blocks=blocks, asset_dir=None, engine=engine, parser_signature="sig-1"
    )


@pytest.fixture
def library(tmp_path: Path):
    raw = tmp_path / "kb" / "raw"
    raw.mkdir(parents=True)
    path = raw / "doc.pdf"
    path.write_bytes(_pdf_bytes())
    return SimpleNamespace(path=path, kb=tmp_path / "kb", count=len(PAGES))


def _snapshot(documents) -> list[tuple]:
    # The "unlocated" document is created without an id, so llama_index draws a random UUID.
    return [
        (
            None if d.metadata.get("page_status") == "unlocated" else d.id_,
            d.text,
            d.metadata,
            d.excluded_embed_metadata_keys,
            d.excluded_llm_metadata_keys,
        )
        for d in documents
    ]


def _candidate(index: int, text: str, **extra) -> dict:
    ref = {
        "kb_ref": "kb",
        "document_key": "doc.pdf",
        "source_digest": "0" * 64,
        "page_index": index,
    }
    return {"id": f"c{index}", "ref": ref, "text": text, **extra}


@pytest.fixture
def resolve_to(monkeypatch: pytest.MonkeyPatch):
    def install(path: Path) -> None:
        monkeypatch.setattr(lessons, "resolve_source", lambda ref: path)

    return install


class _RecordingBackend(PyMuPDFTextBackend):
    def __init__(self) -> None:
        self.requests: list[tuple[tuple[int, ...] | None, PdfTextOrder | str]] = []

    def extract_text(self, data, *, filename="", pages=None, order=PdfTextOrder.CONTENT_STREAM):
        self.requests.append((None if pages is None else tuple(pages), order))
        return super().extract_text(data, filename=filename, pages=pages, order=order)


def _use_backend(monkeypatch: pytest.MonkeyPatch, backend) -> None:
    monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: backend)


# ------------------------------------------------------------------------------ the oracles


class TestTheOraclesAreTheLegacyCode:
    def test_they_run_the_direct_pymupdf_path_not_the_boundary(
        self, library, resolve_to, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def forbidden(*args, **kwargs):
            raise AssertionError("the oracle must not use the shared boundary")

        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", forbidden)
        resolve_to(library.path)

        documents = _legacy_build_pdf_documents(library.path, _parsed(), library.kb)
        assert len(documents) == library.count
        assert _legacy_enrich_pages([_candidate(0, "Membrane lipids")])[0]["text"]


# ------------------------------------------------------------------------ source_pages parity


class TestBuildPdfDocumentsMatchesTheLegacyReader:
    @pytest.mark.parametrize(
        "blocks",
        [
            None,
            [],
            [{"text": "Parser text for the first page", "page_idx": 0}],
            [{"text": f"Parser text {i}", "page_idx": i} for i in (0, 2, 3, 4, 5, 6, 7, 8)],
            [{"text": f"Parser text {i}", "page_idx": i} for i in range(9)],
            [
                {"text": "Located", "page_idx": 1, "image_caption": ["A caption"]},
                {"text": "No page at all"},
                {"text": "Beyond the document", "page_idx": 40},
            ],
        ],
        ids=["none", "empty", "one-page", "mixed", "all-located", "captions-and-unlocated"],
    )
    @pytest.mark.parametrize("engine", ["native_pdf", "markitdown"])
    def test_documents_text_and_metadata_are_identical(self, library, blocks, engine) -> None:
        parsed = _parsed(blocks, engine, markdown="Whole-document markdown")

        new = build_pdf_documents(library.path, parsed, library.kb)
        old = _legacy_build_pdf_documents(library.path, parsed, library.kb)

        assert _snapshot(new) == _snapshot(old)

    def test_page_numbers_references_and_status_are_as_before(self, library) -> None:
        documents = build_pdf_documents(library.path, _parsed(), library.kb)
        pages = [d for d in documents if "page_index" in d.metadata]

        assert [d.metadata["page_index"] for d in pages] == list(range(library.count))
        assert [d.metadata["page"] for d in pages] == list(range(1, library.count + 1))
        assert {d.metadata["page_count"] for d in pages} == {library.count}
        assert pages[0].id_ == f"pdf-{source_digest(library.path)}-0"
        by_name = dict(zip(PAGES, pages, strict=True))
        assert by_name["blank"].metadata["page_status"] == "needs_ocr"
        assert by_name["blank"].text == "[Unsearchable PDF page 6]"
        assert by_name["single-column"].metadata["page_status"] == "searchable"
        assert by_name["single-column"].metadata["parse_engine"] == "native_pdf"
        assert "Membrane lipids form a bilayer." in by_name["single-column"].text

    def test_native_text_is_the_layout_sorted_text_not_the_content_stream(self, library) -> None:
        pages = build_pdf_documents(library.path, _parsed(), library.kb)
        by_name = dict(zip(PAGES, pages, strict=True))

        lines = [line for line in by_name["shuffled-stream"].text.splitlines() if line.strip()]
        assert lines == ["Block A first", "Block B second", "Block C third", "Block D fourth"]

    def test_a_page_the_parser_located_never_uses_native_text(self, library) -> None:
        parsed = _parsed([{"text": "OCR text only", "page_idx": 0}], "mineru")

        documents = build_pdf_documents(library.path, parsed, library.kb)

        assert documents[0].text == "OCR text only"
        assert documents[0].metadata["parse_engine"] == "mineru"

    def test_a_path_outside_the_knowledge_base_raw_directory_returns_nothing(
        self, library, tmp_path: Path
    ) -> None:
        outside = tmp_path / "outside.pdf"
        outside.write_bytes(library.path.read_bytes())

        assert build_pdf_documents(outside, _parsed(), library.kb) == []
        assert _legacy_build_pdf_documents(outside, _parsed(), library.kb) == []


class TestBuildPdfDocumentsReadsOnlyThePagesItNeeds:
    def test_one_boundary_call_for_the_unlocated_pages_with_the_sorted_order(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backend = _RecordingBackend()
        _use_backend(monkeypatch, backend)
        located = [0, 2, 3, 4, 5, 6, 7]
        parsed = _parsed([{"text": f"Parser {i}", "page_idx": i} for i in located], "mineru")

        build_pdf_documents(library.path, parsed, library.kb)

        assert backend.requests == [((2, 9), PdfTextOrder.LAYOUT_SORTED)]  # 1-based, 2 of 9 pages

    def test_every_page_is_requested_when_the_parser_located_nothing(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backend = _RecordingBackend()
        _use_backend(monkeypatch, backend)

        build_pdf_documents(library.path, _parsed(), library.kb)

        every = tuple(range(1, library.count + 1))
        assert backend.requests == [(every, PdfTextOrder.LAYOUT_SORTED)]

    def test_nothing_is_read_when_every_page_is_located(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backend = _RecordingBackend()
        _use_backend(monkeypatch, backend)
        parsed = _parsed([{"text": f"Parser {i}", "page_idx": i} for i in range(library.count)])

        build_pdf_documents(library.path, parsed, library.kb)

        assert backend.requests == []

    def test_get_text_runs_only_for_the_pages_without_parser_text(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real = pymupdf.Page.get_text
        seen: list[int] = []

        def counting(page, *args, **kwargs):
            seen.append(page.number)
            return real(page, *args, **kwargs)

        monkeypatch.setattr(pymupdf.Page, "get_text", counting)
        parsed = _parsed([{"text": f"Parser {i}", "page_idx": i} for i in range(7)], "mineru")

        build_pdf_documents(library.path, parsed, library.kb)

        assert seen == [7, 8]  # the legacy reader read all nine pages and discarded seven of them


class TestBuildPdfDocumentsErrors:
    def test_a_password_protected_pdf_is_refused_with_the_same_error(self, tmp_path: Path) -> None:
        raw = tmp_path / "kb" / "raw"
        raw.mkdir(parents=True)
        path = raw / "locked.pdf"
        document = fitz.open()
        document.new_page().insert_text((72, 72), "Secret")
        path.write_bytes(
            document.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
        )

        with pytest.raises(SourcePageError) as new:
            build_pdf_documents(path, _parsed(), tmp_path / "kb")
        with pytest.raises(SourcePageError) as old:
            _legacy_build_pdf_documents(path, _parsed(), tmp_path / "kb")

        assert str(new.value) == str(old.value)

    def test_an_owner_only_password_pdf_still_yields_identical_documents(
        self, tmp_path: Path
    ) -> None:
        raw = tmp_path / "kb" / "raw"
        raw.mkdir(parents=True)
        path = raw / "owner.pdf"
        document = fitz.open()
        document.new_page().insert_text((72, 72), "Readable without a password")
        path.write_bytes(
            document.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="")
        )

        new = build_pdf_documents(path, _parsed(), tmp_path / "kb")
        old = _legacy_build_pdf_documents(path, _parsed(), tmp_path / "kb")

        assert _snapshot(new) == _snapshot(old)
        assert "Readable without a password" in new[0].text

    def test_a_damaged_file_still_raises_the_pymupdf_open_error_the_loader_catches(
        self, library
    ) -> None:
        library.path.write_bytes(b"%PDF-1.7 not really a pdf")

        with pytest.raises(pymupdf.FileDataError):
            build_pdf_documents(library.path, _parsed(), library.kb)
        with pytest.raises(pymupdf.FileDataError):
            _legacy_build_pdf_documents(library.path, _parsed(), library.kb)

    def test_a_page_that_cannot_be_read_raises_and_never_becomes_empty_text(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real = pymupdf.Page.get_text

        def failing(page, *args, **kwargs):
            if page.number == 3:
                raise RuntimeError("simulated page failure")
            return real(page, *args, **kwargs)

        monkeypatch.setattr(pymupdf.Page, "get_text", failing)

        with pytest.raises(RuntimeError):
            _legacy_build_pdf_documents(library.path, _parsed(), library.kb)
        with pytest.raises(PdfTextExtractionError) as new:
            build_pdf_documents(library.path, _parsed(), library.kb)

        assert isinstance(new.value, RuntimeError) and new.value.reason == "unreadable"

    def test_an_encrypted_refusal_from_the_boundary_becomes_the_password_error(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class Refusing(PyMuPDFTextBackend):
            def extract_text(self, data, **kwargs):
                raise CorruptDocumentError("x", filename="doc.pdf", reason="encrypted")

        _use_backend(monkeypatch, Refusing())

        with pytest.raises(SourcePageError, match="Password protected"):
            build_pdf_documents(library.path, _parsed(), library.kb)

    def test_a_backend_that_cannot_sort_fails_instead_of_indexing_unsorted_text(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pytest.importorskip("pypdfium2")
        _use_backend(monkeypatch, Pypdfium2TextBackend())

        with pytest.raises(PdfTextExtractionError) as info:
            build_pdf_documents(library.path, _parsed(), library.kb)

        assert info.value.reason == "unsupported_order"

    def test_a_backend_returning_other_pages_is_refused(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class Wrong(PyMuPDFTextBackend):
            def extract_text(self, data, **kwargs):
                real = super().extract_text(data, **kwargs)
                return pdf_text.PdfTextResult(pages=real.pages[:-1], total_pages=real.total_pages)

        _use_backend(monkeypatch, Wrong())

        with pytest.raises(PdfTextExtractionError):
            build_pdf_documents(library.path, _parsed(), library.kb)


# ------------------------------------------------------------------- lesson_evidence parity


class TestEnrichPagesMatchesTheLegacyReader:
    @staticmethod
    def _pair(candidates: list[dict]):
        return (
            lessons._enrich_pages(copy.deepcopy(candidates)),
            _legacy_enrich_pages(copy.deepcopy(candidates)),
        )

    @pytest.mark.parametrize("page", range(len(PAGES)), ids=PAGES)
    @pytest.mark.parametrize(
        "parsed",
        ["Membrane lipids", "Right paragraph line one.", "OCR-only words not on the page", ""],
        ids=["short-hit", "column-text", "ocr-only", "empty"],
    )
    def test_the_enriched_candidate_is_identical_for_every_page_and_kind_of_text(
        self, library, resolve_to, page: int, parsed: str
    ) -> None:
        resolve_to(library.path)

        new, old = self._pair([_candidate(page, parsed, score=0.5)])

        assert new == old

    def test_an_indexed_chunk_is_found_in_the_page_text_and_never_duplicated(
        self, library, resolve_to
    ) -> None:
        resolve_to(library.path)
        documents = build_pdf_documents(library.path, _parsed(), library.kb)
        splitter = SentenceSplitter(chunk_size=512, chunk_overlap=50)
        windowed = checked = 0

        for node in splitter.get_nodes_from_documents(
            [d for d in documents if d.metadata["page_status"] == "searchable"]
        ):
            index = node.metadata["page_index"]
            new, old = self._pair([_candidate(index, node.text)])
            assert new == old, (index, node.text)
            checked += 1
            if node.text in documents[index].text:  # the chunk is a slice of the indexed page text
                windowed += 1
                text = new[0]["text"]
                assert text.count(node.text) == documents[index].text.count(node.text)
                if len(documents[index].text) <= 8000:
                    assert text == documents[index].text  # the whole page text, nothing appended

        assert checked >= len(PAGES) - 1 and windowed >= 5  # the check is not vacuous

    def test_ocr_text_on_a_page_with_native_text_is_merged_once_not_twice(
        self, library, resolve_to
    ) -> None:
        resolve_to(library.path)
        ocr = "OCR line recovered from a scan. " * 3

        new, old = self._pair([_candidate(0, ocr)])

        assert new == old
        assert new[0]["text"].count(ocr.strip()) == 1
        assert "Membrane lipids form a bilayer." in new[0]["text"]

    def test_a_long_native_page_is_windowed_around_the_hit_exactly_as_before(
        self, library, resolve_to
    ) -> None:
        resolve_to(library.path)
        index = PAGES.index("long-page")
        hit = _LONG_LINE.format(n=190)

        new, old = self._pair([_candidate(index, hit)])

        assert new == old
        text = new[0]["text"]
        # Centered on the hit, at most 8,000 characters, and not the page's opening prefix.
        assert hit in text and len(text) <= 8000
        assert not text.startswith(_LONG_LINE.format(n=0))

    def test_several_candidates_on_several_pages_are_enriched_identically_and_in_order(
        self, library, resolve_to
    ) -> None:
        resolve_to(library.path)
        candidates = [_candidate(i, f"text {i}", score=i) for i in (8, 0, 4, 3, 1)]

        new, old = self._pair(candidates)

        assert new == old
        assert [c["id"] for c in new] == ["c8", "c0", "c4", "c3", "c1"]
        assert [c["ref"]["page_index"] for c in new] == [8, 0, 4, 3, 1]

    def test_only_the_candidates_page_is_extracted_with_the_sorted_order(
        self, library, resolve_to, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        resolve_to(library.path)
        backend = _RecordingBackend()
        _use_backend(monkeypatch, backend)

        lessons._enrich_pages([_candidate(4, "x")])

        assert backend.requests == [((5,), PdfTextOrder.LAYOUT_SORTED)]

    def test_candidates_on_one_file_share_one_request_for_exactly_their_pages(
        self, library, resolve_to, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Phase 3.10: Phase 3.9 made one boundary request per candidate; the pages of one file
        # are now requested together (see test_sorted_readers_io_and_failure_contract.py).
        resolve_to(library.path)
        backend = _RecordingBackend()
        _use_backend(monkeypatch, backend)

        lessons._enrich_pages([_candidate(4, "x"), _candidate(7, "y")])

        assert backend.requests == [((5, 8), PdfTextOrder.LAYOUT_SORTED)]


class TestEnrichPagesErrors:
    @staticmethod
    def _both(candidates: list[dict]) -> tuple[Exception, Exception]:
        with pytest.raises(lessons.LessonUnavailable) as new:
            lessons._enrich_pages(copy.deepcopy(candidates))
        with pytest.raises(lessons.LessonUnavailable) as old:
            _legacy_enrich_pages(copy.deepcopy(candidates))
        return new.value, old.value

    @pytest.mark.parametrize("index", [9, 500])
    def test_a_page_beyond_the_document_has_the_same_message(
        self, library, resolve_to, index
    ) -> None:
        resolve_to(library.path)

        new, old = self._both([_candidate(index, "x")])

        assert str(new) == str(old) == "The retrieved physical page is unavailable."

    def test_an_unauthorized_source_keeps_the_resolver_message(
        self, library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(ref):
            raise SourcePageError("The selected PDF is unavailable or access was revoked.")

        monkeypatch.setattr(lessons, "resolve_source", refuse)

        new, old = self._both([_candidate(0, "x")])

        assert str(new) == str(old) == "The selected PDF is unavailable or access was revoked."

    def test_a_damaged_file_is_reported_as_unreadable_like_before(
        self, library, resolve_to
    ) -> None:
        library.path.write_bytes(b"%PDF-1.7 not really a pdf")
        resolve_to(library.path)

        new, old = self._both([_candidate(0, "x")])

        assert str(new) == str(old) == "The retrieved PDF page could not be read."

    def test_a_password_protected_file_is_reported_as_unreadable_like_before(
        self, library, resolve_to
    ) -> None:
        document = fitz.open()
        document.new_page().insert_text((72, 72), "Secret")
        library.path.write_bytes(
            document.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
        )
        resolve_to(library.path)

        new, old = self._both([_candidate(0, "x")])

        assert str(new) == str(old) == "The retrieved PDF page could not be read."

    def test_a_missing_file_after_authorization_is_reported_as_unreadable_like_before(
        self, library, resolve_to
    ) -> None:
        resolve_to(library.path.with_name("gone.pdf"))

        new, old = self._both([_candidate(0, "x")])

        assert str(new) == str(old) == "The retrieved PDF page could not be read."

    def test_a_page_failure_raises_and_never_returns_empty_or_partial_text(
        self, library, resolve_to, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        resolve_to(library.path)
        real = pymupdf.Page.get_text

        def failing(page, *args, **kwargs):
            if page.number == 2:
                raise RuntimeError("simulated page failure")
            return real(page, *args, **kwargs)

        monkeypatch.setattr(pymupdf.Page, "get_text", failing)
        candidates = [_candidate(0, "first"), _candidate(2, "second"), _candidate(3, "third")]
        new_input, old_input = copy.deepcopy(candidates), copy.deepcopy(candidates)

        with pytest.raises(lessons.LessonUnavailable, match="could not be read"):
            lessons._enrich_pages(new_input)
        with pytest.raises(lessons.LessonUnavailable, match="could not be read"):
            _legacy_enrich_pages(old_input)

        # Phase 3.10, intentional: the legacy loop had already enriched the candidate before the
        # failing one when it raised; the batched reader fails before it merges anything, so
        # no candidate is changed.  Both raise the same LessonUnavailable and return nothing.
        assert old_input[0]["text"] != "first" and old_input[2]["text"] == "third"
        assert new_input == candidates

    def test_a_backend_that_cannot_sort_stops_the_lesson_instead_of_using_unsorted_text(
        self, library, resolve_to, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pytest.importorskip("pypdfium2")
        resolve_to(library.path)
        _use_backend(monkeypatch, Pypdfium2TextBackend())
        candidates = [_candidate(0, "Membrane lipids")]

        with pytest.raises(lessons.LessonUnavailable, match="could not be read"):
            lessons._enrich_pages(candidates)

        assert candidates[0]["text"] == "Membrane lipids"  # untouched, not enriched with other text


# ------------------------------------------------------- why both readers migrate together


class TestBothReadersShareOneDefinitionOfNativeText:
    def test_both_modules_call_the_same_function_and_neither_reads_text_directly(self) -> None:
        assert lessons.native_page_texts is source_pages.native_page_texts
        for module in (lessons, source_pages):
            calls = {
                node.func.attr
                for node in ast.walk(ast.parse(inspect.getsource(module)))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            }
            assert "get_text" not in calls, module.__name__  # code, not docstrings

        def imports_pymupdf(module) -> bool:
            return any(
                isinstance(node, ast.Import) and any(a.name == "pymupdf" for a in node.names)
                for node in ast.walk(ast.parse(inspect.getsource(module)))
            )

        assert not imports_pymupdf(lessons)  # the lesson reader no longer opens PDFs itself
        assert imports_pymupdf(source_pages)  # labels, images, drawings and the password check stay

    def test_native_page_texts_returns_stripped_sorted_text_for_exactly_the_requested_pages(
        self, library
    ) -> None:
        texts = source_pages.native_page_texts(library.path, [6, 1, 6])

        assert list(texts) == [6, 1]
        assert texts[6] == ""  # the blank page: present, empty, never missing
        assert texts[1] == texts[1].strip() and "Membrane lipids form a bilayer." in texts[1]
        assert source_pages.native_page_texts(library.path, []) == {}

    def test_indexing_and_enrichment_text_stay_identical_only_while_both_use_it(
        self, library, resolve_to, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The hazard that makes a one-sided migration unsafe: the indexed chunk spans the first
        # two blocks of the *sorted* text.  If enrichment read the content stream instead, the
        # chunk would not be found in it, the OCR-merge branch would run, and the page text
        # would be appended after the chunk (the same words twice, in two orders).
        resolve_to(library.path)
        index = PAGES.index("shuffled-stream")
        indexed = build_pdf_documents(library.path, _parsed(), library.kb)[index].text
        chunk = indexed[: indexed.index("second") + len("second")]

        together = lessons._enrich_pages([_candidate(index, chunk)])[0]["text"]
        assert together == indexed and together.count("Block A first") == 1

        def content_stream_only(path, page_numbers):
            result = PyMuPDFTextBackend().extract_text(path.read_bytes(), pages=page_numbers)
            return {p.page_number: p.text.strip() for p in result.pages}

        monkeypatch.setattr(lessons, "native_page_texts", content_stream_only)
        split = lessons._enrich_pages([_candidate(index, chunk)])[0]["text"]
        assert split != indexed
        assert split.count("Block A first") == 2 and split.count("Block D fourth") == 1
