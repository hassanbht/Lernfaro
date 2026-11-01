"""Whole-book page extraction: every page gets an outcome, none is dropped.

Phase 4.17 read the head of the document only - the outline read pages
``1..MAX_OUTLINE_MODULES`` (twelve) and each lesson read ``1..len(modules)`` - so
a chapter on page 40 could never reach a course and a 300-page book was
described by its first twelve pages. Raising that number would only move the
boundary, so this module replaces it with a manifest over the whole page range:

* extraction runs in bounded batches, never as one unbounded read of the book;
* every page ends in an explicit state, including ``blank`` and ``no_text``;
* a page that cannot be read is recorded and does not abort its neighbours;
* the manifest is an ordinary value the caller persists, so a later run
  resumes the pages still pending instead of starting the book again;
* ``complete`` is derived from the page range and the states, never from a job
  having returned.

Text still comes from exactly one definition - ``sources.read_page_texts``,
which is the same ``native_page_texts`` layout-sorted page text the index and
the lesson reader use - and the digest is re-verified before the first batch.
This module adds no second extractor.
"""

from __future__ import annotations

import logging
from pathlib import Path
import time
from typing import Callable

from deeptutor.learning.course_factory import sources as src
from deeptutor.learning.course_factory.models import DocumentManifest, PageRecord, SourcePin

logger = logging.getLogger(__name__)

#: One page-text request per batch. Equal to ``sources.MAX_PAGES`` on purpose:
#: that is the existing ceiling for a single page read at the PDF boundary, and a
#: batch that exceeded it would be refused by the resolver it depends on.
PAGE_BATCH = src.MAX_PAGES

#: A page that failed once is retried at most this many times in total. Terminal
#: failure is a recorded state, not an infinite loop.
MAX_PAGE_ATTEMPTS = 2

UNREADABLE = "unreadable"
GEOMETRY = "geometry"
CORRUPT = "corrupt"
UNSUPPORTED = "unsupported"

TextReader = Callable[[SourcePin, list[int]], dict[int, str]]
VisualProbe = Callable[[SourcePin, list[int]], set[int]]


def start(pin: SourcePin) -> DocumentManifest:
    """A fresh manifest: every page of the document, all of them pending."""

    return DocumentManifest(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        page_count=pin.page_count,
        pages=[PageRecord(page=number) for number in range(1, pin.page_count + 1)],
    )


def resume(manifest: DocumentManifest | None, pin: SourcePin) -> DocumentManifest:
    """Return ``manifest`` only if it describes *this* source version.

    A manifest built from a different digest is not a partial result for this
    document; reusing it would carry page outcomes across a source change.
    """

    if manifest is None:
        return start(pin)
    if manifest.source_digest != pin.source_digest:
        return start(pin)
    if manifest.page_count != pin.page_count or len(manifest.pages) != pin.page_count:
        # The page range itself disagrees with the file, so the manifest cannot
        # be trusted for any page; start over rather than patch around it.
        return start(pin)
    return manifest


def pending_pages(manifest: DocumentManifest) -> list[int]:
    return manifest.pending


def retryable_pages(manifest: DocumentManifest) -> list[int]:
    """Pages that failed and have not yet exhausted their attempts."""

    return [
        row.page
        for row in manifest.pages
        if row.state == "failed" and row.attempts < MAX_PAGE_ATTEMPTS
    ]


def _reader(pin: SourcePin, pages: list[int]) -> dict[int, str]:
    return {page: item.text for page, item in src.read_page_texts(pin, pages).items()}


def _visual_pages(pin: SourcePin, pages: list[int]) -> set[int]:
    """Pages carrying artwork, used only to tell a blank page from a scan.

    PyMuPDF is opened read-only and no text is read here: this answers one
    question - does the page draw anything? - that the text boundary cannot
    answer, because "no text" is ambiguous between a blank page and a scan. Any
    failure returns an empty set, which classifies the page as blank rather than
    inventing content for it.
    """

    try:
        import pymupdf

        path: Path = src.ensure_unchanged(pin)
        with pymupdf.open(path) as document:
            found: set[int] = set()
            for page in pages:
                if not 1 <= page <= document.page_count:
                    continue
                target = document[page - 1]
                if target.get_images() or target.get_drawings():
                    found.add(page)
            return found
    except Exception:  # pragma: no cover - defensive; never blocks extraction
        logger.debug("%s: visual probe failed", pin.document_key, exc_info=True)
        return set()


def _classify(page: int, text: str, visual: set[int], previous: PageRecord | None) -> PageRecord:
    stripped = str(text or "").strip()
    attempts = previous.attempts if previous is not None else 0
    if stripped:
        return PageRecord(page=page, state="extracted", chars=len(stripped), attempts=attempts)
    if page in visual:
        # Artwork but no native text: a scan, which this phase does not OCR.
        return PageRecord(page=page, state="no_text", reason=UNREADABLE, attempts=attempts)
    return PageRecord(page=page, state="blank", attempts=attempts)


def _reason(exc: BaseException) -> str:
    code = str(getattr(exc, "reason", "") or "")
    if code in (UNREADABLE, GEOMETRY, CORRUPT, UNSUPPORTED, "encrypted", "no_text"):
        return code
    return UNREADABLE


def _read_one(pin: SourcePin, page: int, reader: TextReader) -> PageRecord:
    """Read one page in isolation, so one bad page cannot hide its neighbours."""

    try:
        texts = reader(pin, [page])
    except src.SourceError as exc:
        return PageRecord(page=page, state="failed", attempts=1, reason=exc.code[:60])
    except Exception as exc:
        return PageRecord(page=page, state="failed", attempts=1, reason=_reason(exc))
    value = str(texts.get(page, "") or "").strip()
    return PageRecord(
        page=page,
        state="extracted" if value else "blank",
        chars=len(value),
        attempts=1,
    )


def _replace(manifest: DocumentManifest, records: list[PageRecord]) -> None:
    by_page = {row.page: row for row in manifest.pages}
    by_page.update({record.page: record for record in records})
    manifest.pages = [by_page[number] for number in range(1, manifest.page_count + 1)]


def extract(
    pin: SourcePin,
    manifest: DocumentManifest | None = None,
    *,
    batch_pages: int = PAGE_BATCH,
    max_batches: int | None = None,
    reader: TextReader | None = None,
    visuals: VisualProbe | None = None,
    include_failed: bool = True,
) -> tuple[DocumentManifest, int]:
    """Process the pages still pending, in bounded batches.

    Returns the manifest and how many batches ran. ``max_batches`` lets a caller
    persist between batches (the service does), so an interrupted run loses at
    most one batch of work. Idempotent: calling it again with the returned
    manifest continues rather than repeating finished pages.
    """

    reader = reader or _reader
    visuals = visuals or _visual_pages
    manifest = resume(manifest, pin)
    size = max(1, min(int(batch_pages), src.MAX_PAGES))
    queue = pending_pages(manifest)
    if include_failed:
        queue = sorted(set(queue) | set(retryable_pages(manifest)))
    if not queue:
        return manifest, 0

    batches = 0
    while queue and (max_batches is None or batches < max_batches):
        batch = queue[:size]
        queue = queue[size:]
        try:
            texts = reader(pin, batch)
        except src.SourceError as exc:
            # The batch was refused as a whole (a changed digest or a vanished
            # file is not a per-page problem), so nothing is retried here.
            logger.info("%s: batch refused (%s)", pin.document_key, exc.code)
            if exc.code == src.SOURCE_CHANGED:
                raise
            break
        except Exception:
            # One page poisoned the batch: fall back to per-page reads so its
            # neighbours are still recorded and only the culprit fails.
            previous = {row.page: row for row in manifest.pages}
            records = []
            for page in batch:
                record = _read_one(pin, page, reader)
                before = previous.get(page)
                if before is not None:
                    record = record.model_copy(
                        update={"attempts": before.attempts + 1}
                    )
                records.append(record)
            _replace(manifest, records)
            batches += 1
            manifest.batches += 1
            continue

        try:
            visual = visuals(pin, batch)
        except Exception:
            visual = set()
        by_page = {row.page: row for row in manifest.pages}
        _replace(
            manifest,
            [_classify(page, texts.get(page, ""), visual, by_page.get(page)) for page in batch],
        )
        batches += 1
        manifest.batches += 1

    if batches:
        manifest.updated_at = max(time.time(), manifest.updated_at)
    return manifest, batches


def missing_pages(manifest: DocumentManifest) -> list[int]:
    """Pages with no terminal state, i.e. what a resumed run still owes."""

    return [row.page for row in manifest.pages if row.state == "pending"]


def summary(manifest: DocumentManifest) -> dict[str, object]:
    """What the API may report about a document. Counts only, never page text."""

    counts = manifest.counts()
    readable = counts["extracted"] + counts["blank"]
    return {
        "kb_ref": manifest.kb_ref,
        "document_key": manifest.document_key,
        "source_digest": manifest.source_digest,
        "page_count": manifest.page_count,
        "counts": counts,
        "complete": manifest.complete,
        "readable_pages": readable,
        "readable_ratio": round(readable / manifest.page_count, 4) if manifest.page_count else 0.0,
        # Capped: a 300-page scan should not put 300 numbers in a payload, but
        # the fact that pages are unreadable must never be hidden.
        "unreadable_pages": manifest.unreadable[:50],
        "unreadable_count": len(manifest.unreadable),
        "batches": manifest.batches,
    }


__all__ = [
    "MAX_PAGE_ATTEMPTS",
    "PAGE_BATCH",
    "extract",
    "missing_pages",
    "pending_pages",
    "resume",
    "retryable_pages",
    "start",
    "summary",
]
