"""Phase 3.9: the explicit text-order option of the shared PDF text boundary.

``extract_text(data, *, filename="", pages=None, order=PdfTextOrder.CONTENT_STREAM)``.

``CONTENT_STREAM`` is the unchanged default.  ``LAYOUT_SORTED`` means exactly what PyMuPDF
``Page.get_text(sort=True)`` returns today, nothing more: it is not a promise of correct visual
or linguistic reading order.  The assertions below describe the *observed* behavior of the
installed engines, including the known limits (columns are merged into shared lines, the
logical word order of right-to-left Persian lines comes out reversed); none of them endorses it.
The pypdfium2 adapter refuses ``LAYOUT_SORTED`` with ``reason="unsupported_order"``.

Every PDF is generated in memory (PyMuPDF ``insert_text``, one hand-built ToUnicode ligature
page) or is the existing Persian fixture.  Nothing is downloaded.
"""

from __future__ import annotations

from collections import Counter
from functools import cache
import inspect
import io
from pathlib import Path

import pytest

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

_PERSIAN_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "pdf_text" / "persian_mixed.pdf"
)

LEFT = ["LEFT HEADING", "Left paragraph line one.", "Left paragraph line two."]
RIGHT = ["RIGHT HEADING", "Right paragraph line one.", "Right paragraph line two."]


def _build(items, *, rotate: int = 0) -> bytes:
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    for position, text, size in items:
        page.insert_text(position, text, fontsize=size)
    if rotate:
        page.set_rotation(rotate)
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def _ligature_pdf() -> bytes:
    """One page whose code ``1`` is U+FB01 and ``2`` is U+FB02 through a ToUnicode CMap."""
    mapping = {code: chr(code) for code in range(0x20, 0x7F)}
    mapping[ord("1")], mapping[ord("2")] = "ﬁ", "ﬂ"
    bfchars = "\n".join(
        f"<{code:02X}> <{text.encode('utf-16-be').hex().upper()}>"
        for code, text in sorted(mapping.items())
    )
    cmap = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange <00> <FF> endcodespacerange\n"
        f"{len(mapping)} beginbfchar\n{bfchars}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end\n"
    ).encode("ascii")
    content = (
        b"BT /F1 14 Tf\n1 0 0 1 72 700 Tm <" + b"12".hex().upper().encode() + b"> Tj\n"
        b"1 0 0 1 72 600 Tm <" + b"o1ce".hex().upper().encode() + b"> Tj\nET\n"
    )
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [5 0 R] /Count 1 >>",
        3: (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding /ToUnicode 4 0 R >>"
        ),
        4: b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"endstream",
        5: (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents 6 0 R >>"
        ),
        6: b"<< /Length %d >>\nstream\n" % len(content) + content + b"endstream",
    }
    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + objects[number] + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 7\n0000000000 65535 f \n"
    for number in range(1, 7):
        out += b"%010d 00000 n \n" % offsets[number]
    out += b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


def _lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


def _ink(text: str) -> Counter[str]:
    return Counter(ch for ch in text if not ch.isspace())


def _encrypted() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Secret")
    return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")


def _fixtures() -> dict[str, bytes]:
    """One single-page PDF per case of the matrix, in page order of ``_matrix``."""
    columns = [
        ((72, 96), LEFT[0], 11),
        ((72, 120), LEFT[1], 11),
        ((72, 136), LEFT[2], 11),
        ((320, 96), RIGHT[0], 11),
        ((320, 120), RIGHT[1], 11),
        ((320, 136), RIGHT[2], 11),
    ]
    title_columns = [((72, 60), "DOCUMENT TITLE", 20)] + [
        ((x, y + 40), text, size) for (x, y), text, size in columns
    ]
    upright = [
        ((100, 100), "LINE ONE", 12),
        ((100, 120), "LINE TWO", 12),
        ((100, 140), "LINE THREE", 12),
    ]
    return {
        "single-column": _build(
            [
                ((72, 80), "Chapter One Heading", 18),
                ((72, 120), "First sentence one.", 11),
                ((72, 136), "First sentence two.", 11),
            ]
        ),
        "shuffled-stream": _build(
            [
                ((72, 300), "Block C third", 11),
                ((72, 100), "Block A first", 11),
                ((72, 400), "Block D fourth", 11),
                ((72, 200), "Block B second", 11),
            ]
        ),
        "detached-heading": _build(
            [
                ((72, 420), "Paragraph body text that explains the heading.", 11),
                ((72, 80), "DETACHED HEADING", 18),
            ]
        ),
        "two-columns": _build([columns[i] for i in (3, 5, 0, 2, 4, 1)]),
        "title-plus-columns": _build([title_columns[i] for i in (4, 6, 0, 1, 3, 5, 2)]),
        "persian-mixed": _PERSIAN_FIXTURE.read_bytes(),
        "ligatures": _ligature_pdf(),
        "line-end-hyphen": _build([((72, 100), "inter-", 12), ((72, 120), "national trade", 12)]),
        "blank": _build([]),
        "rotate-90": _build(upright, rotate=90),
        "rotate-270": _build(upright, rotate=270),
    }


@cache
def _matrix() -> tuple[bytes, tuple[str, ...]]:
    """One document with every fixture as its own page, and the page names in order."""
    merged = fitz.open()
    names = []
    for name, data in _fixtures().items():
        with fitz.open(stream=data, filetype="pdf") as single:
            merged.insert_pdf(single)
        names.append(name)
    buffer = io.BytesIO()
    merged.save(buffer)
    merged.close()
    return buffer.getvalue(), tuple(names)


def _page(name: str) -> int:
    return _matrix()[1].index(name) + 1


def _direct(data: bytes, *, sort: bool) -> list[str]:
    with fitz.open(stream=data, filetype="pdf") as document:
        return [page.get_text(sort=True) if sort else page.get_text() for page in document]


@pytest.fixture(params=["pymupdf", "pypdfium2"])
def backend(request):
    if request.param == "pymupdf":
        return PyMuPDFTextBackend()
    pytest.importorskip("pypdfium2")
    return Pypdfium2TextBackend()


class TestOrderApi:
    def test_the_order_values_and_their_string_forms(self) -> None:
        assert [member.value for member in PdfTextOrder] == ["content_stream", "layout_sorted"]
        assert PdfTextOrder.CONTENT_STREAM == "content_stream"
        assert PdfTextOrder("layout_sorted") is PdfTextOrder.LAYOUT_SORTED

    @pytest.mark.parametrize("backend_class", [PyMuPDFTextBackend, Pypdfium2TextBackend])
    def test_order_is_keyword_only_and_defaults_to_content_stream(self, backend_class) -> None:
        parameter = inspect.signature(backend_class.extract_text).parameters["order"]

        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
        assert parameter.default is PdfTextOrder.CONTENT_STREAM

    def test_the_string_value_is_accepted_like_the_member(self) -> None:
        data, _ = _matrix()
        backend = PyMuPDFTextBackend()

        assert backend.extract_text(data, order="layout_sorted") == backend.extract_text(
            data, order=PdfTextOrder.LAYOUT_SORTED
        )
        assert backend.extract_text(data, order="content_stream") == backend.extract_text(data)

    @pytest.mark.parametrize(
        "unknown",
        [
            "sorted",
            "LAYOUT_SORTED",
            "Layout_Sorted",
            " layout_sorted",
            "",
            "visual",
            None,
            1,
            b"layout_sorted",
        ],
        ids=repr,
    )
    def test_unknown_values_fail_explicitly_for_both_adapters(self, backend, unknown) -> None:
        data, _ = _matrix()

        with pytest.raises(PdfTextOrderError) as info:
            backend.extract_text(data, filename="m.pdf", order=unknown)

        assert isinstance(info.value, ValueError)
        assert "content_stream" in str(info.value) and "layout_sorted" in str(info.value)

    def test_unknown_values_are_refused_before_anything_is_opened(
        self, backend, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pdfium = pytest.importorskip("pypdfium2")

        def forbidden(*args: object, **kwargs: object):
            raise AssertionError("the document must not be opened for an invalid order")

        monkeypatch.setattr(fitz, "open", forbidden)
        monkeypatch.setattr(pdfium, "PdfDocument", forbidden)

        with pytest.raises(PdfTextOrderError):
            backend.extract_text(b"%PDF-1.7 damaged", filename="bad.pdf", order="nope")

    def test_the_order_is_checked_before_the_page_selection(self, backend) -> None:
        with pytest.raises(PdfTextOrderError):
            backend.extract_text(_matrix()[0], pages=[0], order="nope")

    def test_the_error_message_stays_short_whatever_the_value(self, backend) -> None:
        with pytest.raises(PdfTextOrderError) as info:
            backend.extract_text(_matrix()[0], order="x" * 500)

        assert len(str(info.value)) < 200


class TestOmittedOrderRetainsPhase38Behavior:
    def test_omitting_it_equals_content_stream_for_every_page(self, backend) -> None:
        data, names = _matrix()

        omitted = backend.extract_text(data, filename="m.pdf")
        explicit = backend.extract_text(data, filename="m.pdf", order=PdfTextOrder.CONTENT_STREAM)

        assert omitted == explicit
        assert omitted.total_pages == len(names)

    def test_pymupdf_content_stream_is_still_plain_get_text(self) -> None:
        data, _ = _matrix()

        for kwargs in ({}, {"order": PdfTextOrder.CONTENT_STREAM}, {"order": "content_stream"}):
            result = PyMuPDFTextBackend().extract_text(data, **kwargs)
            assert [page.text for page in result.pages] == _direct(data, sort=False)

    def test_content_stream_never_sorts_even_when_sorted_text_is_available(self) -> None:
        data = _fixtures()["shuffled-stream"]

        text = PyMuPDFTextBackend().extract_text(data, order="content_stream").pages[0].text

        assert _lines(text) == [
            "Block C third",
            "Block A first",
            "Block D fourth",
            "Block B second",
        ]


class TestLayoutSortedThroughPyMuPDF:
    def test_every_page_equals_the_direct_sort_true_call_on_the_same_bytes(self) -> None:
        data, names = _matrix()

        result = PyMuPDFTextBackend().extract_text(data, order=PdfTextOrder.LAYOUT_SORTED)

        assert [page.text for page in result.pages] == _direct(data, sort=True)
        assert [page.page_number for page in result.pages] == list(range(1, len(names) + 1))
        assert result.total_pages == len(names)

    def test_it_differs_from_content_stream_where_the_layout_differs(self) -> None:
        data, _ = _matrix()
        backend = PyMuPDFTextBackend()
        stream = backend.extract_text(data).pages
        ordered = backend.extract_text(data, order=PdfTextOrder.LAYOUT_SORTED).pages

        for name in ("single-column", "shuffled-stream", "two-columns", "persian-mixed"):
            assert stream[_page(name) - 1].text != ordered[_page(name) - 1].text, name
        assert stream[_page("blank") - 1].text == ordered[_page("blank") - 1].text == ""

    def test_page_selection_applies_to_the_sorted_text_with_original_numbers(self) -> None:
        data, names = _matrix()
        direct = _direct(data, sort=True)
        first, second = _page("two-columns"), _page("single-column")

        result = PyMuPDFTextBackend().extract_text(
            data, pages=[first, second, first], order=PdfTextOrder.LAYOUT_SORTED
        )

        assert [p.page_number for p in result.pages] == [first, second]  # request order, no repeat
        assert [p.text for p in result.pages] == [direct[first - 1], direct[second - 1]]
        assert result.total_pages == len(names) and result.page_count == 2

    @pytest.mark.parametrize("order", list(PdfTextOrder))
    def test_an_empty_selection_still_reports_total_pages(self, order) -> None:
        data, names = _matrix()

        result = PyMuPDFTextBackend().extract_text(data, pages=[], order=order)

        assert result.pages == () and result.total_pages == len(names)

    @pytest.mark.parametrize("order", list(PdfTextOrder))
    @pytest.mark.parametrize("bad", [[0], [-1], [True], ["1"], [1.0], "12", [10_000]])
    def test_invalid_selections_are_refused_under_both_orders(self, bad, order) -> None:
        with pytest.raises(PdfPageSelectionError):
            PyMuPDFTextBackend().extract_text(_matrix()[0], pages=bad, order=order)

    def test_the_last_page_is_selectable_and_the_one_after_it_is_not(self) -> None:
        data, names = _matrix()

        last = PyMuPDFTextBackend().extract_text(data, pages=[len(names)], order="layout_sorted")

        assert last.pages[0].page_number == len(names)
        with pytest.raises(PdfPageSelectionError):
            PyMuPDFTextBackend().extract_text(data, pages=[len(names) + 1], order="layout_sorted")

    @pytest.mark.parametrize("order", list(PdfTextOrder))
    def test_no_selection_means_every_page_for_both_orders(self, order) -> None:
        data, names = _matrix()

        assert PyMuPDFTextBackend().extract_text(data, order=order).page_count == len(names)


class TestFixtureMatrixObservedBehavior:
    """What each case yields today.  Descriptions of the engines, not endorsements of them."""

    @staticmethod
    def _sorted(name: str) -> str:
        data, _ = _matrix()
        return (
            PyMuPDFTextBackend()
            .extract_text(data, pages=[_page(name)], order=PdfTextOrder.LAYOUT_SORTED)
            .pages[0]
            .text
        )

    @staticmethod
    def _stream(name: str) -> str:
        data, _ = _matrix()
        return PyMuPDFTextBackend().extract_text(data, pages=[_page(name)]).pages[0].text

    def test_single_column_keeps_its_lines_in_both_orders(self) -> None:
        expected = ["Chapter One Heading", "First sentence one.", "First sentence two."]

        assert _lines(self._sorted("single-column")) == expected
        assert _lines(self._stream("single-column")) == expected

    def test_a_shuffled_stream_is_put_in_visual_order_by_layout_sorted_only(self) -> None:
        visual = ["Block A first", "Block B second", "Block C third", "Block D fourth"]
        stream = ["Block C third", "Block A first", "Block D fourth", "Block B second"]

        assert _lines(self._sorted("shuffled-stream")) == visual
        assert _lines(self._stream("shuffled-stream")) == stream

    def test_a_detached_heading_moves_above_its_paragraph_only_when_sorted(self) -> None:
        heading, body = "DETACHED HEADING", "Paragraph body text that explains the heading."

        assert _lines(self._sorted("detached-heading")) == [heading, body]
        assert _lines(self._stream("detached-heading")) == [body, heading]

    @pytest.mark.parametrize("name", ["two-columns", "title-plus-columns"])
    def test_known_limit_columns_share_output_lines_instead_of_reading_column_by_column(
        self, name: str
    ) -> None:
        sorted_lines = _lines(self._sorted(name))

        assert sorted_lines != LEFT + RIGHT
        assert any("LEFT HEADING" in line and "RIGHT HEADING" in line for line in sorted_lines)
        assert any(
            "Left paragraph line one." in line and "Right paragraph line one." in line
            for line in sorted_lines
        )

    def test_a_title_stays_above_the_columns_when_sorted(self) -> None:
        assert _lines(self._sorted("title-plus-columns"))[0] == "DOCUMENT TITLE"
        assert _lines(self._stream("title-plus-columns"))[0] != "DOCUMENT TITLE"

    def test_known_limit_persian_logical_word_order_comes_out_reversed_when_sorted(self) -> None:
        logical = ["این", "یک", "آزمون"]  # the first sentence's words, in logical (reading) order

        def positions(text: str) -> list[int]:
            words = next(line for line in text.splitlines() if logical[0] in line).split()
            return [words.index(token) for token in logical]

        stream = positions(self._stream("persian-mixed"))
        ordered = positions(self._sorted("persian-mixed"))
        assert stream == sorted(stream)  # the content stream keeps the logical order
        assert ordered == sorted(ordered, reverse=True)  # visual left-to-right: reversed
        # Same characters on the page; only their order differs, and Latin/digit runs survive.
        assert _ink(self._sorted("persian-mixed")) == _ink(self._stream("persian-mixed"))
        assert "ABC-123" in self._sorted("persian-mixed")

    def test_ligature_code_points_and_line_end_hyphens_survive_sorting(self) -> None:
        ligatures = self._sorted("ligatures")
        hyphen = self._sorted("line-end-hyphen")

        assert "ﬁﬂ" in ligatures and "oﬁce" in ligatures
        assert _ink(ligatures) == _ink(self._stream("ligatures"))
        assert hyphen.splitlines()[:2] == ["inter-", "national trade"]

    def test_a_blank_page_is_empty_in_both_orders(self) -> None:
        assert self._sorted("blank") == "" == self._stream("blank")

    @pytest.mark.parametrize("name", ["rotate-90", "rotate-270"])
    def test_rotated_pages_keep_their_upright_top_to_bottom_order(self, name: str) -> None:
        upright = ["LINE ONE", "LINE TWO", "LINE THREE"]

        assert _lines(self._sorted(name)) == upright
        assert _lines(self._stream(name)) == upright

    def test_sorted_text_is_not_a_pure_reordering_of_the_stream_text(self) -> None:
        # Same visible characters, different whitespace: the layout rebuild adds blank lines and
        # drops the trailing newline, so an offset in one text is not an offset in the other.
        for name in ("single-column", "shuffled-stream"):
            assert _ink(self._sorted(name)) == _ink(self._stream(name))
            assert self._sorted(name) != self._stream(name)
            assert not self._sorted(name).endswith("\n") and self._stream(name).endswith("\n")


class TestPdfiumRefusesLayoutSorted:
    @pytest.fixture(autouse=True)
    def _require_pdfium(self) -> None:
        pytest.importorskip("pypdfium2")

    @pytest.mark.parametrize(
        "pages", [None, [1], [], [10_000]], ids=["all", "page", "empty", "beyond"]
    )
    @pytest.mark.parametrize("order", ["layout_sorted", PdfTextOrder.LAYOUT_SORTED])
    def test_it_raises_unsupported_order_for_every_selection(self, pages, order) -> None:
        with pytest.raises(PdfTextExtractionError) as info:
            Pypdfium2TextBackend().extract_text(
                _matrix()[0], filename="m.pdf", pages=pages, order=order
            )

        assert info.value.reason == "unsupported_order"
        assert isinstance(info.value, RuntimeError) and not isinstance(info.value, ValueError)
        assert "m.pdf" in str(info.value) and "layout_sorted" in str(info.value)

    def test_it_is_raised_before_the_document_is_opened(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pdfium = pytest.importorskip("pypdfium2")

        def forbidden(*args: object, **kwargs: object):
            raise AssertionError("the document must not be opened for an unsupported order")

        monkeypatch.setattr(pdfium, "PdfDocument", forbidden)

        with pytest.raises(PdfTextExtractionError) as info:
            Pypdfium2TextBackend().extract_text(
                b"%PDF-1.7 damaged", filename="bad.pdf", order=PdfTextOrder.LAYOUT_SORTED
            )

        assert info.value.reason == "unsupported_order"

    @pytest.mark.parametrize(
        "data", [_encrypted, lambda: b"%PDF-1.7 damaged"], ids=["encrypted", "damaged"]
    )
    def test_it_wins_over_terminal_document_errors(self, data) -> None:
        with pytest.raises(PdfTextExtractionError) as info:
            Pypdfium2TextBackend().extract_text(data(), filename="x.pdf", order="layout_sorted")

        assert info.value.reason == "unsupported_order"

    def test_it_never_falls_back_to_content_stream_text_or_to_pymupdf(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def forbidden(*args: object, **kwargs: object):
            raise AssertionError("no other engine may answer an unsupported order")

        monkeypatch.setattr(PyMuPDFTextBackend, "extract_text", forbidden)
        monkeypatch.setattr(fitz, "open", forbidden)

        with pytest.raises(PdfTextExtractionError):
            Pypdfium2TextBackend().extract_text(_matrix()[0], order=PdfTextOrder.LAYOUT_SORTED)

    def test_a_bad_selection_shape_is_reported_before_the_unsupported_order(self) -> None:
        with pytest.raises(PdfPageSelectionError):
            Pypdfium2TextBackend().extract_text(_matrix()[0], pages=[0], order="layout_sorted")

    def test_its_content_stream_is_untouched_by_the_new_option(self) -> None:
        data, names = _matrix()
        backend = Pypdfium2TextBackend()

        assert backend.extract_text(data) == backend.extract_text(data, order="content_stream")
        assert backend.extract_text(data, pages=[3, 1]).total_pages == len(names)


class TestTerminalErrorsAndResourcesUnderBothOrders:
    @pytest.mark.parametrize("order", list(PdfTextOrder))
    @pytest.mark.parametrize("selection", [None, [1], []], ids=["all", "page", "empty"])
    def test_pymupdf_encrypted_and_damaged_documents_keep_their_terminal_errors(
        self, order, selection
    ) -> None:
        backend = PyMuPDFTextBackend()

        with pytest.raises(CorruptDocumentError) as encrypted:
            backend.extract_text(_encrypted(), filename="l.pdf", pages=selection, order=order)
        assert encrypted.value.reason == "encrypted"
        for data in (b"%PDF-1.7 damaged", _matrix()[0][:300]):
            with pytest.raises(PdfTextExtractionError) as damaged:
                backend.extract_text(data, filename="b.pdf", pages=selection, order=order)
            assert damaged.value.reason == "unreadable"

    @pytest.mark.parametrize("selection", [None, [1], []], ids=["all", "page", "empty"])
    def test_pypdfium2_keeps_its_terminal_errors_for_content_stream(self, selection) -> None:
        pytest.importorskip("pypdfium2")
        backend = Pypdfium2TextBackend()

        with pytest.raises(CorruptDocumentError) as encrypted:
            backend.extract_text(_encrypted(), filename="l.pdf", pages=selection)
        assert encrypted.value.reason == "encrypted"
        with pytest.raises(PdfTextExtractionError) as damaged:
            backend.extract_text(b"%PDF-1.7 damaged", filename="b.pdf", pages=selection)
        assert damaged.value.reason == "unreadable"

    @pytest.mark.parametrize("fail", [False, True], ids=["success", "failure"])
    def test_pymupdf_closes_its_document_for_layout_sorted(
        self, fail: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data, _ = _matrix()
        opened: list[object] = []
        real_open = fitz.open

        def recording_open(*args: object, **kwargs: object):
            document = real_open(*args, **kwargs)
            opened.append(document)
            return document

        real_get_text = fitz.Page.get_text
        calls = {"n": 0}

        def maybe_failing(self: object, *args: object, **kwargs: object):
            calls["n"] += 1
            if fail and calls["n"] == 2:
                raise RuntimeError("simulated failure on the second selected page")
            return real_get_text(self, *args, **kwargs)

        monkeypatch.setattr(fitz, "open", recording_open)
        monkeypatch.setattr(fitz.Page, "get_text", maybe_failing)

        def extract():
            return PyMuPDFTextBackend().extract_text(
                data, filename="m.pdf", pages=[2, 1, 3], order=PdfTextOrder.LAYOUT_SORTED
            )

        if fail:
            with pytest.raises(PdfTextExtractionError) as info:
                extract()
            assert info.value.reason == "unreadable" and calls["n"] == 2
        else:
            assert extract().page_count == 3
        assert len(opened) == 1 and opened[0].is_closed
