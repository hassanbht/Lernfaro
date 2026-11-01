"""Retrieval quality: a controlled multilingual set, measured rather than asserted.

The claim this file is allowed to make is narrow and checkable: over a synthetic
corpus whose answer is known by construction, lexical retrieval finds the section
that contains the words asked for, ranks it first, and refuses to invent evidence
for a section that shares no term with the request. Nothing here measures
teaching quality, and nothing here implies semantic understanding.

Every fixture is synthetic. No user document, provider, model or network call is
involved, and the corpus lives in a temporary directory for the length of a test.
"""

from __future__ import annotations

import math

import pytest

from deeptutor.learning.course_factory import chunks, retrieval
from deeptutor.learning.course_factory.models import BookSection, PageSpan, SourceChunk, SourcePin
from deeptutor.learning.course_factory.store import CourseStore

DIGEST_EN = "a" * 64
DIGEST_DE = "b" * 64
DIGEST_FA = "c" * 64
FINGERPRINT = "f" * 32

# ---------------------------------------------------------------------------
# Synthetic corpus
# ---------------------------------------------------------------------------

#: (pin, section id, section title, page, body). The body is deliberately plain
#: prose: each fact appears once, so a hit is unambiguous rather than lucky.
CORPUS = [
    (DIGEST_EN, "en.pdf", "en-1", "Chapter 1: Database normalisation", 1,
     "Normalisation removes redundancy. The first normal form requires atomic values, "
     "and the second normal form removes partial dependencies on a composite key."),
    (DIGEST_EN, "en.pdf", "en-2", "Chapter 2: Query planning", 2,
     "The query planner estimates cost before it chooses an access path. An index scan "
     "reads fewer pages than a sequential scan when the predicate is selective."),
    (DIGEST_EN, "en.pdf", "en-3", "Chapter 3: Transactions", 3,
     "Each transaction ends in commit or rollback. The write ahead log records changes "
     "before the pages themselves are flushed to disk."),
    (DIGEST_DE, "de.pdf", "de-1", "Kapitel 1: Datenbankmodelle", 1,
     "Das relationale Modell ordnet Daten in Tabellen. Der Primaerschluessel "
     "identifiziert jede Zeile eindeutig, der Fremdschluessel verweist auf eine andere Tabelle."),
    (DIGEST_DE, "de.pdf", "de-2", "Kapitel 2: Abfrageoptimierung", 2,
     "Der Abfrageoptimierer vergleicht Plaene. Eine Indexsuche ist guenstiger als ein "
     "vollstaendiger Durchlauf, wenn nur wenige Zeilen passen."),
    (DIGEST_FA, "fa.pdf", "fa-1", "فصل ۱: پایگاه داده", 1,
     "پایگاه داده رابطه‌ای داده‌ها را در جدول نگه می‌دارد و کلید اصلی هر سطر را "
     "یکتا مشخص می‌کند."),
    (DIGEST_FA, "fa.pdf", "fa-2", "فصل ۲: بهینه‌سازی پرس‌وجو", 2,
     "بهینه‌ساز پرس‌وجو هزینه هر طرح را می‌سنجد و نمایه را برای جست‌وجوی سریع "
     "انتخاب می‌کند."),
]


def _pin(digest: str, key: str) -> SourcePin:
    return SourcePin(
        kb_ref="kb",
        document_key=key,
        title=key.upper(),
        source_digest=digest,
        page_count=3,
    )


PINS = {
    "en.pdf": _pin(DIGEST_EN, "en.pdf"),
    "de.pdf": _pin(DIGEST_DE, "de.pdf"),
    "fa.pdf": _pin(DIGEST_FA, "fa.pdf"),
}


def _sections() -> list[BookSection]:
    return [
        BookSection(
            id=section_id,
            kb_ref="kb",
            document_key=key,
            source_digest=digest,
            title=title,
            start_page=page,
            end_page=page,
        )
        for digest, key, section_id, title, page, _body in CORPUS
    ]


def _chunks() -> list[SourceChunk]:
    built: list[SourceChunk] = []
    for digest, key, section_id, _title, page, body in CORPUS:
        pin = PINS[key]
        built.append(
            SourceChunk(
                id=chunks.chunk_id(digest, key, section_id, 0),
                kb_ref="kb",
                document_key=key,
                source_digest=digest,
                section_id=section_id,
                ordinal=0,
                pages=[page],
                spans=[PageSpan(page=page, start=0, end=len(body))],
                chars=len(body),
                text=body,
            )
        )
    return built


@pytest.fixture
def store(tmp_path) -> CourseStore:
    store = CourseStore(root=tmp_path / "course_factory")
    store.put_chunks(
        _chunks(),
        chunker_version=chunks.CHUNKER_VERSION,
        extraction_fingerprint=FINGERPRINT,
        structure_revision=1,
    )
    return store


def _pins():
    return [PINS["en.pdf"], PINS["de.pdf"], PINS["fa.pdf"]]


def _retrieve(store, query: str, **kwargs):
    return retrieval.retrieve(store, pins=_pins(), sections=_sections(), query=query, **kwargs)


#: query -> the one section that contains it. Deliberately mixed languages and
#: mixed scripts, because a tokenizer that only folds Latin case would pass an
#: English-only set and fail a Persian learner.
GOLDEN = {
    "second normal form": {"en-1"},
    "index scan": {"en-2"},
    "write ahead log": {"en-3"},
    "Primaerschluessel": {"de-1"},
    "Indexsuche": {"de-2"},
    "کلید اصلی": {"fa-1"},
    "نمایه": {"fa-2"},
}


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def _recall_at(hits: list[str], expected: set[str], k: int) -> float:
    if not expected:
        return 0.0
    return len(set(hits[:k]) & expected) / len(expected)


def _precision_at(hits: list[str], expected: set[str], k: int) -> float:
    top = hits[:k]
    if not top:
        return 0.0
    return len(set(top) & expected) / len(top)


def _reciprocal_rank(hits: list[str], expected: set[str]) -> float:
    for index, section_id in enumerate(hits, start=1):
        if section_id in expected:
            return 1 / index
    return 0.0


def _ndcg_at(hits: list[str], expected: set[str], k: int) -> float:
    gains = [1.0 if section_id in expected else 0.0 for section_id in hits[:k]]
    dcg = sum(gain / math.log2(index + 2) for index, gain in enumerate(gains))
    ideal = sum(1.0 / math.log2(index + 2) for index in range(min(len(expected), k)))
    return dcg / ideal if ideal else 0.0


def _evaluate(store) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for query, expected in GOLDEN.items():
        pack = _retrieve(store, query)
        hits = [hit.section_id for hit in pack.hits]
        results.append(
            {
                "query": query,
                "expected": expected,
                "hits": hits,
                "recall": _recall_at(hits, expected, 5),
                "precision": _precision_at(hits, expected, 5),
                "rr": _reciprocal_rank(hits, expected),
                "ndcg": _ndcg_at(hits, expected, 3),
            }
        )
    return results


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_every_golden_query_finds_the_section_that_contains_it(store):
    for row in _evaluate(store):
        assert row["recall"] == 1.0, f"{row['query']} retrieved {row['hits']}"


def test_the_expected_section_is_ranked_first(store):
    for row in _evaluate(store):
        assert row["rr"] == 1.0, f"{row['query']} ranked {row['hits']}"


def test_precision_is_one_over_the_controlled_corpus(store):
    """No padding: a query matching one section returns that section only."""

    for row in _evaluate(store):
        assert row["precision"] == 1.0, f"{row['query']} retrieved {row['hits']}"


def test_ndcg_at_three_is_one_when_the_first_hit_is_right(store):
    for row in _evaluate(store):
        assert row["ndcg"] == 1.0


def test_section_fairness_does_not_pad_a_pack_with_irrelevant_evidence(store):
    pack = _retrieve(store, "write ahead log")

    assert [hit.section_id for hit in pack.hits] == ["en-3"]
    # Every other selected section is reported as having nothing for this query
    # rather than being handed an arbitrary chunk to make coverage look complete.
    assert set(pack.sections_without_evidence) == {"en-1", "en-2", "de-1", "de-2", "fa-1", "fa-2"}
    assert pack.reduced is False


def test_a_query_matching_several_sections_keeps_all_of_them(store):
    pack = _retrieve(store, "index scan sequential scan indexsuche")

    assert {"en-2", "de-2"}.issubset({hit.section_id for hit in pack.hits})


def test_retrieval_is_deterministic_across_runs(store):
    first = _retrieve(store, "index scan")
    second = _retrieve(store, "index scan")

    assert [(hit.chunk_id, hit.score) for hit in first.hits] == [
        (hit.chunk_id, hit.score) for hit in second.hits
    ]


def test_a_heading_only_term_still_finds_its_section(store):
    """A section's own heading is evidence of its topic, and is weighted as context."""

    pack = _retrieve(store, "Abfrageoptimierung")

    assert [hit.section_id for hit in pack.hits] == ["de-2"]
    assert pack.hits[0].score > 0


def test_persian_spellings_compare_equal_without_changing_the_source(store):
    """ZWNJ, Arabic yeh and Persian yeh are orthography, not different words."""

    joined = _retrieve(store, "پرس‌وجو")  # with the zero-width non-joiner
    spaced = _retrieve(store, "پرس وجو")
    arabic_yeh = _retrieve(store, "پايگاه")  # ARABIC YEH instead of FARSI YEH

    assert [hit.section_id for hit in joined.hits] == ["fa-2"]
    assert [hit.section_id for hit in spaced.hits] == ["fa-2"]
    assert [hit.section_id for hit in arabic_yeh.hits] == ["fa-1"]
    # The stored text is untouched by folding: only the token stream is folded.
    assert "‌" in CORPUS[5][5]
    assert "‌" in CORPUS[6][5]


def test_a_german_compound_is_not_found_by_its_parts(store):
    """Honest limitation: lexical matching does not split compounds.

    Written as a passing test on purpose: it records the limitation instead of
    pretending a query for the compound word finds the two words that compose it.
    A semantic or decompounding index would change this, and that is a different
    decision than the one this phase makes.
    """

    pack = _retrieve(store, "Datenbanknormalisierung")

    assert pack.hits == ()
    assert pack.sections_without_evidence, "nothing found must be reported, not padded"


def test_an_excluded_section_is_never_retrieved(store):
    sections = [
        section.model_copy(update={"review": "excluded"}) if section.id == "en-3" else section
        for section in _sections()
    ]

    pack = retrieval.retrieve(store, pins=_pins(), sections=sections, query="write ahead log")

    assert pack.hits == ()
    assert "en-3" not in pack.sections_considered
