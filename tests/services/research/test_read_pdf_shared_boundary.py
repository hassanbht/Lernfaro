"""Phase 3.6 pilot: ``read_pdf`` takes its page text from the shared PDF text boundary.

``deeptutor.utils.pdf_text`` (``get_pdf_text_backend()``) decides which text is
visible; ``read_pdf`` keeps PyMuPDF only for the page count and for rendering
(figure pages), which are not migrated.  All PDFs are generated in memory.

Observation only (not a contract): for the default PyMuPDF backend the page text is
the same ``page.get_text()`` the reader used to call itself, so the parity tests below
compare against that call.
"""

from __future__ import annotations

import io

import pytest

from deeptutor.services.research.primitives import ResearchError, read_pdf

fitz = pytest.importorskip("fitz")

_VISIBLE = "VISIBLESENTINEL"
_OFF_PAGE = "OFFPAGESENTINEL"


def _pdf(*page_texts: str) -> bytes:
    doc = fitz.open()
    for text in page_texts:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=12)
    return doc.tobytes()


def _cropped_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 100), _VISIBLE, fontsize=12)
    page.insert_text((50, 700), _OFF_PAGE, fontsize=12)
    page.set_cropbox(fitz.Rect(0, 0, 595, 400))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _encrypted_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), _VISIBLE)
    return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")


def _direct_page_texts(data: bytes) -> list[str]:
    with fitz.open(stream=data, filetype="pdf") as doc:
        return [page.get_text() for page in doc]


class _FakeBackend:
    """A backend double: records calls and returns fixed text per page."""

    name = "fake"

    def __init__(self, texts: list[str]) -> None:
        self.texts = texts
        self.calls = 0
        self.requests: list[tuple[int, ...] | None] = []  # the ``pages=`` of every call

    def extract_text(self, data: bytes, *, filename: str = "", pages=None):
        from deeptutor.utils.pdf_text import PdfTextPage, PdfTextResult

        self.calls += 1
        self.requests.append(None if pages is None else tuple(pages))
        numbers = range(1, len(self.texts) + 1) if pages is None else pages
        return PdfTextResult(
            pages=tuple(PdfTextPage(page_number=n, text=self.texts[n - 1]) for n in numbers),
            total_pages=len(self.texts),
        )


def _use_backend(monkeypatch: pytest.MonkeyPatch, backend: object) -> None:
    from deeptutor.utils import pdf_text

    monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: backend)


class TestOutputContractIsPreserved:
    def test_a_single_page_pdf(self) -> None:
        data = _pdf("Hello research")

        result, images = read_pdf(data, None, False)

        assert result["pages"] == [
            {"page": 1, "text": _direct_page_texts(data)[0], "text_truncated": False}
        ]
        assert "Hello research" in result["pages"][0]["text"]
        assert result["total_pages"] == 1
        assert result["text_status"] == "extracted"
        assert result["partial"] is False
        assert result["rendered_pages"] == [] and images == []

    def test_multi_page_numbering_order_and_selection(self) -> None:
        data = _pdf("alpha", "bravo", "charlie", "")

        everything, _ = read_pdf(data, None, False)
        chosen, _ = read_pdf(data, [3, 1, 3], False)

        assert [row["page"] for row in everything["pages"]] == [1, 2, 3, 4]
        assert [row["text"] for row in everything["pages"]] == _direct_page_texts(data)
        assert [row["page"] for row in chosen["pages"]] == [3, 1]  # request order, de-duplicated
        assert "charlie" in chosen["pages"][0]["text"] and "alpha" in chosen["pages"][1]["text"]
        assert chosen["partial"] is True  # only some pages were read

    def test_a_textless_pdf_stays_unknown(self) -> None:
        result, _ = read_pdf(_pdf("", ""), [2], False)

        assert result["pages"] == [{"page": 2, "text": "", "text_truncated": False}]
        assert result["text_status"] == "no_extractable_text"
        assert result["partial"] is True

    @pytest.mark.parametrize("content", ["0", "7", "E=mc2 (1)", "a < b & c > d", "---", "[1]"])
    def test_short_punctuated_and_formula_text_is_unchanged(self, content: str) -> None:
        data = _pdf(content)

        result, _ = read_pdf(data, None, False)

        assert result["pages"][0]["text"] == _direct_page_texts(data)[0]
        assert content in result["pages"][0]["text"]

    def test_truncation_and_the_document_text_budget(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # 10 pages of 5,000 characters: 4,000 each, then the 36,000 total budget runs out.
        _use_backend(monkeypatch, _FakeBackend(["x" * 5000] * 10))

        result, _ = read_pdf(_pdf(*[""] * 10), list(range(1, 11)), False)

        lengths = [len(row["text"]) for row in result["pages"]]
        assert lengths == [4000] * 9 + [0]
        assert all(row["text_truncated"] for row in result["pages"])
        assert result["partial"] is True

    def test_figure_discovery_reads_captions_through_the_boundary(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backend = _FakeBackend(["intro", "plain", "Figure 2: a diagram", "end"])
        _use_backend(monkeypatch, backend)

        result, images = read_pdf(_pdf("", "", "", ""), None, True)

        assert result["rendered_pages"] == [3]  # rendering itself is still PyMuPDF
        assert result["figure_discovery"] == "caption_candidate_pages"
        assert len(images) == 1
        assert backend.calls == 1


class TestVisiblePageAndErrorPolicy:
    def test_off_page_text_is_not_returned_by_the_default_backend(self) -> None:
        result, _ = read_pdf(_cropped_pdf(), None, False)

        text = result["pages"][0]["text"]
        assert _VISIBLE in text
        assert _OFF_PAGE not in text

    def test_the_same_holds_for_the_pypdfium2_backend(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The caller does not know the engine: swapping the backend keeps the contract.
        pytest.importorskip("pypdfium2")
        from deeptutor.utils.pdf_text import Pypdfium2TextBackend

        _use_backend(monkeypatch, Pypdfium2TextBackend())

        result, _ = read_pdf(_cropped_pdf(), None, False)

        assert result["total_pages"] == 1
        assert _VISIBLE in result["pages"][0]["text"]
        assert _OFF_PAGE not in result["pages"][0]["text"]

    @pytest.mark.parametrize("data", [b"%PDF-1.7 damaged", _pdf("x")[:300]])
    def test_a_damaged_pdf_is_a_controlled_error(self, data: bytes) -> None:
        with pytest.raises(ResearchError, match="unreadable or damaged"):
            read_pdf(data, [1], False)

    def test_an_encrypted_pdf_is_a_controlled_error(self) -> None:
        # Before the migration PyMuPDF's bare ValueError("document closed or encrypted") escaped.
        with pytest.raises(ResearchError, match="encrypted") as info:
            read_pdf(_encrypted_pdf(), None, True)

        assert _VISIBLE not in str(info.value)

    def test_a_backend_failure_is_controlled_and_leaks_nothing(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        class Exploding:
            name = "exploding"

            def extract_text(self, data: bytes, *, filename: str = "", pages=None):
                raise RuntimeError(f"engine detail {_OFF_PAGE}")

        _use_backend(monkeypatch, Exploding())

        with caplog.at_level("DEBUG"), pytest.raises(ResearchError, match="unreadable") as info:
            read_pdf(_pdf(_VISIBLE), None, False)

        assert isinstance(info.value.__cause__, RuntimeError)
        assert _OFF_PAGE not in str(info.value)
        assert _OFF_PAGE not in caplog.text and _VISIBLE not in caplog.text

    def test_a_backend_failure_never_falls_back_to_pypdf(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pypdf = pytest.importorskip("pypdf")

        def forbidden(*args: object, **kwargs: object):
            raise AssertionError("pypdf must not be used")

        monkeypatch.setattr(pypdf, "PdfReader", forbidden)

        class Failing:
            name = "failing"

            def extract_text(self, data: bytes, *, filename: str = "", pages=None):
                raise ValueError("boom")

        _use_backend(monkeypatch, Failing())

        with pytest.raises(ResearchError):
            read_pdf(_pdf("x"), None, False)

    def test_a_page_count_that_disagrees_with_the_rendering_document_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Only rendering (figures) opens PyMuPDF; it must agree with the boundary's page count.
        _use_backend(monkeypatch, _FakeBackend(["only one page of text"]))

        with pytest.raises(ResearchError, match="unreadable"):
            read_pdf(_pdf("a", "b"), None, True)

    @pytest.mark.parametrize(
        "make_pages",
        [
            lambda numbers: [],  # nothing returned for a requested page
            lambda numbers: [*numbers, *numbers],  # a page returned twice
            lambda numbers: [n + 1 for n in numbers],  # a different page returned
        ],
        ids=["missing", "duplicated", "wrong-page"],
    )
    def test_a_result_that_is_not_the_requested_pages_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, make_pages
    ) -> None:
        from deeptutor.utils.pdf_text import PdfTextPage, PdfTextResult

        class Misreporting:
            name = "misreporting"

            def extract_text(self, data: bytes, *, filename: str = "", pages=None):
                numbers = list(pages) if pages else []
                return PdfTextResult(
                    pages=tuple(PdfTextPage(page_number=n, text="x") for n in make_pages(numbers)),
                    total_pages=3,
                )

        _use_backend(monkeypatch, Misreporting())

        with pytest.raises(ResearchError, match="unreadable"):
            read_pdf(_pdf("a", "b", "c"), [1, 2], False)

    def test_text_only_reads_never_open_pymupdf(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def forbidden(*args: object, **kwargs: object):
            raise AssertionError("figures=False needs no PyMuPDF document")

        data = _pdf("one", "two")  # built before ``fitz.open`` is disabled
        monkeypatch.setattr(fitz, "open", forbidden)
        _use_backend(monkeypatch, _FakeBackend(["FAKE ONE", "FAKE TWO"]))

        result, images = read_pdf(data, [2], False)

        assert [row["text"] for row in result["pages"]] == ["FAKE TWO"]
        assert images == []

    def test_the_rendering_document_is_closed_when_the_pages_disagree(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        opened: list[object] = []
        real_open = fitz.open

        def recording_open(*args: object, **kwargs: object):
            document = real_open(*args, **kwargs)
            opened.append(document)
            return document

        data = _pdf("a", "b")  # built before ``fitz.open`` is wrapped
        monkeypatch.setattr(fitz, "open", recording_open)
        _use_backend(monkeypatch, _FakeBackend(["only one"]))

        with pytest.raises(ResearchError):
            read_pdf(data, None, True)

        assert len(opened) == 1
        assert opened[0].is_closed


class TestTheReaderUsesTheSharedBoundary:
    def test_page_text_comes_from_the_selected_backend_not_from_pymupdf_pages(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backend = _FakeBackend(["FAKE ONE", "FAKE TWO"])
        _use_backend(monkeypatch, backend)

        def forbidden(self: object, *args: object, **kwargs: object):
            raise AssertionError("read_pdf must not call Page.get_text directly")

        monkeypatch.setattr(fitz.Page, "get_text", forbidden)

        result, _ = read_pdf(_pdf("real one", "real two"), [2, 1], False)

        assert [row["text"] for row in result["pages"]] == ["FAKE TWO", "FAKE ONE"]
        # One call for the page count alone, one for exactly the requested pages.
        assert backend.requests == [(), (2, 1)]

    def test_invalid_page_selections_reach_no_text_extraction(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backend = _FakeBackend(["a"])
        _use_backend(monkeypatch, backend)

        with pytest.raises(ResearchError):
            read_pdf(_pdf("a"), [5], False)

        assert backend.requests == [()]  # only the page count was asked for; no page text


class TestSelectionAndPageCapLimitsArePreserved:
    """Phase 3.7: limits the migration must not move.  Checked equal to the pre-migration reader."""

    _INVALID = "Choose at most 20 valid one-based source pages"

    @pytest.mark.parametrize(
        "pages",
        [list(range(1, 22)), [1] * 21],
        ids=["21-distinct", "21-before-de-duplication"],
    )
    def test_more_than_twenty_requested_pages_is_refused(self, pages: list[int]) -> None:
        with pytest.raises(ResearchError, match=self._INVALID):
            read_pdf(_pdf(*["x"] * 25), pages, False)

    def test_exactly_twenty_pages_and_the_default_selection_return_twenty_rows(self) -> None:
        data = _pdf(*["x"] * 25)

        explicit, _ = read_pdf(data, list(range(1, 21)), False)
        default, _ = read_pdf(data, None, False)

        assert [row["page"] for row in explicit["pages"]] == list(range(1, 21))
        assert [row["page"] for row in default["pages"]] == list(range(1, 21))
        assert default["total_pages"] == 25 and default["partial"] is True

    @pytest.mark.parametrize(
        "bad", [0, 4, True, "1", 1.0], ids=["zero", "past-end", "bool", "str", "float"]
    )
    def test_invalid_page_values_are_refused(self, bad: object) -> None:
        with pytest.raises(ResearchError, match=self._INVALID):
            read_pdf(_pdf("a", "b", "c"), [bad], False)  # type: ignore[list-item]

    def test_the_500_page_cap_is_enforced_on_the_document_not_the_selection(self) -> None:
        result, _ = read_pdf(_pdf(*[""] * 500), [500], False)
        assert result["total_pages"] == 500

        with pytest.raises(ResearchError, match="exceeds 500 pages"):
            read_pdf(_pdf(*[""] * 501), [1], False)


# ---------------------------------------------------------------------------
# Phase 3.8: page-scoped text extraction
# ---------------------------------------------------------------------------

_CAPTION = r"(?m)^\s*(?:Figure|Fig\.?|图)\s*\d+\s*[:：.]"


def _pre_migration_read_pdf(raw: bytes, pages: list[int] | None, figures: bool):
    """The reader as it was before Phase 3.6 (PyMuPDF text, one pass), kept as an oracle."""
    import re

    images: list[bytes] = []
    rendered: list[int] = []
    with fitz.open(stream=raw, filetype="pdf") as document:
        count = document.page_count
        captions = (
            [i + 1 for i in range(count) if re.search(_CAPTION, document[i].get_text(), re.I)]
            if figures and pages is None
            else []
        )
        selected = pages or (captions[:20] if captions else list(range(1, min(count, 20) + 1)))
        rows, budget = [], 36000
        for number in dict.fromkeys(selected):
            page = document[number - 1]
            text = page.get_text()[: min(4000, budget)]
            budget -= len(text)
            rows.append(
                {"page": number, "text": text, "text_truncated": len(page.get_text()) > len(text)}
            )
            if figures and len(images) < 2:
                scale = min(2.0, 1800 / max(page.rect.width, page.rect.height))
                png = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")
                if len(png) <= 5 * 1024 * 1024:
                    images.append(png)
                    rendered.append(number)
        return {
            "pages": rows,
            "total_pages": count,
            "text_status": "extracted"
            if any(r["text"].strip() for r in rows)
            else "no_extractable_text",
            "figure_discovery": "caption_candidate_pages"
            if captions
            else "explicit_pages_or_page_fallback",
            "partial": not any(r["text"].strip() for r in rows)
            or len(rows) != count
            or any(r["text_truncated"] for r in rows),
            "visual_scope": "faithful source-page renders; these are not automatically identified figure crops",
            "rendered_pages": rendered,
        }, images


def _captioned(count: int = 6, captions: tuple[int, ...] = (2, 4)) -> bytes:
    doc = fitz.open()
    for number in range(1, count + 1):
        page = doc.new_page()
        page.insert_text((72, 72), f"Body text of page {number}", fontsize=12)
        if number in captions:
            page.insert_text((72, 100), f"Figure {number}: diagram {number}", fontsize=12)
    return doc.tobytes()


def _long_pages(count: int, chars: int) -> bytes:
    doc = fitz.open()
    words = "alpha bravo charlie delta echo foxtrot golf hotel india juliet".split()
    for number in range(1, count + 1):
        body = " ".join(words[(number + i) % len(words)] for i in range(chars // 6))[:chars]
        assert doc.new_page().insert_textbox(fitz.Rect(36, 36, 559, 806), body, fontsize=8) >= 0
    return doc.tobytes()


@pytest.fixture(params=["pymupdf", "pypdfium2"])
def engine(request, monkeypatch: pytest.MonkeyPatch) -> str:
    if request.param == "pypdfium2":
        pytest.importorskip("pypdfium2")
        from deeptutor.utils.pdf_text import Pypdfium2TextBackend

        _use_backend(monkeypatch, Pypdfium2TextBackend())
    return request.param


class TestResearchOutputMatchesThePreMigrationReader:
    """Same bytes, same arguments: identical result dict and identical image bytes.

    Both adapters, on single-column ASCII fixtures only.  Nothing here compares text order
    between adapters on layouts where they are known to differ.
    """

    @pytest.mark.parametrize(
        ("pages", "figures"),
        [
            (None, False),
            ([], False),
            ([3, 1, 3], False),
            ([6], False),
            (None, True),
            ([4, 2], True),
            ([5], True),
            ([6, 5, 4, 3, 2, 1], True),
        ],
        ids=[
            "default",
            "empty-list-is-default",
            "request-order-dedupe",
            "last-page",
            "caption-discovery",
            "explicit-with-figures",
            "no-caption-page-with-figures",
            "six-pages-with-figures",
        ],
    )
    def test_results_are_identical(self, engine: str, pages, figures: bool) -> None:
        data = _captioned()

        migrated = read_pdf(data, pages, figures)
        reference = _pre_migration_read_pdf(data, pages, figures)

        assert migrated == reference

    def test_at_most_two_pages_are_rendered_from_the_first_selected_ones(self, engine: str) -> None:
        result, images = read_pdf(_captioned(), [6, 5, 4, 3, 2, 1], True)

        assert len(images) == 2
        assert result["rendered_pages"] == [6, 5]  # request order, first two only
        assert [row["page"] for row in result["pages"]] == [6, 5, 4, 3, 2, 1]

    def test_caption_discovery_picks_the_caption_pages_and_renders_them(self, engine: str) -> None:
        result, images = read_pdf(_captioned(), None, True)

        assert [row["page"] for row in result["pages"]] == [2, 4]
        assert result["figure_discovery"] == "caption_candidate_pages"
        assert result["rendered_pages"] == [2, 4]
        assert len(images) == 2 and all(png.startswith(b"\x89PNG") for png in images)

    def test_truncation_and_the_total_budget_are_identical(self, engine: str) -> None:
        data = _long_pages(12, 5000)
        pages = list(range(1, 13))

        migrated, _ = read_pdf(data, pages, False)

        assert migrated == _pre_migration_read_pdf(data, pages, False)[0]
        assert [len(r["text"]) for r in migrated["pages"]] == [4000] * 9 + [0] * 3
        assert all(r["text_truncated"] for r in migrated["pages"])

    def test_the_public_result_has_the_same_keys_and_types(self, engine: str) -> None:
        result, images = read_pdf(_captioned(), [2], True)

        assert set(result) == {
            "pages",
            "total_pages",
            "text_status",
            "figure_discovery",
            "partial",
            "visual_scope",
            "rendered_pages",
        }
        assert set(result["pages"][0]) == {"page", "text", "text_truncated"}
        assert isinstance(result["pages"], list) and isinstance(images, list)
        assert type(result["total_pages"]) is int and type(result["partial"]) is bool
        assert all(type(n) is int for n in result["rendered_pages"])
        assert all(isinstance(png, bytes) for png in images)

    def test_zero_page_documents_keep_the_pre_migration_error_on_the_default_engine(
        self, engine: str
    ) -> None:
        body = (
            b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
        )
        xref = len(body)
        body += (
            b"xref\n0 3\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n"
            b"trailer\n<< /Size 3 /Root 1 0 R >>\nstartxref\n" + str(xref).encode() + b"\n%%EOF\n"
        )

        # PDFium cannot load a document without pages, so that adapter reports it as unreadable.
        expected = "unreadable" if engine == "pypdfium2" else "no source pages"
        with pytest.raises(ResearchError, match=expected):
            read_pdf(body, None, False)


class TestOnlyTheNeededPagesAreExtracted:
    """What the reader asks the boundary for, and how many pages the engine really reads."""

    @staticmethod
    def _count_engine_reads(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
        calls = {"get_text": 0}
        real = fitz.Page.get_text

        def counting(self: object, *args: object, **kwargs: object):
            calls["get_text"] += 1
            return real(self, *args, **kwargs)

        monkeypatch.setattr(fitz.Page, "get_text", counting)
        return calls

    def test_three_requested_pages_of_a_hundred_read_three_pages(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = _pdf(*["x"] * 100)
        calls = self._count_engine_reads(monkeypatch)

        result, _ = read_pdf(data, [1, 50, 100], False)

        assert [row["page"] for row in result["pages"]] == [1, 50, 100]
        assert calls["get_text"] == 3

    def test_the_default_selection_reads_twenty_pages_not_the_document(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = _pdf(*["x"] * 100)
        calls = self._count_engine_reads(monkeypatch)

        read_pdf(data, None, False)

        assert calls["get_text"] == 20

    def test_caption_discovery_still_reads_every_page(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = _captioned(count=30, captions=(7, 9))
        calls = self._count_engine_reads(monkeypatch)

        result, _ = read_pdf(data, None, True)

        assert result["total_pages"] == 30 and calls["get_text"] == 30  # a document-wide operation
        assert result["figure_discovery"] == "caption_candidate_pages"

    def test_explicit_pages_with_figures_skip_the_caption_search(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = _captioned(count=30, captions=(7, 9))
        calls = self._count_engine_reads(monkeypatch)

        result, images = read_pdf(data, [3, 9], True)

        assert calls["get_text"] == 2 and len(images) == 2
        assert result["figure_discovery"] == "explicit_pages_or_page_fallback"

    def test_the_boundary_is_asked_for_the_count_then_exactly_the_returned_pages(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        backend = _FakeBackend([f"text {n}" for n in range(1, 41)])
        _use_backend(monkeypatch, backend)
        data = _pdf(*[""] * 40)

        read_pdf(data, [3, 1, 3], False)
        read_pdf(data, None, False)
        read_pdf(data, None, True)
        read_pdf(data, [8], True)

        assert backend.requests == [
            (),
            (3, 1),  # explicit pages
            (),
            tuple(range(1, 21)),  # default selection
            None,  # caption discovery: every page, in a single call
            (),
            (8,),  # explicit pages with figures: no caption search
        ]

    def test_pymupdf_is_opened_only_to_render(self, monkeypatch: pytest.MonkeyPatch) -> None:
        opened: list[object] = []
        real_open = fitz.open

        def recording(*args: object, **kwargs: object):
            document = real_open(*args, **kwargs)
            opened.append(document)
            return document

        data = _pdf("a", "b")
        monkeypatch.setattr(fitz, "open", recording)
        _use_backend(monkeypatch, _FakeBackend(["a", "b"]))

        read_pdf(data, None, False)
        assert opened == []  # text only: no PyMuPDF document in the reader

        read_pdf(data, [2], True)
        assert len(opened) == 1 and opened[0].is_closed  # figures: one document, closed


class TestFailuresNeverBecomePartialResults:
    def test_a_failure_while_extracting_the_selected_pages_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class FailsOnText:
            name = "fails-on-text"

            def extract_text(self, data: bytes, *, filename: str = "", pages=None):
                from deeptutor.utils.pdf_text import PdfTextResult

                if pages is not None and len(pages) == 0:  # the page-count probe succeeds
                    return PdfTextResult(pages=(), total_pages=3)
                raise RuntimeError(f"engine detail {_OFF_PAGE}")

        _use_backend(monkeypatch, FailsOnText())

        with pytest.raises(ResearchError, match="unreadable") as info:
            read_pdf(_pdf("a", "b", "c"), [2], False)

        assert _OFF_PAGE not in str(info.value)

    def test_a_pdf_whose_page_count_changes_between_the_two_reads_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from deeptutor.utils.pdf_text import PdfTextPage, PdfTextResult

        class Shifting:
            name = "shifting"

            def extract_text(self, data: bytes, *, filename: str = "", pages=None):
                if pages is not None and len(pages) == 0:
                    return PdfTextResult(pages=(), total_pages=3)
                return PdfTextResult(pages=(PdfTextPage(2, "x"),), total_pages=4)

        _use_backend(monkeypatch, Shifting())

        with pytest.raises(ResearchError, match="unreadable"):
            read_pdf(_pdf("a", "b", "c"), [2], False)

    def test_an_encrypted_pdf_is_refused_without_opening_pymupdf_when_no_figures(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = _encrypted_pdf()

        def forbidden(*args: object, **kwargs: object):
            raise AssertionError("no PyMuPDF document is needed to refuse it")

        monkeypatch.setattr(fitz, "open", forbidden)
        from deeptutor.utils import pdf_text

        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: _EncryptedRefuser())

        with pytest.raises(ResearchError, match="encrypted"):
            read_pdf(data, [1], False)


class _EncryptedRefuser:
    name = "refuser"

    def extract_text(self, data: bytes, *, filename: str = "", pages=None):
        from deeptutor.utils.document_extractor import CorruptDocumentError

        raise CorruptDocumentError("locked", filename=filename, reason="encrypted")
