"""Capability-oriented PDF text extraction.

This module is the first migration seam for PDF processing.  It exposes a
small protocol for *text extraction only*; rendering, image extraction,
metadata, outline, and annotation capabilities remain in their existing
call sites and will be moved separately.

The default implementation preserves the historical PyMuPDF behavior.  It is
deliberately not a user-facing backend selector: production licensing is
handled outside this module, and alternative implementations can be supplied
by callers in tests or later migration stages.
"""

from __future__ import annotations

from collections.abc import Sequence
import ctypes
from dataclasses import dataclass
from enum import Enum
import math
from typing import Protocol, runtime_checkable

from deeptutor.utils.document_extractor import CorruptDocumentError


@dataclass(frozen=True, slots=True)
class PdfTextPage:
    """Text for one physical PDF page."""

    page_number: int  # 1-based, matching the existing product convention
    text: str


@dataclass(frozen=True, slots=True)
class PdfTextResult:
    """The text payload returned by a PDF text backend.

    ``pages`` holds the extracted pages: every page of the document by default, or
    only the requested ones when the caller passed ``pages=`` (each keeps its
    original 1-based ``page_number``).  ``total_pages`` is the page count of the
    document itself and is independent of how many pages were extracted; it
    defaults to ``len(pages)``, which is exact for a full extraction.
    """

    pages: tuple[PdfTextPage, ...]
    total_pages: int | None = None

    def __post_init__(self) -> None:
        if self.total_pages is None:
            object.__setattr__(self, "total_pages", len(self.pages))
        elif self.total_pages < len(self.pages):
            raise ValueError("total_pages cannot be smaller than the number of extracted pages")

    @property
    def page_count(self) -> int:
        """Number of page texts carried (the selected pages), not the document's pages."""
        return len(self.pages)


class PdfTextExtractionError(RuntimeError):
    """A backend could not read a PDF for a non-encryption reason.

    ``reason`` is a stable machine-readable code that callers use instead of the
    message text: ``"unreadable"`` (the file could not be opened or parsed, or what the engine
    parsed is not a PDF),
    ``"geometry"`` (the visible page box, the visibility filter or the character
    mapping could not be established), ``"unsupported_order"`` (the backend cannot
    provide the explicitly requested ``PdfTextOrder``; nothing was read) or
    ``"internal"`` (anything else).
    """

    def __init__(self, message: str, *, reason: str = "internal") -> None:
        super().__init__(message)
        self.reason = reason


class PdfPageSelectionError(ValueError):
    """The ``pages`` argument is not a valid selection (a caller error, not a document error).

    The message carries page numbers only, never document text.
    """


class PdfTextOrder(str, Enum):
    """How the text *inside one page* is ordered.  Page selection is independent of it.

    ``CONTENT_STREAM`` (the default) is each backend's own extraction, unchanged: the
    order the engine reports, which is mostly the order the producer wrote the text in.

    ``LAYOUT_SORTED`` means exactly what PyMuPDF's ``Page.get_text(sort=True)`` returns
    today: a word-level layout rebuild (words grouped into lines with a 3 pt tolerance,
    left-to-right within a line, gaps turned into runs of spaces and blank lines).  It is a
    description of that one engine call, **not** a guarantee of correct visual or linguistic
    reading order: it reverses the logical word order of right-to-left (Persian/Arabic)
    lines, merges columns into shared lines, and its output depends on the PyMuPDF version.
    Only the PyMuPDF adapter provides it; the pypdfium2 adapter refuses it with
    ``PdfTextExtractionError(reason="unsupported_order")`` and never falls back.
    """

    CONTENT_STREAM = "content_stream"
    LAYOUT_SORTED = "layout_sorted"


class PdfTextOrderError(ValueError):
    """``order`` is not a known ``PdfTextOrder`` (a caller error; never degrades to the default)."""


def _text_order(order: PdfTextOrder | str) -> PdfTextOrder:
    """Resolve ``order`` (the member or its string value) to a ``PdfTextOrder``, or refuse it."""

    if isinstance(order, str):
        try:
            return PdfTextOrder(order)
        except ValueError:
            pass
    known = ", ".join(member.value for member in PdfTextOrder)
    raise PdfTextOrderError(f"unknown PDF text order {str(order)[:40]!r}; expected one of: {known}")


def _requested_pages(pages: Sequence[int] | None) -> tuple[int, ...] | None:
    """Check the shape of a page selection and de-duplicate it, keeping request order.

    Entries must be integers >= 1 (``bool`` is refused).  The upper bound depends on
    the document and is checked by ``_page_numbers`` once the page count is known.
    """

    if pages is None:
        return None
    if isinstance(pages, (str, bytes)):
        raise PdfPageSelectionError("pages must be a sequence of 1-based page numbers")
    try:
        requested = tuple(pages)
    except TypeError as exc:
        raise PdfPageSelectionError("pages must be a sequence of 1-based page numbers") from exc
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 1 for n in requested):
        raise PdfPageSelectionError("page numbers must be integers >= 1 (1-based)")
    return tuple(dict.fromkeys(requested))


def _page_numbers(requested: tuple[int, ...] | None, total: int) -> tuple[int, ...]:
    """The physical 1-based pages to extract: all of them, or the validated selection."""

    if requested is None:
        return tuple(range(1, total + 1))
    for number in requested:
        if number > total:
            raise PdfPageSelectionError(f"page {number} is outside the document's {total} pages")
    return requested


@runtime_checkable
class PdfTextBackend(Protocol):
    """Minimal text-extraction capability for PDF bytes."""

    name: str

    def extract_text(
        self,
        data: bytes,
        *,
        filename: str = "",
        pages: Sequence[int] | None = None,
        order: PdfTextOrder | str = PdfTextOrder.CONTENT_STREAM,
    ) -> PdfTextResult:
        """Return one text entry per extracted physical page.

        ``pages=None`` extracts every page in document order.  Otherwise ``pages`` lists
        original 1-based page numbers: the result holds exactly those pages, once each,
        in first-request order, each with its original ``page_number``; an empty
        selection extracts nothing but still reports ``total_pages``.  Invalid numbers
        (not an ``int``, a ``bool``, below 1, or beyond the document) raise
        ``PdfPageSelectionError``.

        ``order`` selects the text order inside each page (see ``PdfTextOrder``) and is
        independent of ``pages``.  The default, ``CONTENT_STREAM``, is the backend's own
        extraction.  An unknown value raises ``PdfTextOrderError``; a known order the
        backend cannot provide raises ``PdfTextExtractionError(reason="unsupported_order")``.
        Both are checked before the document is opened (the order first, then the shape
        of ``pages``), so they win over encrypted or damaged input.

        Encrypted documents that cannot be opened with an empty password raise
        ``CorruptDocumentError``.  Other read failures raise
        ``PdfTextExtractionError`` or a subclass of ``Exception``.

        Input that is not a PDF is never returned as page text.  The rule is the engine's own
        verdict, not a byte-prefix test: an adapter returns text only for bytes its engine
        parsed as a PDF document, and otherwise raises
        ``PdfTextExtractionError(reason="unreadable")``, the same reason as a damaged PDF
        (callers treat both as a terminal failure).  Neither the file name nor a ``%PDF-``
        header decides: PDFium parses PDF only; for PyMuPDF the check is ``Document.is_pdf``,
        because MuPDF also opens HTML, SVG, FictionBook, zip comic books and images from the
        same call.  Encrypted PDFs are PDFs and keep ``CorruptDocumentError(reason="encrypted")``.
        Bytes either engine repairs into a PDF (a missing or odd-case header, leading or
        trailing bytes) are not rejected here; the engines differ on those and the difference
        is left as it is.
        """


class PyMuPDFTextBackend:
    """Adapter preserving the historical PyMuPDF text-extraction behavior."""

    name = "pymupdf"

    def extract_text(
        self,
        data: bytes,
        *,
        filename: str = "",
        pages: Sequence[int] | None = None,
        order: PdfTextOrder | str = PdfTextOrder.CONTENT_STREAM,
    ) -> PdfTextResult:
        text_order = _text_order(order)
        requested = _requested_pages(pages)
        try:
            import fitz as fitz_module
        except ImportError as exc:  # pragma: no cover - PyMuPDF is a core dep
            raise PdfTextExtractionError(
                "PyMuPDF is not installed; cannot extract PDF text."
            ) from exc

        try:
            with fitz_module.open(stream=data, filetype="pdf") as document:
                if not document.is_pdf:
                    # ``filetype="pdf"`` is only a hint: MuPDF also opens HTML, SVG, FictionBook,
                    # comic-book zips and images from the same call.  The engine's own verdict, not
                    # a header guess, decides: bytes it parsed as something else are not PDF text.
                    raise PdfTextExtractionError(
                        f"{filename}: the data is not a PDF document", reason="unreadable"
                    )
                if getattr(document, "is_encrypted", False) and not document.authenticate(""):
                    raise CorruptDocumentError(
                        f"{filename} is encrypted and cannot be read",
                        filename=filename,
                        reason="encrypted",
                    )
                total = document.page_count
                layout_sorted = text_order is PdfTextOrder.LAYOUT_SORTED
                extracted = tuple(
                    PdfTextPage(
                        page_number=number,
                        text=(
                            document[number - 1].get_text(sort=True)
                            if layout_sorted
                            else document[number - 1].get_text()
                        )
                        or "",
                    )
                    for number in _page_numbers(requested, total)
                )
        except (CorruptDocumentError, PdfPageSelectionError, PdfTextExtractionError):
            raise
        except Exception as exc:
            # The engine's own sentence names this deployment's file, so it stays
            # in the chain for the log and out of the message a learner may see.
            raise PdfTextExtractionError(
                f"{filename}: failed to read PDF. The file may be damaged or incomplete.",
                reason="unreadable",
            ) from exc

        return PdfTextResult(pages=extracted, total_pages=total)


class Pypdfium2TextBackend:
    """Adapter using pypdfium2 for PDF text extraction.

    Only text extraction is implemented here.  Rendering, image extraction,
    metadata, outlines, coordinates, and annotations remain out of scope.

    Only ``PdfTextOrder.CONTENT_STREAM`` is available; ``LAYOUT_SORTED`` is refused.
    Page text keeps the order PDFium returns it in, drops characters outside
    the visible page box, restores line-end hyphens, and uses LF line endings
    (see ``_extract_page_text``).  It does not reorder text, so for example the
    line order PDFium produces on ``/Rotate 90`` pages is passed through.
    """

    name = "pypdfium2"

    def extract_text(
        self,
        data: bytes,
        *,
        filename: str = "",
        pages: Sequence[int] | None = None,
        order: PdfTextOrder | str = PdfTextOrder.CONTENT_STREAM,
    ) -> PdfTextResult:
        text_order = _text_order(order)
        requested = _requested_pages(pages)
        if text_order is not PdfTextOrder.CONTENT_STREAM:
            # Refused before anything is opened or read, and never answered with
            # content-stream text or by borrowing another engine.
            raise PdfTextExtractionError(
                f"{filename}: the pypdfium2 backend cannot provide {text_order.value!r} text",
                reason="unsupported_order",
            )
        try:
            import pypdfium2 as pdfium_module
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise PdfTextExtractionError(
                "pypdfium2 is not installed; cannot extract PDF text."
            ) from exc

        document = None
        try:
            try:
                document = pdfium_module.PdfDocument(data)
            except Exception as exc:
                if _looks_like_password_error(exc):
                    raise CorruptDocumentError(
                        f"{filename} is encrypted and cannot be read",
                        filename=filename,
                        reason="encrypted",
                    ) from exc
                raise PdfTextExtractionError(
                    f"{filename}: failed to read PDF. The file may be damaged or incomplete.",
                    reason="unreadable",
                ) from exc

            extracted: list[PdfTextPage] = []
            total = len(document)
            for number in _page_numbers(requested, total):
                index = number - 1
                page = None
                text_page = None
                try:
                    page = document.get_page(index)
                    text_page = page.get_textpage()
                    text = _extract_page_text(pdfium_module.raw, page, text_page)
                except Exception as exc:
                    reason = exc.reason if isinstance(exc, PdfTextExtractionError) else "internal"
                    raise PdfTextExtractionError(
                        f"{filename}: failed to extract text from PDF page {index + 1}. "
                        "The page may be damaged.",
                        reason=reason,
                    ) from exc
                finally:
                    if text_page is not None:
                        text_page.close()
                    if page is not None:
                        page.close()
                extracted.append(PdfTextPage(page_number=number, text=text or ""))

        except (CorruptDocumentError, PdfTextExtractionError, PdfPageSelectionError):
            raise
        except Exception as exc:
            raise PdfTextExtractionError(
                f"{filename}: failed to read PDF. The file may be damaged or incomplete."
            ) from exc
        finally:
            if document is not None:
                document.close()

        return PdfTextResult(pages=tuple(extracted), total_pages=total)


_PDFIUM_HYPHEN_MARKER = "￾"  # what get_text_range() shows for a PDFium hyphen marker
_PDFIUM_BOUNDED_HYPHEN = "\x02"  # what get_text_bounded() shows for the same marker
_PDFIUM_HYPHEN_CHAR = 0x0002  # what FPDFText_GetUnicode() reports for that marker
_LINE_PAD = " \t"  # blanks trimmed next to text that the visibility filter removed


def _extract_page_text(pdfium_raw, page, text_page) -> str:
    """Return the text of one page: visible characters only, LF line endings.

    Characters whose PDFium box lies entirely outside the page box
    (``page.get_bbox()``: MediaBox intersected with CropBox) are dropped, line
    breaks and blanks that only existed because of the dropped text are
    cleaned up, and line-end hyphens are restored.  A page whose visible region
    is empty has no text.  If the region cannot be established, or a position
    cannot be tied to exactly one PDFium character box, the page raises
    ``PdfTextExtractionError``: text is never returned unfiltered on a guess.
    Order is always PDFium's own; nothing is reordered.
    """

    bounds = _visible_region(page)
    if bounds is None:
        return ""
    text = text_page.get_text_range()
    if not text:
        return ""
    if _all_text_inside(text_page, text, bounds):
        visible = _restore_line_end_hyphens(pdfium_raw, text_page, text)
    else:
        visible = _filter_to_visible(pdfium_raw, text_page, text, bounds)
    return _finish_page_text(visible)


def _finish_page_text(text: str) -> str:
    """LF line endings, and PyMuPDF's convention that a page with text ends in a newline."""

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text and not text.endswith("\n"):
        text += "\n"
    return text


def _visible_region(page) -> tuple[float, float, float, float] | None:
    """The visible page box ``(left, bottom, right, top)`` in unrotated user space.

    ``None`` means the visible region is empty (a valid CropBox that does not
    meet the MediaBox, or one with no area).  A box that cannot be read or is
    malformed raises ``PdfTextExtractionError``.

    ``get_bbox()`` already applies the inherited CropBox and clamps it to the
    MediaBox, which ``get_cropbox()`` does not; character boxes live in the
    same space whatever ``/Rotate`` says.  PDFium ignores a CropBox of no area
    and shows the MediaBox instead, so that case is checked separately.
    """

    try:
        left, bottom, right, top = (float(value) for value in page.get_bbox())
        crop_box = page.get_cropbox(fallback_ok=False)
    except Exception as exc:
        raise PdfTextExtractionError(
            f"the visible page box is unavailable ({exc})", reason="geometry"
        ) from exc
    if not all(map(math.isfinite, (left, bottom, right, top))) or right < left or top < bottom:
        raise PdfTextExtractionError("the visible page box is malformed", reason="geometry")
    if right == left or top == bottom:
        return None
    if crop_box is not None and (crop_box[0] == crop_box[2] or crop_box[1] == crop_box[3]):
        return None
    return left, bottom, right, top


def _all_text_inside(text_page, text: str, bounds: tuple[float, float, float, float]) -> bool:
    """True only if PDFium's own bounded text of the page box equals ``text``.

    ``get_text_bounded()`` is never used as output.  It is a cheap proof that no
    character lies outside the box: PDFium builds it by dropping the
    characters whose box does not overlap the rectangle, and only substitutes
    the hyphen marker (U+0002 for U+FFFE), so it can equal the full text only
    when nothing was dropped.  Measured on 43,308 glyph positions across all
    four edges, its inclusion rule and the one in ``_filter_to_visible``
    never disagreed.  Any other difference (dropped NULs, a vertical text's
    last line break, a zero-size box) just means the per-character path runs.
    """

    try:
        bounded = text_page.get_text_bounded(*bounds)
    except Exception:
        return False
    return bounded.replace(_PDFIUM_BOUNDED_HYPHEN, _PDFIUM_HYPHEN_MARKER) == text


def _filter_to_visible(
    pdfium_raw, text_page, text: str, bounds: tuple[float, float, float, float]
) -> str:
    """Filter ``text`` to the page box in one pass over the original positions.

    Every code point of ``text`` is translated to its PDFium character via its
    UTF-16 position (astral code points take two units, excluded characters
    shift positions) and must translate back to the same position.  Visibility
    comes from the character box (positive overlap with the page box; touching
    an edge is outside; a zero-size box counts when its point is strictly
    inside), line breaks from PDFium's generated CR/LF, hyphens from the
    Phase 2.6 flag check.  Only afterwards are the lines assembled, so hyphen
    restoration cannot disturb the mapping.  Anything that cannot be decided
    raises ``PdfTextExtractionError``.
    """

    page_left, page_bottom, page_right, page_top = bounds
    char_count = text_page.count_chars()
    char_index_from = pdfium_raw.FPDFText_GetCharIndexFromTextIndex
    text_index_from = pdfium_raw.FPDFText_GetTextIndexFromCharIndex
    is_generated = pdfium_raw.FPDFText_IsGenerated
    get_char_box = pdfium_raw.FPDFText_GetCharBox
    box_left, box_right, box_bottom, box_top = (ctypes.c_double() for _ in range(4))

    lines: list[list[str | None]] = [[]]  # None marks a removed character
    cells = lines[0]
    cr_pending = False  # a generated CR waits for its LF so CRLF is one break
    unit = 0
    last = len(text) - 1
    for index, char in enumerate(text):
        position = unit
        unit += 2 if char > "￿" else 1
        char_index = char_index_from(text_page, position)
        if not 0 <= char_index < char_count or text_index_from(text_page, char_index) != position:
            raise PdfTextExtractionError(
                f"text position {position} does not map to exactly one PDFium character",
                reason="geometry",
            )

        # Only these can be PDFium-generated structure; any other character
        # was always judged by its box, so the flag is not even asked for.
        generated = char in "\r\n " and is_generated(text_page, char_index) == 1
        if generated and char != " ":
            if char == "\n":
                cr_pending = False
                lines.append([])
                cells = lines[-1]
            else:
                if cr_pending:
                    lines.append([])
                    cells = lines[-1]
                cr_pending = True
            continue
        if cr_pending:
            cr_pending = False
            lines.append([])
            cells = lines[-1]

        if generated:
            visible = True  # a separator PDFium inserted; trimming decides its fate
        else:
            if not get_char_box(text_page, char_index, box_left, box_right, box_bottom, box_top):
                raise PdfTextExtractionError(
                    f"no character box at text position {position}", reason="geometry"
                )
            left, right = box_left.value, box_right.value
            bottom, top = box_bottom.value, box_top.value
            if not math.isfinite(left + right + bottom + top):
                raise PdfTextExtractionError(
                    f"unusable character box at text position {position}", reason="geometry"
                )
            if left > right:
                left, right = right, left
            if bottom > top:
                bottom, top = top, bottom
            visible = (
                right > page_left and left < page_right and top > page_bottom and bottom < page_top
            )

        is_marker = char == _PDFIUM_HYPHEN_MARKER and _is_flagged_hyphen(
            pdfium_raw, text_page, char_index
        )
        cells.append(("-" if is_marker else char) if visible else None)
        if is_marker and index < last:  # no text after it, no line to break before
            lines.append([])
            cells = lines[-1]

    if cr_pending:
        lines.append([])
    return "\n".join(line for line in map(_visible_line, lines) if line is not None)


def _visible_line(cells: list[str | None]) -> str | None:
    """Join the visible cells of one line; ``None`` if filtering emptied it.

    A line that was empty to begin with stays empty.  On a line that lost
    characters, blanks touching a removed run at either end of the line are
    trimmed, and blanks on both sides of a removed run in the middle collapse
    to the left-hand ones; the words themselves are never joined.
    """

    if None not in cells:
        return "".join(cells)  # type: ignore[arg-type]

    runs: list[str] = []
    current: list[str] = []
    for cell in cells:
        if cell is not None:
            current.append(cell)
        elif current:
            runs.append("".join(current))
            current = []
    if current:
        runs.append("".join(current))
    if not runs:
        return None

    if cells[0] is None:
        runs[0] = runs[0].lstrip(_LINE_PAD)
    if cells[-1] is None:
        runs[-1] = runs[-1].rstrip(_LINE_PAD)
    line = ""
    for run in runs:
        if line and line[-1] in _LINE_PAD and run[:1] and run[0] in _LINE_PAD:
            run = run.lstrip(_LINE_PAD)
        line += run
    return line or None


def _restore_line_end_hyphens(pdfium_raw, text_page, text: str) -> str:
    """Turn PDFium line-end hyphen markers back into ``-\\n``.

    PDFium replaces a line-end hyphen with a marker and suppresses the line
    break that would follow it; ``get_text_range()`` shows the marker as
    U+FFFE.  U+FFFE also appears for glyphs mapped to U+0000, so a U+FFFE is
    rewritten only when PDFium itself flags the matching character: its
    UTF-16 text position is translated to a char index, which must be flagged
    ``IsHyphen`` with marker code point U+0002 and translate back to the same
    position.  Any other U+FFFE, and the text around it, is left untouched,
    and the words on either side are never joined.
    """

    if _PDFIUM_HYPHEN_MARKER not in text:
        return text

    parts: list[str] = []
    unit = 0  # UTF-16 position in the returned text (astral chars take two)
    last = len(text) - 1
    for index, char in enumerate(text):
        if char == _PDFIUM_HYPHEN_MARKER and _is_line_end_hyphen(pdfium_raw, text_page, unit):
            # A marker with no text after it has no line to break before.
            parts.append("-\n" if index < last else "-")
        else:
            parts.append(char)
        unit += 2 if ord(char) > 0xFFFF else 1
    return "".join(parts)


def _is_line_end_hyphen(pdfium_raw, text_page, text_index: int) -> bool:
    char_index = pdfium_raw.FPDFText_GetCharIndexFromTextIndex(text_page, text_index)
    return (
        char_index >= 0
        and _is_flagged_hyphen(pdfium_raw, text_page, char_index)
        and pdfium_raw.FPDFText_GetTextIndexFromCharIndex(text_page, char_index) == text_index
    )


def _is_flagged_hyphen(pdfium_raw, text_page, char_index: int) -> bool:
    return (
        pdfium_raw.FPDFText_IsHyphen(text_page, char_index) == 1
        and pdfium_raw.FPDFText_GetUnicode(text_page, char_index) == _PDFIUM_HYPHEN_CHAR
    )


def _looks_like_password_error(exc: BaseException) -> bool:
    message = str(exc).casefold()
    return "password" in message or "encrypted" in message


def get_pdf_text_backend() -> PdfTextBackend:
    """Return the configured text backend.

    The default remains PyMuPDF.  This factory is intentionally not a product
    setting: it exists so tests and future migration work can substitute an
    implementation without changing document_extractor callers.
    """

    return PyMuPDFTextBackend()


__all__ = [
    "PdfPageSelectionError",
    "PdfTextBackend",
    "PdfTextExtractionError",
    "PdfTextOrder",
    "PdfTextOrderError",
    "PdfTextPage",
    "PdfTextResult",
    "Pypdfium2TextBackend",
    "PyMuPDFTextBackend",
    "get_pdf_text_backend",
]
