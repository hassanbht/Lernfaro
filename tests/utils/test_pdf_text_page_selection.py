"""Phase 3.8: page selection in the shared PDF text boundary, for both adapters.

``extract_text(data, *, filename="", pages=None)``: ``pages=None`` extracts every page; a
sequence selects original 1-based pages, de-duplicated in first-request order; an empty
selection extracts nothing but still reports ``total_pages``.  Selection says nothing about
the text order inside a page: both adapters keep returning their own page text, and this
module does not compare their orderings.  PDFs are generated in memory.
"""

from __future__ import annotations

import io

import pytest

from deeptutor.utils.document_extractor import CorruptDocumentError
from deeptutor.utils.pdf_text import (
    PdfPageSelectionError,
    PdfTextExtractionError,
    PdfTextPage,
    PdfTextResult,
    PyMuPDFTextBackend,
    Pypdfium2TextBackend,
)

fitz = pytest.importorskip("fitz")

_VISIBLE = "P2-VISIBLE"
_OFF_PAGE = "P2-OFFPAGE"


def _document() -> bytes:
    """Five pages: text, cropped (visible + off-page), blank, line-end hyphen, text."""
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), "P1-alpha", fontsize=12)
    page2 = doc.new_page(width=595, height=842)
    page2.insert_text((72, 100), _VISIBLE, fontsize=12)
    page2.insert_text((72, 700), _OFF_PAGE, fontsize=12)
    page2.set_cropbox(fitz.Rect(0, 0, 595, 400))
    doc.new_page()
    page4 = doc.new_page()
    page4.insert_text((72, 100), "inter-", fontsize=12)
    page4.insert_text((72, 120), "national", fontsize=12)
    doc.new_page().insert_text((72, 100), "P5-echo", fontsize=12)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _encrypted() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Secret")
    return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")


@pytest.fixture(params=["pymupdf", "pypdfium2"])
def backend(request):
    if request.param == "pymupdf":
        return PyMuPDFTextBackend()
    pytest.importorskip("pypdfium2")
    return Pypdfium2TextBackend()


def _numbers(result: PdfTextResult) -> tuple[int, ...]:
    return tuple(page.page_number for page in result.pages)


class TestSelectionSemantics:
    def test_pages_none_extracts_every_page_in_document_order(self, backend) -> None:
        result = backend.extract_text(_document(), filename="d.pdf")

        assert _numbers(result) == (1, 2, 3, 4, 5)
        assert result.total_pages == result.page_count == 5
        assert "P1-alpha" in result.pages[0].text and "P5-echo" in result.pages[4].text

    def test_a_single_selected_page_keeps_its_original_number(self, backend) -> None:
        result = backend.extract_text(_document(), filename="d.pdf", pages=[5])

        assert _numbers(result) == (5,)
        assert "P5-echo" in result.pages[0].text and "P1-alpha" not in result.pages[0].text
        assert result.total_pages == 5 and result.page_count == 1

    def test_several_selected_pages(self, backend) -> None:
        result = backend.extract_text(_document(), filename="d.pdf", pages=[1, 5])

        assert _numbers(result) == (1, 5)
        assert result.total_pages == 5

    def test_the_result_follows_request_order_not_document_order(self, backend) -> None:
        result = backend.extract_text(_document(), filename="d.pdf", pages=[5, 1, 2])

        assert _numbers(result) == (5, 1, 2)

    def test_duplicates_are_removed_keeping_the_first_request(self, backend) -> None:
        result = backend.extract_text(_document(), filename="d.pdf", pages=[5, 1, 5, 1, 5])

        assert _numbers(result) == (5, 1)

    @pytest.mark.parametrize("empty", [[], ()], ids=["list", "tuple"])
    def test_an_empty_selection_extracts_nothing_but_reports_the_page_count(
        self, backend, empty
    ) -> None:
        result = backend.extract_text(_document(), filename="d.pdf", pages=empty)

        assert result.pages == ()
        assert result.page_count == 0 and result.total_pages == 5

    def test_any_sequence_type_is_accepted(self, backend) -> None:
        assert _numbers(backend.extract_text(_document(), pages=range(4, 6))) == (4, 5)
        assert _numbers(backend.extract_text(_document(), pages=(n for n in (2, 1)))) == (2, 1)

    @pytest.mark.parametrize(
        "bad",
        [[0], [-1], [6], [1, 99], [True], [1.0], ["1"], [None], "12", b"12", 3],
        ids=[
            "zero",
            "negative",
            "past-end",
            "one-past-end",
            "bool",
            "float",
            "str-item",
            "none-item",
            "str",
            "bytes",
            "int",
        ],
    )
    def test_invalid_selections_are_refused(self, backend, bad) -> None:
        with pytest.raises(PdfPageSelectionError) as info:
            backend.extract_text(_document(), filename="d.pdf", pages=bad)

        assert isinstance(info.value, ValueError)
        assert "P1-alpha" not in str(info.value)  # numbers only, never document text

    def test_a_malformed_selection_is_refused_before_the_document_is_read(self, backend) -> None:
        with pytest.raises(PdfPageSelectionError):
            backend.extract_text(b"%PDF-1.7 damaged", filename="bad.pdf", pages=[0])

    def test_an_out_of_range_page_needs_the_document_so_a_damaged_one_reports_that_first(
        self, backend
    ) -> None:
        with pytest.raises(PdfTextExtractionError) as info:
            backend.extract_text(b"%PDF-1.7 damaged", filename="bad.pdf", pages=[7])

        assert not isinstance(info.value, PdfPageSelectionError)

    def test_result_total_pages_defaults_to_the_pages_carried(self) -> None:
        result = PdfTextResult(pages=(PdfTextPage(1, "a"), PdfTextPage(2, "b")))

        assert result.total_pages == 2 == result.page_count
        with pytest.raises(ValueError):
            PdfTextResult(pages=(PdfTextPage(1, "a"), PdfTextPage(2, "b")), total_pages=1)


class TestSelectedTextEqualsFullExtraction:
    def test_every_page_alone_equals_that_page_of_the_full_extraction(self, backend) -> None:
        data = _document()
        full = backend.extract_text(data, filename="d.pdf")

        for number in range(1, 6):
            single = backend.extract_text(data, filename="d.pdf", pages=[number])
            assert single.pages == (full.pages[number - 1],), number

        assert backend.extract_text(data, pages=[3, 1, 5]).pages == tuple(
            full.pages[n - 1] for n in (3, 1, 5)
        )

    def test_the_default_call_is_unchanged_by_the_new_parameter(self, backend) -> None:
        data = _document()

        assert backend.extract_text(data, filename="d.pdf") == backend.extract_text(
            data, filename="d.pdf", pages=None
        )
        assert backend.extract_text(data, filename="d.pdf") == backend.extract_text(
            data, filename="d.pdf", pages=range(1, 6)
        )

    def test_pymupdf_default_text_is_still_page_get_text(self) -> None:
        data = _document()
        with fitz.open(stream=data, filetype="pdf") as doc:
            expected = [page.get_text() for page in doc]

        result = PyMuPDFTextBackend().extract_text(data, filename="d.pdf")

        assert [page.text for page in result.pages] == expected

    def test_visible_page_filtering_and_hyphen_restoration_hold_for_a_selected_page(
        self, backend
    ) -> None:
        cropped = backend.extract_text(_document(), pages=[2]).pages[0].text
        hyphen = backend.extract_text(_document(), pages=[4]).pages[0].text

        assert _VISIBLE in cropped and _OFF_PAGE not in cropped
        assert "inter-" in hyphen and "national" in hyphen

    def test_empty_and_textless_pages_are_returned_not_skipped(self, backend) -> None:
        result = backend.extract_text(_document(), pages=[3])

        assert _numbers(result) == (3,)
        assert result.pages[0].text.strip() == ""

    def test_both_adapters_agree_on_numbering_and_page_count(self) -> None:
        pytest.importorskip("pypdfium2")
        data = _document()

        for selection in (None, [], [4, 2], [5]):
            a = PyMuPDFTextBackend().extract_text(data, pages=selection)
            b = Pypdfium2TextBackend().extract_text(data, pages=selection)
            assert _numbers(a) == _numbers(b) and a.total_pages == b.total_pages == 5


class TestDocumentErrorsAreUnchangedBySelection:
    @pytest.mark.parametrize("selection", [None, [1], []], ids=["all", "page", "empty"])
    def test_an_encrypted_document_is_refused_whatever_is_selected(
        self, backend, selection
    ) -> None:
        with pytest.raises(CorruptDocumentError) as info:
            backend.extract_text(_encrypted(), filename="locked.pdf", pages=selection)

        assert info.value.reason == "encrypted"

    @pytest.mark.parametrize("selection", [None, [1], []], ids=["all", "page", "empty"])
    def test_malformed_and_truncated_documents_use_the_extraction_error(
        self, backend, selection
    ) -> None:
        for data in (b"%PDF-1.7 damaged", _document()[:300]):
            with pytest.raises(PdfTextExtractionError):
                backend.extract_text(data, filename="bad.pdf", pages=selection)


class TestResourcesAreReleasedWhenALaterSelectedPageFails:
    def test_pymupdf_closes_the_document(self, monkeypatch: pytest.MonkeyPatch) -> None:
        data = _document()
        opened: list[object] = []
        real_open = fitz.open

        def recording_open(*args: object, **kwargs: object):
            document = real_open(*args, **kwargs)
            opened.append(document)
            return document

        real_get_text = fitz.Page.get_text
        calls = {"n": 0}

        def failing_second(self: object, *args: object, **kwargs: object):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated failure on the second selected page")
            return real_get_text(self, *args, **kwargs)

        monkeypatch.setattr(fitz, "open", recording_open)
        monkeypatch.setattr(fitz.Page, "get_text", failing_second)

        with pytest.raises(PdfTextExtractionError) as info:
            PyMuPDFTextBackend().extract_text(data, filename="d.pdf", pages=[5, 1, 2])

        assert info.value.reason == "unreadable"
        assert calls["n"] == 2  # page 2 was never reached
        assert len(opened) == 1 and opened[0].is_closed

    def test_pypdfium2_closes_every_handle(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pdfium = pytest.importorskip("pypdfium2")
        data = _document()
        created: list[object] = []

        def spy(cls):
            class Recording(cls):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    created.append(self)

            return Recording

        real_get_textpage = pdfium.PdfPage.get_textpage
        calls = {"n": 0}

        def failing_second(self, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated failure on the second selected page")
            return real_get_textpage(self, *args, **kwargs)

        monkeypatch.setattr(pdfium, "PdfDocument", spy(pdfium.PdfDocument))
        monkeypatch.setattr(pdfium.PdfPage, "get_textpage", failing_second)

        with pytest.raises(PdfTextExtractionError, match="page 1"):
            Pypdfium2TextBackend().extract_text(data, filename="d.pdf", pages=[5, 1, 2])

        assert calls["n"] == 2
        assert len(created) == 1 and created[0].raw is None
