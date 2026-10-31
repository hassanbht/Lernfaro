"""Phase 3.11: what the PDF text boundary does with bytes that are, or are not, a PDF.

Policy under test (``PdfTextBackend.extract_text`` docstring): an adapter returns text only for
bytes its engine parsed as a PDF document.  Anything else is ``PdfTextExtractionError(reason=
"unreadable")``, the same terminal reason as a damaged PDF; encrypted PDFs stay
``CorruptDocumentError(reason="encrypted")``.  Neither the file name nor a ``%PDF-`` prefix decides.
PDFium parses PDF only, so it already refuses everything else; PyMuPDF (MuPDF) also opens HTML, SVG,
FictionBook, zip comic books and images through ``fitz.open(stream=..., filetype="pdf")``, so its
adapter checks ``Document.is_pdf``.

Where the two engines disagree about *repairable PDFs* (no header, an odd-case header, more than
1,024 bytes of leading data, a damaged body), the rule is deliberately not extended: those tests pin
the observed difference per adapter instead of asserting one answer.  Observed identically with
pypdfium2 5.12.1 and 5.14.0 (PyMuPDF 2.0, MuPDF 1.28.5).  Every input is constructed in memory; none
is a real-world document.
"""

from __future__ import annotations

import io
from pathlib import Path
import random
import tempfile
import zipfile

import pytest

from deeptutor.utils import pdf_text
from deeptutor.utils.document_extractor import CorruptDocumentError
from deeptutor.utils.pdf_text import (
    PdfPageSelectionError,
    PdfTextExtractionError,
    PdfTextOrder,
    PdfTextOrderError,
    PyMuPDFTextBackend,
    Pypdfium2TextBackend,
)

fitz = pytest.importorskip("fitz")

_HTML = b"<html><head><title>t</title></head><body><p>not a pdf</p></body></html>"


def _pdf(pages: int = 1) -> bytes:
    doc = fitz.open()
    for n in range(pages):
        doc.new_page().insert_text((72, 100), f"Hello probe page {n + 1}", fontsize=12)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _encrypted(user_pw: str = "u") -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Secret")
    return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw=user_pw)


def _incremental_update() -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "inc.pdf"
        path.write_bytes(_pdf(1))
        doc = fitz.open(path)
        doc[0].insert_text((72, 140), "Added by incremental update", fontsize=12)
        doc.saveIncr()
        doc.close()
        return path.read_bytes()


def _zip(*members: tuple[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members:
            archive.writestr(name, data)
    return buffer.getvalue()


_PNG = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 4, 4), False).tobytes("png")
_RANDOM = bytes(random.Random(7).randrange(256) for _ in range(4096))

# Clearly not PDF.  The first six are the ones MuPDF opens as another format.
NON_PDF = {
    "html": _HTML,
    "html-doctype": b"<!DOCTYPE html>\n" + _HTML,
    "xhtml": b'<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><body><p>x</p></body></html>',
    "svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><text x="1" y="5">s</text></svg>',
    "fictionbook": b'<?xml version="1.0"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><body><section><p>x</p></section></body></FictionBook>',
    "comic-zip": _zip(("1.png", _PNG)),
    "png": _PNG,
    "plain-text": b"Just some plain text.\nSecond line.\n",
    "empty": b"",
    "random-binary": _RANDOM,
    "zeros": b"\x00" * 64,
    "postscript": b"%!PS-Adobe-3.0\n%%Pages: 1\n",
    "json": b'{"a": 1}',
}
MUPDF_OPENS_AS_OTHER = ["html", "html-doctype", "xhtml", "svg", "fictionbook", "comic-zip", "png"]


@pytest.fixture(params=["pymupdf", "pypdfium2"])
def backend(request):
    if request.param == "pymupdf":
        return PyMuPDFTextBackend()
    pytest.importorskip("pypdfium2")
    return Pypdfium2TextBackend()


@pytest.fixture
def result_constructions(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    built: list[tuple] = []
    real = pdf_text.PdfTextResult

    def recording(*args, **kwargs):
        built.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(pdf_text, "PdfTextResult", recording)
    return built


class TestNonPdfInputIsNeverPageText:
    @pytest.mark.parametrize("name", sorted(NON_PDF))
    @pytest.mark.parametrize("filename", ["x.pdf", "x.html", "x.txt", ""])
    def test_it_is_a_terminal_unreadable_error_whatever_the_file_name(
        self, backend, result_constructions, name, filename
    ) -> None:
        with pytest.raises(PdfTextExtractionError) as info:
            backend.extract_text(NON_PDF[name], filename=filename)

        assert info.value.reason == "unreadable"
        assert not isinstance(info.value, (CorruptDocumentError, PdfPageSelectionError))
        assert result_constructions == []  # no result object exists, so no apparent success

    @pytest.mark.parametrize("name", MUPDF_OPENS_AS_OTHER)
    @pytest.mark.parametrize(
        "selection", [None, [1], [], [9]], ids=["all", "page", "empty", "beyond"]
    )
    def test_every_selection_is_refused_the_empty_one_and_the_out_of_range_one_included(
        self, backend, result_constructions, name, selection
    ) -> None:
        # An empty selection still opens the document to report ``total_pages``, so it must not
        # be a way to get an apparent success out of non-PDF data; and "page 9" is not reported
        # as a selection problem about a document that is not a PDF.
        with pytest.raises(PdfTextExtractionError) as info:
            backend.extract_text(NON_PDF[name], filename="x.pdf", pages=selection)

        assert info.value.reason == "unreadable" and result_constructions == []

    @pytest.mark.parametrize("name", MUPDF_OPENS_AS_OTHER)
    def test_the_sorted_order_is_refused_the_same_way_by_pymupdf_and_first_by_pdfium(
        self, backend, name
    ) -> None:
        with pytest.raises(PdfTextExtractionError) as info:
            backend.extract_text(NON_PDF[name], filename="x.pdf", order=PdfTextOrder.LAYOUT_SORTED)

        expected = "unsupported_order" if backend.name == "pypdfium2" else "unreadable"
        assert info.value.reason == expected

    def test_pymupdf_rejects_on_the_engine_verdict_not_on_a_failed_open(self) -> None:
        # MuPDF *opens* these (is_pdf is False), so there is no engine exception to chain; the
        # rejection is the adapter's own.  PDFium fails to load them and chains its error.
        for name in MUPDF_OPENS_AS_OTHER:
            with pytest.raises(PdfTextExtractionError) as info:
                PyMuPDFTextBackend().extract_text(NON_PDF[name], filename="x.pdf")
            assert info.value.__cause__ is None, name
            assert "not a PDF" in str(info.value) and "x.pdf" in str(info.value)

    def test_pdfium_chains_the_engine_error(self) -> None:
        pytest.importorskip("pypdfium2")
        with pytest.raises(PdfTextExtractionError) as info:
            Pypdfium2TextBackend().extract_text(_HTML, filename="x.pdf")

        assert info.value.reason == "unreadable" and info.value.__cause__ is not None

    def test_the_message_never_carries_the_content(self, backend) -> None:
        with pytest.raises(PdfTextExtractionError) as info:
            backend.extract_text(_HTML, filename="x.pdf")

        assert "not a pdf</p>" not in str(info.value) and "<html" not in str(info.value)

    def test_pymupdf_closes_the_document_it_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        opened: list[object] = []
        real_open = fitz.open

        def recording(*args, **kwargs):
            document = real_open(*args, **kwargs)
            opened.append(document)
            return document

        monkeypatch.setattr(fitz, "open", recording)

        with pytest.raises(PdfTextExtractionError):
            PyMuPDFTextBackend().extract_text(_HTML, filename="x.pdf")

        assert len(opened) == 1 and opened[0].is_closed

    def test_no_engine_is_substituted_for_the_other(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pdfium = pytest.importorskip("pypdfium2")
        fitz_opens: list[object] = []
        real_open = fitz.open
        monkeypatch.setattr(
            fitz, "open", lambda *a, **k: fitz_opens.append(a) or real_open(*a, **k)
        )
        with pytest.raises(PdfTextExtractionError):
            Pypdfium2TextBackend().extract_text(_HTML, filename="x.pdf")
        assert fitz_opens == []  # PDFium's refusal never asks PyMuPDF

        loads: list[object] = []
        real_document = pdfium.PdfDocument
        monkeypatch.setattr(
            pdfium, "PdfDocument", lambda *a, **k: loads.append(a) or real_document(*a, **k)
        )
        with pytest.raises(PdfTextExtractionError):
            PyMuPDFTextBackend().extract_text(_HTML, filename="x.pdf")
        assert loads == []  # and PyMuPDF's never asks PDFium

    def test_the_default_backend_is_still_pymupdf(self) -> None:
        assert isinstance(pdf_text.get_pdf_text_backend(), PyMuPDFTextBackend)


class TestCallerErrorsStillWinOverTheDocument:
    @pytest.mark.parametrize("data", [_HTML, b"", _RANDOM], ids=["html", "empty", "random"])
    def test_an_unknown_order_and_a_malformed_selection_are_raised_before_the_document_is_read(
        self, backend, data
    ) -> None:
        with pytest.raises(PdfTextOrderError):
            backend.extract_text(data, filename="x.pdf", order="sorted")
        with pytest.raises(PdfPageSelectionError):
            backend.extract_text(data, filename="x.pdf", pages=[0])


class TestValidPdfsAreStillRead:
    @pytest.mark.parametrize("filename", ["x.pdf", "x.html", "x.txt", ""])
    def test_the_file_name_does_not_make_a_real_pdf_unreadable(self, backend, filename) -> None:
        result = backend.extract_text(_pdf(3), filename=filename)

        assert result.total_pages == 3
        assert [p.page_number for p in result.pages] == [1, 2, 3]
        assert "Hello probe page 2" in result.pages[1].text

    def test_page_selection_and_total_pages_are_unchanged(self, backend) -> None:
        data = _pdf(3)

        picked = backend.extract_text(data, pages=[3, 1, 3])
        assert [p.page_number for p in picked.pages] == [3, 1] and picked.total_pages == 3
        empty = backend.extract_text(data, pages=[])
        assert empty.pages == () and empty.total_pages == 3
        with pytest.raises(PdfPageSelectionError):
            backend.extract_text(data, pages=[4])

    def test_the_sorted_order_still_means_get_text_sort_for_pymupdf_and_is_refused_by_pdfium(
        self, backend
    ) -> None:
        data = _pdf(2)
        if backend.name == "pymupdf":
            result = backend.extract_text(data, order=PdfTextOrder.LAYOUT_SORTED)
            with fitz.open(stream=data, filetype="pdf") as doc:
                assert [p.text for p in result.pages] == [page.get_text(sort=True) for page in doc]
        else:
            with pytest.raises(PdfTextExtractionError) as info:
                backend.extract_text(data, order=PdfTextOrder.LAYOUT_SORTED)
            assert info.value.reason == "unsupported_order"

    def test_an_incremental_update_keeps_its_added_text(self, backend) -> None:
        result = backend.extract_text(_incremental_update(), filename="inc.pdf")

        assert "Added by incremental update" in result.pages[0].text

    @pytest.mark.parametrize(
        "suffix",
        [b"\n\n\n" + b"x" * 100, b"\r\n" + b"x" * 5000, b"\x00" * 2048],
        ids=["100-bytes", "5000-bytes", "2048-NULs"],
    )
    def test_trailing_bytes_after_the_end_of_file_marker_are_accepted(
        self, backend, suffix
    ) -> None:
        result = backend.extract_text(_pdf(1) + suffix, filename="t.pdf")

        assert "Hello probe page 1" in result.pages[0].text

    @pytest.mark.parametrize("lead", [b"\xef\xbb\xbf", b"J", b"J" * 100, b"J" * 1024])
    def test_up_to_1024_bytes_before_the_header_are_accepted_by_both_engines(
        self, backend, lead
    ) -> None:
        result = backend.extract_text(lead + _pdf(1), filename="lead.pdf")

        assert "Hello probe page 1" in result.pages[0].text

    def test_html_in_front_of_a_pdf_is_read_as_the_pdf_it_contains(self, backend) -> None:
        # Observed: both engines find the PDF behind the prefix and read it.  Not endorsed.
        result = backend.extract_text(_HTML + b"\n" + _pdf(1), filename="x.pdf")

        assert result.total_pages == 1 and "Hello probe page 1" in result.pages[0].text


class TestEngineDifferencesOnRepairablePdfsAreNotErased:
    """PDFs that MuPDF repairs and PDFium does not.  A byte-prefix rule would turn these from
    "PyMuPDF reads them" into an error for the default engine; no rule here does that."""

    @staticmethod
    def _variants() -> dict[str, bytes]:
        data = _pdf(1)
        return {
            "no-header": data[data.index(b"\n") + 1 :],
            "lowercase-header": b"%pdf-1.7\n" + data[9:],
            "leading-1025-bytes": b"J" * 1025 + data,
            "leading-4096-bytes": b"J" * 4096 + data,
        }

    @pytest.mark.parametrize(
        "name", ["no-header", "lowercase-header", "leading-1025-bytes", "leading-4096-bytes"]
    )
    def test_pymupdf_reads_them(self, name) -> None:
        result = PyMuPDFTextBackend().extract_text(self._variants()[name], filename="r.pdf")

        assert result.total_pages == 1 and "Hello probe page 1" in result.pages[0].text

    @pytest.mark.parametrize(
        "name", ["no-header", "lowercase-header", "leading-1025-bytes", "leading-4096-bytes"]
    )
    def test_pdfium_refuses_them_as_unreadable(self, name) -> None:
        pytest.importorskip("pypdfium2")

        with pytest.raises(PdfTextExtractionError) as info:
            Pypdfium2TextBackend().extract_text(self._variants()[name], filename="r.pdf")

        assert info.value.reason == "unreadable" and info.value.__cause__ is not None


class TestEncryptedAndDamagedPdfsKeepTheirClassification:
    @pytest.mark.parametrize("selection", [None, [1], []], ids=["all", "page", "empty"])
    def test_an_encrypted_pdf_is_encrypted_not_non_pdf(
        self, backend, result_constructions, selection
    ) -> None:
        with pytest.raises(CorruptDocumentError) as info:
            backend.extract_text(_encrypted(), filename="locked.pdf", pages=selection)

        assert info.value.reason == "encrypted" and result_constructions == []

    def test_an_owner_only_password_pdf_is_readable(self, backend) -> None:
        result = backend.extract_text(_encrypted(user_pw=""), filename="o.pdf")

        assert "Secret" in result.pages[0].text

    @pytest.mark.parametrize(
        "make",
        [
            lambda: b"%PDF-1.7\n" + _RANDOM[:500],
            lambda: b"%PDF-1.7\n",
            lambda: _pdf(1)[:300],
            lambda: b"%PDF-",
        ],
        ids=["header+garbage", "header-only", "truncated", "bare-magic"],
    )
    def test_a_pdf_with_a_valid_header_but_a_damaged_body_is_an_explicit_terminal_error(
        self, backend, result_constructions, make
    ) -> None:
        with pytest.raises(PdfTextExtractionError) as info:
            backend.extract_text(make(), filename="d.pdf")

        assert info.value.reason == "unreadable"
        assert info.value.__cause__ is not None  # the engine's own error: damaged, not "not a PDF"
        assert result_constructions == []

    def test_a_corrupted_page_body_is_where_the_engines_still_differ(self) -> None:
        # Observed limitation, unchanged by this phase: a zeroed run inside the file leaves PyMuPDF
        # with an openable one-page document whose text is empty (a silent empty page), while
        # PDFium refuses the document.
        pytest.importorskip("pypdfium2")
        data = _pdf(1)
        damaged = data[:200] + b"\x00" * 80 + data[280:]

        result = PyMuPDFTextBackend().extract_text(damaged, filename="d.pdf")
        assert result.total_pages == 1 and result.pages[0].text.strip() == ""
        with pytest.raises(PdfTextExtractionError):
            Pypdfium2TextBackend().extract_text(damaged, filename="d.pdf")


class TestDocumentExtractorCallers:
    """``document_extractor`` has its own check (``_check_magic``: a ``.pdf`` name needs ``%PDF-`` at
    byte 0) in front of the boundary; the boundary's rule is the second layer behind it."""

    def test_the_entry_point_still_refuses_html_named_pdf_at_the_header_check(self) -> None:
        from deeptutor.utils.document_extractor import extract_text_from_bytes

        with pytest.raises(CorruptDocumentError) as info:
            extract_text_from_bytes("x.pdf", _HTML)

        assert info.value.reason == "unreadable" and "bad header" in str(info.value)

    @pytest.mark.parametrize("name", MUPDF_OPENS_AS_OTHER)
    def test_the_pdf_extractor_reached_without_that_check_is_refused_by_the_boundary(
        self, name
    ) -> None:
        from deeptutor.utils.document_extractor import _extract_pdf

        with pytest.raises(CorruptDocumentError) as info:
            _extract_pdf(NON_PDF[name], "x.pdf")

        assert info.value.reason == "unreadable"
        assert isinstance(
            info.value.__cause__, PdfTextExtractionError
        )  # the boundary error is chained

    def test_an_encrypted_pdf_keeps_its_own_classification_through_the_extractor(self) -> None:
        from deeptutor.utils.document_extractor import _extract_pdf

        with pytest.raises(CorruptDocumentError) as info:
            _extract_pdf(_encrypted(), "locked.pdf")

        assert info.value.reason == "encrypted"

    def test_a_real_pdf_still_extracts_through_the_extractor(self) -> None:
        from deeptutor.utils.document_extractor import extract_text_from_bytes

        text = extract_text_from_bytes("x.pdf", _pdf(2))

        assert "--- Page 2 ---" in text and "Hello probe page 2" in text
