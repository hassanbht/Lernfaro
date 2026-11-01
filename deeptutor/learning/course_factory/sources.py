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
import time
import unicodedata

from deeptutor.learning import practice_authoring as authoring
from deeptutor.learning.course_factory.models import Evidence, SourcePin

MAX_PAGES = 24
MAX_PAGE_CHARS = 12000
#: Upper bound on a whole-book read, matching ``SourcePin.page_count``. A guard
#: against a corrupt page count, not a processing limit.
MAX_BOOK_PAGES = 20000
MIN_QUOTE_CHARS = 12
MAX_QUOTE_CHARS = 300

#: Course Factory readiness, which is *not* index readiness. A document can be
#: perfectly usable here while its embedding index is still running or has
#: failed, because reading a page needs no embedding model.
READY = "ready"
PREPARING = "preparing"
UNREADABLE = "unreadable"

#: A file written inside this window may still be mid-write or mid-registration,
#: so a parse failure is reported as ``preparing`` rather than as a broken
#: document. It only classifies the message; it never permits reading.
SETTLING_SECONDS = 30.0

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


@dataclass(frozen=True)
class SourceReadiness:
    """What Course Factory can honestly say about one candidate document.

    ``status`` is the whole answer: ``ready`` means the digest, the page count
    and page text were all read from the stored file through the learner's own
    access check. Anything else names a reason code, so an empty list is never
    ambiguous — a document that exists but is not usable yet appears as
    ``preparing`` instead of vanishing.
    """

    kb_ref: str
    document_key: str
    title: str
    status: str
    reason: str = ""
    page_count: int = 0
    source_digest: str = ""
    #: The knowledge base's *index* state, reported separately so a failed or
    #: absent embedding model is never misrepresented as ready indexing.
    indexing: str = ""

    @property
    def usable(self) -> bool:
        return self.status == READY

    def as_dict(self) -> dict[str, object]:
        return {
            "kb_ref": self.kb_ref,
            "document_key": self.document_key,
            "title": self.title,
            "status": self.status,
            "reason": self.reason,
            "page_count": self.page_count,
            "indexing": self.indexing,
        }


def indexing_state(kb_status: str) -> str:
    """Map a knowledge base's own status onto a coarse index state.

    ``initializing`` is folded into ``processing`` because both mean "the index
    is not finished"; nothing is upgraded to ``ready`` here.
    """

    value = str(kb_status or "").strip().lower()
    if value in ("processing", "initializing"):
        return "processing"
    if value in ("ready", "needs_reindex", "error"):
        return value
    return "unknown" if not value else value


def _settling(path: Path) -> bool:
    """Whether the file was written recently enough to still be arriving."""

    try:
        return (time.time() - path.stat().st_mtime) < SETTLING_SECONDS
    except OSError:
        return False


def probe_source(kb_ref: str, document_key: str, *, indexing: str = "") -> SourceReadiness:
    """Classify one candidate without ever claiming it is usable when it is not.

    Deliberately separate from :func:`pin_source`: a probe must not raise, and it
    must distinguish "not visible/registered yet" from "present but unreadable".
    Neither state is ever reported as ready, and no metadata is invented.
    """

    title = Path(document_key).name
    try:
        path = _document_path(kb_ref, document_key)
    except SourceError as exc:
        return SourceReadiness(
            kb_ref=kb_ref,
            document_key=document_key,
            title=title,
            status=PREPARING,
            reason=exc.code,
            indexing=indexing,
        )
    try:
        pin = pin_source(kb_ref, document_key)
    except SourceError as exc:
        return SourceReadiness(
            kb_ref=kb_ref,
            document_key=document_key,
            title=title,
            # A file that appeared moments ago is still being written, which is
            # a wait, not a defect. An old file that cannot be pinned is broken.
            status=PREPARING if _settling(path) else UNREADABLE,
            reason=exc.code,
            indexing=indexing,
        )
    except Exception:
        return SourceReadiness(
            kb_ref=kb_ref,
            document_key=document_key,
            title=title,
            status=PREPARING if _settling(path) else UNREADABLE,
            reason=SOURCE_UNREADABLE,
            indexing=indexing,
        )
    try:
        pages = read_pages(pin, [1])
    except SourceError as exc:
        return SourceReadiness(
            kb_ref=kb_ref,
            document_key=document_key,
            title=pin.title,
            status=PREPARING if _settling(path) else UNREADABLE,
            reason=exc.code,
            page_count=pin.page_count,
            source_digest=pin.source_digest,
            indexing=indexing,
        )
    except Exception:
        return SourceReadiness(
            kb_ref=kb_ref,
            document_key=document_key,
            title=pin.title,
            status=PREPARING if _settling(path) else UNREADABLE,
            reason=SOURCE_UNREADABLE,
            page_count=pin.page_count,
            source_digest=pin.source_digest,
            indexing=indexing,
        )
    if not pages[1].text.strip():  # pragma: no cover - read_pages refuses empty text
        return SourceReadiness(
            kb_ref=kb_ref,
            document_key=document_key,
            title=pin.title,
            status=UNREADABLE,
            reason=SOURCE_UNREADABLE,
            page_count=pin.page_count,
            source_digest=pin.source_digest,
            indexing=indexing,
        )
    return SourceReadiness(
        kb_ref=kb_ref,
        document_key=document_key,
        title=pin.title,
        status=READY,
        page_count=pin.page_count,
        source_digest=pin.source_digest,
        indexing=indexing,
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


def read_page_texts(pin: SourcePin, pages: list[int]) -> dict[int, PageText]:
    """Native text of many pages, batched, for whole-book processing.

    Deliberately different from :func:`read_pages`, which is the *citation*
    path: that one refuses a page with no extractable text and caps a request at
    ``MAX_PAGES``, because a citation must name real text. Here a page with no
    text is data - it has to come back empty so the caller can record it as
    ``blank`` or ``no_text`` - and 24 pages is a per-request limit of the PDF
    boundary, so this loops over batches instead of treating it as the end of
    the book.

    The digest is verified once, before the first batch: re-hashing the file per
    batch would read a large book many times over for no extra safety.

    Raises ``SourceError`` when the document changed or cannot be read at all;
    per-page isolation is the caller's job.
    """

    wanted = sorted({int(page) for page in pages})
    if not wanted:
        return {}
    if len(wanted) > MAX_BOOK_PAGES:
        raise SourceError(PAGE_OUT_OF_RANGE, "That is more pages than a document can have.")
    if any(not 1 <= page <= pin.page_count for page in wanted):
        raise SourceError(PAGE_OUT_OF_RANGE, "That page does not exist in the document.")
    path = ensure_unchanged(pin)
    source_pages = _source_pages()
    texts: dict[int, PageText] = {}
    for start in range(0, len(wanted), MAX_PAGES):
        batch = wanted[start : start + MAX_PAGES]
        try:
            native = source_pages.native_page_texts(path, batch)
        except Exception as exc:
            raise SourceError(SOURCE_UNREADABLE, "That PDF could not be read.") from exc
        for page in batch:
            value = str(native.get(page, "") or "")[:MAX_PAGE_CHARS]
            texts[page] = PageText(page=page, text=value)
    return texts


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
    "MAX_BOOK_PAGES",
    "MAX_PAGES",
    "PREPARING",
    "READY",
    "SETTLING_SECONDS",
    "SourceReadiness",
    "UNREADABLE",
    "indexing_state",
    "probe_source",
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
    "read_page_texts",
    "read_pages",
    "source_key",
    "squash",
    "verify_evidence",
    "verify_revision_evidence",
]
