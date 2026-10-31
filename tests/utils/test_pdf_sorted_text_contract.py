"""Phase 3.7 audit: what "sorted" PDF text means today, and why the boundary must not claim it.

``source_pages.build_pdf_documents`` and ``lesson_evidence._enrich_pages`` read text with
PyMuPDF ``Page.get_text(sort=True)``.  In the installed PyMuPDF (2.0, MuPDF 1.28.5) that call is
``pymupdf.utils.get_sorted_text``: a *word-level layout reconstruction* (words ordered by bottom
edge then left edge, grouped into lines with a 3 pt tolerance, ordered left-to-right inside a
line, horizontal gaps turned into runs of spaces, vertical gaps into up to five extra blank
lines, no trailing newline).  It is not a reordering of the default text, and it is not the
order PDFium returns.

These tests are characterization tests of the installed engines on deterministic, in-memory
PDFs.  They record observed behavior, including known limits (two columns, Persian, ``/Rotate
90``); they do not endorse it.  They were written so the shared boundary could not claim a
"sorted" mode before an explicit contract existed; Phase 3.9 added that contract
(``PdfTextOrder``, tested in ``test_pdf_text_order.py``) and they still pin what the sorted
text is.  PDFs are generated with PyMuPDF
``insert_text`` (ASCII) or taken from the existing Persian fixture; nothing is downloaded.
"""

from __future__ import annotations

from collections import Counter
import inspect
import io
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.utils.pdf_text import PyMuPDFTextBackend, Pypdfium2TextBackend

fitz = pytest.importorskip("fitz")
pytest.importorskip("pypdfium2")

_PERSIAN_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "pdf_text" / "persian_mixed.pdf"
)

LEFT = ["LEFT HEADING", "Left paragraph line one.", "Left paragraph line two."]
RIGHT = ["RIGHT HEADING", "Right paragraph line one.", "Right paragraph line two."]


def _build(items, *, rotate: int = 0, cropbox=None) -> bytes:
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    for position, text, size in items:
        page.insert_text(position, text, fontsize=size)
    if cropbox:
        page.set_cropbox(fitz.Rect(*cropbox))
    if rotate:
        page.set_rotation(rotate)
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def _lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


def _default(data: bytes) -> str:
    with fitz.open(stream=data, filetype="pdf") as document:
        return document[0].get_text()


def _sorted(data: bytes) -> str:
    with fitz.open(stream=data, filetype="pdf") as document:
        return document[0].get_text(sort=True)


def _pymupdf_backend(data: bytes) -> str:
    return PyMuPDFTextBackend().extract_text(data, filename="x.pdf").pages[0].text


def _pdfium_backend(data: bytes) -> str:
    return Pypdfium2TextBackend().extract_text(data, filename="x.pdf").pages[0].text


def _shuffled_blocks() -> bytes:
    # Known y positions: A (100) above B (200) above C (300) above D (400); stream order C, A, D, B.
    return _build(
        [
            ((72, 300), "Block C third", 11),
            ((72, 100), "Block A first", 11),
            ((72, 400), "Block D fourth", 11),
            ((72, 200), "Block B second", 11),
        ]
    )


BLOCKS_VISUAL = ["Block A first", "Block B second", "Block C third", "Block D fourth"]
BLOCKS_STREAM = ["Block C third", "Block A first", "Block D fourth", "Block B second"]


def _detached_heading() -> bytes:
    # The paragraph is first in the content stream; the heading is above it on the page.
    return _build(
        [
            ((72, 420), "Paragraph body text that explains the heading.", 11),
            ((72, 80), "DETACHED HEADING", 18),
        ]
    )


def _two_columns_shuffled() -> bytes:
    items = [
        ((72, 96), LEFT[0], 11),
        ((72, 120), LEFT[1], 11),
        ((72, 136), LEFT[2], 11),
        ((320, 96), RIGHT[0], 11),
        ((320, 120), RIGHT[1], 11),
        ((320, 136), RIGHT[2], 11),
    ]
    return _build([items[i] for i in (3, 5, 0, 2, 4, 1)])


class TestKnownVisualOrderSeparatesTheMethods:
    def test_a_natural_single_column_page_is_the_control_all_methods_agree(self) -> None:
        data = _build(
            [
                ((72, 80), "Chapter One Heading", 18),
                ((72, 120), "First paragraph sentence one.", 11),
                ((72, 136), "First paragraph sentence two.", 11),
            ]
        )
        expected = [
            "Chapter One Heading",
            "First paragraph sentence one.",
            "First paragraph sentence two.",
        ]

        for text in (_default(data), _sorted(data), _pymupdf_backend(data), _pdfium_backend(data)):
            assert _lines(text) == expected

    @pytest.mark.parametrize(
        ("factory", "visual", "stream"),
        [
            (_shuffled_blocks, BLOCKS_VISUAL, BLOCKS_STREAM),
            (
                _detached_heading,
                ["DETACHED HEADING", "Paragraph body text that explains the heading."],
                ["Paragraph body text that explains the heading.", "DETACHED HEADING"],
            ),
        ],
        ids=["shuffled-blocks", "detached-heading"],
    )
    def test_only_sort_true_recovers_the_known_vertical_order_when_the_stream_is_shuffled(
        self, factory, visual: list[str], stream: list[str]
    ) -> None:
        data = factory()

        assert _lines(_sorted(data)) == visual
        # Content-stream order: PyMuPDF default, its adapter and the PDFium adapter all keep it.
        assert _lines(_default(data)) == stream
        assert _lines(_pymupdf_backend(data)) == stream
        assert _lines(_pdfium_backend(data)) == stream

    def test_known_limit_no_available_method_reads_two_columns_column_by_column(self) -> None:
        data = _two_columns_shuffled()
        column_major = LEFT + RIGHT

        assert _lines(_default(data)) != column_major
        assert _lines(_pdfium_backend(data)) != column_major
        sorted_lines = _lines(_sorted(data))
        assert sorted_lines != column_major
        # sort=True interleaves the columns: one output line carries both headings.
        assert any("LEFT HEADING" in line and "RIGHT HEADING" in line for line in sorted_lines)


class TestSortTrueIsNotAPureReordering:
    def test_content_characters_match_but_whitespace_does_not(self) -> None:
        data = _build(
            [
                ((72, 100), "0", 11),
                ((72, 130), "---", 11),
                ((72, 160), "[1]", 11),
                ((72, 190), "a  b   c", 11),
            ]
        )
        default, ordered, pdfium = _default(data), _sorted(data), _pdfium_backend(data)

        def ink(text: str) -> Counter[str]:
            return Counter(ch for ch in text if not ch.isspace())

        assert ink(default) == ink(ordered) == ink(pdfium)  # same words, identifiers, punctuation
        assert "a  b   c" in default  # PyMuPDF default keeps the authored space runs
        assert "a  b   c" not in ordered  # sorted text is rebuilt from words and gaps
        assert "a b c" in pdfium  # PDFium's text range collapses them
        assert default.endswith("\n") and pdfium.endswith("\n")
        assert not ordered.endswith("\n")  # get_sorted_text has no trailing newline
        assert "\n\n" in ordered  # vertical gaps become blank lines; default has none
        assert "\n\n" not in default

    def test_sorted_text_is_not_a_permutation_of_default_lines(self) -> None:
        # Two authored lines far apart: the sorted string is longer than the default one
        # because the gap is rendered as blank lines, so a text offset in one is not an offset in the other.
        data = _build([((72, 100), "TOP LINE", 11), ((72, 600), "BOTTOM LINE", 11)])

        assert _sorted(data) != _default(data)
        assert len(_sorted(data)) > len(_default(data).strip())
        assert _lines(_sorted(data)) == _lines(_default(data)) == ["TOP LINE", "BOTTOM LINE"]


class TestPersianAndRotationLimits:
    @staticmethod
    def _positions(text: str, tokens: list[str]) -> list[int]:
        line = next(line for line in text.splitlines() if tokens[0] in line)
        words = line.split()
        return [words.index(token) for token in tokens]

    def test_known_limit_sort_true_returns_persian_words_in_visual_not_logical_order(self) -> None:
        # Logical order of the first line is: این، یک، آزمون, ... (right to left on the page).
        data = _PERSIAN_FIXTURE.read_bytes()
        logical = ["این", "یک", "آزمون"]

        assert self._positions(_default(data), logical) == sorted(
            self._positions(_default(data), logical)
        )
        assert self._positions(_pdfium_backend(data), logical) == sorted(
            self._positions(_pdfium_backend(data), logical)
        )
        visual = self._positions(_sorted(data), logical)
        assert visual == sorted(
            visual, reverse=True
        )  # left-to-right on the page = reversed logical order

    @pytest.mark.parametrize("rotate", [0, 90, 180, 270])
    def test_sort_true_keeps_top_to_bottom_under_page_rotation_while_pdfium_reverses_at_90(
        self, rotate: int
    ) -> None:
        data = _build(
            [
                ((100, 100), "LINE ONE", 12),
                ((100, 120), "LINE TWO", 12),
                ((100, 140), "LINE THREE", 12),
            ],
            rotate=rotate,
        )
        upright = ["LINE ONE", "LINE TWO", "LINE THREE"]

        assert _lines(_sorted(data)) == upright
        assert _lines(_default(data)) == upright
        # Unresolved since Phase 2.5: /Rotate 90 makes PDFium return the lines bottom-first.
        assert _lines(_pdfium_backend(data)) == (upright[::-1] if rotate == 90 else upright)


class TestVisiblePageFilteringHoldsForEveryMethod:
    def test_off_page_text_is_excluded_by_sorted_and_by_both_adapters(self) -> None:
        data = _build(
            [
                ((50, 100), "VISIBLE-TOP", 12),
                ((50, 300), "VISIBLE-MID", 12),
                ((50, 700), "OFFPAGE-BOTTOM", 12),
            ],
            cropbox=(0, 0, 595, 400),
        )

        for text in (_sorted(data), _pymupdf_backend(data), _pdfium_backend(data)):
            assert "VISIBLE-TOP" in text and "VISIBLE-MID" in text
            assert "OFFPAGE" not in text


class TestTheBoundaryDoesNotClaimSortedOutput:
    @pytest.mark.parametrize("backend", [PyMuPDFTextBackend, Pypdfium2TextBackend])
    def test_extract_text_has_only_the_explicit_order_selector(self, backend) -> None:
        parameters = list(inspect.signature(backend.extract_text).parameters)

        # Phase 3.8 added page selection; Phase 3.9 added the explicit ``order`` keyword
        # (default CONTENT_STREAM).  No second, implicit way to ask for sorted text exists.
        assert parameters == ["self", "data", "filename", "pages", "order"]
        assert not {"sort", "reading_order", "layout"} & set(parameters)
        assert (
            inspect.signature(backend.extract_text).parameters["order"].default == "content_stream"
        )

    @pytest.mark.parametrize("backend", [PyMuPDFTextBackend, Pypdfium2TextBackend])
    def test_both_adapters_return_content_stream_order_never_sorted_order(self, backend) -> None:
        text = backend().extract_text(_shuffled_blocks(), filename="x.pdf").pages[0].text

        assert _lines(text) == BLOCKS_STREAM
        assert _lines(text) != BLOCKS_VISUAL


class TestSortedReadersShareOneTextDefinition:
    """``_enrich_pages`` finds an indexed chunk inside the page text with ``parsed in native``.

    The chunk comes from ``build_pdf_documents`` (index time).  Both must therefore produce the
    same page text; migrating only one of them silently changes the branch taken.
    """

    @staticmethod
    def _index_and_enrich(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, enrich_with_default: bool
    ):
        pytest.importorskip("llama_index.core")
        import pymupdf

        from deeptutor.learning import lesson_evidence as lessons
        from deeptutor.services.rag.source_pages import build_pdf_documents

        raw = tmp_path / "kb" / "raw"
        raw.mkdir(parents=True)
        path = raw / "order.pdf"
        path.write_bytes(_shuffled_blocks())
        parsed = SimpleNamespace(
            markdown="", blocks=None, asset_dir=None, engine="native_pdf", parser_signature="v"
        )
        documents = build_pdf_documents(path, parsed, tmp_path / "kb")
        indexed = documents[0].text
        # A chunk that spans the first two blocks of the indexed text, as a splitter chunk would.
        chunk = indexed[: indexed.index("second") + len("second")]

        if enrich_with_default:
            original = pymupdf.Page.get_text
            monkeypatch.setattr(pymupdf.Page, "get_text", lambda self, *a, **k: original(self))
        monkeypatch.setattr(lessons, "resolve_source", lambda ref: path)
        candidate = {
            "ref": {
                "kb_ref": "kb",
                "document_key": "order.pdf",
                "source_digest": "0" * 64,
                "page_index": 0,
            },
            "text": chunk,
        }
        return indexed, chunk, lessons._enrich_pages([candidate])[0]["text"], path

    def test_index_text_and_enrichment_text_are_the_same_string_today(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        indexed, chunk, enriched, _ = self._index_and_enrich(
            tmp_path, monkeypatch, enrich_with_default=False
        )

        assert chunk in indexed
        assert enriched == indexed  # the hit is found in the page text; nothing is appended
        assert enriched.count(chunk) == 1

    def test_changing_only_the_enrichment_reader_makes_the_hit_miss_and_appends_the_page(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        indexed, chunk, enriched, path = self._index_and_enrich(
            tmp_path, monkeypatch, enrich_with_default=True
        )
        with fitz.open(path) as document:
            unsorted_page = document[0].get_text().strip()

        assert chunk not in unsorted_page
        # The OCR-merge branch runs instead: indexed chunk, then the other representation of the page.
        assert enriched == chunk + "\n" + unsorted_page
        assert enriched != indexed
