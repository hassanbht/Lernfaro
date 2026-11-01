"""Deterministic, section-aware retrieval over persisted chunks.

The thing this module refuses to be: a global top-K search. A single ranked list
over a 400-page book reliably returns the best-matching chunks from the most
prominent early chapters, which would quietly recreate the page-sampling defect
that Phase 4.17.2 removed. So retrieval runs *per section*, keeps at least one
result per section that has chunks, and only then spends a global budget —
best-first, round-robin across sections, so a late chapter cannot be starved by
an early one.

Ranking is BM25 over the section-scoped chunk corpus. That is lexical matching,
not semantic search: it rewards the words a query actually contains and cannot
find a synonym the source never wrote. It is deterministic, needs no model, and
makes no network call, which is what the provider restrictions require.

Nothing here reads a page from the PDF: every result comes from a chunk that was
persisted against one immutable source version, and each result carries the page
spans of the chunk so a citation can name the exact page it came from.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
import unicodedata

from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION
from deeptutor.learning.course_factory.models import (
    BookSection,
    EvidencePackRecord,
    SourceChunk,
    SourceIdentity,
    SourcePage,
    SourcePin,
)

#: Chunks one section may contribute before the global budget is consulted.
PER_SECTION_CHUNKS = 3
#: Chunks one pack may hold, across all sections.
MAX_PACK_CHUNKS = 36
#: Characters one pack may carry. A chunk is ~2,800 characters, so this is
#: roughly twenty full chunks; the rest are recorded as omitted, never dropped
#: silently.
MAX_PACK_CHARS = 60_000
#: BM25 parameters. Chosen by convention, not tuned: there is no evaluation set
#: for course relevance, and pretending otherwise would be a false claim.
BM25_K1 = 1.2
BM25_B = 0.75
#: A hit must match at least one query term. Round-robin fairness is about which
#: *matching* chunks are chosen, not about guaranteeing a section an entry: a
#: section that shares no term with the request has no evidence for it, and
#: padding the pack to reach it would present an arbitrary passage as support.
MIN_HIT_SCORE = 0.0
#: Weight of a query term that appears in the section's own heading. Small on
#: purpose - a heading is context, not a claim - and lexical, not semantic.
TITLE_BOOST = 0.35

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)

#: Function words only. Small, English/German, and deliberately not a stemmer:
#: stemming would make "regulation" match "regulate" and quietly claim a
#: semantic capability this module does not have.
_STOPWORDS = frozenset(
    """
    a an and are as at be been being both but by can could did do does for from
    had has have how if in into is it its may might must no nor not of on or our
    out over own same shall should so some such than that the their them then
    there these they this those through to too under until up very was we were
    what when where which while who whom why will with would you your
    der die das den dem des ein eine einer eines und oder aber ist sind war
    waren wird werden wurde wurden nicht kein keine mit von zu zum zur für auf
    aus bei nach über unter zwischen sich auch als wie wenn dass diese dieser
    dieses im am an es er sie wir ihr ihre
    """.split()
)


#: Orthographic folding for *retrieval representation only*. Arabic yeh and kaf
#: are written as their Persian counterparts, the zero-width non-joiner becomes a
#: space so "پرس‌وجو" and "پرس وجو" tokenize alike, tatweel disappears and the
#: Arabic vowel marks are dropped. None of this changes a meaning, a quotation or
#: stored text - it makes two spellings of the same word compare equal, which is
#: orthography, not semantics.
_FOLD = str.maketrans(
    {
        "\u064a": "\u06cc",  # ARABIC YEH -> FARSI YEH
        "\u0649": "\u06cc",  # ALEF MAKSURA -> FARSI YEH
        "\u0643": "\u06a9",  # ARABIC KAF -> KEHEH
        "\u0640": "",  # TATWEEL
        "\u200c": " ",  # ZERO WIDTH NON-JOINER
        "\u200d": " ",  # ZERO WIDTH JOINER
        "\u00ad": "",  # SOFT HYPHEN
    }
)
_DIACRITICS = re.compile(r"[\u064b-\u0652\u0670]")


def fold(text: str) -> str:
    """Orthographic normalisation applied before tokenising, never before storing."""

    return _DIACRITICS.sub("", unicodedata.normalize("NFKC", str(text or "")).translate(_FOLD))


def tokenize(text: str, *, limit: int = 4_000) -> list[str]:
    """Lowercased word tokens without punctuation, digits kept, stopwords removed."""

    tokens = [
        token
        for token in (match.group(0).casefold() for match in _TOKEN.finditer(fold(text)))
        if len(token) >= 2 and token not in _STOPWORDS
    ]
    return tokens[:limit]


def _ranking(query_tokens: list[str], corpus: list[list[str]]) -> tuple[dict[str, float], float]:
    """Inverse document frequency and mean length for one section-scoped corpus."""

    total = len(corpus) or 1
    document_frequency: dict[str, int] = {}
    for tokens in corpus:
        for token in set(tokens):
            document_frequency[token] = document_frequency.get(token, 0) + 1
    idf: dict[str, float] = {}
    for token in set(query_tokens):
        found = document_frequency.get(token, 0)
        idf[token] = math.log(1 + (total - found + 0.5) / (found + 0.5))
    average = sum(len(tokens) for tokens in corpus) / total if corpus else 0.0
    return idf, average or 1.0


def _bm25(query_tokens: list[str], tokens: list[str], idf: dict[str, float], average: float) -> float:
    if not tokens:
        return 0.0
    counts: dict[str, int] = {}
    for token in tokens:
        counts[token] = counts.get(token, 0) + 1
    length = len(tokens)
    score = 0.0
    for token in query_tokens:
        frequency = counts.get(token, 0)
        if not frequency:
            continue
        weight = idf.get(token, 0.0)
        numerator = frequency * (BM25_K1 + 1)
        denominator = frequency + BM25_K1 * (1 - BM25_B + BM25_B * length / average)
        score += weight * numerator / denominator
    return score


@dataclass(frozen=True)
class EvidenceHit:
    """One retrieved chunk, with everything a citation needs to name its source."""

    chunk_id: str
    kb_ref: str
    document_key: str
    source_digest: str
    section_id: str
    section_title: str
    ordinal: int
    pages: tuple[int, ...]
    spans: tuple[tuple[int, int, int], ...]
    text: str
    score: float
    source_title: str = ""

    def page_slices(self) -> tuple[SourcePage, ...]:
        """Split the chunk back into (page, text) pieces using its stored spans.

        This is why a chunk keeps one span per contributing page rather than a
        single "start page": a quote taken from the third page of a chunk is
        verifiable against *that* page, not against the first one.
        """

        pieces: list[SourcePage] = []
        body = self.text
        for page, start, end in self.spans:
            if start >= len(body):
                continue
            piece = body[start:min(end, len(body))].strip()
            if not piece:
                continue
            pieces.append(
                SourcePage(
                    kb_ref=self.kb_ref,
                    document_key=self.document_key,
                    page=page,
                    text=piece,
                    section_id=self.section_id,
                    source_title=self.source_title,
                )
            )
        return tuple(pieces)


@dataclass(frozen=True)
class EvidencePack:
    """Bounded, reproducible evidence for one generation request.

    ``reduced`` and ``omitted_chunks`` exist so a budget cut is visible instead
    of being mistaken for "the book had nothing more to offer".
    """

    query: str
    hits: tuple[EvidenceHit, ...]
    pages: tuple[SourcePage, ...]
    sections_considered: tuple[str, ...]
    sections_with_evidence: tuple[str, ...]
    sections_without_evidence: tuple[str, ...]
    sources: tuple[SourceIdentity, ...]
    omitted_chunks: int = 0
    reduced: bool = False

    @property
    def chars(self) -> int:
        return sum(len(page.text) for page in self.pages)

    @property
    def chunk_ids(self) -> tuple[str, ...]:
        return tuple(hit.chunk_id for hit in self.hits)

    def record(self, *, pack_id: str, module_id: str = "", created_at: float = 0.0) -> EvidencePackRecord:
        """The durable summary stored on the revision. Never the chunk text."""

        return EvidencePackRecord(
            id=pack_id,
            module_id=module_id,
            chunk_ids=list(self.chunk_ids),
            section_ids=list(self.sections_with_evidence),
            sections_without_evidence=list(self.sections_without_evidence),
            sources=list(self.sources),
            chars=self.chars,
            pages=len(self.pages),
            reduced=self.reduced,
            omitted_chunks=self.omitted_chunks,
            created_at=created_at,
        )


def _query_tokens(query: str) -> list[str]:
    tokens = tokenize(query)
    if tokens:
        return tokens[:120]
    return []


def _empty(
    query: str,
    sections: list[BookSection],
    sources: tuple[SourceIdentity, ...],
    *,
    searchable: list[str],
) -> EvidencePack:
    return EvidencePack(
        query=query,
        hits=(),
        pages=(),
        sections_considered=tuple(section.id for section in sections),
        sections_with_evidence=tuple(searchable),
        sections_without_evidence=tuple(
            section.id for section in sections if section.id not in set(searchable)
        ),
        sources=sources,
    )


def retrieve(
    store,
    *,
    pins: list[SourcePin],
    sections: list[BookSection],
    query: str,
    per_section: int = PER_SECTION_CHUNKS,
    max_chunks: int = MAX_PACK_CHUNKS,
    max_chars: int = MAX_PACK_CHARS,
) -> EvidencePack:
    """Retrieve the best chunks of every selected section, then bound the total.

    ``store`` is the owner's own course store, so authorization is structural:
    there is no parameter with which a caller could ask for another account's
    chunks, and a chunk id from elsewhere simply is not in this database.
    """

    considered = [section for section in sections if section.review != "excluded"]
    pins_by_key = {(pin.kb_ref, pin.document_key, pin.source_digest): pin for pin in pins}
    identities: list[SourceIdentity] = []
    by_section: dict[str, list[SourceChunk]] = {}
    section_of: dict[str, BookSection] = {}
    for section in considered:
        key = (section.kb_ref, section.document_key, section.source_digest)
        if key not in pins_by_key:
            continue
        section_of[section.id] = section
        identities.append(
            SourceIdentity(
                kb_ref=section.kb_ref,
                document_key=section.document_key,
                source_digest=section.source_digest,
                title=pins_by_key[key].title,
            )
        )
        by_section.setdefault(section.id, [])

    for key, pin in pins_by_key.items():
        if not any(
            (section.kb_ref, section.document_key, section.source_digest) == key
            for section in considered
        ):
            continue
        for chunk in store.chunks_for_source(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=CHUNKER_VERSION,
        ):
            if chunk.section_id in by_section:
                by_section[chunk.section_id].append(chunk)

    unique_identities = tuple({(item.kb_ref, item.document_key, item.source_digest): item for item in identities}.values())
    searchable = [section_id for section_id, items in by_section.items() if items]
    tokens = _query_tokens(query) or _query_tokens(
        " ".join(section_of[section_id].title for section_id in by_section)
    )
    if not searchable:
        return _empty(query, considered, unique_identities, searchable=[])

    corpus = [tokenize(chunk.text) for chunk in (c for items in by_section.values() for c in items)]
    idf, average = _ranking(tokens, corpus)

    ranked: dict[str, list[EvidenceHit]] = {}
    for section_id, items in by_section.items():
        section = section_of[section_id]
        pin = pins_by_key[(section.kb_ref, section.document_key, section.source_digest)]
        title_tokens = set(tokenize(section.title))
        scored: list[tuple[float, int, SourceChunk]] = [
            (
                _bm25(tokens, tokenize(chunk.text), idf, average)
                + TITLE_BOOST * len(title_tokens.intersection(tokens)),
                chunk.ordinal,
                chunk,
            )
            for chunk in items
        ]
        if tokens:
            # Only chunks that actually share a term with the request. The
            # heading boost above can only lift a chunk that already matched.
            scored = [row for row in scored if row[0] > MIN_HIT_SCORE]
        # Deterministic order: relevance, then document order. A tie never
        # depends on database row order.
        scored.sort(key=lambda row: (-row[0], row[1]))
        if not tokens:
            scored.sort(key=lambda row: row[1])
        ranked[section_id] = [
            EvidenceHit(
                chunk_id=chunk.id,
                kb_ref=chunk.kb_ref,
                document_key=chunk.document_key,
                source_digest=chunk.source_digest,
                section_id=chunk.section_id,
                section_title=section.title,
                ordinal=chunk.ordinal,
                pages=tuple(chunk.pages),
                spans=tuple((span.page, span.start, span.end) for span in chunk.spans),
                text=chunk.text,
                score=round(score, 6),
                source_title=pin.title,
            )
            for score, _, chunk in scored[: max(1, per_section)]
        ]

    # Round-robin by section, best hit first: every section that has chunks puts
    # one forward before any section contributes a second.
    ordered: list[EvidenceHit] = []
    depth = 0
    while len(ordered) < max_chunks:
        added = False
        for section in considered:
            bucket = ranked.get(section.id, [])
            if depth < len(bucket):
                ordered.append(bucket[depth])
                added = True
                if len(ordered) >= max_chunks:
                    break
        depth += 1
        if not added:
            break

    kept: list[EvidenceHit] = []
    total = 0
    omitted = 0
    for hit in ordered:
        if total + len(hit.text) > max_chars and kept:
            omitted += 1
            continue
        kept.append(hit)
        total += len(hit.text)

    pages: list[SourcePage] = []
    seen: set[tuple[str, int]] = set()
    for hit in kept:
        for piece in hit.page_slices():
            key = (piece.document_key, piece.page)
            if key in seen:
                continue
            seen.add(key)
            pages.append(piece)

    # Evidence is presented in source order, not in ranking order. A generator
    # reading a book should see page 12 before page 300, and a bounded selection
    # over this list must be able to reach the last page of each document.
    order = {pin.document_key: index for index, pin in enumerate(pins)}
    pages.sort(key=lambda item: (order.get(item.document_key, len(order)), item.page))

    return EvidencePack(
        query=query,
        hits=tuple(kept),
        pages=tuple(pages),
        sections_considered=tuple(section.id for section in considered),
        sections_with_evidence=tuple(section.id for section in considered if ranked.get(section.id)),
        sections_without_evidence=tuple(
            section.id for section in considered if not ranked.get(section.id)
        ),
        sources=unique_identities,
        omitted_chunks=omitted,
        reduced=bool(omitted),
    )


def resolve_chunk(store, *, pins: list[SourcePin], chunk_id: str) -> EvidenceHit | None:
    """One persisted chunk, but only if it belongs to one of *these* pins."""

    for pin in pins:
        for chunk in store.chunks_for_source(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=CHUNKER_VERSION,
        ):
            if chunk.id != chunk_id:
                continue
            section_title = ""
            return EvidenceHit(
                chunk_id=chunk.id,
                kb_ref=chunk.kb_ref,
                document_key=chunk.document_key,
                source_digest=chunk.source_digest,
                section_id=chunk.section_id,
                section_title=section_title,
                ordinal=chunk.ordinal,
                pages=tuple(chunk.pages),
                spans=tuple((span.page, span.start, span.end) for span in chunk.spans),
                text=chunk.text,
                score=0.0,
                source_title=pin.title,
            )
    return None


__all__ = [
    "BM25_B",
    "BM25_K1",
    "MIN_HIT_SCORE",
    "TITLE_BOOST",
    "MAX_PACK_CHARS",
    "MAX_PACK_CHUNKS",
    "PER_SECTION_CHUNKS",
    "EvidenceHit",
    "EvidencePack",
    "fold",
    "resolve_chunk",
    "retrieve",
    "tokenize",
]
