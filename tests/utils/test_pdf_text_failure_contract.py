"""Phase 3.10: how both adapters fail, pinned as observable behavior.

Scope: zero-page, malformed, truncated, encrypted and out-of-range inputs, and an extraction error
on a later selected page after an earlier one was read.  The two adapters are *not* required to
raise the same class where their documented capabilities differ (see the zero-page tests); every
failure must be explicit, carry a stable ``reason`` where the type defines one, keep the engine's own
exception as ``__cause__``, and never produce a result: no ``PdfTextResult`` is built on a failure,
so there is no partial or empty-text success to mistake for evidence.

Observed on PyMuPDF 2.0 (MuPDF 1.28.5) and pypdfium2 5.12.1 in the test environment.  The declared
pypdfium2 range is ``>=5.14.0,<5.15.0``; the pypdfium2 zero-page behavior below was not re-checked
on that version.  PDFs are synthetic.  Real page-level extraction failures could not be built from
corrupted synthetic files with these libraries (PyMuPDF repairs or silently skips damaged content
and returns empty page text, which is an engine behavior outside this contract), so later-page
failures are simulated at the engine call, as the Phase 3.8 resource tests already do.
"""

from __future__ import annotations

import io

import pytest

from deeptutor.utils import pdf_text
from deeptutor.utils.document_extractor import CorruptDocumentError
from deeptutor.utils.pdf_text import (
    PdfPageSelectionError,
    PdfTextExtractionError,
    PdfTextOrder,
    PdfTextOrderError,
    Pypdfium2TextBackend,
    PyMuPDFTextBackend,
)

fitz = pytest.importorskip("fitz")

_ORDERS = [PdfTextOrder.CONTENT_STREAM, PdfTextOrder.LAYOUT_SORTED]


def _three_pages() -> bytes:
    doc = fitz.open()
    for n in (1, 2, 3):
        doc.new_page().insert_text((72, 100), f"P{n}-text", fontsize=12)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _zero_page_pdf() -> bytes:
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


def _encrypted(*, user_pw: str = "secret") -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Secret")
    return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw=user_pw)


@pytest.fixture(params=["pymupdf", "pypdfium2"])
def backend(request):
    if request.param == "pymupdf":
        return PyMuPDFTextBackend()
    pytest.importorskip("pypdfium2")
    return Pypdfium2TextBackend()


@pytest.fixture
def result_constructions(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Records every ``PdfTextResult`` the adapters build; a failing call must build none."""
    built: list[tuple] = []
    real = pdf_text.PdfTextResult

    def recording(*args, **kwargs):
        built.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(pdf_text, "PdfTextResult", recording)
    return built


class TestZeroPageDocument:
    """A document whose page tree is empty: valid for PyMuPDF, unloadable for PDFium."""

    def test_pymupdf_returns_an_empty_result_that_reports_zero_pages(self) -> None:
        backend = PyMuPDFTextBackend()
        for order in _ORDERS:
            for selection in (None, [], ()):
                result = backend.extract_text(
                    _zero_page_pdf(), filename="z.pdf", pages=selection, order=order
                )
                assert result.pages == () and result.total_pages == 0 and result.page_count == 0

    @pytest.mark.parametrize("selection", [[1], [2, 1], [1, 1]])
    def test_pymupdf_refuses_any_page_of_a_zero_page_document(self, selection) -> None:
        with pytest.raises(PdfPageSelectionError) as info:
            PyMuPDFTextBackend().extract_text(_zero_page_pdf(), filename="z.pdf", pages=selection)

        assert "outside the document's 0 pages" in str(info.value)

    def test_pypdfium2_cannot_load_it_and_says_so_for_every_selection(self) -> None:
        pytest.importorskip("pypdfium2")
        for selection in (None, [], [1]):
            with pytest.raises(PdfTextExtractionError) as info:
                Pypdfium2TextBackend().extract_text(
                    _zero_page_pdf(), filename="z.pdf", pages=selection
                )

            assert info.value.reason == "unreadable"
            assert info.value.__cause__ is not None  # PDFium's own error

    def test_the_two_adapters_differ_here_and_neither_returns_pages(self) -> None:
        # The remaining discrepancy, pinned so a change in either engine shows up: an empty
        # successful result from one adapter, a terminal "unreadable" from the other.
        pytest.importorskip("pypdfium2")
        data = _zero_page_pdf()

        assert PyMuPDFTextBackend().extract_text(data).pages == ()
        with pytest.raises(PdfTextExtractionError):
            Pypdfium2TextBackend().extract_text(data)

    def test_the_unsupported_order_is_refused_before_the_document_is_even_considered(self) -> None:
        pytest.importorskip("pypdfium2")

        with pytest.raises(PdfTextExtractionError) as info:
            Pypdfium2TextBackend().extract_text(
                _zero_page_pdf(), filename="z.pdf", order=PdfTextOrder.LAYOUT_SORTED
            )

        assert info.value.reason == "unsupported_order" and info.value.__cause__ is None


class TestMalformedDocuments:
    @pytest.mark.parametrize(
        "payload",
        [b"", b"%PDF-1.7 damaged", b"\x00" * 64, b"plain text, not a document\n"],
        ids=["empty", "bad-body", "zeros", "plain-text"],
    )
    @pytest.mark.parametrize("selection", [None, [1], []], ids=["all", "page", "empty"])
    @pytest.mark.parametrize("order", _ORDERS, ids=lambda o: o.value)
    def test_an_unreadable_file_is_a_terminal_unreadable_error_with_its_cause(
        self, backend, result_constructions, payload, selection, order
    ) -> None:
        with pytest.raises(PdfTextExtractionError) as info:
            backend.extract_text(payload, filename="bad.pdf", pages=selection, order=order)

        if isinstance(backend, Pypdfium2TextBackend) and order is PdfTextOrder.LAYOUT_SORTED:
            # Refused before the file is looked at, so there is no engine error to chain.
            assert info.value.reason == "unsupported_order" and info.value.__cause__ is None
        else:
            assert info.value.reason == "unreadable"
            assert info.value.__cause__ is not None and not isinstance(
                info.value.__cause__, PdfTextExtractionError
            )
        assert result_constructions == []

    def test_both_adapters_refuse_html_that_mupdf_would_open_as_a_document(self) -> None:
        # Phase 3.10 pinned the opposite here: ``filetype="pdf"`` is only a hint, and MuPDF opened
        # this HTML as a one-page document whose text came back as a "PDF".  Phase 3.11 made the
        # PyMuPDF adapter refuse it (``Document.is_pdf``), as PDFium always did; the full input
        # matrix is in ``test_pdf_text_input_validation.py``.
        pytest.importorskip("pypdfium2")
        html = b"<html><body>not a pdf</body></html>"

        for backend in (PyMuPDFTextBackend(), Pypdfium2TextBackend()):
            with pytest.raises(PdfTextExtractionError) as info:
                backend.extract_text(html, filename="x.pdf")
            assert info.value.reason == "unreadable"

    def test_a_truncated_document_is_never_a_partial_success_with_an_error_free_gap(
        self, backend
    ) -> None:
        # Truncation after the first object: either an explicit error or a complete, honest
        # result.  Which one is the engine's decision (PyMuPDF may repair), so only the
        # invariants are pinned: the result's page numbers are exactly 1..total_pages.
        data = _three_pages()[:300]

        try:
            result = backend.extract_text(data, filename="cut.pdf")
        except PdfTextExtractionError as exc:
            assert exc.reason == "unreadable"
        else:
            assert len(result.pages) == result.total_pages
            assert [p.page_number for p in result.pages] == list(range(1, result.total_pages + 1))


class TestEncryptedDocuments:
    @pytest.mark.parametrize("selection", [None, [1], []], ids=["all", "page", "empty"])
    def test_a_user_password_is_refused_with_the_encrypted_reason(
        self, backend, result_constructions, selection
    ) -> None:
        with pytest.raises(CorruptDocumentError) as info:
            backend.extract_text(_encrypted(), filename="locked.pdf", pages=selection)

        assert info.value.reason == "encrypted"
        assert result_constructions == []

    def test_pymupdf_refuses_it_for_the_sorted_order_too(self, result_constructions) -> None:
        with pytest.raises(CorruptDocumentError) as info:
            PyMuPDFTextBackend().extract_text(
                _encrypted(), filename="l.pdf", pages=[1], order=PdfTextOrder.LAYOUT_SORTED
            )

        assert info.value.reason == "encrypted" and result_constructions == []

    def test_pypdfium2_refuses_the_sorted_order_before_it_looks_at_the_encryption(self) -> None:
        pytest.importorskip("pypdfium2")

        with pytest.raises(PdfTextExtractionError) as info:
            Pypdfium2TextBackend().extract_text(
                _encrypted(), filename="l.pdf", order=PdfTextOrder.LAYOUT_SORTED
            )

        assert info.value.reason == "unsupported_order"

    def test_an_owner_only_password_is_readable_by_both_adapters(self, backend) -> None:
        result = backend.extract_text(_encrypted(user_pw=""), filename="owner.pdf", pages=[1])

        assert "Secret" in result.pages[0].text


class TestInvalidSelections:
    @pytest.mark.parametrize(
        "selection", [[4], [1, 4], [4, 1], [2, 3, 99]], ids=["only", "after", "before", "later"]
    )
    @pytest.mark.parametrize("order", _ORDERS, ids=lambda o: o.value)
    def test_one_out_of_range_page_fails_the_whole_request_before_any_page_is_read(
        self, backend, monkeypatch: pytest.MonkeyPatch, result_constructions, selection, order
    ) -> None:
        reads: list[object] = []
        monkeypatch.setattr(
            fitz.Page, "get_text", lambda self, *a, **k: reads.append(self) or "unread"
        )
        monkeypatch.setattr(
            pdf_text, "_extract_page_text", lambda *a, **k: reads.append(a) or "unread"
        )
        sorted_on_pdfium = (
            isinstance(backend, Pypdfium2TextBackend) and order is PdfTextOrder.LAYOUT_SORTED
        )
        expected = PdfTextExtractionError if sorted_on_pdfium else PdfPageSelectionError

        with pytest.raises(expected) as info:
            backend.extract_text(_three_pages(), filename="d.pdf", pages=selection, order=order)

        if sorted_on_pdfium:  # the order is refused first, whatever the selection
            assert info.value.reason == "unsupported_order"
        assert reads == []  # not even the valid pages of the request were extracted
        assert result_constructions == []
        assert "P1-text" not in str(info.value)
        if not sorted_on_pdfium:
            assert "d.pdf" not in str(info.value)  # the selection error names page numbers only

    def test_unknown_orders_and_malformed_selections_win_over_a_bad_document(self, backend) -> None:
        with pytest.raises(PdfTextOrderError):
            backend.extract_text(b"", filename="bad.pdf", order="sorted")
        with pytest.raises(PdfPageSelectionError):
            backend.extract_text(b"", filename="bad.pdf", pages=[0])


class TestAnErrorAfterAnEarlierPageWasRead:
    def test_pymupdf_a_later_page_failure_is_terminal_for_both_orders(
        self, monkeypatch: pytest.MonkeyPatch, result_constructions
    ) -> None:
        data = _three_pages()
        for order in _ORDERS:
            real = fitz.Page.get_text
            read: list[int] = []
            boom = RuntimeError(f"simulated failure ({order.value})")

            def failing(self, *args, _read=read, _real=real, _boom=boom, **kwargs):
                _read.append(self.number)
                if self.number == 1:
                    raise _boom
                return _real(self, *args, **kwargs)

            monkeypatch.setattr(fitz.Page, "get_text", failing)

            with pytest.raises(PdfTextExtractionError) as info:
                PyMuPDFTextBackend().extract_text(
                    data, filename="d.pdf", pages=[1, 2, 3], order=order
                )

            assert read == [0, 1]  # page 1 was read, page 2 failed, page 3 never reached
            assert info.value.reason == "unreadable"
            assert info.value.__cause__ is boom  # the engine's own exception, not a copy
            assert result_constructions == []
            monkeypatch.setattr(fitz.Page, "get_text", real)

    def test_pymupdf_closes_the_document_for_the_sorted_order_as_well(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = _three_pages()
        opened: list[object] = []
        real_open = fitz.open

        def recording_open(*args, **kwargs):
            document = real_open(*args, **kwargs)
            opened.append(document)
            return document

        real = fitz.Page.get_text
        calls = {"n": 0}

        def failing_second(self, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated")
            return real(self, *args, **kwargs)

        monkeypatch.setattr(fitz, "open", recording_open)
        monkeypatch.setattr(fitz.Page, "get_text", failing_second)

        with pytest.raises(PdfTextExtractionError):
            PyMuPDFTextBackend().extract_text(
                data, pages=[3, 1], order=PdfTextOrder.LAYOUT_SORTED
            )

        assert len(opened) == 1 and opened[0].is_closed

    @pytest.mark.parametrize(
        "failure, expected_reason",
        [
            (RuntimeError("engine fault"), "internal"),
            (PdfTextExtractionError("no page box", reason="geometry"), "geometry"),
        ],
        ids=["plain-exception", "geometry-error"],
    )
    def test_pypdfium2_translates_the_failure_keeping_reason_and_cause(
        self, monkeypatch: pytest.MonkeyPatch, result_constructions, failure, expected_reason
    ) -> None:
        pytest.importorskip("pypdfium2")
        extracted: list[int] = []
        real = pdf_text._extract_page_text

        def second_page_fails(raw, page, text_page):
            extracted.append(len(extracted) + 1)
            if len(extracted) == 2:
                raise failure
            return real(raw, page, text_page)

        monkeypatch.setattr(pdf_text, "_extract_page_text", second_page_fails)

        with pytest.raises(PdfTextExtractionError) as info:
            Pypdfium2TextBackend().extract_text(_three_pages(), filename="d.pdf", pages=[3, 1, 2])

        assert extracted == [1, 2]  # page 3 read, page 1 failed, page 2 never reached
        assert info.value.reason == expected_reason
        assert info.value.__cause__ is failure
        assert "page 1" in str(info.value)  # which original page; numbers only, no page text
        assert "P3-text" not in str(info.value)
        assert result_constructions == []

    def test_pypdfium2_closes_every_handle_when_a_later_page_fails_after_an_earlier_success(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pdfium = pytest.importorskip("pypdfium2")
        documents: list[object] = []
        pages: list[object] = []
        text_pages: list[object] = []

        def spy(cls, sink):
            class Recording(cls):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    sink.append(self)

            return Recording

        real_get_page = pdfium.PdfDocument.get_page
        real_get_textpage = pdfium.PdfPage.get_textpage

        def get_page(self, index):
            page = real_get_page(self, index)
            pages.append(page)
            return page

        def get_textpage(self, *args, **kwargs):
            text_page = real_get_textpage(self, *args, **kwargs)
            text_pages.append(text_page)
            return text_page

        calls = {"n": 0}
        real_extract = pdf_text._extract_page_text

        def second_fails(raw, page, text_page):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated")
            return real_extract(raw, page, text_page)

        monkeypatch.setattr(pdfium, "PdfDocument", spy(pdfium.PdfDocument, documents))
        monkeypatch.setattr(pdfium.PdfDocument, "get_page", get_page)
        monkeypatch.setattr(pdfium.PdfPage, "get_textpage", get_textpage)
        monkeypatch.setattr(pdf_text, "_extract_page_text", second_fails)

        with pytest.raises(PdfTextExtractionError):
            Pypdfium2TextBackend().extract_text(_three_pages(), pages=[1, 2, 3])

        assert len(documents) == 1 and documents[0].raw is None
        assert len(pages) == 2 and all(p.raw is None for p in pages)  # both opened pages closed
        assert len(text_pages) == 2 and all(t.raw is None for t in text_pages)
