"""Phase 2.4 geometry feasibility tests.

Experimental, test-only checks of the character/word geometry that pypdfium2
(and, for comparison, PyMuPDF) report.  They exist to document what geometry
can and cannot establish about reading order; they do not exercise or change
any production extraction path, and they intentionally assert only
fixture-specific facts (never a general reading-order result).

Phase 2.7 (``TestPageBoxes`` onward) adds the same kind of evidence for page
boxes, off-page text, page rotation and the interaction with the Phase 2.6
hyphen restoration.  It includes one test-local filter prototype that serves
as an acceptance sketch for a future CropBox phase.

Phase 2.8 (``TestPhase28*``) tests the production filter that followed:
``Pypdfium2TextBackend`` now drops text outside the visible page box, cleans up
the lines it leaves behind and returns LF line endings.  The Phase 2.7 sketch
and its tests are kept as they were.
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import io
import math
from pathlib import Path
import random
import re
from types import SimpleNamespace

import pytest

from deeptutor.utils import pdf_text
from deeptutor.utils.pdf_text import (
    PdfTextExtractionError,
    PyMuPDFTextBackend,
    Pypdfium2TextBackend,
)

pdfium = pytest.importorskip("pypdfium2")
fitz = pytest.importorskip("fitz")
pdfium_raw = pytest.importorskip("pypdfium2.raw")

_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "pdf_text" / "persian_mixed.pdf"

A4_HEIGHT = 842.0
COLUMN_SPLIT_X = 300.0  # known by construction: left column x=72, right column x=320
BBOX_TOLERANCE = 0.5

LEFT_COLUMN = ["LEFT HEADING", "Left paragraph line one.", "Left paragraph line two."]
RIGHT_COLUMN = ["RIGHT HEADING", "Right paragraph line one.", "Right paragraph line two."]

# Logical lines as authored for the Persian fixture (see PDF_BACKEND_PILOT.md).
PERSIAN_LOGICAL_LINES = [
    "سلام دنیا. این یک آزمون متن فارسی است.",
    "شناسه: ABC-123، تاریخ: 2026-10-22، مقدار: 42.",
    "فرمول: E = m c^2 و مجموع i=1 تا n.",
    "پاراگراف دوم برای بررسی ترتیب بلوکها.",
]


def _fold(text: str) -> str:
    """Comparison fold for the fixture's documented text-layer quirks only.

    Removes whitespace/ZWNJ (the fixture drops the ZWNJ in the last line) and
    folds Arabic yeh U+064A to Persian yeh U+06CC (the fixture's text layer
    stores U+064A for two words).  It does not reorder anything.
    """
    return re.sub(r"[\s‌]", "", text).replace("ي", "ی")


def _build(items: list[tuple[tuple[float, float], str, float]], *, rotation: int = 0) -> bytes:
    document = fitz.open()
    page = document.new_page()
    for position, text, size in items:
        page.insert_text(position, text, fontsize=size)
    if rotation:
        page.set_rotation(rotation)
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def _two_column(order: tuple[int, ...] = (0, 1, 2, 3, 4, 5), *, title: bool = False) -> bytes:
    items = [
        ((72, 96), LEFT_COLUMN[0], 11),
        ((72, 120), LEFT_COLUMN[1], 11),
        ((72, 136), LEFT_COLUMN[2], 11),
        ((320, 96), RIGHT_COLUMN[0], 11),
        ((320, 120), RIGHT_COLUMN[1], 11),
        ((320, 136), RIGHT_COLUMN[2], 11),
    ]
    items = [items[index] for index in order]
    if title:
        items.insert(
            0, ((72, 60), "Full width title spanning both columns across the page width", 11)
        )
    return _build(items)


@contextmanager
def _text_geometry(data: bytes):
    """Open document/page/text page and always close them, even on error."""
    document = pdfium.PdfDocument(data)
    page = text_page = None
    try:
        page = document[0]
        text_page = page.get_textpage()
        yield page, text_page
    finally:
        if text_page is not None:
            text_page.close()
        if page is not None:
            page.close()
        document.close()


def _char_rows(text_page) -> list[tuple[str, tuple[float, float, float, float], bool]]:
    return [
        (
            chr(pdfium_raw.FPDFText_GetUnicode(text_page, index)),
            text_page.get_charbox(index),
            bool(pdfium_raw.FPDFText_IsGenerated(text_page, index)),
        )
        for index in range(text_page.count_chars())
    ]


def _baseline_y(text_page, index: int) -> float:
    x, y = ctypes.c_double(), ctypes.c_double()
    assert pdfium_raw.FPDFText_GetCharOrigin(text_page, index, ctypes.byref(x), ctypes.byref(y))
    return y.value


def _visible_boxes(text_page) -> list[tuple[float, float, float, float]]:
    return [box for char, box, generated in _char_rows(text_page) if char.strip() and not generated]


def _stream_order_text(page, text_page) -> list[str]:
    """Text of each text object, in content-stream (paint) order."""
    return [
        obj.extract()
        for obj in page.get_objects(
            filter=[pdfium_raw.FPDF_PAGEOBJ_TEXT], max_depth=2, textpage=text_page
        )
    ]


class TestPdfiumCharacterIndexing:
    def test_char_index_matches_text_index_for_ascii_fixture(self) -> None:
        with _text_geometry(_two_column()) as (_, text_page):
            text = text_page.get_text_range()

            assert text_page.count_chars() == len(text)
            for index in range(text_page.count_chars()):
                assert chr(pdfium_raw.FPDFText_GetUnicode(text_page, index)) == text[index]
                assert pdfium_raw.FPDFText_GetTextIndexFromCharIndex(text_page, index) == index

    def test_char_index_matches_text_index_for_persian_fixture(self) -> None:
        # Verified for this one fixture only; pypdfium2 documents that the
        # mapping can differ when chars are excluded or inserted.
        with _text_geometry(_FIXTURE.read_bytes()) as (_, text_page):
            text = text_page.get_text_range()

            assert text_page.count_chars() == len(text) == 160
            assert all(
                pdfium_raw.FPDFText_GetTextIndexFromCharIndex(text_page, index) == index
                and chr(pdfium_raw.FPDFText_GetUnicode(text_page, index)) == text[index]
                for index in range(text_page.count_chars())
            )

    def test_generated_line_breaks_and_zero_height_space_boxes(self) -> None:
        with _text_geometry(_two_column()) as (_, text_page):
            rows = _char_rows(text_page)

            generated = [char for char, _, is_generated in rows if is_generated]
            assert generated and set(generated) <= {"\r", "\n"}
            for char, box, _ in rows:
                if char == " ":
                    assert box[3] - box[1] < 0.1, (
                        "space boxes are (near) zero-height in this fixture"
                    )
                    assert box[2] > box[0]


class TestPdfiumCoordinates:
    @pytest.mark.parametrize(
        "data_factory", [_two_column, _FIXTURE.read_bytes], ids=["ascii", "persian"]
    )
    def test_char_boxes_are_finite_and_inside_page_bbox(self, data_factory) -> None:
        with _text_geometry(data_factory()) as (page, text_page):
            left, bottom, right, top = page.get_bbox()
            rows = _char_rows(text_page)

            assert rows
            for char, (l, b, r, t), _ in rows:  # noqa: E741 - PDF box: left, bottom, right, top
                assert all(math.isfinite(value) for value in (l, b, r, t)), char
                assert l <= r and b <= t, char
                assert left - BBOX_TOLERANCE <= l and r <= right + BBOX_TOLERANCE, char
                assert bottom - BBOX_TOLERANCE <= b and t <= top + BBOX_TOLERANCE, char

    def test_origin_is_bottom_left_in_pdf_points(self) -> None:
        # fitz inserts text with a top-left origin: baseline y=96 from the top.
        with _text_geometry(_two_column()) as (_, text_page):
            first_box = text_page.get_charbox(0)

            assert text_page.get_text_range().startswith("LEFT HEADING")
            assert first_box[1] == pytest.approx(A4_HEIGHT - 96, abs=1.0)
            assert first_box[0] == pytest.approx(72, abs=1.5)

    def test_known_text_lies_in_expected_page_region(self) -> None:
        with _text_geometry(_two_column()) as (_, text_page):
            text = text_page.get_text_range()
            for phrase, in_left in (("LEFT HEADING", True), ("RIGHT HEADING", False)):
                start = text.index(phrase)
                boxes = [text_page.get_charbox(i) for i in range(start, start + len(phrase))]
                if in_left:
                    assert max(box[2] for box in boxes) < COLUMN_SPLIT_X
                else:
                    assert min(box[0] for box in boxes) > COLUMN_SPLIT_X

    @pytest.mark.parametrize("rotation", [90, 180, 270])
    def test_page_rotation_does_not_change_char_boxes(self, rotation: int) -> None:
        items = [((72, 72), "Rotated page text", 11)]
        with _text_geometry(_build(items)) as (_, upright_text):
            upright = [upright_text.get_charbox(i) for i in range(upright_text.count_chars())]
        with _text_geometry(_build(items, rotation=rotation)) as (page, rotated_text):
            rotated = [rotated_text.get_charbox(i) for i in range(rotated_text.count_chars())]

            assert page.get_rotation() == rotation
            # get_size() reports the rotated (display) size; boxes stay in unrotated user space.
            expected_size = (595.0, 842.0) if rotation == 180 else (842.0, 595.0)
            assert page.get_size() == expected_size
            assert rotated == pytest.approx(upright)

    def test_bounded_extraction_separates_columns(self) -> None:
        with _text_geometry(_two_column()) as (page, text_page):
            left = text_page.get_text_bounded(left=0, right=COLUMN_SPLIT_X)
            right = text_page.get_text_bounded(left=COLUMN_SPLIT_X, right=page.get_bbox()[2])

            assert left.splitlines() == LEFT_COLUMN
            assert right.splitlines() == RIGHT_COLUMN


class TestStreamOrderVersusGeometry:
    SHUFFLED = (3, 5, 0, 2, 4, 1)

    def test_stream_order_is_exposed_by_text_objects(self) -> None:
        with _text_geometry(_two_column(self.SHUFFLED)) as (page, text_page):
            streamed = [text.strip() for text in _stream_order_text(page, text_page)]

        assert streamed == [
            "RIGHT HEADING",
            "Right paragraph line two.",
            "LEFT HEADING",
            "Left paragraph line two.",
            "Right paragraph line one.",
            "Left paragraph line one.",
        ]

    def test_naive_coordinate_order_interleaves_columns(self) -> None:
        with _text_geometry(_two_column(self.SHUFFLED)) as (_, text_page):
            visible = [
                (-round(_baseline_y(text_page, i)), box[0], char)
                for i, (char, box, generated) in enumerate(_char_rows(text_page))
                if char.strip() and not generated
            ]
            ordered = "".join(char for _, _, char in sorted(visible))

        # top-to-bottom, left-to-right reads across both columns on each baseline
        assert ordered == (
            "LEFTHEADINGRIGHTHEADING"
            "Leftparagraphlineone.Rightparagraphlineone."
            "Leftparagraphlinetwo.Rightparagraphlinetwo."
        )

    def test_known_column_boundary_isolates_columns_but_not_line_order(self) -> None:
        with _text_geometry(_two_column(self.SHUFFLED)) as (page, text_page):
            right_edge = page.get_bbox()[2]
            left = text_page.get_text_bounded(left=0, right=COLUMN_SPLIT_X).split("\r\n")
            right = text_page.get_text_bounded(left=COLUMN_SPLIT_X, right=right_edge).split("\r\n")

        assert sorted(line.strip() for line in left) == sorted(LEFT_COLUMN)
        assert sorted(line.strip() for line in right) == sorted(RIGHT_COLUMN)
        # inside each column pdfium keeps stream order, so lines still need geometry
        assert [line.strip() for line in left] != LEFT_COLUMN

    def test_vertical_gap_between_columns_exists_without_spanning_title(self) -> None:
        with _text_geometry(_two_column()) as (_, text_page):
            boxes = _visible_boxes(text_page)
            left_edge_of_right = min(box[0] for box in boxes if box[0] > COLUMN_SPLIT_X)
            right_edge_of_left = max(box[2] for box in boxes if box[2] < COLUMN_SPLIT_X)

        assert left_edge_of_right - right_edge_of_left > 100
        assert not any(box[0] < COLUMN_SPLIT_X < box[2] for box in boxes)

    def test_spanning_title_closes_the_global_column_gap(self) -> None:
        with _text_geometry(_two_column(title=True)) as (_, text_page):
            boxes = _visible_boxes(text_page)

        # the title's characters cover x=300, so a single page-wide vertical
        # gap no longer separates the columns on every line
        title_boxes = [box for box in boxes if box[1] > A4_HEIGHT - 70]
        assert title_boxes
        assert (
            min(box[0] for box in title_boxes) < COLUMN_SPLIT_X < max(box[2] for box in title_boxes)
        )
        assert any(box[2] < COLUMN_SPLIT_X for box in boxes)
        assert any(box[0] > COLUMN_SPLIT_X for box in boxes)

    def test_heading_is_distinguishable_from_paragraph_by_font_size_and_gap(self) -> None:
        items = [
            ((72, 80), "Section heading", 18),
            ((72, 110), "Body paragraph line one.", 10),
            ((72, 123), "Body paragraph line two.", 10),
        ]
        with _text_geometry(_build(items)) as (_, text_page):
            text = text_page.get_text_range()

            assert pdfium_raw.FPDFText_GetFontSize(
                text_page, text.index("Section")
            ) == pytest.approx(18)
            assert pdfium_raw.FPDFText_GetFontSize(text_page, text.index("Body")) == pytest.approx(
                10
            )
            text_page.count_rects()  # pypdfium2 requires this before get_rect()
            rects = [text_page.get_rect(i) for i in range(text_page.count_rects())]
            gap_heading_to_body = rects[0][1] - rects[1][3]
            gap_between_body_lines = rects[1][1] - rects[2][3]

        assert len(rects) == 3
        assert gap_heading_to_body > gap_between_body_lines


class TestPersianFixtureGeometry:
    def test_content_stream_order_is_logical_order(self) -> None:
        with _text_geometry(_FIXTURE.read_bytes()) as (page, text_page):
            streamed = _fold("".join(_stream_order_text(page, text_page)))

        assert streamed == _fold("".join(PERSIAN_LOGICAL_LINES))

    def test_pdfium_text_is_a_permutation_of_stream_characters(self) -> None:
        with _text_geometry(_FIXTURE.read_bytes()) as (page, text_page):
            streamed = _fold("".join(_stream_order_text(page, text_page)))
            extracted = _fold(text_page.get_text_range())

        assert sorted(extracted) == sorted(streamed)

    def test_lines_group_by_baseline_and_run_top_to_bottom(self) -> None:
        with _text_geometry(_FIXTURE.read_bytes()) as (_, text_page):
            text = text_page.get_text_range()
            tops = [
                text_page.get_charbox(text.index(word))[3]
                for word in ("سلام", "شناسه", "فرمول", "پاراگراف")
            ]

        assert tops == sorted(tops, reverse=True)
        assert len({round(top) for top in tops}) == 4

    def test_rtl_and_ltr_runs_are_distinguishable_by_char_positions(self) -> None:
        with _text_geometry(_FIXTURE.read_bytes()) as (_, text_page):
            text = text_page.get_text_range()
            abc = text.index("ABC")
            latin_lefts = [text_page.get_charbox(i)[0] for i in range(abc, abc + 3)]
            persian = text.index("فارسی")
            persian_lefts = [text_page.get_charbox(i)[0] for i in range(persian, persian + 5)]

        assert latin_lefts == sorted(latin_lefts) and len(set(latin_lefts)) == 3
        assert persian_lefts == sorted(persian_lefts, reverse=True)

    def test_visual_date_order_differs_from_logical_date_order(self) -> None:
        # The fixture's generator laid the hyphenated date out as separate
        # groups, so left-to-right geometry reads 22-10-2026 while the stream
        # (logical) text is 2026-10-22.  Geometry alone cannot recover the
        # logical date here.
        with _text_geometry(_FIXTURE.read_bytes()) as (page, text_page):
            digits = [
                (box[0], char)
                for char, box, generated in _char_rows(text_page)
                if not generated
                and 175 < box[0] < 242
                and 775 < box[1] < 783
                and char in "0123456789-"
            ]
            visual = "".join(char for _, char in sorted(digits))
            streamed = "".join(text.strip() for text in _stream_order_text(page, text_page))

        assert visual == "22-10-2026"
        assert "2026-10-22" in streamed.replace(" ", "")


class TestPyMuPDFGeometry:
    def test_word_boxes_use_top_left_origin(self) -> None:
        document = fitz.open(stream=_two_column(), filetype="pdf")
        try:
            words = document[0].get_text("words")
        finally:
            document.close()

        first = next(word for word in words if word[4] == "LEFT")
        assert first[0] == pytest.approx(72, abs=1.5)
        assert 80 < first[1] < 96 < first[3] < 110  # y grows downward; baseline y=96

    def test_default_order_follows_stream_and_sort_true_merges_columns_into_rows(self) -> None:
        data = _two_column(TestStreamOrderVersusGeometry.SHUFFLED)
        document = fitz.open(stream=data, filetype="pdf")
        try:
            default_lines = [ln for ln in document[0].get_text().splitlines() if ln.strip()]
            sorted_lines = [ln for ln in document[0].get_text(sort=True).splitlines() if ln.strip()]
        finally:
            document.close()

        assert default_lines[:3] == ["RIGHT HEADING", "Right paragraph line two.", "LEFT HEADING"]
        assert any("LEFT HEADING" in ln and "RIGHT HEADING" in ln for ln in sorted_lines)


class TestGeometryResourceCleanup:
    def test_handles_are_closed_after_geometry_error(self) -> None:
        captured = {}
        with pytest.raises(pdfium.PdfiumError):
            with _text_geometry(_two_column()) as (page, text_page):
                captured["page"], captured["text_page"] = page, text_page
                text_page.get_charbox(text_page.count_chars() + 5)

        assert captured["text_page"].raw is None
        assert captured["page"].raw is None

    def test_closing_document_closes_children(self) -> None:
        document = pdfium.PdfDocument(_two_column())
        page = document[0]
        text_page = page.get_textpage()

        document.close()

        assert page.raw is None and text_page.raw is None


# ---------------------------------------------------------------------------
# Phase 2.7: page boxes, off-page text, rotation, hyphen interaction
# ---------------------------------------------------------------------------

BASE_LINES = [(100, 700, "ALPHA"), (100, 600, "BRAVO"), (100, 500, "CHARLIE")]
OFF_MEDIABOX_LINES = [
    (100, 700, "ALPHA"),
    (700, 700, "RIGHTOFF"),
    (100, -60, "BELOWOFF"),
    (-100, 650, "LEFTOFF"),
    (100, 900, "ABOVEOFF"),
]
OFFSET_CROP_LINES = [
    (250, 650, "INCROP1"),
    (250, 500, "INCROP2"),
    (100, 650, "LEFTOUT"),
    (250, 200, "BELOWOUT"),
    (520, 650, "RIGHTOUT"),
]
OFFSET_MEDIA_LINES = [
    (172, 800, "MBIN1"),
    (172, 780, "MBIN2"),
    (50, 800, "MBLEFT"),
    (172, 50, "MBBELOW"),
]
OFFSET_MEDIABOX = (100, 100, 500, 900)
CROP_LINES = [
    (100, 700, "CROPIN1"),
    (100, 600, "CROPIN2"),
    (100, 400, "CROPOUT"),
    (450, 700, "CROPRIGHT"),
]
THREE_LINES = [(172, 800, "LINE ONE"), (172, 780, "LINE TWO"), (172, 760, "LINE THREE")]
HYPHEN_LINES = [(72, 700, "inter-"), (72, 680, "national")]


def _page_box_pdf(
    lines: list[tuple[float, float, str]],
    *,
    mediabox: tuple[float, ...] = (0, 0, 595, 842),
    cropbox: tuple[float, ...] | None = None,
    rotate: int = 0,
    inherit_cropbox: bool = False,
    font_size: float = 14,
) -> bytes:
    """Single-page PDF with exact page boxes and Helvetica 14pt text.

    ``lines`` are ``(x, y, text)`` in PDF user space (origin bottom-left,
    unrotated).  ``inherit_cropbox`` puts the CropBox on the /Pages node
    instead of the page.  Hand-built so every box is exact by construction.
    """
    stream = (
        f"BT /F1 {font_size} Tf\n"
        + "".join(f"1 0 0 1 {x} {y} Tm ({text}) Tj\n" for x, y, text in lines)
        + "ET\n"
    )
    content = stream.encode("ascii")
    crop = "/CropBox [%s %s %s %s]" % cropbox if cropbox else ""
    page_extra = ("" if inherit_cropbox else crop) + (f" /Rotate {rotate}" if rotate else "")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [3 0 R] /Count 1 {crop if inherit_cropbox else ''} >>".encode(
            "ascii"
        ),
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [{' '.join(str(v) for v in mediabox)}] {page_extra} "
            "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ).encode("ascii"),
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


def _rotated_text_pdf(text_rotation: int, page_rotation: int) -> bytes:
    """Three lines drawn in direction ``text_rotation`` on a page with /Rotate ``page_rotation``."""
    document = fitz.open()
    page = document.new_page()
    for index, label in enumerate(["FIRST LINE", "SECOND LINE", "THIRD LINE"]):
        origin = {
            0: (100, 100 + 40 * index),
            90: (100 + 40 * index, 700),
            180: (400, 700 - 40 * index),
            270: (400 - 40 * index, 100),
        }[text_rotation]
        page.insert_text(origin, label, fontsize=14, rotate=text_rotation)
    if page_rotation:
        page.set_rotation(page_rotation)
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def _displayed_direction(data: bytes) -> tuple[int, int]:
    """Direction of the text lines as displayed (PyMuPDF y-down coordinates)."""
    document = fitz.open(stream=data, filetype="pdf")
    try:
        page = document[0]
        matrix = page.rotation_matrix
        directions = {
            (round(matrix.a * dx + matrix.c * dy), round(matrix.b * dx + matrix.d * dy))
            for block in page.get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for dx, dy in [line["dir"]]
        }
    finally:
        document.close()
    assert len(directions) == 1
    return directions.pop()


def _pdfium_texts(data: bytes) -> tuple[str, str]:
    """``(get_text_range(), get_text_bounded())`` for page 0."""
    with _text_geometry(data) as (_, text_page):
        return text_page.get_text_range(), text_page.get_text_bounded()


def _pymupdf_text(data: bytes, **kwargs) -> str:
    document = fitz.open(stream=data, filetype="pdf")
    try:
        return document[0].get_text(**kwargs)
    finally:
        document.close()


def _pymupdf_lines(data: bytes) -> list[str]:
    return _pymupdf_text(data).rstrip("\n").split("\n")


def _without_final_newline(text: str) -> str:
    """Strip the one final newline an adapter page with text must end in (Phase 2.9)."""
    assert text == "" or text.endswith("\n"), ascii(text)
    return text[:-1]


def _backend_text(data: bytes) -> str:
    """Page-0 adapter text without its final newline, which every call asserts."""
    text = Pypdfium2TextBackend().extract_text(data, filename="geometry.pdf").pages[0].text
    return _without_final_newline(text) if text else text


# (id, lines, page kwargs, get_text_range, get_text_bounded, PyMuPDF default text)
VISIBILITY_CASES = [
    (
        "baseline",
        BASE_LINES,
        {},
        "ALPHA\r\nBRAVO\r\nCHARLIE",
        "ALPHA\r\nBRAVO\r\nCHARLIE",
        "ALPHA\nBRAVO\nCHARLIE\n",
    ),
    (
        "all-inside-cropbox",
        BASE_LINES,
        {"cropbox": (50, 450, 400, 750)},
        "ALPHA\r\nBRAVO\r\nCHARLIE",
        "ALPHA\r\nBRAVO\r\nCHARLIE",
        "ALPHA\nBRAVO\nCHARLIE\n",
    ),
    (
        "outside-cropbox-inside-mediabox",
        BASE_LINES,
        {"cropbox": (50, 550, 400, 750)},
        "ALPHA\r\nBRAVO\r\nCHARLIE",
        "ALPHA\r\nBRAVO",
        "ALPHA\nBRAVO\n",
    ),
    (
        "outside-mediabox",
        OFF_MEDIABOX_LINES,
        {},
        "ALPHA RIGHTOFF\r\nBELOWOFF\r\nLEFTOFF\r\nABOVEOFF",
        "ALPHA ",
        "ALPHA\n",
    ),
    (
        "offset-cropbox",
        OFFSET_CROP_LINES,
        {"cropbox": (200, 300, 500, 700)},
        "INCROP1\r\nINCROP2\r\nLEFTOUT\r\nBELOWOUT\r\nRIGHTOUT",
        "INCROP1\r\nINCROP2",
        "INCROP1\nINCROP2\n",
    ),
    (
        # MBLEFT starts left of the page edge; only its last glyph overlaps it.
        "offset-mediabox",
        OFFSET_MEDIA_LINES,
        {"mediabox": OFFSET_MEDIABOX},
        "MBIN1\r\nMBIN2\r\nMBLEFT\r\nMBBELOW",
        "MBIN1\r\nMBIN2\r\nT",
        "MBIN1\nMBIN2\nT\n",
    ),
    (
        "offset-mediabox-and-cropbox",
        OFFSET_MEDIA_LINES,
        {"mediabox": OFFSET_MEDIABOX, "cropbox": (150, 150, 450, 850)},
        "MBIN1\r\nMBIN2\r\nMBLEFT\r\nMBBELOW",
        "MBIN1\r\nMBIN2",
        "MBIN1\nMBIN2\n",
    ),
]
VISIBILITY_IDS = [case[0] for case in VISIBILITY_CASES]


class TestPageBoxes:
    @pytest.mark.parametrize("rotate", [0, 90, 180, 270])
    def test_boxes_are_reported_in_unrotated_user_space_and_size_follows_rotation(
        self, rotate: int
    ) -> None:
        pdf = _page_box_pdf(BASE_LINES, cropbox=(50, 500, 400, 750), rotate=rotate)
        expected_size = (350.0, 250.0) if rotate in (0, 180) else (250.0, 350.0)
        with _text_geometry(pdf) as (page, _):
            assert page.get_mediabox() == (0, 0, 595, 842)
            assert page.get_cropbox() == (50, 500, 400, 750)
            assert page.get_bbox() == (50, 500, 400, 750)
            assert page.get_size() == expected_size
            assert page.get_rotation() == rotate

        document = fitz.open(stream=pdf, filetype="pdf")
        try:
            fitz_page = document[0]
            assert fitz_page.rotation == rotate
            assert fitz_page.mediabox == fitz.Rect(0, 0, 595, 842)
            assert fitz_page.cropbox == fitz.Rect(50, 842 - 750, 400, 842 - 500)
            assert (fitz_page.rect.width, fitz_page.rect.height) == expected_size
        finally:
            document.close()

    @pytest.mark.parametrize(
        ("mediabox", "cropbox", "pdfium_bbox"),
        [
            ((0, 0, 595, 842), (200, 300, 500, 700), (200, 300, 500, 700)),
            (OFFSET_MEDIABOX, (150, 150, 450, 850), (150, 150, 450, 850)),
            (OFFSET_MEDIABOX, None, OFFSET_MEDIABOX),
        ],
        ids=["offset-cropbox", "offset-mediabox-and-cropbox", "offset-mediabox-only"],
    )
    def test_pymupdf_cropbox_is_y_flipped_against_the_mediabox_top(
        self, mediabox, cropbox, pdfium_bbox
    ) -> None:
        pdf = _page_box_pdf(BASE_LINES, mediabox=mediabox, cropbox=cropbox)
        with _text_geometry(pdf) as (page, _):
            assert page.get_mediabox() == mediabox
            assert page.get_bbox() == pdfium_bbox

        left, bottom, right, top = pdfium_bbox
        document = fitz.open(stream=pdf, filetype="pdf")
        try:
            assert document[0].cropbox == fitz.Rect(
                left, mediabox[3] - top, right, mediabox[3] - bottom
            )
            assert document[0].rect == fitz.Rect(0, 0, right - left, top - bottom)
        finally:
            document.close()

    def test_char_boxes_use_absolute_user_space_even_with_an_offset_mediabox(self) -> None:
        pdf = _page_box_pdf(OFFSET_MEDIA_LINES, mediabox=OFFSET_MEDIABOX)
        with _text_geometry(pdf) as (page, text_page):
            first = text_page.get_charbox(text_page.get_text_range().index("MBIN1"))

            assert page.get_bbox() == OFFSET_MEDIABOX
            assert first[0] == pytest.approx(173, abs=1.5)
            assert first[1] == pytest.approx(800, abs=1.0)

    def test_cropbox_larger_than_mediabox_is_clamped_by_get_bbox_but_not_by_get_cropbox(
        self,
    ) -> None:
        pdf = _page_box_pdf(
            [(100, 700, "ALPHA"), (700, 700, "RIGHTOFF")], cropbox=(-50, -50, 800, 900)
        )
        with _text_geometry(pdf) as (page, text_page):
            assert page.get_cropbox() == (-50, -50, 800, 900)
            assert page.get_bbox() == (0, 0, 595, 842)
            assert page.get_size() == (595, 842)
            assert text_page.get_text_range() == "ALPHA RIGHTOFF"
            assert text_page.get_text_bounded() == "ALPHA "
        assert _pymupdf_text(pdf) == "ALPHA\n"

    def test_inherited_cropbox_is_missed_by_get_cropbox_but_honoured_by_get_bbox_and_pymupdf(
        self,
    ) -> None:
        # pypdfium2 documents that get_*box() do not inherit from the page tree.
        pdf = _page_box_pdf(
            [(100, 700, "ALPHA"), (100, 400, "CROPOUT")],
            cropbox=(50, 500, 400, 750),
            inherit_cropbox=True,
        )
        with _text_geometry(pdf) as (page, text_page):
            assert page.get_cropbox() == (0, 0, 595, 842)  # fell back to the MediaBox
            assert page.get_bbox() == (50, 500, 400, 750)
            assert text_page.get_text_range() == "ALPHA\r\nCROPOUT"
            assert text_page.get_text_bounded() == "ALPHA"
        assert _pymupdf_text(pdf) == "ALPHA\n"

    @pytest.mark.parametrize("rotate", [0, 90, 180, 270])
    def test_default_bounded_bounds_equal_page_bbox_in_every_tested_rotation(
        self, rotate: int
    ) -> None:
        pdf = _page_box_pdf(CROP_LINES, cropbox=(50, 500, 400, 750), rotate=rotate)
        with _text_geometry(pdf) as (page, text_page):
            explicit = text_page.get_text_bounded(*page.get_bbox())

            assert explicit == text_page.get_text_bounded()
            assert "CROPOUT" not in explicit and "CROPRIGHT" not in explicit
            assert "CROPIN1" in explicit and "CROPIN2" in explicit


class TestVisibleTextByEngine:
    @pytest.mark.parametrize(
        ("lines", "kwargs", "range_text", "bounded_text", "pymupdf_text"),
        [case[1:] for case in VISIBILITY_CASES],
        ids=VISIBILITY_IDS,
    )
    def test_range_bounded_and_pymupdf_text(
        self, lines, kwargs, range_text, bounded_text, pymupdf_text
    ) -> None:
        pdf = _page_box_pdf(lines, **kwargs)

        assert _pdfium_texts(pdf) == (range_text, bounded_text)
        assert _pymupdf_text(pdf) == pymupdf_text

    @pytest.mark.parametrize(
        ("x", "y", "kept"),
        [
            (86, 500, False),  # glyph box right edge 99.1 vs left page edge 100
            (87, 500, True),  # right edge 100.1: overlaps by ~0.1pt
            (499, 500, True),  # glyph box left edge 499.2 vs right page edge 500
            (500, 500, False),  # left edge 500.2
            (200, 88, False),  # glyph box top 98 vs bottom page edge 100
            (200, 92, True),  # glyph box top 102
        ],
    )
    def test_a_glyph_straddling_the_page_edge_is_kept_when_its_box_overlaps_it(
        self, x, y, kept
    ) -> None:
        pdf = _page_box_pdf([(x, y, "W"), (200, 500, "Z")], mediabox=OFFSET_MEDIABOX)
        range_text, bounded_text = _pdfium_texts(pdf)

        assert "W" in range_text
        assert ("W" in bounded_text) is kept
        assert ("W" in _pymupdf_text(pdf)) is kept
        assert "Z" in bounded_text and "Z" in _pymupdf_text(pdf)

    def test_pymupdf_mediabox_clip_flag_is_not_a_control_for_these_fixtures(self) -> None:
        pdf = _page_box_pdf(OFF_MEDIABOX_LINES)
        flags = (
            fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_MEDIABOX_CLIP
        )

        assert _pymupdf_text(pdf) == _pymupdf_text(pdf, flags=flags) == "ALPHA\n"
        assert _pymupdf_text(pdf, flags=flags & ~fitz.TEXT_MEDIABOX_CLIP) == "ALPHA\n"


class TestRotationOrder:
    @pytest.mark.parametrize(
        ("rotate", "pdfium_text"),
        [
            (0, "LINE ONE\r\nLINE TWO\r\nLINE THREE"),
            (90, "LINE THREE\r\nLINE TWO\r\nLINE ONE"),
            (180, "LINE ONE\r\nLINE TWO\r\nLINE THREE"),
            (270, "LINE ONE\r\nLINE TWO\r\nLINE THREE"),
        ],
    )
    def test_rotation_changes_pdfium_text_order_but_not_boxes_or_stream_order(
        self, rotate, pdfium_text
    ) -> None:
        upright = _page_box_pdf(THREE_LINES)
        pdf = _page_box_pdf(THREE_LINES, rotate=rotate)
        with _text_geometry(upright) as (_, upright_text):
            upright_boxes = {
                label: upright_text.get_charbox(upright_text.get_text_range().index(label))
                for label in ("LINE ONE", "LINE TWO", "LINE THREE")
            }
        with _text_geometry(pdf) as (page, text_page):
            text = text_page.get_text_range()
            boxes = {label: text_page.get_charbox(text.index(label)) for label in upright_boxes}

            assert text == text_page.get_text_bounded() == pdfium_text
            for label, box in boxes.items():  # geometry is rotation independent
                assert box == pytest.approx(upright_boxes[label])
            assert [item.strip() for item in _stream_order_text(page, text_page)] == [
                "LINE ONE",
                "LINE TWO",
                "LINE THREE",
            ]
        assert _pymupdf_text(pdf) == "LINE ONE\nLINE TWO\nLINE THREE\n"

    @pytest.mark.parametrize("rotate", [0, 90, 180, 270])
    def test_separated_lines_follow_the_same_per_rotation_order(self, rotate: int) -> None:
        pdf = _page_box_pdf([(100, 700, "TOP LINE"), (100, 300, "BOTTOM LINE")], rotate=rotate)
        expected = "BOTTOM LINE\r\nTOP LINE" if rotate == 90 else "TOP LINE\r\nBOTTOM LINE"

        assert _pdfium_texts(pdf) == (expected, expected)
        assert _pymupdf_text(pdf) == "TOP LINE\nBOTTOM LINE\n"
        sorted_text = _pymupdf_text(pdf, sort=True)
        assert sorted_text.index("TOP LINE") < sorted_text.index("BOTTOM LINE")

    @pytest.mark.parametrize("page_rotation", [0, 90, 180, 270])
    @pytest.mark.parametrize("text_rotation", [0, 90, 180, 270])
    def test_pdfium_reverses_lines_exactly_when_the_displayed_text_flows_downward(
        self, text_rotation: int, page_rotation: int
    ) -> None:
        pdf = _rotated_text_pdf(text_rotation, page_rotation)
        reversed_pairs = {(0, 90), (90, 180), (180, 270), (270, 0)}
        expected = (
            "THIRD LINE\r\nSECOND LINE\r\nFIRST LINE"
            if (text_rotation, page_rotation) in reversed_pairs
            else "FIRST LINE\r\nSECOND LINE\r\nTHIRD LINE"
        )

        head, _, tail = expected.rpartition("\r\n")
        # For text drawn vertically in user space, get_text_bounded() loses the
        # last line break and glues the final two lines together.
        bounded = head + tail if text_rotation in (90, 270) else expected

        assert _pdfium_texts(pdf) == (expected, bounded)
        assert _pymupdf_text(pdf) == "FIRST LINE\nSECOND LINE\nTHIRD LINE\n"
        # (0, 1) is "left to right turned 90 degrees clockwise" in y-down display coordinates.
        assert (_displayed_direction(pdf) == (0, 1)) is (
            (text_rotation, page_rotation) in reversed_pairs
        )
        if text_rotation == page_rotation:
            assert _displayed_direction(pdf) == (1, 0)  # upright on screen: always in stream order

    @pytest.mark.parametrize(
        ("rotate", "range_text", "bounded_text"),
        [
            (0, "CROPIN1\r\nCROPIN2\r\nCROPOUT\r\nCROPRIGHT", "CROPIN1\r\nCROPIN2"),
            (90, "CROPOUT\r\nCROPIN2\r\nCROPIN1 CROPRIGHT", "CROPIN2\r\nCROPIN1 "),
            (180, "CROPIN1\r\nCROPIN2\r\nCROPOUT\r\nCROPRIGHT", "CROPIN1\r\nCROPIN2"),
            (270, "CROPIN1\r\nCROPIN2\r\nCROPOUT\r\nCROPRIGHT", "CROPIN1\r\nCROPIN2"),
        ],
    )
    def test_cropbox_combined_with_rotation(self, rotate, range_text, bounded_text) -> None:
        pdf = _page_box_pdf(CROP_LINES, cropbox=(50, 500, 400, 750), rotate=rotate)

        assert _pdfium_texts(pdf) == (range_text, bounded_text)
        assert _pymupdf_text(pdf) == "CROPIN1\nCROPIN2\n"


def _visible_lines_by_char_intersection(data: bytes) -> list[str]:
    """Test-local feasibility sketch of a future CropBox/off-page filter.

    Not production code.  Walks ``get_text_range()`` once; each character is
    kept when its char box overlaps ``page.get_bbox()`` (media box intersected
    with the crop box, in the same unrotated user space as the char boxes).
    PDFium's generated CR/LF pairs delimit lines; a line that lost characters
    is right-trimmed and dropped if nothing visible is left.  Flagged
    line-end hyphen markers are handled as in the Phase 2.6 adapter.
    """
    lines: list[list[tuple[str, bool]]] = [[]]
    with _text_geometry(data) as (page, text_page):
        left, bottom, right, top = page.get_bbox()
        unit = 0
        for char in text_page.get_text_range():
            index = pdfium_raw.FPDFText_GetCharIndexFromTextIndex(text_page, unit)
            unit += 2 if ord(char) > 0xFFFF else 1
            if index < 0:
                lines[-1].append((char, True))
                continue
            generated = pdfium_raw.FPDFText_IsGenerated(text_page, index) == 1
            if generated and char == "\r":
                continue
            if generated and char == "\n":
                lines.append([])
                continue
            l, b, r, t = text_page.get_charbox(index)  # noqa: E741 - PDF box edges
            visible = r > left and l < right and t > bottom and b < top
            is_hyphen_marker = (
                char == "￾"
                and pdfium_raw.FPDFText_IsHyphen(text_page, index) == 1
                and pdfium_raw.FPDFText_GetUnicode(text_page, index) == 2
            )
            lines[-1].append(("-" if is_hyphen_marker else char, visible))
            if is_hyphen_marker:
                lines.append([])

    result = []
    for line in lines:
        text = "".join(char for char, visible in line if visible)
        if any(not visible for _, visible in line):
            text = text.rstrip()
            if not text:
                continue
        result.append(text)
    return result


class TestFilterPrototypeFeasibility:
    @pytest.mark.parametrize(
        ("lines", "kwargs"),
        [case[1:3] for case in VISIBILITY_CASES]
        + [
            (CROP_LINES, {"cropbox": (50, 500, 400, 750)}),
            (CROP_LINES, {"cropbox": (50, 500, 400, 750), "rotate": 180}),
            (CROP_LINES, {"cropbox": (50, 500, 400, 750), "rotate": 270}),
            (HYPHEN_LINES, {"cropbox": (50, 660, 400, 720)}),
            (HYPHEN_LINES, {"cropbox": (50, 695, 400, 720)}),
            (HYPHEN_LINES, {"cropbox": (50, 660, 400, 690)}),
        ],
        ids=VISIBILITY_IDS
        + [
            "crop-rot0",
            "crop-rot180",
            "crop-rot270",
            "hyphen-both-kept",
            "hyphen-next-line-cropped",
            "hyphen-line-cropped",
        ],
    )
    def test_char_intersection_reproduces_pymupdf_lines(self, lines, kwargs) -> None:
        pdf = _page_box_pdf(lines, **kwargs)

        assert _visible_lines_by_char_intersection(pdf) == _pymupdf_lines(pdf)

    def test_char_intersection_cannot_fix_the_rotate_90_line_order(self) -> None:
        pdf = _page_box_pdf(CROP_LINES, cropbox=(50, 500, 400, 750), rotate=90)

        assert _visible_lines_by_char_intersection(pdf) == ["CROPIN2", "CROPIN1"]
        assert _pymupdf_lines(pdf) == ["CROPIN1", "CROPIN2"]

    def test_naive_range_text_keeps_stray_spaces_and_line_breaks_when_chars_are_dropped(
        self,
    ) -> None:
        pdf = _page_box_pdf(OFF_MEDIABOX_LINES)
        range_text, bounded_text = _pdfium_texts(pdf)
        for hidden in ("RIGHTOFF", "BELOWOFF", "LEFTOFF", "ABOVEOFF"):
            range_text = range_text.replace(hidden, "")

        # Dropping characters alone leaves a trailing space and empty lines
        # (PyMuPDF: "ALPHA\n"), so a filter needs the line-aware cleanup done
        # by the sketch above.
        assert range_text == "ALPHA \r\n\r\n\r\n"
        assert bounded_text == "ALPHA "


class TestPhase26HyphenInteraction:
    def test_hyphen_correction_is_still_active_and_matches_pymupdf_line_structure(self) -> None:
        pdf = _page_box_pdf(HYPHEN_LINES)

        assert _pdfium_texts(pdf) == ("inter￾national", "inter\x02national")
        assert _backend_text(pdf) == "inter-\nnational"
        assert _pymupdf_text(pdf) == "inter-\nnational\n"

    def test_flag_is_set_for_a_later_object_on_the_same_baseline(self) -> None:
        pdf = _page_box_pdf([(72, 700, "inter-"), (200, 700, "x"), (72, 680, "national")])
        with _text_geometry(pdf) as (_, text_page):
            assert pdfium_raw.FPDFText_IsHyphen(text_page, 5) == 1
            assert pdfium_raw.FPDFText_GetUnicode(text_page, 5) == 2
            assert text_page.get_text_range() == "inter￾x\r\nnational"
            assert text_page.get_text_bounded() == "inter\x02x\r\nnational"

        # The restored break separates "inter-" from "x"; PyMuPDF also puts
        # the separate text object on its own line, so the line structure agrees.
        assert _backend_text(pdf) == "inter-\nx\nnational"
        assert _pymupdf_text(pdf) == "inter-\nx\nnational\n"

    def test_an_adjacent_same_baseline_object_is_not_flagged_and_gets_no_break(self) -> None:
        with _text_geometry(_page_box_pdf([(72, 700, "well-")])) as (_, text_page):
            hyphen_right_edge = text_page.get_charbox(4)[2]
        pdf = _page_box_pdf([(72, 700, "well-"), (hyphen_right_edge, 700, "known")])

        assert _pdfium_texts(pdf) == ("well-known", "well-known")
        assert _backend_text(pdf) == "well-known"
        assert _pymupdf_text(pdf) == "well-known\n"

    @pytest.mark.parametrize("rotate", [180, 270])
    def test_flag_and_restoration_survive_rotations_that_keep_line_order(self, rotate: int) -> None:
        pdf = _page_box_pdf(HYPHEN_LINES, rotate=rotate)

        assert _pdfium_texts(pdf) == ("inter￾national", "inter\x02national")
        assert _backend_text(pdf) == "inter-\nnational"

    def test_rotate_90_reverses_the_lines_and_pdfium_sets_no_hyphen_flag(self) -> None:
        pdf = _page_box_pdf(HYPHEN_LINES, rotate=90)
        with _text_geometry(pdf) as (_, text_page):
            assert not any(
                pdfium_raw.FPDFText_IsHyphen(text_page, i) for i in range(text_page.count_chars())
            )

        assert _pdfium_texts(pdf) == ("national\r\ninter-", "national\r\ninter-")
        assert _backend_text(pdf) == "national\ninter-"
        assert _pymupdf_text(pdf) == "inter-\nnational\n"

    def test_cropbox_does_not_change_the_flag_but_the_adapter_no_longer_returns_cropped_out_text(
        self,
    ) -> None:
        pdf = _page_box_pdf(HYPHEN_LINES, cropbox=(50, 660, 400, 690))
        with _text_geometry(pdf) as (_, text_page):
            assert (
                pdfium_raw.FPDFText_IsHyphen(text_page, 5) == 1
            )  # the CropBox leaves the flag alone

        assert _pdfium_texts(pdf) == ("inter￾national", "national")
        # Phase 2.7 returned "inter-\nnational" here; since Phase 2.8 the
        # cropped-out "inter-" is filtered before the hyphen is restored.
        assert _backend_text(pdf) == "national"
        assert _pymupdf_text(pdf) == "national\n"


class TestPhase27ResourceCleanup:
    def test_handles_are_closed_when_bounded_extraction_fails_on_a_cropped_rotated_page(
        self,
    ) -> None:
        captured = {}
        pdf = _page_box_pdf(CROP_LINES, cropbox=(50, 500, 400, 750), rotate=90)
        with pytest.raises(ctypes.ArgumentError):
            with _text_geometry(pdf) as (page, text_page):
                captured["page"], captured["text_page"] = page, text_page
                text_page.get_text_bounded(left="not a number")

        assert captured["text_page"].raw is None
        assert captured["page"].raw is None


# ---------------------------------------------------------------------------
# Phase 2.8: visible-page filtering and line cleanup in Pypdfium2TextBackend
# ---------------------------------------------------------------------------
# Expected strings carry no trailing newline: the adapter never added one
# (PyMuPDF ends every line with "\n", hence the ``+ "\n"`` comparisons).

LEFT_AND_RIGHT_OFF = [(-100, 700, "LEFTOFF"), (100, 700, "ALPHA"), (700, 700, "RIGHTOFF")]
CROPBOX_CROP_LINES = (50, 500, 400, 750)

# (id, lines, page kwargs, adapter text); PyMuPDF's text is this plus "\n" in every case.
PHASE28_CASES = [
    ("baseline", BASE_LINES, {}, "ALPHA\nBRAVO\nCHARLIE"),
    ("all-inside-cropbox", BASE_LINES, {"cropbox": (50, 450, 400, 750)}, "ALPHA\nBRAVO\nCHARLIE"),
    (
        "outside-cropbox-inside-mediabox",
        BASE_LINES,
        {"cropbox": (50, 550, 400, 750)},
        "ALPHA\nBRAVO",
    ),
    (
        "inherited-cropbox",
        BASE_LINES,
        {"cropbox": (50, 550, 400, 750), "inherit_cropbox": True},
        "ALPHA\nBRAVO",
    ),
    ("outside-mediabox", OFF_MEDIABOX_LINES, {}, "ALPHA"),
    ("oversized-cropbox", OFF_MEDIABOX_LINES, {"cropbox": (-50, -50, 800, 900)}, "ALPHA"),
    ("offset-cropbox", OFFSET_CROP_LINES, {"cropbox": (200, 300, 500, 700)}, "INCROP1\nINCROP2"),
    ("offset-mediabox", OFFSET_MEDIA_LINES, {"mediabox": OFFSET_MEDIABOX}, "MBIN1\nMBIN2\nT"),
    (
        "offset-mediabox-and-cropbox",
        OFFSET_MEDIA_LINES,
        {"mediabox": OFFSET_MEDIABOX, "cropbox": (150, 150, 450, 850)},
        "MBIN1\nMBIN2",
    ),
    ("hidden-text-on-both-sides-of-a-line", LEFT_AND_RIGHT_OFF, {}, "ALPHA"),
    ("cropbox-rotate-0", CROP_LINES, {"cropbox": CROPBOX_CROP_LINES}, "CROPIN1\nCROPIN2"),
    (
        "cropbox-rotate-180",
        CROP_LINES,
        {"cropbox": CROPBOX_CROP_LINES, "rotate": 180},
        "CROPIN1\nCROPIN2",
    ),
    (
        "cropbox-rotate-270",
        CROP_LINES,
        {"cropbox": CROPBOX_CROP_LINES, "rotate": 270},
        "CROPIN1\nCROPIN2",
    ),
    ("left-edge-cuts-through-a-word", [(-60, 700, "AAA BBB CCC DDD")], {}, "CCC DDD"),
    ("nothing-hidden-keeps-spaces", [(100, 700, "AB CD")], {}, "AB CD"),
    ("hyphen-visible", HYPHEN_LINES, {"cropbox": (50, 660, 400, 720)}, "inter-\nnational"),
    ("hyphen-next-line-cropped", HYPHEN_LINES, {"cropbox": (50, 695, 400, 720)}, "inter-"),
    ("hyphen-line-cropped", HYPHEN_LINES, {"cropbox": (50, 660, 400, 690)}, "national"),
    (
        "same-baseline-object-cropped-after-a-flagged-hyphen",
        [(72, 700, "inter-"), (200, 700, "x"), (72, 680, "national")],
        {"cropbox": (50, 600, 150, 720)},
        "inter-\nnational",
    ),
    ("hyphen-on-the-last-line", [(72, 700, "inter-")], {}, "inter-"),
    (
        "hyphen-last-line-other-text-cropped",
        [(72, 700, "inter-"), (72, 300, "below")],
        {"cropbox": (0, 500, 595, 842)},
        "inter-",
    ),
]
PHASE28_IDS = [case[0] for case in PHASE28_CASES]


def _pdf_with_pages(pages: list[list[tuple[float, float, str]]]) -> bytes:
    """One PDF page per entry (``(x, y, text)`` in PDF space), each CropBox-ed to y >= 500."""
    document = fitz.open()
    for lines in pages:
        page = document.new_page(width=595, height=842)
        for x, y, text in lines:
            page.insert_text((x, 842 - y), text, fontsize=14)
        page.set_cropbox(fitz.Rect(0, 0, 595, 842 - 500))
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


class TestPhase28VisibleFiltering:
    @pytest.mark.parametrize(
        ("lines", "kwargs", "expected"), [case[1:] for case in PHASE28_CASES], ids=PHASE28_IDS
    )
    def test_adapter_returns_only_the_visible_text_in_pymupdfs_line_structure(
        self, lines, kwargs, expected
    ) -> None:
        pdf = _page_box_pdf(lines, **kwargs)
        text = _backend_text(pdf)

        assert text == expected
        assert "\r" not in text
        assert text + "\n" == _pymupdf_text(pdf)

    def test_the_hidden_words_are_present_in_the_raw_range_text_the_filter_works_on(self) -> None:
        pdf = _page_box_pdf(OFF_MEDIABOX_LINES)

        assert _pdfium_texts(pdf)[0] == "ALPHA RIGHTOFF\r\nBELOWOFF\r\nLEFTOFF\r\nABOVEOFF"
        assert _backend_text(pdf) == "ALPHA"  # not "ALPHA \n\n\n" as plain removal would leave

    def test_a_page_with_nothing_visible_or_nothing_at_all_is_empty(self) -> None:
        assert _backend_text(_page_box_pdf([(700, 700, "GONE"), (100, -60, "GONE")])) == ""
        assert _backend_text(_page_box_pdf([])) == ""

    def test_same_baseline_objects_stay_on_one_line_as_before_filtering_existed(self) -> None:
        pdf = _page_box_pdf([(100, 700, "ALPHA"), (200, 700, "BETA")])

        assert _backend_text(pdf) == "ALPHA BETA"  # PDFium joins them; PyMuPDF uses two lines
        assert _pymupdf_text(pdf) == "ALPHA\nBETA\n"

    def test_a_trailing_real_space_next_to_hidden_text_is_trimmed_unlike_pymupdf(self) -> None:
        pdf = _page_box_pdf([(100, 700, "ALPHA "), (700, 700, "GONE")])

        assert _backend_text(pdf) == "ALPHA"
        assert _pymupdf_text(pdf) == "ALPHA \n"

    @pytest.mark.parametrize(
        ("x", "y", "kept"),
        [
            (86, 500, False),  # glyph box right edge 99.06 vs left page edge 100
            (86.9, 500, False),  # 99.96
            (87, 500, True),  # 100.06: overlaps by ~0.06pt
            (92, 500, True),  # box straddles the edge, not contained in the page
            (200, 89, False),  # glyph box top 99.02 vs bottom page edge 100
            (200, 90, True),  # top 100.02
            (200, 899, True),  # glyph box bottom 899.0 vs top page edge 900
            (200, 900, False),  # the box only touches the edge
        ],
    )
    def test_boundary_rule_is_positive_overlap_of_the_glyph_box_with_the_page_box(
        self, x, y, kept
    ) -> None:
        pdf = _page_box_pdf([(x, y, "W"), (200, 500, "Z")], mediabox=OFFSET_MEDIABOX)

        assert ("W" in _backend_text(pdf)) is kept
        assert ("W" in _pymupdf_text(pdf)) is kept
        assert "Z" in _backend_text(pdf)

    def test_a_straddling_glyph_is_not_contained_in_the_page_box_yet_is_kept(self) -> None:
        pdf = _page_box_pdf([(92, 500, "W"), (200, 500, "Z")], mediabox=OFFSET_MEDIABOX)
        with _text_geometry(pdf) as (page, text_page):
            left = page.get_bbox()[0]
            box = text_page.get_charbox(text_page.get_text_range().index("W"))

        assert box[0] < left < box[2]  # strict containment would drop it
        assert _backend_text(pdf) == "W Z"
        assert "W" in _pymupdf_text(pdf)

    def test_right_edge_differs_from_pymupdf_by_about_a_fifth_of_a_point(self) -> None:
        # Observed on this fixture only: PDFium's glyph box starts ~0.17pt after
        # the glyph origin, and PyMuPDF dropped the glyph from x=499.7 although
        # that box still overlaps the page.  The adapter follows the PDFium box.
        for x, adapter_keeps, pymupdf_keeps in [
            (499.6, True, True),
            (499.8, True, False),
            (499.9, False, False),
        ]:
            pdf = _page_box_pdf([(200, 500, "Z"), (x, 500, "W")], mediabox=OFFSET_MEDIABOX)

            assert ("W" in _backend_text(pdf)) is adapter_keeps
            assert ("W" in _pymupdf_text(pdf)) is pymupdf_keeps

    def test_cropbox_that_misses_the_mediabox_has_no_visible_text_since_phase_2_9(self) -> None:
        pdf = _page_box_pdf(BASE_LINES, cropbox=(700, 900, 800, 1000))
        with _text_geometry(pdf) as (page, _):
            assert page.get_bbox() == (0.0, 0.0, 0.0, 0.0)

        # Phase 2.8 returned the unfiltered text here; the region is empty, so the page is empty.
        assert _backend_text(pdf) == ""
        assert _pymupdf_text(pdf) == ""

    def test_pages_are_filtered_independently(self) -> None:
        pdf = _pdf_with_pages(
            [[(100, 700, "A1"), (100, 300, "B1")], [(100, 300, "B2")], [(100, 700, "A3")]]
        )
        result = Pypdfium2TextBackend().extract_text(pdf, filename="pages.pdf")

        assert [page.text for page in result.pages] == ["A1\n", "", "A3\n"]


class TestPhase28Rotation:
    @pytest.mark.parametrize(
        ("rotate", "expected"),
        [
            (0, "CROPIN1\nCROPIN2"),
            (90, "CROPIN2\nCROPIN1"),
            (180, "CROPIN1\nCROPIN2"),
            (270, "CROPIN1\nCROPIN2"),
        ],
    )
    def test_the_same_text_is_visible_on_every_rotation(self, rotate, expected) -> None:
        pdf = _page_box_pdf(CROP_LINES, cropbox=CROPBOX_CROP_LINES, rotate=rotate)

        assert _backend_text(pdf) == expected
        assert sorted(_backend_text(pdf).split("\n")) == sorted(
            _pymupdf_lines(pdf)
        )  # visibility, apart from order

    def test_rotate_90_keeps_the_known_reversed_line_order(self) -> None:
        pdf = _page_box_pdf(CROP_LINES, cropbox=CROPBOX_CROP_LINES, rotate=90)

        assert _pdfium_texts(pdf)[0] == "CROPOUT\r\nCROPIN2\r\nCROPIN1 CROPRIGHT"
        assert _backend_text(pdf) == "CROPIN2\nCROPIN1"  # PDFium's order, filtered; not repaired
        assert _pymupdf_text(pdf) == "CROPIN1\nCROPIN2\n"

    @pytest.mark.parametrize("page_rotation", [0, 90, 180, 270])
    @pytest.mark.parametrize("text_rotation", [0, 90, 180, 270])
    def test_a_fully_visible_page_keeps_pdfiums_order_on_all_sixteen_combinations(
        self, text_rotation: int, page_rotation: int
    ) -> None:
        pdf = _rotated_text_pdf(text_rotation, page_rotation)

        assert _backend_text(pdf) == _pdfium_texts(pdf)[0].replace("\r\n", "\n")
        assert _backend_text(pdf).count("\n") == 2

    @pytest.mark.parametrize("rotate", [0, 90, 180, 270])
    def test_offset_boxes_filter_the_same_text_on_every_rotation(self, rotate: int) -> None:
        pdf = _page_box_pdf(OFFSET_CROP_LINES, cropbox=(200, 300, 500, 700), rotate=rotate)
        lines = _backend_text(pdf).split("\n")

        assert sorted(lines) == ["INCROP1", "INCROP2"]
        assert (lines == ["INCROP2", "INCROP1"]) is (rotate == 90)


# Fake PDFium objects with 1:1 text/char indices.  Each character gets a box
# inside the 100x100 page unless its index is listed in ``outside``.  Without
# ``bounded`` the fake's get_text_bounded() fails, so the per-character path runs.
def _fake_pdfium(
    text: str,
    *,
    outside: tuple[int, ...] = (),
    generated: tuple[int, ...] | None = None,
    hyphens: tuple[int, ...] = (),
    bbox=(0.0, 0.0, 100.0, 100.0),
    crop_box=None,
    boxes: dict | None = None,
    char_index=None,
    text_index=None,
    bounded: str | None = None,
):
    generated = (
        tuple(i for i, char in enumerate(text) if char in "\r\n")
        if generated is None
        else generated
    )
    all_boxes = {
        i: (200.0, 10.0, 210.0, 20.0) if i in outside else (10.0, 10.0, 20.0, 20.0)
        for i in range(len(text))
    }
    all_boxes.update(boxes or {})
    box_calls: list[int] = []
    bounded_calls: list[tuple] = []

    def get_char_box(_text_page, index, left, right, bottom, top):
        box_calls.append(index)
        box = all_boxes[index]
        if isinstance(box, Exception):
            return 0
        left.value, bottom.value, right.value, top.value = (
            box  # stored as (left, bottom, right, top)
        )
        return 1

    def get_text_bounded(*args):
        bounded_calls.append(args)
        if bounded is None:
            raise RuntimeError("bounded text unavailable")
        if bounded == "simulate":  # what PDFium returns: every character that is not outside
            return "".join(
                "\x02" if i in hyphens else c for i, c in enumerate(text) if i not in outside
            )
        return bounded

    raw = SimpleNamespace(
        FPDFText_GetCharIndexFromTextIndex=char_index
        or (lambda _tp, i: i if i < len(text) else -1),
        FPDFText_GetTextIndexFromCharIndex=text_index or (lambda _tp, i: i),
        FPDFText_IsGenerated=lambda _tp, i: int(i in generated),
        FPDFText_IsHyphen=lambda _tp, i: int(i in hyphens),
        FPDFText_GetUnicode=lambda _tp, i: 2 if i in hyphens else ord(text[i]),
        FPDFText_GetCharBox=get_char_box,
    )
    page = SimpleNamespace(
        get_bbox=bbox if callable(bbox) else (lambda: bbox),
        get_cropbox=lambda fallback_ok=True: crop_box,
    )
    text_page = SimpleNamespace(
        count_chars=lambda: len(text),
        get_text_range=lambda: text,
        get_text_bounded=get_text_bounded,
    )
    return SimpleNamespace(
        raw=raw, page=page, text_page=text_page, box_calls=box_calls, bounded_calls=bounded_calls
    )


def _run(fake) -> str:
    return pdf_text._extract_page_text(fake.raw, fake.page, fake.text_page)


def _filtered(text: str, **kwargs) -> str:
    """Adapter text of the fake page without its final newline (asserted)."""
    result = _run(_fake_pdfium(text, **kwargs))
    return _without_final_newline(result) if result else result


def _raise_pdfium_error(*_args, **_kwargs):
    raise pdfium.PdfiumError("Failed to get page bounding box.")


def _spy_on_handles(monkeypatch: pytest.MonkeyPatch) -> list:
    created: list = []
    original_get_page = pdfium.PdfDocument.get_page
    original_get_textpage = pdfium.PdfPage.get_textpage

    def get_page(self, index):
        page = original_get_page(self, index)
        created.extend([self, page])
        return page

    def get_textpage(self, *args, **kwargs):
        text_page = original_get_textpage(self, *args, **kwargs)
        created.append(text_page)
        return text_page

    monkeypatch.setattr(pdfium.PdfDocument, "get_page", get_page)
    monkeypatch.setattr(pdfium.PdfPage, "get_textpage", get_textpage)
    return created


class TestPhase28LineCleanup:
    @pytest.mark.parametrize(
        ("text", "outside", "expected"),
        [
            ("A\r\nB", (), "A\nB"),
            ("A\r\n\r\nB", (), "A\n\nB"),  # a blank line the source had stays
            ("A\r\nX\r\nB", (3,), "A\nB"),  # a line emptied by filtering goes, with its break
            ("A\r\n\r\nX\r\nB", (5,), "A\n\nB"),  # ... without taking the source's blank line along
            ("X\r\nA", (0,), "A"),
            ("A\r\nX", (3,), "A"),
            ("X", (0,), ""),
            ("A\rB", (), "A\nB"),  # a lone generated CR is one break
            ("A\nB", (), "A\nB"),  # so is a lone generated LF
            ("A\r", (), "A"),  # a break the source ended with is the page's final newline
            ("A X B", (2,), "A B"),  # blanks on both sides of removed text collapse to one run
            ("A  X  B", (3,), "A  B"),  # ... the left-hand one
            ("A XB", (2,), "A B"),  # a single blank is not touched
            ("X A", (0,), "A"),
            ("A X", (2,), "A"),
            ("A  B X", (5,), "A  B"),  # other spaces on the line are not touched
            (" A X", (3,), " A"),  # nor is indentation that no removed text touches
        ],
    )
    def test_cleanup_is_limited_to_what_filtering_left_behind(
        self, text, outside, expected
    ) -> None:
        assert _filtered(text, outside=outside) == expected

    def test_generated_separator_spaces_are_cleaned_up_like_real_ones(self) -> None:
        assert _filtered("A X B", outside=(2,), generated=(1, 3)) == "A B"
        assert _filtered("X A", outside=(0,), generated=(1,)) == "A"
        assert _filtered("A X", outside=(2,), generated=(1,)) == "A"
        assert _filtered("A B", generated=(1,)) == "A B"

    def test_a_generated_separator_is_kept_even_if_its_zero_size_box_is_outside(self) -> None:
        assert _filtered("A B", generated=(1,), boxes={1: (500.0, 50.0, 500.0, 50.0)}) == "A B"

    def test_a_real_space_with_a_tiny_box_inside_the_page_is_not_lost(self) -> None:
        assert _filtered("A B", boxes={1: (15.0, 50.0, 18.0, 50.014)}) == "A B"

    def test_nothing_is_changed_when_everything_is_visible_except_the_line_endings(self) -> None:
        assert _filtered(" A  B \r\n\tC\r\n\r\n D") == " A  B \n\tC\n\n D"

    def test_empty_text_stays_empty(self) -> None:
        assert _run(_fake_pdfium("")) == ""

    def test_line_ending_normalization_covers_real_cr_and_crlf_characters(self) -> None:
        assert pdf_text._finish_page_text("a\r\nb\rc\nd") == "a\nb\nc\nd\n"
        assert _filtered("A\rB", generated=()) == "A\nB"  # a CR that is text, not a PDFium break


class TestPhase28BoxRule:
    """The overlap rule, exercised through a one-character page of 100 x 100."""

    @pytest.mark.parametrize(
        ("box", "expected"),
        [
            ((10.0, 10.0, 20.0, 20.0), True),
            ((-5.0, 10.0, 5.0, 20.0), True),  # straddles the left edge
            ((95.0, 95.0, 105.0, 105.0), True),  # straddles a corner
            ((-50.0, -50.0, 150.0, 150.0), True),  # larger than the page
            ((100.0, 10.0, 110.0, 20.0), False),  # only touches the right edge
            ((-10.0, 10.0, 0.0, 20.0), False),  # only touches the left edge
            ((10.0, 100.0, 20.0, 110.0), False),  # only touches the top edge
            ((10.0, -10.0, 20.0, 0.0), False),  # only touches the bottom edge
            ((200.0, 10.0, 210.0, 20.0), False),
            ((99.999, 10.0, 110.0, 20.0), True),  # overlaps by 0.001pt
            ((50.0, 50.0, 50.0, 50.0), True),  # a point inside
            ((50.0, 50.0, 60.0, 50.0), True),  # zero height, as a space has
            ((0.0, 50.0, 0.0, 50.0), False),  # a point on the edge
            ((100.0, 50.0, 100.0, 50.0), False),
            ((200.0, 50.0, 200.0, 50.0), False),
            ((20.0, 20.0, 10.0, 10.0), True),  # swapped corners are normalized
            ((120.0, 20.0, 110.0, 10.0), False),
        ],
    )
    def test_positive_overlap_decides_and_touching_does_not_count(self, box, expected) -> None:
        # The fake box is (left, bottom, right, top).
        assert _filtered("A", boxes={0: box}) == ("A" if expected else "")

    @pytest.mark.parametrize(
        "box",
        [(float("nan"), 0.0, 1.0, 1.0), (0.0, 0.0, float("inf"), 1.0), RuntimeError("no box")],
        ids=["nan", "inf", "unreadable"],
    )
    def test_an_unusable_box_makes_the_page_fail(self, box) -> None:
        with pytest.raises(PdfTextExtractionError, match="character box"):
            _run(_fake_pdfium("A", boxes={0: box}))


class TestPhase29PageRegion:
    @pytest.mark.parametrize(
        ("bbox", "crop_box"),
        [
            ((0.0, 0.0, 0.0, 0.0), None),  # a CropBox that does not meet the MediaBox
            ((595.0, 0.0, 595.0, 842.0), None),  # touching, no area
            ((0.0, 50.0, 100.0, 50.0), None),
            (
                (0.0, 0.0, 100.0, 100.0),
                (30.0, 30.0, 30.0, 80.0),
            ),  # PDFium ignored a CropBox of no area
            ((0.0, 0.0, 100.0, 100.0), (30.0, 30.0, 80.0, 30.0)),
        ],
        ids=["disjoint", "touching", "flat", "crop-zero-width", "crop-zero-height"],
    )
    def test_an_empty_visible_region_gives_an_empty_page_without_reading_text(
        self, bbox, crop_box
    ) -> None:
        fake = _fake_pdfium("A\r\nB", bbox=bbox, crop_box=crop_box)
        fake.text_page.get_text_range = lambda: pytest.fail("the text must not even be read")

        assert _run(fake) == ""

    def test_a_crop_box_with_area_does_not_change_a_normal_page(self) -> None:
        assert _filtered("A\r\nB", crop_box=(0.0, 0.0, 100.0, 100.0)) == "A\nB"
        assert _filtered("A\r\nB", crop_box=None) == "A\nB"

    @pytest.mark.parametrize(
        "bbox",
        [
            (10.0, 10.0, 5.0, 50.0),
            (10.0, 50.0, 50.0, 10.0),
            (float("nan"), 0.0, 5.0, 5.0),
            (0.0, 0.0, float("inf"), 5.0),
        ],
        ids=["inverted-x", "inverted-y", "nan", "inf"],
    )
    def test_a_malformed_page_box_makes_the_page_fail(self, bbox) -> None:
        with pytest.raises(PdfTextExtractionError, match="malformed"):
            _run(_fake_pdfium("A", bbox=bbox))

    def test_an_unreadable_page_box_or_crop_box_makes_the_page_fail(self) -> None:
        with pytest.raises(PdfTextExtractionError, match="unavailable"):
            _run(_fake_pdfium("A", bbox=_raise_pdfium_error))
        fake = _fake_pdfium("A")
        fake.page.get_cropbox = _raise_pdfium_error
        with pytest.raises(PdfTextExtractionError, match="unavailable"):
            _run(fake)

    @pytest.mark.parametrize(
        ("kwargs", "expected_pdfium_bbox"),
        [
            ({"cropbox": (700, 900, 800, 1000)}, (0.0, 0.0, 0.0, 0.0)),
            ({"cropbox": (595, 0, 700, 842)}, (595.0, 0.0, 595.0, 842.0)),
            ({"mediabox": OFFSET_MEDIABOX, "cropbox": (0, 0, 50, 50)}, (0.0, 0.0, 0.0, 0.0)),
        ],
        ids=["disjoint", "touching", "disjoint-with-offset-mediabox"],
    )
    def test_real_pages_with_an_empty_visible_region_are_empty_like_pymupdf(
        self, kwargs, expected_pdfium_bbox
    ) -> None:
        pdf = _page_box_pdf(BASE_LINES, **kwargs)
        with _text_geometry(pdf) as (page, _):
            assert page.get_bbox() == expected_pdfium_bbox

        assert Pypdfium2TextBackend().extract_text(pdf, filename="empty.pdf").pages[0].text == ""
        assert _pymupdf_text(pdf) == ""

    @pytest.mark.parametrize("crop", [(100, 100, 100, 100), (100, 0, 100, 842), (0, 100, 595, 100)])
    def test_a_real_crop_box_of_no_area_is_empty_although_pdfium_shows_the_mediabox(
        self, crop
    ) -> None:
        pdf = _page_box_pdf(BASE_LINES, cropbox=crop)
        with _text_geometry(pdf) as (page, text_page):
            assert page.get_bbox() == (0.0, 0.0, 595.0, 842.0)  # PDFium ignores the CropBox
            assert text_page.get_text_range() == "ALPHA\r\nBRAVO\r\nCHARLIE"

        assert _backend_text(pdf) == ""
        assert _pymupdf_text(pdf) == ""  # PyMuPDF agrees on these fixtures

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"mediabox": (0, 0, 0, 0)},
            {"mediabox": (0, 0, 0, 842)},
            {"mediabox": (595, 842, 0, 0)},
            {"cropbox": (400, 750, 50, 500)},  # corners in the other order
            {"cropbox": (-1e9, -1e9, 1e9, 1e9)},
        ],
        ids=[
            "media-zero",
            "media-zero-width",
            "media-inverted",
            "crop-inverted-corners",
            "crop-huge",
        ],
    )
    def test_malformed_but_repaired_boxes_keep_the_visible_text_like_pymupdf(self, kwargs) -> None:
        pdf = _page_box_pdf(BASE_LINES, **kwargs)

        assert _backend_text(pdf) == "ALPHA\nBRAVO\nCHARLIE"
        assert _pymupdf_text(pdf) == "ALPHA\nBRAVO\nCHARLIE\n"

    def test_a_real_page_whose_box_cannot_be_read_fails_and_closes_every_handle(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        created = _spy_on_handles(monkeypatch)
        monkeypatch.setattr(pdfium.PdfPage, "get_bbox", _raise_pdfium_error)

        with pytest.raises(PdfTextExtractionError, match="page 1.*page box is unavailable"):
            Pypdfium2TextBackend().extract_text(_page_box_pdf(BASE_LINES), filename="nobox.pdf")

        assert len(created) >= 3
        assert all(obj.raw is None for obj in created)


class TestPhase29UnreliableMapping:
    TEXT = "A\r\nX\r\nB"  # X (index 3) would be filtered

    def test_the_text_is_filtered_when_the_mapping_is_sound(self) -> None:
        assert _filtered(self.TEXT, outside=(3,)) == "A\nB"

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"char_index": lambda _tp, i: -1 if i == 6 else i}, "does not map"),
            ({"char_index": lambda _tp, i: 99 if i == 6 else i}, "does not map"),
            ({"text_index": lambda _tp, i: i + 1 if i == 6 else i}, "does not map"),
            ({"boxes": {0: (float("nan"), 0.0, 1.0, 1.0)}}, "unusable character box"),
            ({"boxes": {6: RuntimeError("no box")}}, "no character box"),
        ],
        ids=["unmapped", "index-out-of-range", "no-round-trip", "nan-box", "box-error"],
    )
    def test_a_page_that_cannot_be_filtered_safely_fails_instead_of_returning_hidden_text(
        self, kwargs, message
    ) -> None:
        with pytest.raises(PdfTextExtractionError, match=message):
            _run(_fake_pdfium(self.TEXT, outside=(3,), **kwargs))

    def test_a_real_page_whose_character_box_cannot_be_read_fails_and_closes_every_handle(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        created = _spy_on_handles(monkeypatch)
        monkeypatch.setattr(pdfium_raw, "FPDFText_GetCharBox", lambda *args: 0)

        with pytest.raises(PdfTextExtractionError, match="page 1.*no character box"):
            Pypdfium2TextBackend().extract_text(
                _page_box_pdf(OFF_MEDIABOX_LINES), filename="nobox.pdf"
            )

        assert len(created) >= 3
        assert all(obj.raw is None for obj in created)

    def test_fully_visible_text_does_not_need_the_per_character_mapping(self) -> None:
        # The bounded-text proof makes the per-character reads unnecessary here, so a broken
        # mapping cannot matter; hidden text on the same page would still fail (above).
        fake = _fake_pdfium(self.TEXT, bounded="simulate", char_index=lambda _tp, i: -1)

        assert _run(fake) == "A\nX\nB\n"
        assert fake.box_calls == []


class TestPhase28HyphenFiltering:
    TEXT = "inter￾national"

    @pytest.mark.parametrize("bounded", [None, "simulate"], ids=["per-character", "bounded-proof"])
    def test_a_visible_flagged_hyphen_is_restored(self, bounded) -> None:
        assert _filtered(self.TEXT, hyphens=(5,), bounded=bounded) == "inter-\nnational"

    def test_a_flagged_hyphen_outside_the_page_is_not_emitted_and_the_line_stays_intact(
        self,
    ) -> None:
        assert _filtered(self.TEXT, hyphens=(5,), outside=(5,)) == "inter\nnational"

    def test_a_line_end_hyphen_on_a_cropped_out_line_goes_with_the_line(self) -> None:
        assert _filtered(self.TEXT, hyphens=(5,), outside=tuple(range(6))) == "national"

    def test_the_visible_hyphen_line_survives_when_the_next_line_is_cropped_out(self) -> None:
        assert _filtered(self.TEXT, hyphens=(5,), outside=tuple(range(6, 14))) == "inter-"

    @pytest.mark.parametrize("bounded", [None, "simulate"], ids=["per-character", "bounded-proof"])
    def test_a_marker_that_ends_the_text_gets_no_invented_break(self, bounded) -> None:
        assert _filtered("inter￾", hyphens=(5,), bounded=bounded) == "inter-"

    @pytest.mark.parametrize("bounded", [None, "simulate"], ids=["per-character", "bounded-proof"])
    def test_an_unflagged_marker_look_alike_is_left_alone(self, bounded) -> None:
        assert _filtered("a￾b", bounded=bounded) == "a￾b"
        assert _filtered("a￾b", outside=(2,)) == "a￾"

    @pytest.mark.parametrize("bounded", [None, "simulate"], ids=["per-character", "bounded-proof"])
    def test_a_flag_without_the_hyphen_code_point_is_left_alone(self, bounded) -> None:
        fake = _fake_pdfium(self.TEXT, hyphens=(5,), bounded=bounded)
        fake.raw.FPDFText_GetUnicode = lambda _tp, i: 0x2D if i == 5 else ord(self.TEXT[i])

        assert _without_final_newline(_run(fake)) == self.TEXT

    def test_hyphen_decisions_use_the_original_positions_when_text_is_dropped_before_them(
        self,
    ) -> None:
        assert _filtered("XXinter￾national", hyphens=(7,), outside=(0, 1)) == "inter-\nnational"

    @pytest.mark.parametrize(
        "kwargs", [{}, {"cropbox": (0, 500, 595, 842)}], ids=["no-crop", "crop"]
    )
    def test_a_hyphen_that_pdfium_did_not_flag_does_not_acquire_a_break(self, kwargs) -> None:
        assert _backend_text(_page_box_pdf([(72, 700, "well-known")], **kwargs)) == "well-known"

    def test_an_adjacent_object_is_not_split_from_its_hyphen_when_the_crop_ends_between_them(
        self,
    ) -> None:
        with _text_geometry(_page_box_pdf([(72, 700, "well-")])) as (_, text_page):
            edge = text_page.get_charbox(4)[2]
        pdf = _page_box_pdf(
            [(72, 700, "well-"), (edge, 700, "known")], cropbox=(50, 600, edge - 0.5, 800)
        )

        assert _backend_text(pdf) == "well-"
        assert _pymupdf_text(pdf) == "well-\n"

    def test_the_same_baseline_object_case_keeps_its_phase_2_6_break(self) -> None:
        pdf = _page_box_pdf([(72, 700, "inter-"), (200, 700, "x"), (72, 680, "national")])

        assert _backend_text(pdf) == "inter-\nx\nnational"
        assert _pymupdf_text(pdf) == "inter-\nx\nnational\n"


class TestPhase28ResourceSafety:
    def test_every_handle_is_closed_after_a_filtered_extraction(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        created = _spy_on_handles(monkeypatch)
        pdf = _pdf_with_pages([[(100, 700, "A1"), (100, 300, "B1")], [(100, 700, "A2")]])

        result = Pypdfium2TextBackend().extract_text(pdf, filename="ok.pdf")

        assert [page.text for page in result.pages] == ["A1\n", "A2\n"]
        assert len(created) >= 5
        assert all(obj.raw is None for obj in created)

    @pytest.mark.parametrize(
        "failing",
        [
            "FPDFText_GetCharIndexFromTextIndex",
            "FPDFText_GetCharBox",
            "FPDFText_GetTextIndexFromCharIndex",
        ],
    )
    def test_every_handle_is_closed_when_the_filter_fails_midway(
        self, monkeypatch: pytest.MonkeyPatch, failing: str
    ) -> None:
        created = _spy_on_handles(monkeypatch)

        def boom(*args, **kwargs):
            raise RuntimeError("simulated failure inside the filter")

        monkeypatch.setattr(pdfium_raw, failing, boom)
        pdf = _pdf_with_pages(
            [[(100, 700, "A1"), (100, 300, "B1")], [(100, 700, "A2"), (100, 300, "B2")]]
        )

        with pytest.raises(PdfTextExtractionError, match="page 1"):
            Pypdfium2TextBackend().extract_text(pdf, filename="boom.pdf")

        assert len(created) >= 3
        assert all(obj.raw is None for obj in created)

    def test_every_handle_is_closed_when_the_bounded_proof_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        created = _spy_on_handles(monkeypatch)
        monkeypatch.setattr(pdfium.PdfTextPage, "get_text_bounded", _raise_pdfium_error)

        result = Pypdfium2TextBackend().extract_text(_page_box_pdf(BASE_LINES), filename="slow.pdf")

        assert result.pages[0].text == "ALPHA\nBRAVO\nCHARLIE\n"  # per-character path, same text
        assert all(obj.raw is None for obj in created)


# Phase 2.9 --------------------------------------------------------------------


def _phase28_reference(data: bytes) -> str:
    """The Phase 2.8 per-character filter, kept as an independent oracle.

    No bounded-text shortcut, public pypdfium2 wrappers only, page 0.  It
    returns the page text without the final newline Phase 2.9 added.
    """
    lines: list[list[tuple[str, bool]]] = [[]]
    cr_pending = False
    with _text_geometry(data) as (page, text_page):
        left, bottom, right, top = page.get_bbox()
        text = text_page.get_text_range()
        count, unit, last = text_page.count_chars(), 0, len(text) - 1
        for index, char in enumerate(text):
            position, unit = unit, unit + (2 if ord(char) > 0xFFFF else 1)
            char_index = pdfium_raw.FPDFText_GetCharIndexFromTextIndex(text_page, position)
            assert 0 <= char_index < count
            assert pdfium_raw.FPDFText_GetTextIndexFromCharIndex(text_page, char_index) == position
            generated = pdfium_raw.FPDFText_IsGenerated(text_page, char_index) == 1
            if generated and char in "\r\n":
                if char == "\n":
                    cr_pending = False
                    lines.append([])
                else:
                    if cr_pending:
                        lines.append([])
                    cr_pending = True
                continue
            if cr_pending:
                cr_pending = False
                lines.append([])
            if generated and char == " ":
                visible = True
            else:
                box_left, box_bottom, box_right, box_top = text_page.get_charbox(char_index)
                visible = (
                    box_right > left and box_left < right and box_top > bottom and box_bottom < top
                )
            marker = (
                char == "￾"
                and pdfium_raw.FPDFText_IsHyphen(text_page, char_index) == 1
                and pdfium_raw.FPDFText_GetUnicode(text_page, char_index) == 2
            )
            lines[-1].append(("-" if marker else char, visible))
            if marker and index < last:
                lines.append([])
        if cr_pending:
            lines.append([])

    result = []
    for cells in lines:
        if all(visible for _, visible in cells):
            result.append("".join(char for char, _ in cells))
            continue
        runs, current = [], []
        for char, visible in cells:
            if visible:
                current.append(char)
            elif current:
                runs.append("".join(current))
                current = []
        if current:
            runs.append("".join(current))
        if not runs:
            continue
        if not cells[0][1]:
            runs[0] = runs[0].lstrip(" \t")
        if not cells[-1][1]:
            runs[-1] = runs[-1].rstrip(" \t")
        line = ""
        for run in runs:
            if line and line[-1] in " \t" and run[:1] in (" ", "\t"):
                run = run.lstrip(" \t")
            line += run
        if line:
            result.append(line)
    return "\n".join(result).replace("\r\n", "\n").replace("\r", "\n")


def _random_page(rng: random.Random) -> bytes:
    words = ["alpha", "beta", "gamma", "delta", "inter-", "x", "WORLD", "ab cd", "q", "re-", "Z"]
    lines = [
        (
            rng.choice([-80, 20, 90, 200, 330, 480, 560, 640]),
            rng.choice([-40, 30, 120, 300, 480, 640, 760, 830, 900]),
            " ".join(rng.choice(words) for _ in range(rng.randint(1, 3))),
        )
        for _ in range(rng.randint(2, 7))
    ]
    kwargs: dict = {}
    if rng.random() < 0.5:
        x0, y0 = rng.choice([0, 40, 150]), rng.choice([0, 100, 300])
        kwargs["cropbox"] = (
            x0,
            y0,
            x0 + rng.choice([200, 350, 600]),
            y0 + rng.choice([250, 400, 700]),
        )
    if rng.random() < 0.3:
        kwargs["mediabox"] = rng.choice(
            [(0, 0, 595, 842), (100, 100, 500, 900), (-50, -50, 400, 600)]
        )
    kwargs["rotate"] = rng.choice([0, 0, 90, 180, 270])
    return _page_box_pdf(lines, **kwargs)


def _fidelity_helpers():
    import importlib.util

    path = Path(__file__).with_name("test_pdf_text_fidelity.py")
    spec = importlib.util.spec_from_file_location("_fidelity_helpers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestPhase29FastPath:
    """The bounded-text proof must never change the output, only skip work."""

    @staticmethod
    def _slow(monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pdf_text, "_all_text_inside", lambda *args: False)

    @staticmethod
    def _spy_proof(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
        outcomes: list[bool] = []
        original = pdf_text._all_text_inside

        def spy(*args):
            outcomes.append(original(*args))
            return outcomes[-1]

        monkeypatch.setattr(pdf_text, "_all_text_inside", spy)
        return outcomes

    @pytest.mark.parametrize(
        ("lines", "kwargs", "expected"), [case[1:] for case in PHASE28_CASES], ids=PHASE28_IDS
    )
    def test_output_is_identical_with_and_without_the_proof_on_the_fixture_matrix(
        self, monkeypatch, lines, kwargs, expected
    ) -> None:
        pdf = _page_box_pdf(lines, **kwargs)
        outcomes = self._spy_proof(monkeypatch)
        with_proof = Pypdfium2TextBackend().extract_text(pdf, filename="x.pdf").pages[0].text
        self._slow(monkeypatch)
        without_proof = Pypdfium2TextBackend().extract_text(pdf, filename="x.pdf").pages[0].text

        assert with_proof == without_proof == expected + "\n"
        assert len(outcomes) == 1

    def test_the_proof_is_used_for_fully_visible_pages_and_refused_when_text_is_hidden(
        self, monkeypatch
    ) -> None:
        outcomes = self._spy_proof(monkeypatch)
        for lines, kwargs in [
            (BASE_LINES, {}),
            (HYPHEN_LINES, {}),
            (BASE_LINES, {"cropbox": (50, 450, 400, 750)}),
            (OFFSET_MEDIA_LINES[:2], {"mediabox": OFFSET_MEDIABOX}),
        ]:
            assert _backend_text(_page_box_pdf(lines, **kwargs)) != ""
        assert outcomes == [True, True, True, True]

        outcomes.clear()
        for lines, kwargs in [
            (BASE_LINES, {"cropbox": (50, 550, 400, 750)}),
            (OFF_MEDIABOX_LINES, {}),
            (OFFSET_MEDIA_LINES, {"mediabox": OFFSET_MEDIABOX}),
            ([(100, 700, "ALPHA "), (700, 700, "GONE")], {}),
        ]:
            assert _backend_text(_page_box_pdf(lines, **kwargs)) != ""
        assert outcomes == [False, False, False, False]

    def test_the_proof_is_asked_for_exactly_the_visible_page_box(self) -> None:
        fake = _fake_pdfium("A\r\nB", bbox=(10.0, 20.0, 300.0, 400.0), bounded="simulate")

        assert _run(fake) == "A\nB\n"
        assert fake.bounded_calls == [(10.0, 20.0, 300.0, 400.0)]
        assert fake.box_calls == []

    @pytest.mark.parametrize(
        "bounded",
        [None, "", "A\r\n", "A\r\nB\r\nB", "A\r\nB "],
        ids=["unavailable", "empty", "shorter", "longer", "different"],
    )
    def test_any_bounded_text_that_is_not_the_full_text_runs_the_per_character_path(
        self, bounded
    ) -> None:
        fake = _fake_pdfium("A\r\nB", bounded=bounded)

        assert _run(fake) == "A\nB\n"
        assert len(fake.box_calls) > 0

    def test_the_output_never_comes_from_the_bounded_text(self) -> None:
        # A "bounded" text equal to the range text but for the hyphen substitution is only a proof.
        fake = _fake_pdfium("inter￾national", hyphens=(5,), bounded="inter\x02national")

        assert _run(fake) == "inter-\nnational\n"
        assert fake.box_calls == []

    def test_a_real_u_0002_character_does_not_pass_for_the_hyphen_substitution(self) -> None:
        # bounded "a\x02b" -> "a￾b" != range "a\x02b": per-character path, text kept as is.
        fake = _fake_pdfium("a\x02b", bounded="a\x02b")

        assert _run(fake) == "a\x02b\n"
        assert len(fake.box_calls) == 3

    @pytest.mark.parametrize("text_rotation", [90, 270])
    def test_vertical_text_loses_its_last_break_in_the_bounded_text_so_the_slow_path_keeps_the_text(
        self, monkeypatch, text_rotation
    ) -> None:
        pdf = _rotated_text_pdf(text_rotation, 0)
        outcomes = self._spy_proof(monkeypatch)

        assert _backend_text(pdf) == _pdfium_texts(pdf)[0].replace("\r\n", "\n")
        assert outcomes == [False]

    def test_a_nul_mapped_glyph_is_dropped_by_bounded_text_so_the_slow_path_keeps_it(
        self, monkeypatch
    ) -> None:
        pdf = _fidelity_helpers()._one_page((72, 700, "a~b"), overrides={"~": "\x00"})
        outcomes = self._spy_proof(monkeypatch)

        assert Pypdfium2TextBackend().extract_text(pdf, filename="nul.pdf").pages[0].text == "a￾b\n"
        assert outcomes == [False]

    def test_the_persian_fixture_takes_the_proof_and_is_unchanged(self, monkeypatch) -> None:
        data = _FIXTURE.read_bytes()
        outcomes = self._spy_proof(monkeypatch)
        with_proof = Pypdfium2TextBackend().extract_text(data, filename="p.pdf").pages[0].text
        self._slow(monkeypatch)
        without_proof = Pypdfium2TextBackend().extract_text(data, filename="p.pdf").pages[0].text

        assert outcomes == [True]
        assert with_proof == without_proof
        assert with_proof == _pdfium_texts(data)[0].replace("\r\n", "\n") + "\n"

    def test_random_pages_give_the_same_text_with_the_proof_without_it_and_in_the_phase_2_8_oracle(
        self, monkeypatch
    ) -> None:
        rng = random.Random(2909)
        pages = [_random_page(rng) for _ in range(60)]
        outcomes = self._spy_proof(monkeypatch)
        with_proof = [
            Pypdfium2TextBackend().extract_text(pdf, filename="r.pdf").pages[0].text
            for pdf in pages
        ]
        proof_outcomes = list(outcomes)
        self._slow(monkeypatch)
        without_proof = [
            Pypdfium2TextBackend().extract_text(pdf, filename="r.pdf").pages[0].text
            for pdf in pages
        ]

        assert with_proof == without_proof
        assert any(proof_outcomes) and not all(proof_outcomes)  # both paths were exercised
        checked = 0
        for pdf, text in zip(pages, with_proof):
            with _text_geometry(pdf) as (page, _):
                left, bottom, right, top = page.get_bbox()
            if left == right or bottom == top:
                assert text == ""
                continue
            oracle = _phase28_reference(pdf)
            assert text == (oracle + "\n" if oracle else "")
            checked += 1
        assert checked >= 30


class TestPhase29BoundedMatchesTheOverlapRule:
    """The invariant behind the proof: PDFium includes a glyph in bounded text iff its box overlaps."""

    @pytest.mark.parametrize("glyph", ["W", "A", "."])
    @pytest.mark.parametrize("edge", ["left", "right", "bottom", "top"])
    def test_bounded_text_and_the_adapter_rule_agree_across_each_edge(
        self, edge: str, glyph: str
    ) -> None:
        span = {"left": (86, 102), "right": (498, 514), "bottom": (86, 102), "top": (898, 914)}[
            edge
        ]
        steps = 40
        outcomes = set()
        for step in range(steps + 1):
            value = span[0] + (span[1] - span[0]) * step / steps
            lines = (
                [(200, 500, "Z"), (value, 500, glyph)]
                if edge in ("left", "right")
                else [(200, 500, "Z"), (200, value, glyph)]
            )
            pdf = _page_box_pdf(lines, mediabox=OFFSET_MEDIABOX)
            with _text_geometry(pdf) as (page, text_page):
                text = text_page.get_text_range()
                left, bottom, right, top = text_page.get_charbox(text.index(glyph))
                p_left, p_bottom, p_right, p_top = page.get_bbox()
                overlaps = right > p_left and left < p_right and top > p_bottom and bottom < p_top
                bounded_has_glyph = glyph in text_page.get_text_bounded(*page.get_bbox())

            assert bounded_has_glyph is overlaps, (edge, value)
            assert (glyph in _backend_text(pdf)) is overlaps, (edge, value)
            outcomes.add(overlaps)

        assert outcomes == {True, False}  # the sweep really crosses the edge


class TestPhase29RightEdgeVersusPyMuPDF:
    """PyMuPDF flips a glyph slightly before or after PDFium's box does; nothing here is a tolerance."""

    @staticmethod
    def _flip_offset(edge: str, glyph: str, size: int) -> float:
        """Signed distance between PDFium's box edge and the page edge where PyMuPDF flips."""

        def build(value: float) -> bytes:
            moving = (value, 500) if edge in ("left", "right") else (200, value)
            lines = [(*moving, glyph), (300, 500, "Z")]
            return _page_box_pdf(lines, mediabox=OFFSET_MEDIABOX, font_size=size)

        def keeps(value: float) -> bool:
            return glyph in _pymupdf_text(build(value))

        low, high = {
            "right": (480, 520),
            "left": (60, 120),
            "top": (880, 920),
            "bottom": (60, 120),
        }[edge]
        kept, dropped = (low, high) if edge in ("right", "top") else (high, low)
        assert keeps(kept) and not keeps(dropped)
        for _ in range(14):
            middle = (kept + dropped) / 2
            kept, dropped = (middle, dropped) if keeps(middle) else (kept, middle)
        with _text_geometry(build((kept + dropped) / 2)) as (_, text_page):
            left, bottom, right, top = text_page.get_charbox(
                text_page.get_text_range().index(glyph)
            )
        return {"right": left - 500, "left": right - 100, "top": bottom - 900, "bottom": top - 100}[
            edge
        ]

    @pytest.mark.parametrize("glyph", ["W", "A"])
    @pytest.mark.parametrize("edge", ["left", "right", "bottom", "top"])
    def test_the_flip_point_differs_from_the_pdfium_box_by_at_most_two_percent_of_the_font_size(
        self, edge: str, glyph: str
    ) -> None:
        offset = self._flip_offset(edge, glyph, 14)

        assert abs(offset) <= 0.02 * 14  # measured: 0 to 0.017 x size, either sign, glyph dependent
        if edge == "top":
            assert abs(offset) < 0.01  # the top edge agrees to the precision of the search

    def test_the_offset_scales_with_the_font_size(self) -> None:
        small, large = self._flip_offset("right", "A", 8), self._flip_offset("right", "A", 24)

        assert small < 0 and large < 0  # PyMuPDF drops a glyph whose PDFium box still overlaps
        assert abs(large) == pytest.approx(abs(small) * 3, rel=0.15)  # linear in the font size


class TestPhase29FinalNewline:
    @pytest.mark.parametrize(
        ("lines", "kwargs", "expected"),
        [
            ([], {}, ""),  # an empty page is empty, not "\n"
            ([(700, 700, "GONE")], {}, ""),  # nothing visible left
            ([(100, 700, "ALPHA")], {}, "ALPHA\n"),
            ([(100, 700, "ALPHA"), (100, 600, "BRAVO")], {}, "ALPHA\nBRAVO\n"),
            (
                [(100, 700, "ALPHA "), (100, 600, "BRAVO ")],
                {},
                "ALPHA \nBRAVO \n",
            ),  # trailing spaces kept
            (
                BASE_LINES,
                {"cropbox": (50, 550, 400, 750)},
                "ALPHA\nBRAVO\n",
            ),  # last visible line cropped
            (BASE_LINES, {"cropbox": (50, 650, 400, 750)}, "ALPHA\n"),
            ([(72, 700, "inter-")], {}, "inter-\n"),  # hyphen at the end of the page
            (HYPHEN_LINES, {}, "inter-\nnational\n"),
            (HYPHEN_LINES, {"cropbox": (50, 695, 400, 720)}, "inter-\n"),
            (
                [(72, 700, "inter-"), (200, 700, "x"), (72, 680, "national")],
                {},
                "inter-\nx\nnational\n",
            ),
            (OFF_MEDIABOX_LINES, {}, "ALPHA\n"),
        ],
        ids=[
            "empty-page",
            "all-hidden",
            "one-word",
            "two-lines",
            "trailing-spaces",
            "last-line-cropped",
            "two-lines-cropped",
            "hyphen-at-page-end",
            "hyphen-restored",
            "hyphen-next-line-cropped",
            "same-baseline",
            "off-page-text",
        ],
    )
    def test_the_adapter_page_text_equals_pymupdfs_including_the_final_newline(
        self, lines, kwargs, expected
    ) -> None:
        pdf = _page_box_pdf(lines, **kwargs)

        assert Pypdfium2TextBackend().extract_text(pdf, filename="nl.pdf").pages[0].text == expected
        assert PyMuPDFTextBackend().extract_text(pdf, filename="nl.pdf").pages[0].text == expected

    @pytest.mark.parametrize(
        ("lines", "adapter", "pymupdf"),
        [
            ([(100, 700, "   ")], " \n", "   \n"),  # PDFium collapses a run of spaces
            ([(100, 700, "  ALPHA")], " ALPHA\n", "  ALPHA\n"),
            (
                [(100, 700, "ALPHA"), (100, 680, " "), (100, 660, "BRAVO")],
                "ALPHA\nBRAVO\n",
                "ALPHA\n \nBRAVO\n",
            ),
            ([(100, 700, "ALPHA"), (200, 700, "BETA")], "ALPHA BETA\n", "ALPHA\nBETA\n"),
        ],
        ids=["spaces-only", "leading-spaces", "space-only-line", "same-baseline-objects"],
    )
    def test_known_differences_that_are_not_about_the_final_newline(
        self, lines, adapter, pymupdf
    ) -> None:
        pdf = _page_box_pdf(lines)

        assert Pypdfium2TextBackend().extract_text(pdf, filename="nl.pdf").pages[0].text == adapter
        assert PyMuPDFTextBackend().extract_text(pdf, filename="nl.pdf").pages[0].text == pymupdf

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("A\r\nB", "A\nB\n"),
            ("A\r\n", "A\n"),
            ("A\r", "A\n"),
            ("A\r\n\r\n", "A\n\n"),
            ("A\n", "A\n"),
            ("", ""),
        ],
        ids=[
            "lines",
            "source-crlf-end",
            "source-cr-end",
            "source-blank-line-end",
            "lf-end",
            "empty",
        ],
    )
    def test_a_newline_is_added_only_when_missing_and_never_to_empty_text(
        self, text, expected
    ) -> None:
        assert _run(_fake_pdfium(text)) == expected

    def test_a_document_with_empty_and_visible_pages_matches_pymupdf_page_by_page(self) -> None:
        pdf = _pdf_with_pages(
            [[(100, 300, "HIDDEN")], [(100, 700, "SHOWN"), (100, 650, "TWO")], []]
        )

        ours = Pypdfium2TextBackend().extract_text(pdf, filename="m.pdf")
        theirs = PyMuPDFTextBackend().extract_text(pdf, filename="m.pdf")

        assert [page.text for page in ours.pages] == ["", "SHOWN\nTWO\n", ""]
        assert [page.text for page in ours.pages] == [page.text for page in theirs.pages]

    def test_the_document_text_is_the_same_whichever_backend_the_extractor_uses(
        self, monkeypatch
    ) -> None:
        from deeptutor.utils import document_extractor

        pdf = _pdf_with_pages([[(100, 700, "FIRST"), (100, 300, "HIDDEN")], [(100, 700, "SECOND")]])
        default_text = document_extractor.extract_text_from_bytes("doc.pdf", pdf)
        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: Pypdfium2TextBackend())

        assert document_extractor.extract_text_from_bytes("doc.pdf", pdf) == default_text
        assert "FIRST" in default_text and "HIDDEN" not in default_text


def _baseline_edge_pdf(extra_hidden_line: bool) -> tuple[bytes, list[float]]:
    """One page per CropBox bottom edge, the edge sweeping across a line's baseline.

    A space glyph's character box is a sliver on the baseline (about 0.01 pt
    tall), so near the baseline the box is outside the visible region while the
    letters above it still overlap it.  ``extra_hidden_line`` adds text below
    the crop, which forces the per-character path.
    """
    edges = [297.0 + step * 0.1 for step in range(61)]
    document = fitz.open()
    for edge in edges:
        page = document.new_page(width=595, height=842)
        page.insert_text((50, 300), "aa bb cc dd", fontsize=12)
        if extra_hidden_line:
            page.insert_text((50, 700), "below the crop", fontsize=12)
        page.set_cropbox(fitz.Rect(0, 0, 595, edge))
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue(), edges


class TestPhase30AuditFindings:
    """Phase 3.0 audit findings about the bounded-text fast path and space glyphs."""

    def test_the_fast_path_never_adds_or_removes_anything_but_whitespace(self, monkeypatch) -> None:
        # Invariant: whichever way a page is decided, the non-blank characters
        # are the ones the per-character rule keeps.  Blanks can differ (see the
        # strict xfail below); letters must not.
        pdf, _ = _baseline_edge_pdf(extra_hidden_line=False)
        outcomes: list[bool] = []
        original = pdf_text._all_text_inside

        def spy(*args):
            outcomes.append(original(*args))
            return outcomes[-1]

        monkeypatch.setattr(pdf_text, "_all_text_inside", spy)
        fast = [
            page.text for page in Pypdfium2TextBackend().extract_text(pdf, filename="e.pdf").pages
        ]
        monkeypatch.setattr(pdf_text, "_all_text_inside", lambda *args: False)
        slow = [
            page.text for page in Pypdfium2TextBackend().extract_text(pdf, filename="e.pdf").pages
        ]

        assert (
            all(outcomes) and outcomes
        )  # every page took the fast path; the second run forced the other
        assert ["".join(text.split()) for text in fast] == ["".join(text.split()) for text in slow]

    @pytest.mark.xfail(
        strict=True,
        reason="Phase 3.0 finding: the per-character path drops a space glyph (sliver box on the "
        "baseline) while its letters stay, which joins words; PyMuPDF keeps them apart",
    )
    def test_words_stay_apart_when_only_their_space_glyph_is_outside_the_page_box(self) -> None:
        pdf, _ = _baseline_edge_pdf(extra_hidden_line=True)

        texts = [
            page.text for page in Pypdfium2TextBackend().extract_text(pdf, filename="e.pdf").pages
        ]

        for text in texts:
            assert not any(joined in text for joined in ("aabb", "bbcc", "ccdd"))
