"""Authorized source resolution and citation validation.

There is one source identity in this product and it is not invented here:
``resolve_kb_document_path`` (the learner's own knowledge-base visibility) plus
``source_digest`` (SHA-256 of the stored file) plus ``native_page_texts`` (the
one page-text definition the index and the lesson reader already share). Course
Factory adds no second source registry and no second extractor.

Consequences, restated because they are the point:

* A ``kb_ref``/``document_key`` arriving from a client or from model output is a
  *claim*. It is resolved again on every use; a file the account may not read is
  simply absent.
* A quote is only evidence when the server finds it on the cited page of the
  digest-pinned document. The generator's own page number is never proof.
* A changed digest or a vanished file makes previously approved provenance
  invalid, so approval and publication refuse instead of publishing stale text.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata

from deeptutor.learning import practice_authoring as authoring
from deeptutor.learning.course_factory.models import Evidence, SourcePin

MAX_PAGES = 24
MAX_PAGE_CHARS = 12000
MIN_QUOTE_CHARS = 12
MAX_QUOTE_CHARS = 300

SOURCE_UNAVAILABLE = "source_unavailable"
SOURCE_CHANGED = "source_changed"
SOURCE_UNREADABLE = "source_unreadable"
QUOTE_NOT_FOUND = "quote_not_found"
QUOTE_TOO_SHORT = "quote_too_short"
PAGE_OUT_OF_RANGE = "page_out_of_range"


class SourceError(ValueError):
    """A refusal with a stable machine code."""

    status = 422

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _source_pages():
    from deeptutor.services.rag import source_pages

    return source_pages


def _document_path(kb_ref: str, document_key: str) -> Path:
    """The one authorization seam. ``None`` from it becomes a refusal here."""

    from deeptutor.multi_user.knowledge_access import resolve_kb_document_path

    path = resolve_kb_document_path(kb_ref, document_key)
    if path is None or path.suffix.lower() != ".pdf":
        raise SourceError(
            SOURCE_UNAVAILABLE, "That document is unavailable or you may not read it."
        )
    return path


def squash(text: str) -> str:
    """Case-, accent-, punctuation- and whitespace-insensitive comparison form."""

    decomposed = unicodedata.normalize("NFKD", str(text or "")).casefold()
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip()


def pin_source(kb_ref: str, document_key: str, *, title: str = "") -> SourcePin:
    """Pin digest and page count of a document the current account may read."""

    path = _document_path(kb_ref, document_key)
    source_pages = _source_pages()
    try:
        digest = source_pages.source_digest(path)
        page_count = int(authoring._page_count(path))
    except SourceError:
        raise
    except Exception as exc:  # unreadable file, not an access decision
        raise SourceError(SOURCE_UNREADABLE, "That PDF could not be read.") from exc
    if page_count < 1:
        raise SourceError(SOURCE_UNREADABLE, "That PDF has no readable pages.")
    return SourcePin(
        kb_ref=kb_ref,
        document_key=document_key,
        title=title or Path(document_key).name,
        source_digest=digest,
        page_count=page_count,
    )


def ensure_unchanged(pin: SourcePin) -> Path:
    """Re-resolve the pin now. Used before approval, publication and generation."""

    path = _document_path(pin.kb_ref, pin.document_key)
    current = _source_pages().source_digest(path)
    if current != pin.source_digest:
        raise SourceError(
            SOURCE_CHANGED, "The source document changed since this course used it."
        )
    return path


@dataclass(frozen=True)
class PageText:
    page: int
    text: str


def read_pages(pin: SourcePin, pages: list[int]) -> dict[int, PageText]:
    """Bounded native text of already-authorized pages, digest-checked.

    One read per document, exactly the pages asked for, and the digest is
    re-verified first so a document swapped between selection and generation
    cannot slip text from a different version into a course.
    """

    wanted = sorted(dict.fromkeys(int(page) for page in pages))
    if not wanted:
        raise SourceError(PAGE_OUT_OF_RANGE, "Choose at least one page.")
    if len(wanted) > MAX_PAGES:
        raise SourceError(PAGE_OUT_OF_RANGE, f"Choose at most {MAX_PAGES} pages.")
    if any(not 1 <= page <= pin.page_count for page in wanted):
        raise SourceError(PAGE_OUT_OF_RANGE, "That page does not exist in the document.")
    path = ensure_unchanged(pin)
    try:
        texts = _source_pages().native_page_texts(path, wanted)
    except Exception as exc:
        raise SourceError(SOURCE_UNREADABLE, "That PDF could not be read.") from exc
    bounded: dict[int, PageText] = {}
    for page in wanted:
        text = str(texts.get(page, "") or "")[:MAX_PAGE_CHARS]
        if not text.strip():
            raise SourceError(SOURCE_UNREADABLE, f"Page {page} has no extractable text.")
        bounded[page] = PageText(page=page, text=text)
    return bounded


def verify_evidence(evidence: Evidence, pin: SourcePin) -> Evidence:
    """Check one citation against the stored source and record the verdict.

    Returns a *copy*: the stored evidence carries the server's verdict, never
    the generator's claim about it.
    """

    quote = str(evidence.quote or "").strip()
    if len(quote) < MIN_QUOTE_CHARS:
        return evidence.model_copy(update={"verified": False, "problem": QUOTE_TOO_SHORT})
    if len(quote) > MAX_QUOTE_CHARS:
        quote = quote[:MAX_QUOTE_CHARS]
    if not 1 <= evidence.page <= pin.page_count:
        return evidence.model_copy(update={"verified": False, "problem": PAGE_OUT_OF_RANGE})
    try:
        pages = read_pages(pin, [evidence.page])
    except SourceError as exc:
        return evidence.model_copy(update={"verified": False, "problem": exc.code})
    page_text = squash(pages[evidence.page].text)
    if squash(quote) not in page_text:
        return evidence.model_copy(
            update={"quote": quote, "verified": False, "problem": QUOTE_NOT_FOUND}
        )
    return evidence.model_copy(update={"quote": quote, "verified": True, "problem": ""})


def verify_revision_evidence(revision, sources: list[SourcePin]) -> list[Evidence]:
    """Re-verify every citation in a revision, keeping order and ids."""

    pins = {(pin.kb_ref, pin.document_key): pin for pin in sources}
    verified: list[Evidence] = []
    for item in revision.evidence:
        pin = pins.get(_evidence_source_key(item))
        if pin is None:
            verified.append(
                item.model_copy(update={"verified": False, "problem": SOURCE_UNAVAILABLE})
            )
            continue
        verified.append(verify_evidence(item, pin))
    return verified


def _evidence_source_key(evidence: Evidence) -> tuple[str, str]:
    return (str(evidence.kb_ref or ""), str(evidence.document_key or ""))


def source_key(pin: SourcePin) -> tuple[str, str]:
    return (pin.kb_ref, pin.document_key)


__all__ = [
    "MAX_PAGES",
    "MIN_QUOTE_CHARS",
    "PAGE_OUT_OF_RANGE",
    "QUOTE_NOT_FOUND",
    "QUOTE_TOO_SHORT",
    "SOURCE_CHANGED",
    "SOURCE_UNAVAILABLE",
    "SOURCE_UNREADABLE",
    "PageText",
    "SourceError",
    "ensure_unchanged",
    "pin_source",
    "read_pages",
    "source_key",
    "squash",
    "verify_evidence",
    "verify_revision_evidence",
]
