"""Deterministic, page-aware, section-aware chunks with per-page provenance.

A chunk exists so that generated content can point back at exact page numbers,
so its provenance is the point of it: identity, source version, section, and the
character span each contributing page occupies in the chunk. Two runs over the
same digest, section and text produce byte-identical chunks, which is what lets
a resumed job reuse its earlier output instead of duplicating it.

``CHUNKER_VERSION`` is part of the identity, not metadata: when the splitting
rule changes, the old chunks stay valid for the revisions that cite them and a
new chunk set is written beside them, keyed by the new version.

Sizes reuse the reader's own convention rather than inventing new ones: a
"section" there is ~2,800 characters (about one dense printed page) and never
longer than 4,200 even without a paragraph break, so a chunk here feels the same
size to the reader and to a model.
"""

from __future__ import annotations

import hashlib
import re

from deeptutor.learning.course_factory.models import BookSection, PageSpan, SourceChunk, SourcePin

CHUNK_TARGET_CHARS = 2800
CHUNK_HARD_CHARS = 4200
MAX_PAGES_PER_CHUNK = 4
#: Bumped when the splitting rule changes. Historical chunks keep their version.
CHUNKER_VERSION = 1
#: Ceiling on stored chunk text, so one pathological paragraph cannot bloat a row.
MAX_CHUNK_TEXT = 20_000


def chunk_id(
    source_digest: str, document_key: str, section_id: str, ordinal: int, version: int = CHUNKER_VERSION
) -> str:
    """Stable id: same document version, section, ordinal and rule always agree.

    ``document_key`` is part of the hash as well as the digest, because two
    documents can legitimately hold identical bytes; identity must not silently
    merge them.
    """

    digest = hashlib.sha256(
        f"{source_digest}:{document_key}:{section_id}:{ordinal}:v{version}".encode("utf-8")
    ).hexdigest()[:12]
    return f"chk_{digest}_{ordinal:04d}"


def _paragraphs(text: str) -> list[str]:
    normalised = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return [block.strip() for block in normalised.split("\n\n") if block.strip()]


def _hard_split(block: str, limit: int) -> list[str]:
    """Break an over-long paragraph at whitespace near *limit*, else mid-word."""

    if len(block) <= limit:
        return [block]
    pieces: list[str] = []
    remaining = block
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = window.rfind(" ")
        if cut < limit // 2:
            cut = limit
        pieces.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        pieces.append(remaining)
    return [piece for piece in pieces if piece]


def build(
    pin: SourcePin,
    section: BookSection,
    texts: dict[int, str],
    *,
    target_chars: int = CHUNK_TARGET_CHARS,
    hard_chars: int = CHUNK_HARD_CHARS,
    max_pages: int = MAX_PAGES_PER_CHUNK,
    version: int = CHUNKER_VERSION,
) -> list[SourceChunk]:
    """Cut one section's page texts into chunks, keeping every page mapping.

    Pages are consumed in order and only within the section's range. A paragraph
    that has to be split keeps its page association because the split happens
    after the page is known, and a chunk that spans pages records one span per
    page rather than a single approximate citation page.
    """

    if section.end_page < section.start_page:
        return []
    texts = {page: text for page, text in texts.items() if section.covers(page)}
    chunks: list[SourceChunk] = []
    buffer: list[str] = []
    spans: list[PageSpan] = []
    pages: list[int] = []
    size = 0

    def flush() -> None:
        nonlocal buffer, spans, pages, size
        body = "\n\n".join(buffer).strip()
        if not body:
            buffer, spans, pages, size = [], [], [], 0
            return
        ordinal = len(chunks)
        chunks.append(
            SourceChunk(
                id=chunk_id(pin.source_digest, pin.document_key, section.id, ordinal, version),
                kb_ref=pin.kb_ref,
                document_key=pin.document_key,
                source_digest=pin.source_digest,
                section_id=section.id,
                ordinal=ordinal,
                pages=list(dict.fromkeys(pages)),
                spans=spans,
                chars=len(body),
                text=body[:MAX_CHUNK_TEXT],
            )
        )
        buffer, spans, pages, size = [], [], [], 0

    for page in range(section.start_page, section.end_page + 1):
        text = str(texts.get(page, "") or "")
        if not text.strip():
            continue
        for block in _paragraphs(text):
            for piece in _hard_split(block, hard_chars):
                piece_len = len(piece)
                if buffer and (size + piece_len > target_chars or len(set(pages)) >= max_pages):
                    flush()
                if not buffer:
                    pages = []
                offset = size + (2 if buffer else 0)
                buffer.append(piece)
                pages.append(page)
                spans.append(PageSpan(page=page, start=offset, end=offset + piece_len))
                size = offset + piece_len
                if size >= target_chars:
                    flush()
    flush()
    return chunks


def build_all(
    pin: SourcePin,
    sections: list[BookSection],
    texts: dict[int, str],
    **kwargs: object,
) -> list[SourceChunk]:
    """Chunks for every selected section, in source order."""

    built: list[SourceChunk] = []
    for section in sections:
        if section.review == "excluded":
            continue
        built.extend(build(pin, section, texts, **kwargs))  # type: ignore[arg-type]
    return built


def pages_of(chunks: list[SourceChunk]) -> set[int]:
    return {page for chunk in chunks for page in chunk.pages}


def summarise(chunks: list[SourceChunk]) -> dict[str, int]:
    """Counts a job may report; computed from stored chunks, never estimated."""

    return {
        "chunks": len(chunks),
        "pages": len(pages_of(chunks)),
        "chars": sum(chunk.chars for chunk in chunks),
    }


__all__ = [
    "CHUNKER_VERSION",
    "CHUNK_HARD_CHARS",
    "CHUNK_TARGET_CHARS",
    "MAX_CHUNK_TEXT",
    "MAX_PAGES_PER_CHUNK",
    "build",
    "build_all",
    "chunk_id",
    "pages_of",
    "summarise",
]
