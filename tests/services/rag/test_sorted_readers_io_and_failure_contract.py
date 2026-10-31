"""Phase 3.10: file I/O and the terminal-failure contract of the two sorted readers.

``lesson_evidence._enrich_pages`` used to ask the shared PDF boundary for one page per
candidate, which read the whole file and opened a backend document once per candidate.  It now
authorizes each document identity once and sends one request per file for exactly the distinct
pages its candidates need.  The counters here are behavioral (calls, not timings): digest
verifications (``source_digest``), whole-file byte loads (``Path.read_bytes``), backend documents
opened from bytes (``fitz.open``) and documents opened directly from a path (``pymupdf.open``).

The failure contract is pinned for pages that are *requested* from the boundary (a failure is
terminal and nothing is returned or merged) and for pages that are *not* requested because the
parser already located them (they are never extracted, so they cannot fail; the legacy reader
extracted and discarded them, so a failure there used to abort indexing).  ``_legacy_*`` are the
v1.6.15 oracles from ``test_sorted_readers_shared_boundary``; ``_phase39_enrich_pages`` is the
per-candidate Phase 3.9 implementation, kept only to show its I/O.  PDFs are synthetic and
generated in memory; nothing here says anything about real-world documents.
"""

from __future__ import annotations

import copy
import io
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("llama_index.core")
fitz = pytest.importorskip("fitz")

import pymupdf  # noqa: E402

from deeptutor.learning import lesson_evidence as lessons  # noqa: E402
from deeptutor.services.rag import source_pages  # noqa: E402
from deeptutor.services.rag.source_pages import (  # noqa: E402
    SourcePageError,
    SourceRef,
    build_pdf_documents,
    source_digest,
)
from deeptutor.utils import pdf_text  # noqa: E402
from deeptutor.utils.document_extractor import CorruptDocumentError  # noqa: E402
from deeptutor.utils.pdf_text import (  # noqa: E402
    PdfPageSelectionError,
    PdfTextExtractionError,
    PdfTextOrder,
    PyMuPDFTextBackend,
    Pypdfium2TextBackend,
)
from tests.services.rag.test_sorted_readers_shared_boundary import (  # noqa: E402
    PAGES,
    _legacy_build_pdf_documents,
    _legacy_enrich_pages,
    _parsed,
    _pdf_bytes,
    _snapshot,
)

# ------------------------------------------------------------------------------------ helpers


def _other_pdf_bytes() -> bytes:
    document = fitz.open()
    for n in range(4):
        document.new_page().insert_text(
            (72, 100), f"Second document page {n + 1} osmosis", fontsize=12
        )
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def _zero_page_pdf() -> bytes:
    """A syntactically valid PDF whose page tree has no pages (``/Count 0``)."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [] /Count 0 >>"]
    out = io.BytesIO(b"%PDF-1.4\n")
    out.seek(0, io.SEEK_END)
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


def _encrypted_pdf_bytes() -> bytes:
    document = fitz.open()
    document.new_page().insert_text((72, 72), "Secret")
    return document.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")


class _Workspace:
    """A knowledge base with real files, real digests and a real ``resolve_source``."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.kb = tmp_path / "kb"
        (self.kb / "raw").mkdir(parents=True)
        self.files: dict[str, Path] = {}
        monkeypatch.setattr(
            "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
            lambda kb_ref, key: self.files.get(key),
        )

    def add(self, key: str, data: bytes) -> Path:
        path = self.kb / "raw" / key
        path.write_bytes(data)
        self.files[key] = path
        return path

    def candidate(self, key: str, index: int, text: str = "x", kb_ref: str = "kb", **extra) -> dict:
        ref = {
            "kb_ref": kb_ref,
            "document_key": key,
            "source_digest": source_digest(self.files[key]),
            "page_index": index,
        }
        return {"id": f"{key}:{index}", "ref": ref, "text": text, **extra}


class _IO:
    """Counts reads and opens of the workspace files; installed before the call under test."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, files: dict[str, Path]) -> None:
        self.digests: list[str] = []
        self.byte_loads: list[str] = []
        self.stream_opens = 0  # backend documents opened from bytes (fitz.open(stream=...))
        self.path_opens: list[str] = []  # documents opened straight from a file (pymupdf.open)
        self.requests: list[tuple[tuple[int, ...] | None, object]] = []
        known = {path.name for path in files.values()}

        real_digest = source_pages.source_digest
        real_read_bytes = Path.read_bytes
        real_fitz_open = fitz.open
        real_pymupdf_open = pymupdf.open

        def digest(path):
            self.digests.append(Path(path).name)
            return real_digest(path)

        def read_bytes(path):
            if path.name in known:
                self.byte_loads.append(path.name)
            return real_read_bytes(path)

        def fitz_open(*args, **kwargs):
            if "stream" in kwargs:
                self.stream_opens += 1
            return real_fitz_open(*args, **kwargs)

        def pymupdf_open(*args, **kwargs):
            if args and Path(str(args[0])).name in known:
                self.path_opens.append(Path(str(args[0])).name)
            return real_pymupdf_open(*args, **kwargs)

        class Recording(PyMuPDFTextBackend):
            def extract_text(inner, data, *, filename="", pages=None, order=None):  # noqa: N805
                self.requests.append((None if pages is None else tuple(pages), order))
                return super().extract_text(
                    data, filename=filename, pages=pages, order=order or PdfTextOrder.CONTENT_STREAM
                )

        monkeypatch.setattr(source_pages, "source_digest", digest)
        monkeypatch.setattr(Path, "read_bytes", read_bytes)
        monkeypatch.setattr(fitz, "open", fitz_open)
        monkeypatch.setattr(pymupdf, "open", pymupdf_open)
        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: Recording())


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Workspace:
    space = _Workspace(tmp_path, monkeypatch)
    space.add("doc.pdf", _pdf_bytes())
    return space


def _phase39_enrich_pages(candidates: list[dict]) -> list[dict]:
    """``_enrich_pages`` as Phase 3.9 shipped it: one boundary call per candidate."""
    for candidate in candidates:
        ref = SourceRef.model_validate(candidate["ref"])
        number = ref.page_index + 1
        try:
            path = lessons.resolve_source(ref)
            native = source_pages.native_page_texts(path, [number])[number]
        except SourcePageError as exc:
            raise lessons.LessonUnavailable(str(exc)) from exc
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


def _legacy_enrich_with_real_resolver(candidates: list[dict]) -> list[dict]:
    return _legacy_enrich_pages(candidates)


# ------------------------------------------------------------- Part 2: file reads and opens


class TestMultipleCandidatesOfOneFileAreReadOnce:
    PAGE_INDEXES = [8, 0, 4, 3, 1, 6, 2]  # seven different pages of one nine-page PDF, unordered

    def _candidates(self, workspace: _Workspace) -> list[dict]:
        return [
            workspace.candidate("doc.pdf", i, f"retrieved text {i}", score=i)
            for i in self.PAGE_INDEXES
        ]

    def test_one_digest_check_one_byte_load_one_backend_open_one_request(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        candidates = self._candidates(workspace)
        io_counts = _IO(monkeypatch, workspace.files)

        lessons._enrich_pages(candidates)

        assert io_counts.digests == ["doc.pdf"]
        assert io_counts.byte_loads == ["doc.pdf"]
        assert io_counts.stream_opens == 1
        assert io_counts.path_opens == []
        assert io_counts.requests == [
            (tuple(i + 1 for i in self.PAGE_INDEXES), PdfTextOrder.LAYOUT_SORTED)
        ]

    def test_the_output_is_the_legacy_output_in_candidate_order(self, workspace) -> None:
        candidates = self._candidates(workspace)

        new = lessons._enrich_pages(copy.deepcopy(candidates))
        old = _legacy_enrich_with_real_resolver(copy.deepcopy(candidates))

        assert new == old
        assert [c["id"] for c in new] == [c["id"] for c in candidates]
        assert [c["ref"]["page_index"] for c in new] == self.PAGE_INDEXES
        assert [c["score"] for c in new] == self.PAGE_INDEXES  # extra fields are untouched

    def test_phase_39_and_the_legacy_reader_read_once_per_candidate(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The "before" measurement: same candidates, same bytes, the previous implementations.
        count = len(self.PAGE_INDEXES)
        io_counts = _IO(monkeypatch, workspace.files)
        _phase39_enrich_pages(self._candidates(workspace))
        assert io_counts.digests == ["doc.pdf"] * count
        assert io_counts.byte_loads == ["doc.pdf"] * count
        assert io_counts.stream_opens == count
        assert len(io_counts.requests) == count

        io_counts = _IO(monkeypatch, workspace.files)
        _legacy_enrich_with_real_resolver(self._candidates(workspace))
        assert io_counts.digests == ["doc.pdf"] * count
        assert io_counts.byte_loads == []  # path-based open, no whole-file bytes in Python
        assert io_counts.path_opens == ["doc.pdf"] * count

    def test_a_repeated_page_is_requested_once_and_each_candidate_keeps_its_own_text(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # ``_balanced_candidates`` drops repeated (kb, document, page) triples, so production never
        # sends this; the function itself still handles it.
        candidates = [
            workspace.candidate("doc.pdf", 0, "Membrane lipids"),
            workspace.candidate("doc.pdf", 3, "unrelated OCR words"),
            workspace.candidate("doc.pdf", 0, "bilayer is selectively"),
        ]
        io_counts = _IO(monkeypatch, workspace.files)

        new = lessons._enrich_pages(copy.deepcopy(candidates))

        assert io_counts.requests == [((1, 4), PdfTextOrder.LAYOUT_SORTED)]
        assert io_counts.byte_loads == ["doc.pdf"] and io_counts.digests == ["doc.pdf"]
        assert new == _legacy_enrich_with_real_resolver(copy.deepcopy(candidates))
        assert new[0]["text"] == new[2]["text"]  # both hits sit inside the one page text

    def test_a_single_candidate_still_costs_one_read_and_one_open(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        io_counts = _IO(monkeypatch, workspace.files)

        lessons._enrich_pages([workspace.candidate("doc.pdf", 4)])

        assert (len(io_counts.digests), len(io_counts.byte_loads), io_counts.stream_opens) == (
            1,
            1,
            1,
        )


class TestSeveralFilesGetOneRequestEach:
    def test_interleaved_candidates_are_mapped_back_to_the_right_file_and_page(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workspace.add("other.pdf", _other_pdf_bytes())
        candidates = [
            workspace.candidate("doc.pdf", 2, "Block"),
            workspace.candidate("other.pdf", 1, "Second document page 2"),
            workspace.candidate("doc.pdf", 0, "Membrane lipids"),
            workspace.candidate("other.pdf", 3, "ocr only"),
            workspace.candidate("other.pdf", 0, "osmosis"),
        ]
        io_counts = _IO(monkeypatch, workspace.files)

        new = lessons._enrich_pages(copy.deepcopy(candidates))

        # One request per file, pages in first-seen order, files in first-seen order.
        assert io_counts.requests == [
            ((3, 1), PdfTextOrder.LAYOUT_SORTED),
            ((2, 4, 1), PdfTextOrder.LAYOUT_SORTED),
        ]
        assert sorted(io_counts.digests) == ["doc.pdf", "other.pdf"]
        assert sorted(io_counts.byte_loads) == ["doc.pdf", "other.pdf"]
        assert io_counts.stream_opens == 2
        assert new == _legacy_enrich_with_real_resolver(copy.deepcopy(candidates))
        assert [c["id"] for c in new] == [c["id"] for c in candidates]
        assert "Second document page 2" in new[1]["text"] and "Membrane" in new[2]["text"]

    def test_one_file_reached_through_two_knowledge_bases_is_read_once_but_authorized_twice(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Authorization is per document identity (kb, key, digest); the file is the same.
        candidates = [
            workspace.candidate("doc.pdf", 1, "a", kb_ref="kb-one"),
            workspace.candidate("doc.pdf", 2, "b", kb_ref="kb-two"),
        ]
        io_counts = _IO(monkeypatch, workspace.files)

        lessons._enrich_pages(candidates)

        assert io_counts.digests == ["doc.pdf", "doc.pdf"]
        assert io_counts.byte_loads == ["doc.pdf"] and io_counts.stream_opens == 1
        assert io_counts.requests == [((2, 3), PdfTextOrder.LAYOUT_SORTED)]

    def test_nothing_is_cached_between_calls(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        io_counts = _IO(monkeypatch, workspace.files)
        candidates = [workspace.candidate("doc.pdf", 0, "Membrane lipids")]

        first = lessons._enrich_pages(copy.deepcopy(candidates))
        # The file changes between two calls.  A ref that still carries the old digest is refused
        # (the check is repeated on every call, nothing is remembered) and reads nothing...
        workspace.files["doc.pdf"].write_bytes(_other_pdf_bytes())
        with pytest.raises(lessons.LessonUnavailable, match="has changed"):
            lessons._enrich_pages(copy.deepcopy(candidates))
        assert io_counts.byte_loads == ["doc.pdf"]
        # ...and a ref for the new content, same path and same page, gets the new text: no page
        # text survives from the first call.
        fresh = lessons._enrich_pages([workspace.candidate("doc.pdf", 0, "osmosis")])

        assert first[0]["text"].startswith("Chapter One Heading")
        assert fresh[0]["text"].startswith("Second document page 1 osmosis")
        assert io_counts.digests == ["doc.pdf"] * 3  # re-verified on every call
        assert io_counts.byte_loads == ["doc.pdf"] * 2  # once per call that got past the check


class TestBuildPdfDocumentsIo:
    def test_one_digest_one_direct_open_and_one_boundary_read_for_all_unlocated_pages(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = workspace.files["doc.pdf"]
        io_counts = _IO(monkeypatch, workspace.files)

        build_pdf_documents(path, _parsed(), workspace.kb)

        assert io_counts.digests == ["doc.pdf"]
        assert io_counts.path_opens == ["doc.pdf"]  # labels, images, drawings, password check
        assert io_counts.byte_loads == ["doc.pdf"] and io_counts.stream_opens == 1
        assert io_counts.requests == [(tuple(range(1, len(PAGES) + 1)), PdfTextOrder.LAYOUT_SORTED)]

    def test_no_bytes_are_loaded_and_no_backend_document_is_opened_when_every_page_is_located(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = workspace.files["doc.pdf"]
        parsed = _parsed([{"text": f"Parser {i}", "page_idx": i} for i in range(len(PAGES))])
        io_counts = _IO(monkeypatch, workspace.files)

        build_pdf_documents(path, parsed, workspace.kb)

        assert io_counts.byte_loads == [] and io_counts.stream_opens == 0
        assert io_counts.requests == []
        assert io_counts.path_opens == ["doc.pdf"]


# --------------------------------------------------- Part 3: requested versus excluded pages


def _failing_get_text(monkeypatch: pytest.MonkeyPatch, *page_numbers: int) -> list[int]:
    real = pymupdf.Page.get_text
    seen: list[int] = []
    boom = RuntimeError("simulated page failure")

    def failing(page, *args, **kwargs):
        seen.append(page.number)
        if page.number in page_numbers:
            raise boom
        return real(page, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Page, "get_text", failing)
    failing.boom = boom  # type: ignore[attr-defined]
    return seen


class TestEnrichPagesFailureOnARequestedPage:
    def test_it_is_terminal_nothing_is_merged_and_the_cause_chain_is_kept(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = _failing_get_text(monkeypatch, 3)
        candidates = [
            workspace.candidate("doc.pdf", 0, "first"),
            workspace.candidate("doc.pdf", 3, "second"),
            workspace.candidate("doc.pdf", 5, "third"),
        ]
        before = copy.deepcopy(candidates)
        io_counts = _IO(monkeypatch, workspace.files)

        with pytest.raises(lessons.LessonUnavailable) as info:
            lessons._enrich_pages(candidates)

        # LessonUnavailable <- PdfTextExtractionError(unreadable) <- the engine's own exception.
        boundary = info.value.__cause__
        assert isinstance(boundary, PdfTextExtractionError) and boundary.reason == "unreadable"
        assert isinstance(boundary.__cause__, RuntimeError)
        assert str(boundary.__cause__) == "simulated page failure"
        assert candidates == before  # no candidate was enriched, none emptied
        assert len(io_counts.requests) == 1  # no per-candidate retry against the same file
        assert 5 not in seen  # extraction stopped at the failing page

    def test_an_earlier_page_that_was_read_fine_is_not_returned_either(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = _failing_get_text(monkeypatch, 4)
        candidates = [
            workspace.candidate("doc.pdf", 1, "p"),
            workspace.candidate("doc.pdf", 4, "q"),
        ]

        with pytest.raises(lessons.LessonUnavailable, match="could not be read"):
            lessons._enrich_pages(candidates)

        assert seen == [1, 4]  # page 2 was extracted, then page 5 failed
        assert [c["text"] for c in candidates] == ["p", "q"]

    def test_a_failure_in_a_later_file_discards_the_earlier_file_too(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workspace.add("other.pdf", _other_pdf_bytes())
        real = PyMuPDFTextBackend.extract_text

        def failing_for_other(self, data, *, filename="", pages=None, order=None):
            if filename == "other.pdf":
                raise PdfTextExtractionError("simulated", reason="unreadable")
            return real(self, data, filename=filename, pages=pages, order=order)

        monkeypatch.setattr(PyMuPDFTextBackend, "extract_text", failing_for_other)
        candidates = [
            workspace.candidate("doc.pdf", 0, "kept"),
            workspace.candidate("other.pdf", 0, "z"),
        ]

        with pytest.raises(lessons.LessonUnavailable, match="could not be read"):
            lessons._enrich_pages(candidates)

        assert [c["text"] for c in candidates] == ["kept", "z"]

    @pytest.mark.parametrize("beyond", [9, 500])
    def test_a_page_beyond_the_document_fails_the_whole_file_request(
        self, workspace, beyond: int
    ) -> None:
        candidates = [
            workspace.candidate("doc.pdf", 0, "ok"),
            workspace.candidate("doc.pdf", beyond),
        ]
        before = copy.deepcopy(candidates)

        with pytest.raises(lessons.LessonUnavailable) as info:
            lessons._enrich_pages(candidates)

        assert str(info.value) == "The retrieved physical page is unavailable."
        assert isinstance(info.value.__cause__, PdfPageSelectionError)
        assert candidates == before
        with pytest.raises(lessons.LessonUnavailable, match="physical page is unavailable"):
            _legacy_enrich_with_real_resolver(copy.deepcopy(candidates))

    def test_encrypted_and_vanished_files_keep_their_causes(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workspace.add("locked.pdf", _encrypted_pdf_bytes())
        with pytest.raises(lessons.LessonUnavailable, match="could not be read") as locked:
            lessons._enrich_pages([workspace.candidate("locked.pdf", 0)])
        assert isinstance(locked.value.__cause__, CorruptDocumentError)
        assert locked.value.__cause__.reason == "encrypted"

        candidate = workspace.candidate("doc.pdf", 0)
        workspace.files["doc.pdf"].unlink()
        monkeypatch.setattr(
            source_pages, "source_digest", lambda path: candidate["ref"]["source_digest"]
        )
        with pytest.raises(lessons.LessonUnavailable, match="could not be read") as gone:
            lessons._enrich_pages([candidate])
        assert isinstance(gone.value.__cause__, OSError)

    def test_a_backend_without_layout_sorted_stops_the_lesson(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pytest.importorskip("pypdfium2")
        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: Pypdfium2TextBackend())
        candidates = [workspace.candidate("doc.pdf", 0, "Membrane lipids")]

        with pytest.raises(lessons.LessonUnavailable) as info:
            lessons._enrich_pages(candidates)

        cause = info.value.__cause__
        assert isinstance(cause, PdfTextExtractionError) and cause.reason == "unsupported_order"
        assert candidates[0]["text"] == "Membrane lipids"

    def test_an_authorization_failure_is_reported_before_any_file_is_read(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workspace.add("other.pdf", _other_pdf_bytes())
        candidates = [workspace.candidate("doc.pdf", 0), workspace.candidate("other.pdf", 0)]
        candidates[1]["ref"]["source_digest"] = "0" * 64  # the second document changed
        io_counts = _IO(monkeypatch, workspace.files)

        with pytest.raises(lessons.LessonUnavailable, match="has changed"):
            lessons._enrich_pages(candidates)

        assert (
            io_counts.byte_loads == [] and io_counts.stream_opens == 0 and io_counts.requests == []
        )


class TestBuildPdfDocumentsFailureOnRequestedAndExcludedPages:
    LOCATED_EXCEPT_3_AND_4 = [0, 1, 2, 5, 6, 7, 8]

    def _parsed_without_3_and_4(self):
        return _parsed(
            [{"text": f"Parser text {i}", "page_idx": i} for i in self.LOCATED_EXCEPT_3_AND_4],
            "mineru",
        )

    def test_a_failure_on_a_requested_page_raises_and_returns_no_documents(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = workspace.files["doc.pdf"]
        seen = _failing_get_text(monkeypatch, 4)  # page 4 (index) is requested; page 3 read fine
        io_counts = _IO(monkeypatch, workspace.files)

        with pytest.raises(PdfTextExtractionError) as info:
            build_pdf_documents(path, self._parsed_without_3_and_4(), workspace.kb)

        assert info.value.reason == "unreadable"
        assert isinstance(info.value.__cause__, RuntimeError)
        assert str(info.value.__cause__) == "simulated page failure"
        assert seen == [3, 4]  # only the two requested pages were ever extracted
        assert io_counts.requests == [((4, 5), PdfTextOrder.LAYOUT_SORTED)]
        # What the loader's handlers see: not an OSError, FileDataError or SourcePageError, so it
        # is not turned into an isolated per-document skip; it propagates like the legacy
        # RuntimeError did.
        assert isinstance(info.value, RuntimeError)
        assert not isinstance(info.value, (OSError, SourcePageError, pymupdf.FileDataError))

    def test_a_failure_on_the_only_requested_page_is_equally_terminal(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = workspace.files["doc.pdf"]
        _failing_get_text(monkeypatch, 8)
        parsed = _parsed([{"text": f"P{i}", "page_idx": i} for i in range(8)], "mineru")

        with pytest.raises(PdfTextExtractionError, match="doc.pdf"):
            build_pdf_documents(path, parsed, workspace.kb)

    def test_a_failure_on_a_page_the_parser_located_no_longer_aborts_indexing(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The deliberate difference.  Page index 1 is located by the parser, so its native text
        # is not needed and is never requested; the legacy reader extracted it anyway and its
        # failure aborted indexing.  The documents are exactly what the legacy reader would have
        # produced had the page been readable.
        path = workspace.files["doc.pdf"]
        parsed = self._parsed_without_3_and_4()
        expected = _snapshot(_legacy_build_pdf_documents(path, parsed, workspace.kb))
        seen = _failing_get_text(monkeypatch, 1)
        io_counts = _IO(monkeypatch, workspace.files)

        documents = build_pdf_documents(path, parsed, workspace.kb)

        assert _snapshot(documents) == expected
        assert 1 not in seen
        assert io_counts.requests == [((4, 5), PdfTextOrder.LAYOUT_SORTED)]
        assert documents[1].text == "Parser text 1"
        with pytest.raises(RuntimeError, match="simulated page failure"):
            _legacy_build_pdf_documents(path, parsed, workspace.kb)

    def test_a_located_page_that_would_fail_does_not_mask_a_failing_requested_page(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = workspace.files["doc.pdf"]
        _failing_get_text(monkeypatch, 1, 4)

        with pytest.raises(PdfTextExtractionError):
            build_pdf_documents(path, self._parsed_without_3_and_4(), workspace.kb)

    def test_the_boundary_error_passes_through_native_page_texts_unchanged(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _failing_get_text(monkeypatch, 2)

        with pytest.raises(PdfTextExtractionError) as info:
            source_pages.native_page_texts(workspace.files["doc.pdf"], [1, 3, 2])

        assert info.value.reason == "unreadable"
        assert str(info.value.__cause__) == "simulated page failure"

    def test_no_partial_result_when_the_backend_returns_the_wrong_pages(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class Short(PyMuPDFTextBackend):
            def extract_text(self, data, **kwargs):
                real = super().extract_text(data, **kwargs)
                return pdf_text.PdfTextResult(pages=real.pages[:1], total_pages=real.total_pages)

        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: Short())
        with pytest.raises(PdfTextExtractionError) as info:
            source_pages.native_page_texts(workspace.files["doc.pdf"], [1, 2, 3])
        assert info.value.reason == "internal"

        candidates = [
            workspace.candidate("doc.pdf", 0, "k"),
            workspace.candidate("doc.pdf", 1, "m"),
        ]
        with pytest.raises(lessons.LessonUnavailable):
            lessons._enrich_pages(candidates)
        assert [c["text"] for c in candidates] == ["k", "m"]


# --------------------------------------------------- Part 4: zero-page and damaged documents


class TestZeroPageDocuments:
    @pytest.fixture
    def zero(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Workspace:
        space = _Workspace(tmp_path, monkeypatch)
        space.add("zero.pdf", _zero_page_pdf())
        return space

    def test_the_fixture_is_a_valid_document_with_no_pages(self, zero) -> None:
        with pymupdf.open(zero.files["zero.pdf"]) as pdf:
            assert pdf.page_count == 0 and not pdf.needs_pass

    @pytest.mark.parametrize(
        "markdown, engine, expected",
        [
            ("", "native_pdf", []),
            ("Whole-document markdown", "markitdown", ["unlocated"]),
        ],
    )
    def test_indexing_never_reaches_the_boundary_and_matches_the_legacy_reader(
        self, zero, monkeypatch: pytest.MonkeyPatch, markdown, engine, expected
    ) -> None:
        path = zero.files["zero.pdf"]
        parsed = _parsed(None, engine, markdown=markdown)
        io_counts = _IO(monkeypatch, zero.files)

        documents = build_pdf_documents(path, parsed, zero.kb)

        assert [d.metadata["page_status"] for d in documents] == expected
        assert _snapshot(documents) == _snapshot(_legacy_build_pdf_documents(path, parsed, zero.kb))
        assert io_counts.requests == [] and io_counts.byte_loads == []

    def test_a_zero_page_document_is_unaffected_by_a_backend_that_cannot_sort(
        self, zero, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pytest.importorskip("pypdfium2")
        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: Pypdfium2TextBackend())

        assert build_pdf_documents(zero.files["zero.pdf"], _parsed(), zero.kb) == []

    def test_native_page_texts_for_no_pages_reads_nothing_and_for_a_page_refuses(
        self, zero, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = zero.files["zero.pdf"]
        io_counts = _IO(monkeypatch, zero.files)

        assert source_pages.native_page_texts(path, []) == {}
        assert io_counts.byte_loads == []
        with pytest.raises(PdfPageSelectionError):
            source_pages.native_page_texts(path, [1])

    @pytest.mark.parametrize("index", [0, 3])
    def test_enrichment_reports_the_page_as_unavailable_exactly_like_the_legacy_reader(
        self, zero, index: int
    ) -> None:
        candidates = [zero.candidate("zero.pdf", index)]

        with pytest.raises(lessons.LessonUnavailable) as new:
            lessons._enrich_pages(copy.deepcopy(candidates))
        with pytest.raises(lessons.LessonUnavailable) as old:
            _legacy_enrich_with_real_resolver(copy.deepcopy(candidates))

        assert str(new.value) == str(old.value) == "The retrieved physical page is unavailable."
        assert isinstance(new.value.__cause__, PdfPageSelectionError)

    def test_enrichment_with_a_backend_that_cannot_sort_stops_without_reading_the_document(
        self, zero, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pytest.importorskip("pypdfium2")
        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: Pypdfium2TextBackend())

        with pytest.raises(lessons.LessonUnavailable, match="could not be read") as info:
            lessons._enrich_pages([zero.candidate("zero.pdf", 0)])

        assert info.value.__cause__.reason == "unsupported_order"


class TestMalformedAndEncryptedDocumentsInTheReaders:
    @pytest.mark.parametrize(
        "payload",
        [b"%PDF-1.7 not really a pdf", b"", b"plain text, not a document\n"],
        ids=["bad-header-body", "empty", "plain-text"],
    )
    def test_enrichment_refuses_a_damaged_file_with_the_unreadable_message(
        self, workspace, payload: bytes
    ) -> None:
        candidate = workspace.candidate("doc.pdf", 0, "x")
        workspace.files["doc.pdf"].write_bytes(payload)
        candidate["ref"]["source_digest"] = source_digest(workspace.files["doc.pdf"])

        with pytest.raises(lessons.LessonUnavailable) as new:
            lessons._enrich_pages([copy.deepcopy(candidate)])
        with pytest.raises(lessons.LessonUnavailable) as old:
            _legacy_enrich_with_real_resolver([copy.deepcopy(candidate)])

        assert str(new.value) == str(old.value) == "The retrieved PDF page could not be read."
        cause = new.value.__cause__
        assert isinstance(cause, PdfTextExtractionError) and cause.reason == "unreadable"
        assert cause.__cause__ is not None  # the engine's own exception is kept

    def test_html_named_pdf_is_a_deliberate_difference_from_the_legacy_readers(
        self, workspace
    ) -> None:
        # Phase 3.10 pinned parity here: the adapter did not check that what MuPDF opened was a
        # PDF, so an HTML file named ``.pdf`` was enriched with its HTML text, as the legacy
        # ``pymupdf.open(path)`` readers did.  Phase 3.11 deliberately ends that for the readers that
        # cross the boundary: the page text is refused, terminally, and the legacy oracle shows what
        # used to happen instead.
        workspace.files["doc.pdf"].write_bytes(b"<html><body>not a pdf</body></html>")
        candidate = workspace.candidate("doc.pdf", 0, "x")

        old = _legacy_enrich_with_real_resolver([copy.deepcopy(candidate)])
        assert "not a pdf" in old[0]["text"]  # legacy: HTML text served as "page text"
        candidates = [copy.deepcopy(candidate)]
        with pytest.raises(lessons.LessonUnavailable, match="could not be read") as info:
            lessons._enrich_pages(candidates)
        assert isinstance(info.value.__cause__, PdfTextExtractionError)
        assert info.value.__cause__.reason == "unreadable"
        assert candidates == [candidate]  # nothing merged

        # Indexing: legacy asserted inside ``page.get_label()``.  Phase 3.11 refused the page text
        # first, as a ``PdfTextExtractionError`` that the loader does not isolate.  Phase 3.12 checks
        # the opened document itself, before any PDF-only call, and raises ``SourcePageError`` like
        # the other "the original cannot supply evidence" failures, which the loader isolates per
        # document (``invalid_source``).  The full matrix is in
        # ``tests/services/test_direct_pdf_readers_input_contract.py``.
        parsed = _parsed()
        with pytest.raises(AssertionError):
            _legacy_build_pdf_documents(workspace.files["doc.pdf"], parsed, workspace.kb)
        with pytest.raises(SourcePageError, match="not a PDF document"):
            build_pdf_documents(workspace.files["doc.pdf"], parsed, workspace.kb)

    def test_a_page_the_parser_located_is_refused_too_without_reading_any_text(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Phase 3.11 left this to the untouched ``page.get_label()`` assertion because, with every
        # page located, nothing reaches the boundary.  The type is now checked on the opened
        # document, so the outcome no longer depends on how many pages the parser located, and no
        # text is extracted to get there.
        workspace.files["doc.pdf"].write_bytes(b"<html><body>not a pdf</body></html>")
        parsed = _parsed([{"text": "Parser text", "page_idx": 0}], "mineru")
        io_counts = _IO(monkeypatch, workspace.files)

        with pytest.raises(SourcePageError, match="not a PDF document"):
            build_pdf_documents(workspace.files["doc.pdf"], parsed, workspace.kb)
        with pytest.raises(AssertionError):  # the legacy oracle: failed later, in ``get_label()``
            _legacy_build_pdf_documents(workspace.files["doc.pdf"], parsed, workspace.kb)

        assert io_counts.requests == [] and io_counts.byte_loads == []

    def test_indexing_a_damaged_file_still_raises_the_open_error_the_loader_catches(
        self, workspace
    ) -> None:
        path = workspace.files["doc.pdf"]
        path.write_bytes(b"%PDF-1.7 not really a pdf")

        with pytest.raises(pymupdf.FileDataError):
            build_pdf_documents(path, _parsed(), workspace.kb)

    def test_indexing_an_encrypted_file_is_refused_before_the_boundary(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = workspace.add("locked.pdf", _encrypted_pdf_bytes())
        io_counts = _IO(monkeypatch, workspace.files)

        with pytest.raises(SourcePageError, match="Password protected"):
            build_pdf_documents(path, _parsed(), workspace.kb)

        assert io_counts.requests == [] and io_counts.byte_loads == []

    def test_a_password_that_the_boundary_alone_notices_is_still_the_same_refusal(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # ``needs_pass`` passed (e.g. the file changed after it), the boundary then reports it.
        class Locked(PyMuPDFTextBackend):
            def extract_text(self, data, **kwargs):
                raise CorruptDocumentError("x", filename="doc.pdf", reason="encrypted")

        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: Locked())

        with pytest.raises(SourcePageError, match="Password protected") as info:
            build_pdf_documents(workspace.files["doc.pdf"], _parsed(), workspace.kb)

        assert isinstance(info.value.__cause__, CorruptDocumentError)


class TestNativePageTextsRefusesNonPdfBytes:
    def test_html_named_pdf_is_refused_even_for_one_page_and_reads_the_file_once(
        self, workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workspace.files["doc.pdf"].write_bytes(b"<html><body>not a pdf</body></html>")
        io_counts = _IO(monkeypatch, workspace.files)

        with pytest.raises(PdfTextExtractionError) as info:
            source_pages.native_page_texts(workspace.files["doc.pdf"], [1, 1])

        assert info.value.reason == "unreadable"
        assert io_counts.byte_loads == ["doc.pdf"] and io_counts.requests == [
            ((1,), PdfTextOrder.LAYOUT_SORTED)
        ]

    def test_the_direct_call_sites_outside_the_boundary_still_open_it(self, workspace) -> None:
        # Remaining risk, documented: ``pymupdf.open(path)`` (indexing's password check, labels,
        # images, drawings; rendering; ``reading/*``; ...) does not cross the boundary and still
        # opens HTML as a one-page document.
        workspace.files["doc.pdf"].write_bytes(b"<html><body>not a pdf</body></html>")

        with pymupdf.open(workspace.files["doc.pdf"]) as document:
            assert document.page_count == 1 and document.is_pdf is False
