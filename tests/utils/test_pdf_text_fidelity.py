"""Phase 2.5 pypdfium2 text-fidelity and character-index contract audit.

Characterization tests for the installed pypdfium2/PDFium text behavior.  The
PDFs are hand-built with an explicit ToUnicode CMap so every code point is
known by construction (PyMuPDF's ``insert_text`` truncates non-BMP text).  They
pin *observed* behavior of the installed engines, including known limitations
(for example the U+FFFE hyphen marker); they do not endorse that behavior.
``TestLineEndHyphenRestoration`` (Phase 2.6) covers the one adapter correction
made so far: PDFium-flagged line-end hyphens are returned as ``-\\n``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deeptutor.utils.pdf_text import PdfTextExtractionError, Pypdfium2TextBackend

pdfium = pytest.importorskip("pypdfium2")
pdfium_raw = pytest.importorskip("pypdfium2.raw")
fitz = pytest.importorskip("fitz")

_PERSIAN_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "pdf_text" / "persian_mixed.pdf"
)

# Carrier byte codes; their ToUnicode mapping is overridden per test.
X, Y, Z = "X", "Y", "Z"


def _raw_pdf(
    pages: list[list[tuple[float, float, str]]],
    overrides: dict[str, str] | None = None,
    *,
    mediabox: tuple[float, ...] = (0, 0, 595, 842),
    cropbox: tuple[float, ...] | None = None,
    rotate: int = 0,
) -> bytes:
    """Build a PDF with one Helvetica font whose codes map via ToUnicode.

    Every printable ASCII code maps to itself unless ``overrides`` maps the
    carrier character to another Unicode string (surrogate pairs, U+FFFE,
    multi-character strings, ...).
    """
    mapping = {code: chr(code) for code in range(0x20, 0x7F)}
    for carrier, text in (overrides or {}).items():
        mapping[ord(carrier)] = text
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

    objects: dict[int, bytes] = {
        3: (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding /ToUnicode 4 0 R >>"
        ),
        4: b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"endstream",
    }
    page_ids: list[int] = []
    next_id = 5
    for items in pages:
        stream = (
            "BT /F1 14 Tf\n"
            + "".join(
                f"1 0 0 1 {x} {y} Tm <{text.encode('latin-1').hex().upper()}> Tj\n"
                for x, y, text in items
            )
            + "ET\n"
        )
        content = stream.encode("ascii")
        page_id, content_id = next_id, next_id + 1
        next_id += 2
        page_ids.append(page_id)
        extras = (" /CropBox [%s %s %s %s]" % cropbox if cropbox else "") + (
            f" /Rotate {rotate}" if rotate else ""
        )
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [{' '.join(str(v) for v in mediabox)}]{extras} "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        objects[content_id] = b"<< /Length %d >>\nstream\n" % len(content) + content + b"endstream"
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for obj_id in sorted(objects):
        offsets[obj_id] = len(out)
        out += b"%d 0 obj\n" % obj_id + objects[obj_id] + b"\nendobj\n"
    xref = len(out)
    size = max(objects) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for obj_id in range(1, size):
        out += b"%010d 00000 n \n" % offsets[obj_id]
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref)
    return bytes(out)


def _one_page(*lines: tuple[float, float, str], **kwargs) -> bytes:
    return _raw_pdf([list(lines)], **kwargs)


class _Page:
    """Context manager exposing page-0 text for both pypdfium2 text APIs."""

    def __init__(self, data: bytes, page_index: int = 0) -> None:
        self._data, self._index = data, page_index

    def __enter__(self):
        self.document = pdfium.PdfDocument(self._data)
        self.page = self.document[self._index]
        self.text_page = self.page.get_textpage()
        return self

    def __exit__(self, *exc) -> None:
        self.text_page.close()
        self.page.close()
        self.document.close()

    @property
    def chars(self) -> int:
        return self.text_page.count_chars()

    @property
    def range_text(self) -> str:
        return self.text_page.get_text_range()

    @property
    def bounded_text(self) -> str:
        return self.text_page.get_text_bounded()

    def unicode_at(self, index: int) -> int:
        return pdfium_raw.FPDFText_GetUnicode(self.text_page, index)

    def text_index(self, index: int) -> int:
        return pdfium_raw.FPDFText_GetTextIndexFromCharIndex(self.text_page, index)

    def char_index(self, text_index: int) -> int:
        return pdfium_raw.FPDFText_GetCharIndexFromTextIndex(self.text_page, text_index)

    def is_hyphen(self, index: int) -> bool:
        return bool(pdfium_raw.FPDFText_IsHyphen(self.text_page, index))

    def is_generated(self, index: int) -> bool:
        return bool(pdfium_raw.FPDFText_IsGenerated(self.text_page, index))

    def box(self, index: int) -> tuple[float, float, float, float]:
        return self.text_page.get_charbox(index)


def _pymupdf_text(data: bytes) -> str:
    document = fitz.open(stream=data, filetype="pdf")
    try:
        return document[0].get_text()
    finally:
        document.close()


def _backend_text(data: bytes) -> str:
    """Adapter text of all pages, each without the final newline it must end in (Phase 2.9)."""
    result = Pypdfium2TextBackend().extract_text(data, filename="fidelity.pdf")
    for page in result.pages:
        assert page.text == "" or page.text.endswith("\n"), ascii(page.text)
    return "\n".join(page.text[:-1] if page.text else "" for page in result.pages)


HYPHEN_LINES = ((72, 700, "inter-"), (72, 680, "national"))
SOFT = {"~": "­"}


class TestIndexAndUnicodeAlignment:
    def test_ascii_indices_coincide_with_text_and_code_points(self) -> None:
        with _Page(_one_page((72, 700, "Hello well-known world"))) as page:
            assert page.chars == len(page.range_text) == 22
            assert page.range_text == page.bounded_text == "Hello well-known world"
            assert [page.text_index(i) for i in range(page.chars)] == list(range(22))

    def test_non_bmp_pdfium_chars_are_utf16_code_units_not_code_points(self) -> None:
        pdf = _one_page(
            (72, 700, "aXbYcZd"),
            overrides={X: "\U0001d465", Y: "\U0001f600", Z: "\U00010000"},
        )
        expected = "a\U0001d465b\U0001f600c\U00010000d"
        with _Page(pdf) as page:
            text = page.range_text

            assert text == page.bounded_text == expected
            assert len(text) == 7  # Python code points
            assert len(text.encode("utf-16-le")) // 2 == page.chars == 10  # UTF-16 units
            # each astral character is two PDFium chars (high + low surrogate) sharing one box
            assert [hex(page.unicode_at(i)) for i in (1, 2)] == ["0xd835", "0xdc65"]
            assert page.box(1) == page.box(2)
            assert [page.text_index(i) for i in range(10)] == list(range(10))

    def test_range_slice_inside_a_surrogate_pair_silently_drops_the_half(self) -> None:
        pdf = _one_page((72, 700, "aXbYc"), overrides={X: "\U0001d465", Y: "\U0001f600"})
        with _Page(pdf) as page:
            assert page.chars == 7
            assert page.text_page.get_text_range(1, 2) == "\U0001d465"
            assert page.text_page.get_text_range(1, 1) == ""
            assert page.text_page.get_text_range(2, 1) == ""
            assert page.text_page.get_text_range(2, 2) == "b"

    def test_explicit_u_fffe_char_is_excluded_from_range_but_kept_by_bounded(self) -> None:
        pdf = _one_page((72, 700, "a~b"), overrides={"~": "￾"})
        with _Page(pdf) as page:
            assert page.chars == 3
            assert page.range_text == "ab"
            assert page.bounded_text == "a￾b"
            assert page.unicode_at(1) == 0xFFFE
            assert [page.text_index(i) for i in range(3)] == [0, -1, 1]
            assert page.char_index(1) == 2  # text index 1 is char index 2: indices diverge
            assert len(page.box(1)) == 4  # the excluded char still has geometry

    def test_explicit_u0000_mapping_surfaces_as_fffe_without_hyphen_flag(self) -> None:
        pdf = _one_page((72, 700, "a~b"), overrides={"~": "\x00"})
        with _Page(pdf) as page:
            assert page.range_text == "a￾b"
            assert page.bounded_text == "ab"
            assert not any(page.is_hyphen(i) for i in range(page.chars))

    def test_combining_mark_is_its_own_pdfium_char_with_its_own_box(self) -> None:
        pdf = _one_page((72, 700, "e~"), overrides={"~": "́"})
        with _Page(pdf) as page:
            assert page.range_text == "é"
            assert page.chars == 2  # one grapheme cluster, two PDFium chars / code points
            assert page.box(0) != page.box(1)


class TestPersianFixtureIndexContract:
    def test_generated_characters_have_boxes_and_map_to_the_text(self) -> None:
        with _Page(_PERSIAN_FIXTURE.read_bytes()) as page:
            generated = [i for i in range(page.chars) if page.is_generated(i)]
            text = page.range_text

            assert page.chars == len(text) == 160
            assert len(generated) == 12
            assert sorted(text[i] for i in generated) == sorted(["\r"] * 3 + ["\n"] * 3 + [" "] * 6)
            for index in generated:
                left, bottom, right, top = page.box(index)
                assert left == right and bottom == top  # zero-size boxes
                assert page.text_index(index) == index

    def test_range_and_bounded_agree_and_backend_returns_that_text(self) -> None:
        data = _PERSIAN_FIXTURE.read_bytes()
        with _Page(data) as page:
            assert page.range_text == page.bounded_text
            expected = page.range_text

        # Phase 2.8: nothing on this page is outside the page box, so the adapter
        # returns PDFium's text with its generated CRLF turned into LF.
        assert "\r\n" in expected  # PDFium's generated line breaks are CRLF, not LF
        assert _backend_text(data) == expected.replace("\r\n", "\n")
        assert "\r" not in _backend_text(data)


class TestHyphenAndFffeMarker:
    def test_ordinary_visible_hyphen_is_preserved(self) -> None:
        pdf = _one_page((72, 700, "well-known"))
        with _Page(pdf) as page:
            assert page.range_text == page.bounded_text == "well-known"
        assert _pymupdf_text(pdf) == "well-known\n"

    def test_line_end_hyphen_becomes_marker_and_joins_lines_in_range_text(self) -> None:
        pdf = _one_page(*HYPHEN_LINES)
        with _Page(pdf) as page:
            assert page.range_text == "inter￾national"
            assert page.bounded_text == "inter\x02national"
            assert page.is_hyphen(5) and page.unicode_at(5) == 0x02
            assert not any(page.is_generated(i) for i in range(page.chars))  # CRLF is suppressed
            assert page.box(5)[2] > page.box(5)[0]  # the hyphen glyph geometry is retained
        assert _pymupdf_text(pdf) == "inter-\nnational\n"

    @pytest.mark.parametrize(
        "second_line",
        [(72, 680, "National"), (72, 680, "123"), (72, 600, "national"), (300, 680, "national")],
        ids=["uppercase", "digits", "paragraph-gap", "indented"],
    )
    def test_marker_does_not_depend_on_the_continuation_text(self, second_line) -> None:
        with _Page(_one_page((72, 700, "inter-"), second_line)) as page:
            assert page.range_text == "inter￾" + second_line[2]

    def test_soft_hyphen_mid_line_is_preserved_but_at_line_end_becomes_marker(self) -> None:
        with _Page(_one_page((72, 700, "inter~national"), overrides=SOFT)) as page:
            assert page.range_text == page.bounded_text == "inter­national"
        with _Page(_one_page((72, 700, "inter~"), (72, 680, "national"), overrides=SOFT)) as page:
            assert page.range_text == "inter￾national"
            assert page.is_hyphen(5)

    @pytest.mark.parametrize("hyphen", ["‐", "‑"])
    def test_other_dash_code_points_at_line_end_are_not_marked(self, hyphen: str) -> None:
        pdf = _one_page((72, 700, "inter~"), (72, 680, "national"), overrides={"~": hyphen})
        with _Page(pdf) as page:
            assert page.range_text == f"inter{hyphen}\r\nnational"
            assert not any(page.is_hyphen(i) for i in range(page.chars))

    def test_glyph_that_looks_like_hyphen_but_maps_to_minus_is_not_marked(self) -> None:
        pdf = _one_page(*HYPHEN_LINES, overrides={"-": "−"})
        with _Page(pdf) as page:
            assert page.range_text == "inter−\r\nnational"

    @pytest.mark.parametrize(
        "lines",
        [
            ((72, 700, "inter-"),),
            ((72, 700, "x -"), (72, 680, "5")),
            ((72, 700, "inter-"), (120, 700, "national")),
        ],
        ids=["last-line-on-page", "space-before-hyphen", "same-line-continuation"],
    )
    def test_hyphen_not_marked_when_no_wrapped_word_continues(self, lines) -> None:
        with _Page(_one_page(*lines)) as page:
            assert "￾" not in page.range_text
            assert not any(page.is_hyphen(i) for i in range(page.chars))

    def test_hyphen_at_page_boundary_is_kept_on_both_pages(self) -> None:
        pdf = _raw_pdf([[(72, 700, "inter-")], [(72, 700, "national")]])
        result = Pypdfium2TextBackend().extract_text(pdf, filename="two-pages.pdf")

        assert [page.text for page in result.pages] == ["inter-\n", "national\n"]

    def test_u_fffe_in_range_text_is_a_marker_only_in_the_hyphen_case(self) -> None:
        # Evidence for distinguishing sources: FPDFText_IsHyphen is set for the
        # hyphen marker and clear for the NUL-mapped char that also yields U+FFFE.
        with _Page(_one_page(*HYPHEN_LINES)) as hyphen_page:
            hyphen_fffe = [i for i, ch in enumerate(hyphen_page.range_text) if ch == "￾"]
            assert [hyphen_page.is_hyphen(i) for i in hyphen_fffe] == [True]
        with _Page(_one_page((72, 700, "a~b"), overrides={"~": "\x00"})) as nul_page:
            nul_fffe = [i for i, ch in enumerate(nul_page.range_text) if ch == "￾"]
            assert nul_fffe and not nul_page.is_hyphen(nul_fffe[0])


class TestLineEndHyphenRestoration:
    """Phase 2.6: the adapter rewrites only PDFium-flagged line-end hyphens."""

    NUL = {"~": "\x00"}
    FFFE = {"~": "￾"}

    def test_line_end_hyphen_becomes_hyphen_plus_newline_without_joining_words(self) -> None:
        pdf = _one_page(*HYPHEN_LINES)
        text = _backend_text(pdf)

        assert text == "inter-\nnational"
        assert "international" not in text
        assert "￾" not in text and "\x02" not in text
        assert text + "\n" == _pymupdf_text(pdf)  # same visible result as PyMuPDF here

    def test_every_line_end_hyphen_on_a_page_is_restored(self) -> None:
        pdf = _one_page((72, 700, "a well-"), (72, 686, "known and tele-"), (72, 672, "phone"))
        assert _backend_text(pdf) == "a well-\nknown and tele-\nphone"

    def test_soft_hyphen_at_line_end_is_restored_as_ascii_hyphen(self) -> None:
        # PDFium reports U+0002 for both '-' and U+00AD, so the original code
        # point is not recoverable; PyMuPDF keeps U+00AD here.
        pdf = _one_page((72, 700, "inter~"), (72, 680, "national"), overrides=SOFT)
        assert _backend_text(pdf) == "inter-\nnational"
        assert _pymupdf_text(pdf) == "inter\xad\nnational\n"

    def test_marker_followed_by_other_text_on_the_same_baseline_follows_pdfiums_line_decision(
        self,
    ) -> None:
        # PDFium flagged the hyphen (and suppressed its break) although a later
        # text object shares the baseline; the break is restored where PDFium
        # removed it, nowhere else.
        pdf = _one_page((72, 700, "inter-"), (200, 700, "x"), (72, 680, "national"))
        with _Page(pdf) as page:
            assert page.is_hyphen(5)
        assert _backend_text(pdf) == "inter-\nx\nnational"

    def test_mid_word_hyphen_is_unchanged(self) -> None:
        assert _backend_text(_one_page((72, 700, "well-known"))) == "well-known"

    @pytest.mark.parametrize("dash", ["‐", "‑", "−"], ids=["U+2010", "U+2011", "U+2212"])
    def test_other_dash_and_minus_code_points_are_not_converted(self, dash: str) -> None:
        pdf = _one_page((72, 700, "inter~"), (72, 680, "national"), overrides={"~": dash})
        assert _backend_text(pdf) == f"inter{dash}\nnational"

    def test_u_fffe_from_a_nul_mapped_glyph_is_not_replaced(self) -> None:
        assert _backend_text(_one_page((72, 700, "a~b"), overrides=self.NUL)) == "a￾b"

    def test_nul_mapped_glyph_next_to_a_hyphen_marker_is_not_confused_with_it(self) -> None:
        pdf = _one_page((72, 700, "a~b inter-"), (72, 680, "national"), overrides=self.NUL)
        assert _backend_text(pdf) == "a￾b inter-\nnational"

    def test_genuine_u_fffe_mapping_stays_dropped_by_pdfium_and_does_not_shift_the_repair(
        self,
    ) -> None:
        # Documented limitation: get_text_range() excludes a real U+FFFE, so
        # it cannot be recovered; the two excluded chars before the hyphen
        # shift char indices against text positions and the repair still lands
        # on the marker.
        assert _backend_text(_one_page((72, 700, "a~b"), overrides=self.FFFE)) == "ab"
        pdf = _one_page((72, 700, "a~b~ inter-"), (72, 680, "national"), overrides=self.FFFE)
        with _Page(pdf) as page:
            hyphen_char = next(i for i in range(page.chars) if page.is_hyphen(i))
            assert page.text_index(hyphen_char) == hyphen_char - 2
        assert _backend_text(pdf) == "ab inter-\nnational"

    @pytest.mark.parametrize(
        "pages",
        [
            [[(72, 700, "inter-")]],
            [[(72, 700, "inter-")], [(72, 700, "national")]],
        ],
        ids=["last-line", "end-of-page"],
    )
    def test_hyphen_that_pdfium_does_not_mark_gets_no_invented_newline(self, pages) -> None:
        result = Pypdfium2TextBackend().extract_text(_raw_pdf(pages), filename="end.pdf")
        assert result.pages[0].text == "inter-\n"  # only the page's final newline, nothing invented

    def test_astral_text_before_the_hyphen_is_not_corrupted(self) -> None:
        pdf = _one_page((72, 700, "aXb inter-"), (72, 680, "national"), overrides={X: "\U0001f600"})
        with _Page(pdf) as page:
            hyphen_char = next(i for i in range(page.chars) if page.is_hyphen(i))
            assert page.range_text.index("￾") == hyphen_char - 1  # code points lag UTF-16 units
        assert _backend_text(pdf) == "a\U0001f600b inter-\nnational"

    def test_ligature_expansion_before_the_hyphen_is_not_corrupted(self) -> None:
        pdf = _one_page((72, 700, "a3b inter-"), (72, 680, "national"), overrides={"3": "ﬃ"})
        assert _backend_text(pdf) == "affib inter-\nnational"

    def test_repair_runs_per_page(self) -> None:
        pdf = _raw_pdf(
            [
                [(72, 700, "inter-"), (72, 680, "national")],
                [(72, 700, "tele-"), (72, 680, "phone")],
            ]
        )
        result = Pypdfium2TextBackend().extract_text(pdf, filename="pages.pdf")
        assert [page.text for page in result.pages] == ["inter-\nnational\n", "tele-\nphone\n"]

    def test_persian_fixture_output_is_unchanged(self) -> None:
        result = Pypdfium2TextBackend().extract_text(
            _PERSIAN_FIXTURE.read_bytes(), filename="p.pdf"
        )
        with _Page(_PERSIAN_FIXTURE.read_bytes()) as page:
            # Same text; PDFium's generated CRLF became LF (Phase 2.8) and the page ends in a newline (Phase 2.9).
            assert result.pages[0].text == page.range_text.replace("\r\n", "\n") + "\n"

    @staticmethod
    def _fake_raw(*, char_index=3, hyphen=1, unicode=0x02, round_trip=3):
        from types import SimpleNamespace

        return SimpleNamespace(
            FPDFText_GetCharIndexFromTextIndex=lambda tp, i: char_index,
            FPDFText_IsHyphen=lambda tp, i: hyphen,
            FPDFText_GetUnicode=lambda tp, i: unicode,
            FPDFText_GetTextIndexFromCharIndex=lambda tp, i: round_trip,
        )

    def test_text_without_a_marker_is_returned_without_touching_pdfium(self) -> None:
        from deeptutor.utils.pdf_text import _restore_line_end_hyphens

        assert _restore_line_end_hyphens(None, None, "plain text") == "plain text"

    @pytest.mark.parametrize(
        "bad",
        [
            {"char_index": -1},
            {"hyphen": 0},
            {"hyphen": -1},
            {"unicode": 0x00},
            {"round_trip": 4},
        ],
        ids=["no-char", "not-flagged", "flag-error", "not-marker-codepoint", "no-round-trip"],
    )
    def test_marker_is_left_alone_unless_every_pdfium_check_agrees(self, bad) -> None:
        from deeptutor.utils.pdf_text import _restore_line_end_hyphens

        text = "abc￾d"
        assert _restore_line_end_hyphens(self._fake_raw(**bad), None, text) == text
        assert _restore_line_end_hyphens(self._fake_raw(), None, text) == "abc-\nd"

    def test_marker_with_no_text_after_it_gets_no_newline(self) -> None:
        from deeptutor.utils.pdf_text import _restore_line_end_hyphens

        assert _restore_line_end_hyphens(self._fake_raw(), None, "abc￾") == "abc-"

    def test_text_positions_are_utf16_units_not_code_points(self) -> None:
        from types import SimpleNamespace

        from deeptutor.utils.pdf_text import _restore_line_end_hyphens

        seen: list[int] = []
        raw = SimpleNamespace(
            FPDFText_GetCharIndexFromTextIndex=lambda tp, i: seen.append(i) or i,
            FPDFText_IsHyphen=lambda tp, i: 1,
            FPDFText_GetUnicode=lambda tp, i: 0x02,
            FPDFText_GetTextIndexFromCharIndex=lambda tp, i: i,
        )
        _restore_line_end_hyphens(raw, None, "\U0001f600￾x")
        assert seen == [2]

    def test_handles_are_closed_when_the_repair_itself_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        created: list[object] = []
        original_get_page = pdfium.PdfDocument.get_page
        original_get_textpage = pdfium.PdfPage.get_textpage

        def spy_get_page(self, index):
            page = original_get_page(self, index)
            created.extend([self, page])
            return page

        def spy_get_textpage(self, *args, **kwargs):
            text_page = original_get_textpage(self, *args, **kwargs)
            created.append(text_page)
            return text_page

        def failing_is_hyphen(*args):
            raise RuntimeError("simulated hyphen lookup failure")

        monkeypatch.setattr(pdfium.PdfDocument, "get_page", spy_get_page)
        monkeypatch.setattr(pdfium.PdfPage, "get_textpage", spy_get_textpage)
        monkeypatch.setattr(pdfium_raw, "FPDFText_IsHyphen", failing_is_hyphen)

        with pytest.raises(PdfTextExtractionError, match="page 1"):
            Pypdfium2TextBackend().extract_text(_one_page(*HYPHEN_LINES), filename="fail.pdf")

        assert len(created) == 3
        assert all(obj.raw is None for obj in created)


class TestLigaturesAndSharedBoxes:
    PDF_OVERRIDES = {
        "1": "ﬁ",
        "2": "ﬀ",
        "3": "ﬃ",
        "4": "fi",
        "5": "ﬆ",
        "7": "ﻼ",
        "8": "ﭐ",
    }

    @pytest.mark.parametrize(
        ("carrier", "expected", "pdfium_chars"),
        [
            ("1", "fi", 2),  # U+FB01
            ("2", "ff", 2),  # U+FB00
            ("3", "ffi", 3),  # U+FB03
            ("4", "fi", 2),  # two-code-point ToUnicode string, not a ligature code point
            ("5", "st", 2),  # U+FB06
            ("7", "لا", 2),  # Arabic presentation form U+FEFC
        ],
    )
    def test_one_glyph_yields_several_pdfium_chars_sharing_one_box(
        self, carrier: str, expected: str, pdfium_chars: int
    ) -> None:
        with _Page(_one_page((72, 700, f"a{carrier}b"), overrides=self.PDF_OVERRIDES)) as page:
            assert page.range_text == f"a{expected}b" == page.bounded_text
            assert page.chars == pdfium_chars + 2
            shared = {page.box(i) for i in range(1, 1 + pdfium_chars)}
            assert len(shared) == 1
            assert page.box(0) not in shared and page.box(1 + pdfium_chars) not in shared

    def test_arabic_presentation_form_is_normalized_to_base_letter(self) -> None:
        with _Page(_one_page((72, 700, "a8b"), overrides=self.PDF_OVERRIDES)) as page:
            assert page.range_text == "aٱb"

    def test_two_separate_glyphs_f_and_i_have_distinct_boxes(self) -> None:
        with _Page(_one_page((72, 700, "afib"))) as page:
            assert page.range_text == "afib"
            assert page.box(1) != page.box(2)

    def test_pymupdf_preserves_the_ligature_code_point(self) -> None:
        pdf = _one_page((72, 700, "a1b"), overrides=self.PDF_OVERRIDES)
        assert _pymupdf_text(pdf) == "aﬁb\n"


class TestRangeVersusBoundedContract:
    @pytest.mark.parametrize(
        "kwargs",
        [{}, {"rotate": 180}, {"rotate": 270}, {"mediabox": (100, 100, 500, 900)}],
        ids=["upright", "rotate-180", "rotate-270", "offset-mediabox"],
    )
    def test_equal_on_in_page_text_in_top_to_bottom_order(self, kwargs) -> None:
        pdf = _one_page((172, 800, "on the page"), (172, 780, "second line"), **kwargs)
        with _Page(pdf) as page:
            assert page.range_text == page.bounded_text == "on the page\r\nsecond line"

    def test_rotate_90_reverses_line_order_in_pdfium_but_not_in_pymupdf(self) -> None:
        # Observed ordering difference on a synthetic page, independent of
        # content-stream order; the cause inside PDFium is not established.
        lines = ((172, 800, "line one"), (172, 780, "line two"), (172, 760, "line three"))
        for ordered in (lines, (lines[2], lines[0], lines[1])):
            pdf = _one_page(*ordered, rotate=90)
            with _Page(pdf) as page:
                assert page.range_text == page.bounded_text == "line three\r\nline two\r\nline one"
        assert _pymupdf_text(_one_page(*lines, rotate=90)) == "line one\nline two\nline three\n"

    @pytest.mark.parametrize(
        ("pdf_kwargs", "lines", "bounded"),
        [
            ({}, ((72, 700, "in page"), (700, 700, "off page")), "in page "),
            ({}, ((72, 700, "in page"), (72, -50, "below")), "in page"),
            (
                {"cropbox": (0, 0, 300, 842)},
                ((72, 700, "left half"), (400, 700, "right half")),
                "left half ",
            ),
        ],
        ids=["right-of-page", "below-page", "outside-cropbox"],
    )
    def test_range_includes_clipped_text_that_bounded_pymupdf_and_the_backend_exclude(
        self, pdf_kwargs, lines, bounded
    ) -> None:
        pdf = _one_page(*lines, **pdf_kwargs)
        hidden_word = lines[1][2].split()[0]
        with _Page(pdf) as page:
            assert page.bounded_text == bounded
            assert len(page.range_text) > len(page.bounded_text)
            assert hidden_word in page.range_text
        assert hidden_word not in _pymupdf_text(pdf)
        # Phase 2.8: the adapter filters the raw range text to the visible page
        # (before, it returned the hidden word).
        assert hidden_word not in _backend_text(pdf)
        assert _backend_text(pdf) + "\n" == _pymupdf_text(pdf)

    def test_bounded_keeps_raw_hyphen_marker_and_pdfium_crlf(self) -> None:
        with _Page(_one_page(*HYPHEN_LINES)) as page:
            assert page.bounded_text == "inter\x02national"
        with _Page(_one_page((72, 700, "one"), (72, 680, "two"))) as page:
            assert page.range_text == page.bounded_text == "one\r\ntwo"

    def test_backend_returns_non_bmp_text_intact(self) -> None:
        pdf = _one_page(
            (72, 700, "aXbYcZd"), overrides={X: "\U0001d465", Y: "\U0001f600", Z: "\U00010000"}
        )
        assert _backend_text(pdf) == "a\U0001d465b\U0001f600c\U00010000d"
        assert _pymupdf_text(pdf) == "a\U0001d465b\U0001f600c\U00010000d\n"


class TestBackendCleanupAfterRealFailures:
    def test_all_handles_closed_when_text_extraction_fails_on_a_later_page(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        created: list[object] = []
        original_get_page = pdfium.PdfDocument.get_page
        original_get_textpage = pdfium.PdfPage.get_textpage
        original_get_text_range = pdfium.PdfTextPage.get_text_range
        calls = {"n": 0}

        def spy_get_page(self, index):
            page = original_get_page(self, index)
            created.extend([self, page])
            return page

        def spy_get_textpage(self, *args, **kwargs):
            text_page = original_get_textpage(self, *args, **kwargs)
            created.append(text_page)
            return text_page

        def failing_get_text_range(self, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated extraction failure")
            return original_get_text_range(self, *args, **kwargs)

        monkeypatch.setattr(pdfium.PdfDocument, "get_page", spy_get_page)
        monkeypatch.setattr(pdfium.PdfPage, "get_textpage", spy_get_textpage)
        monkeypatch.setattr(pdfium.PdfTextPage, "get_text_range", failing_get_text_range)
        pdf = _raw_pdf([[(72, 700, "one")], [(72, 700, "two")], [(72, 700, "three")]])

        with pytest.raises(PdfTextExtractionError, match="page 2"):
            Pypdfium2TextBackend().extract_text(pdf, filename="fail.pdf")

        assert calls["n"] == 2
        assert len(created) >= 5
        assert all(obj.raw is None for obj in created)


class TestPhase28MappingUnderFiltering:
    """Phase 2.8: the visibility filter keeps text positions, char indices and hyphen flags aligned."""

    CROP = (
        0,
        500,
        595,
        842,
    )  # keeps y >= 500; the second text line of these pages (y=300) is cropped out
    NUL = {"~": "\x00"}
    FFFE = {"~": "￾"}

    def test_astral_characters_survive_with_text_dropped_around_them(self) -> None:
        pdf = _one_page(
            (72, 700, "aXb"), (72, 300, "cXd"), overrides={X: "\U0001f600"}, cropbox=self.CROP
        )

        assert _backend_text(pdf) == "a\U0001f600b"
        assert _backend_text(pdf) + "\n" == _pymupdf_text(pdf)

    def test_a_multi_character_expansion_is_filtered_as_part_of_its_line(self) -> None:
        pdf = _one_page((72, 700, "a3b"), (72, 300, "c3d"), overrides={"3": "ﬃ"}, cropbox=self.CROP)

        assert _backend_text(pdf) == "affib"  # PDFium expands the ligature; PyMuPDF keeps U+FB03

    def test_excluded_genuine_u_fffe_shifts_positions_but_not_the_filter(self) -> None:
        assert (
            _backend_text(
                _one_page(
                    (72, 700, "a~b"), (72, 300, "c~d"), overrides=self.FFFE, cropbox=self.CROP
                )
            )
            == "ab"
        )
        pdf = _one_page(
            (72, 700, "a~b~ inter-"),
            (72, 680, "national"),
            (72, 300, "c~d"),
            overrides=self.FFFE,
            cropbox=self.CROP,
        )
        assert _backend_text(pdf) == "ab inter-\nnational"

    def test_u_fffe_from_a_nul_mapped_glyph_is_not_taken_for_a_hyphen_marker(self) -> None:
        pdf = _one_page((72, 700, "a~b"), (72, 300, "c~d"), overrides=self.NUL, cropbox=self.CROP)

        assert _backend_text(pdf) == "a\ufffeb"

    @pytest.mark.parametrize(
        ("crop", "expected"),
        [
            ((0, 600, 595, 842), "a\ufffeb inter-\nnational"),  # both lines visible
            ((0, 695, 595, 842), "a\ufffeb inter-"),  # the line after the hyphen is cropped away
            (
                (0, 660, 595, 692),
                "national",
            ),  # the hyphen line, with the NUL glyph, is cropped away
        ],
        ids=["both-lines", "next-line-cropped", "hyphen-line-cropped"],
    )
    def test_a_nul_glyph_and_a_flagged_hyphen_on_one_line_are_told_apart_under_cropping(
        self, crop, expected
    ) -> None:
        pdf = _one_page(
            (72, 700, "a~b inter-"), (72, 680, "national"), overrides=self.NUL, cropbox=crop
        )

        assert _backend_text(pdf) == expected

    def test_pages_of_one_document_are_filtered_on_their_own(self) -> None:
        pdf = _raw_pdf(
            [
                [(100, 700, "A1"), (100, 300, "B1")],
                [(100, 700, "inter-"), (100, 680, "national"), (100, 300, "B2")],
            ],
            cropbox=self.CROP,
        )
        result = Pypdfium2TextBackend().extract_text(pdf, filename="two.pdf")

        assert [page.text for page in result.pages] == ["A1\n", "inter-\nnational\n"]
        assert all("\r" not in page.text for page in result.pages)


class TestPhase29HyphenAndMappingRegression:
    """Phase 2.9: the bounded-text proof and the stricter failure policy leave Phase 2.6 untouched."""

    NUL = {"~": "\x00"}
    FFFE = {"~": "￾"}
    CROP = (0, 500, 595, 842)

    CASES = [
        ("visible-flagged-hyphen", (HYPHEN_LINES, {}), "inter-\nnational\n"),
        (
            "same-baseline-continuation",
            (((72, 700, "inter-"), (200, 700, "x"), (72, 680, "national")), {}),
            "inter-\nx\nnational\n",
        ),
        ("unflagged-visible-hyphen", (((72, 700, "well-known"),), {}), "well-known\n"),
        ("trailing-hyphen-on-the-last-line", (((72, 700, "inter-"),), {}), "inter-\n"),
        (
            "nul-mapped-u-fffe-before-a-hyphen",
            (((72, 700, "a~b inter-"), (72, 680, "national")), {"overrides": NUL}),
            "a\ufffeb inter-\nnational\n",
        ),
        (
            "genuine-u-fffe-before-a-hyphen",
            (((72, 700, "a~b~ inter-"), (72, 680, "national")), {"overrides": FFFE}),
            "ab inter-\nnational\n",
        ),
        (
            "astral-text-before-a-hyphen",
            (((72, 700, "aXb inter-"), (72, 680, "national")), {"overrides": {X: "\U0001f600"}}),
            "a\U0001f600b inter-\nnational\n",
        ),
        (
            "ligature-before-a-hyphen",
            (((72, 700, "a3b inter-"), (72, 680, "national")), {"overrides": {"3": "ﬃ"}}),
            "affib inter-\nnational\n",
        ),
        (
            "soft-hyphen-at-line-end",
            (HYPHEN_LINES, {"overrides": {"-": "\xad"}}),
            "inter-\nnational\n",
        ),
        (
            "hyphen-with-the-next-line-cropped",
            (HYPHEN_LINES, {"cropbox": (0, 695, 595, 842)}),
            "inter-\n",
        ),
        ("hyphen-line-cropped-out", (HYPHEN_LINES, {"cropbox": (0, 660, 595, 692)}), "national\n"),
        (
            "hyphen-with-both-lines-visible-under-a-crop",
            (HYPHEN_LINES, {"cropbox": (0, 600, 595, 842)}),
            "inter-\nnational\n",
        ),
        (
            "rotate-90-keeps-pdfiums-order-and-has-no-flag",
            (HYPHEN_LINES, {"rotate": 90}),
            "national\ninter-\n",
        ),
    ]

    @pytest.mark.parametrize(
        ("lines_and_kwargs", "expected"),
        [case[1:] for case in CASES],
        ids=[case[0] for case in CASES],
    )
    def test_text_is_exact_and_identical_with_and_without_the_bounded_proof(
        self, monkeypatch, lines_and_kwargs, expected
    ) -> None:
        import deeptutor.utils.pdf_text as pdf_text

        lines, kwargs = lines_and_kwargs
        pdf = _one_page(*lines, **kwargs)
        with_proof = Pypdfium2TextBackend().extract_text(pdf, filename="h.pdf").pages[0].text
        monkeypatch.setattr(pdf_text, "_all_text_inside", lambda *args: False)
        without_proof = Pypdfium2TextBackend().extract_text(pdf, filename="h.pdf").pages[0].text

        assert with_proof == without_proof == expected

    def test_a_hidden_flagged_hyphen_is_never_emitted_whichever_path_runs(self) -> None:
        pdf = _one_page(*HYPHEN_LINES, cropbox=(0, 660, 595, 692))

        assert "-" not in _backend_text(pdf)
        assert _backend_text(pdf) + "\n" == _pymupdf_text(pdf)

    def test_empty_and_fully_hidden_pages_have_no_text_and_do_not_disturb_other_pages(self) -> None:
        pdf = _raw_pdf(
            [[(72, 300, "hidden")], [(72, 700, "inter-"), (72, 680, "national")], []],
            cropbox=self.CROP,
        )
        result = Pypdfium2TextBackend().extract_text(pdf, filename="mixed.pdf")

        assert [page.text for page in result.pages] == ["", "inter-\nnational\n", ""]
        assert [page.page_number for page in result.pages] == [1, 2, 3]

    def test_a_page_whose_filter_cannot_be_trusted_fails_the_document_with_the_existing_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(pdfium_raw, "FPDFText_GetCharBox", lambda *args: 0)
        pdf = _one_page((72, 700, "inside"), (900, 700, "outside"))

        with pytest.raises(PdfTextExtractionError, match="page 1"):
            Pypdfium2TextBackend().extract_text(pdf, filename="untrusted.pdf")
