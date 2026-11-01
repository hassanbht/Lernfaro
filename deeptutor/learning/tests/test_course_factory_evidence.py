"""Persistent evidence retrieval: stored chunks, real scoping, multi-source identity.

The defect this file is built around is subtler than a wrong page range: a
retriever that ranks every chunk in the book once will hand back the strongest
early chapters and starve the rest, which is page sampling wearing a different
name. So the retrieval tests do not merely assert "something came back" - they
assert that every selected section contributed, that a late-chapter query
returns late-chapter evidence, and that a chunk's identity follows its source
version rather than a filename.

No provider is reachable from this file. Generation runs on the deterministic
test generator, which production refuses twice.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from deeptutor.learning.course_factory import chunks, generator as gen, retrieval
from deeptutor.learning.course_factory import service
from deeptutor.learning.course_factory.store import CourseStore


def marker(page: int, topic: str = "PETUNIA") -> str:
    return f"{topic}{page:02d}"


CHAPTERS = {1: "Chapter 1: Foundations", 4: "Chapter 2: Reactions", 7: "Chapter 3: Summary"}


def _page_text(page: int, topic: str = "PETUNIA") -> str:
    title = CHAPTERS.get(page, f"Section {page}")
    return (
        f"{title}\n"
        f"Page {page} states fact number {page * 7}: the marker {marker(page, topic)} "
        f"appears only on this page of the book and nowhere else. "
        f"The paragraph continues with detail about item {page} and its place in "
        f"the wider argument of the chapter, at some length."
    )


def _write_book(path: Path, pages: list[int], *, toc=None, topic: str = "PETUNIA") -> Path:
    book = pymupdf.open()
    for page in pages:
        sheet = book.new_page()
        sheet.insert_text((72, 72), _page_text(page, topic), fontsize=11)
    if toc:
        book.set_toc([[1, title, page] for page, title in toc.items()])
    book.save(path)
    book.close()
    return path


def _wire(monkeypatch, mapping: dict[tuple[str, str], Path]) -> None:
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb, key: mapping.get((kb, key)) if mapping.get((kb, key), None) and mapping[(kb, key)].exists() else None,
    )
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.TEST_PROVIDER_ID)


@pytest.fixture
def book(tmp_path, monkeypatch) -> Path:
    path = _write_book(tmp_path / "book.pdf", list(range(1, 8)), toc=CHAPTERS)
    _wire(monkeypatch, {("kb1", "book.pdf"): path})
    return path


@pytest.fixture
def store(tmp_path) -> CourseStore:
    return CourseStore(root=tmp_path / "course_factory")


@pytest.fixture
def course(book, store):
    return service.create_course(store, kb_ref="kb1", document_key="book.pdf")


def _prepared(store: CourseStore, course):
    """Extract, detect structure, store chunks and propose an outline."""

    course = service.extract_pages(store, course.id, max_batches=10)
    course = service.detect_structure(store, course.id)
    course = service.persist_chunks(store, course.id)
    return service.generate_outline(store, course.id, request_id="req-outline")[0]


def _pins(course):
    return list(course.sources)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def test_chunks_are_persisted_against_the_source_version(course, store):
    course = service.extract_pages(store, course.id, max_batches=10)
    course = service.detect_structure(store, course.id)
    course = service.persist_chunks(store, course.id)

    pin = course.sources[0]
    stored = store.chunks_for_source(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        chunker_version=chunks.CHUNKER_VERSION,
    )
    manifest = store.chunk_manifest(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        chunker_version=chunks.CHUNKER_VERSION,
    )

    assert stored, "persisting chunks must actually store rows"
    assert manifest is not None and manifest.complete is True
    assert manifest.expected_chunks == len(stored) == manifest.persisted_chunks
    assert all(chunk.source_digest == pin.source_digest for chunk in stored)
    assert all(chunk.document_key == pin.document_key for chunk in stored)
    assert all(chunk.text.strip() for chunk in stored)


def test_persisting_twice_does_not_duplicate_chunks(course, store):
    course = service.extract_pages(store, course.id, max_batches=10)
    course = service.detect_structure(store, course.id)
    course = service.persist_chunks(store, course.id)
    pin = course.sources[0]
    first = store.chunks_for_source(
        kb_ref=pin.kb_ref, document_key=pin.document_key, source_digest=pin.source_digest
    )
    course = service.persist_chunks(store, course.id)
    second = store.chunks_for_source(
        kb_ref=pin.kb_ref, document_key=pin.document_key, source_digest=pin.source_digest
    )

    assert [chunk.id for chunk in first] == [chunk.id for chunk in second]
    assert len(store.chunks_for_source(
        kb_ref=pin.kb_ref, document_key=pin.document_key, source_digest=pin.source_digest
    )) == len(first)


def test_chunk_ids_are_stable_and_versioned(course, store):
    course = service.extract_pages(store, course.id, max_batches=10)
    course = service.detect_structure(store, course.id)
    pin = course.sources[0]
    section = course.sections_of(pin)[0]
    texts = service._pin_texts(pin, list(range(section.start_page, section.end_page + 1)))

    first = chunks.build(pin, section, texts)
    second = chunks.build(pin, section, texts)
    other_version = chunks.build(pin, section, texts, version=chunks.CHUNKER_VERSION + 1)

    assert [chunk.id for chunk in first] == [chunk.id for chunk in second]
    assert all(chunk.id not in {item.id for item in first} for chunk in other_version)
    assert all(chunk.document_key in chunk.id or chunk.id.startswith("chk_") for chunk in first)


def test_chunks_of_two_source_versions_coexist(course, store):
    course = service.extract_pages(store, course.id, max_batches=10)
    course = service.detect_structure(store, course.id)
    pin = course.sources[0]
    section = course.sections_of(pin)[0]
    texts = service._pin_texts(pin, list(range(section.start_page, section.end_page + 1)))
    built = chunks.build(pin, section, texts)
    other = chunks.build(pin, section, texts, version=chunks.CHUNKER_VERSION + 1)
    assert {chunk.id for chunk in built}.isdisjoint({chunk.id for chunk in other})
    store.put_chunks(
        built,
        chunker_version=chunks.CHUNKER_VERSION,
        extraction_fingerprint="a" * 32,
        structure_revision=1,
    )
    store.put_chunks(
        other,
        chunker_version=chunks.CHUNKER_VERSION + 1,
        extraction_fingerprint="b" * 32,
        structure_revision=1,
    )

    assert store.count_chunks(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        chunker_version=chunks.CHUNKER_VERSION,
    ) == len(built)
    assert store.count_chunks(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        chunker_version=chunks.CHUNKER_VERSION + 1,
    ) == len(other)


def test_another_account_cannot_read_these_chunks(course, store, tmp_path):
    course = _prepared(store, course)
    pin = course.sources[0]
    other = CourseStore(root=tmp_path / "other_account")

    assert store.count_chunks(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        chunker_version=chunks.CHUNKER_VERSION,
    ) > 0
    assert other.count_chunks(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        chunker_version=chunks.CHUNKER_VERSION,
    ) == 0
    assert other.chunks_for_source(
        kb_ref=pin.kb_ref, document_key=pin.document_key, source_digest=pin.source_digest
    ) == []


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------


def test_retrieval_returns_late_section_evidence_for_a_late_query(course, store):
    course = _prepared(store, course)
    sections = service._selected_sections(course)
    pack = retrieval.retrieve(store, pins=_pins(course), sections=sections, query="marker PETUNIA07")

    assert pack.hits
    assert any(7 in hit.pages for hit in pack.hits)
    assert any(page.page == 7 for page in pack.pages)


def test_no_selected_section_is_starved_by_a_global_ranking(course, store):
    course = _prepared(store, course)
    sections = service._selected_sections(course)
    # A query that matches the first chapter's wording most strongly.
    pack = retrieval.retrieve(store, pins=_pins(course), sections=sections, query="Foundations chapter one")

    assert len(sections) >= 2
    assert set(pack.sections_with_evidence) == {section.id for section in sections}
    assert pack.sections_without_evidence == ()
    # Every section put a hit forward before any section contributed a second.
    first_round = {hit.section_id for hit in pack.hits[: len(sections)]}
    assert first_round == {section.id for section in sections}


def test_an_excluded_section_is_never_retrieved(course, store):
    course = _prepared(store, course)
    pin = course.sources[0]
    dropped = course.sections_of(pin)[-1]
    payload = [
        {"id": section.id, "title": section.title, "start_page": section.start_page,
         "end_page": section.end_page, "review": "excluded"}
        for section in course.sections_of(pin)
    ]
    course = service.update_structure(store, course.id, payload=payload)
    pack = retrieval.retrieve(
        store, pins=_pins(course), sections=service._selected_sections(course), query="marker PETUNIA07"
    )

    assert dropped.id in {section.id for section in course.sections if section.review == "excluded"}
    assert dropped.id not in pack.sections_with_evidence
    assert all(dropped.id != hit.section_id for hit in pack.hits)


def test_retrieval_is_deterministic(course, store):
    course = _prepared(store, course)
    sections = service._selected_sections(course)
    first = retrieval.retrieve(store, pins=_pins(course), sections=sections, query="detail item chapter")
    second = retrieval.retrieve(store, pins=_pins(course), sections=sections, query="detail item chapter")

    assert first.chunk_ids == second.chunk_ids
    assert [page.page for page in first.pages] == [page.page for page in second.pages]


def test_a_page_slice_keeps_the_page_it_came_from(course, store):
    course = _prepared(store, course)
    pack = retrieval.retrieve(
        store, pins=_pins(course), sections=service._selected_sections(course), query="marker"
    )

    for hit in pack.hits:
        for page, start, end in hit.spans:
            assert 0 <= start < len(hit.text)
            assert hit.text[start:min(end, len(hit.text))].strip()
        assert [piece.page for piece in hit.page_slices()] == [span[0] for span in hit.spans if hit.text[span[1]:span[2]].strip()]


# ---------------------------------------------------------------------------
# Generation integration
# ---------------------------------------------------------------------------


def test_outline_records_the_chunks_it_was_built_from(course, store):
    course = _prepared(store, course)
    revision = course.current()
    packs = revision.evidence_packs

    assert packs, "an outline must record which chunks supplied it"
    assert packs[0].chunk_ids
    assert packs[0].sources and packs[0].sources[0].document_key == "book.pdf"
    assert {(item.kb_ref, item.document_key) for item in revision.evidence} <= {
        (pin.kb_ref, pin.document_key) for pin in course.sources
    }


def test_outline_evidence_reaches_the_last_page_of_the_book(course, store):
    course = _prepared(store, course)
    pages = {item.page for item in course.current().evidence if item.verified}

    assert 7 in pages


def test_lesson_evidence_resolves_citations_to_chunks(course, store):
    course = _prepared(store, course)
    course = service.approve_structure(store, course.id)
    course = service.approve_outline(store, course.id, request_id="req-approve")
    course, _ = service.generate_lessons(store, course.id, request_id="req-lessons")
    lesson = course.current().lessons[0]

    payload = service.lesson_evidence(store, course, lesson_id=lesson.id)

    assert payload["citations"]
    assert all(citation["document"] == "book.pdf" for citation in payload["citations"])
    assert all(citation["source_title"] for citation in payload["citations"])
    assert all(citation["chunk_ids"] for citation in payload["citations"])
    assert payload["pack"] is not None


def test_lesson_evidence_of_another_account_resolves_to_nothing(course, store, tmp_path):
    course = _prepared(store, course)
    course = service.approve_structure(store, course.id)
    course = service.approve_outline(store, course.id, request_id="req-approve")
    course, _ = service.generate_lessons(store, course.id, request_id="req-lessons")
    lesson = course.current().lessons[0]
    other = CourseStore(root=tmp_path / "other_account")

    payload = service.lesson_evidence(other, course, lesson_id=lesson.id)

    assert payload["citations"]
    assert all(citation["chunk_ids"] == [] for citation in payload["citations"])


def test_a_late_lesson_reads_its_own_section(course, store):
    course = _prepared(store, course)
    course = service.approve_structure(store, course.id)
    course = service.approve_outline(store, course.id, request_id="req-approve")
    course, _ = service.generate_lessons(store, course.id, request_id="req-lessons")
    revision = course.current()
    index = {item.id: item for item in revision.evidence}
    sections = {section.id: section for section in course.sections}
    checked = 0

    for lesson in revision.lessons:
        module = next(item for item in revision.outline.modules if item.id == lesson.module_id)
        allowed = [sections[item] for item in module.section_ids if item in sections]
        if not allowed:
            continue
        cited = {
            (index[item].document_key, index[item].page)
            for block in lesson.blocks
            for item in block.evidence_ids
            if item in index
        }
        assert cited
        assert all(
            any(section.document_key == document and section.covers(page) for section in allowed)
            for document, page in cited
        ), f"lesson {lesson.id} cited a page outside its module's sections"
        checked += 1

    assert checked, "at least one lesson must declare the sections it was built from"


# ---------------------------------------------------------------------------
# Multiple sources
# ---------------------------------------------------------------------------


def test_two_documents_with_the_same_page_numbers_stay_distinct(tmp_path, monkeypatch):
    first = _write_book(tmp_path / "a.pdf", [1, 2, 3], topic="ALPHA")
    second = _write_book(tmp_path / "b.pdf", [1, 2, 3], topic="BETA")
    _wire(monkeypatch, {("kb1", "a.pdf"): first, ("kb1", "b.pdf"): second})
    store = CourseStore(root=tmp_path / "course_factory")
    course = service.create_course(store, kb_ref="kb1", document_key="a.pdf")
    course = service.add_source(store, course.id, kb_ref="kb1", document_key="b.pdf")
    course = service.extract_pages(store, course.id, max_batches=20)
    course = service.detect_structure(store, course.id, force=True)
    course = service.persist_chunks(store, course.id)
    course = service.generate_outline(store, course.id, request_id="req-outline")[0]

    assert {pin.document_key for pin in course.sources} == {"a.pdf", "b.pdf"}
    pairs = {(item.document_key, item.page) for item in course.current().evidence if item.verified}
    assert ("a.pdf", 2) in pairs or ("b.pdf", 2) in pairs
    assert {document for document, _ in pairs} == {"a.pdf", "b.pdf"}

    pack = course.current().evidence_packs[0]
    assert {source.document_key for source in pack.sources} == {"a.pdf", "b.pdf"}


def test_every_evidence_row_names_a_document_the_course_holds(course, store):
    course = _prepared(store, course)

    assert course.current().evidence
    for item in course.current().evidence:
        assert item.document_key, "a citation without a document cannot be resolved"
        assert course.source_for(item.kb_ref, item.document_key) is not None
        pin = course.source_for(item.kb_ref, item.document_key)
        assert 1 <= item.page <= pin.page_count


# ---------------------------------------------------------------------------
# Coverage and review policy
# ---------------------------------------------------------------------------


def test_coverage_separates_processing_chunks_and_representation(course, store):
    course = _prepared(store, course)
    report = service.coverage(course, store=store)

    assert report["processing"]["complete"] is True
    assert report["chunks"]["complete"] is True
    assert report["retrieval"]["selected_sections"] > 0
    assert report["retrieval"]["searchable_sections"] > 0
    assert report["educational"]["sections_covered"] > 0
    assert report["representation"]
    assert {
        row["state"] for row in report["representation"]
    } <= {"represented", "not_represented"}


def test_approval_refuses_while_the_structure_needs_review(tmp_path, monkeypatch):
    # No bookmarks: boundaries come from headings, which is a proposal, so the
    # structure has to be reviewed before an outline can be approved.
    path = _write_book(tmp_path / "plain.pdf", [1, 2, 3, 4])
    _wire(monkeypatch, {("kb1", "plain.pdf"): path})
    store = CourseStore(root=tmp_path / "course_factory")
    course = service.create_course(store, kb_ref="kb1", document_key="plain.pdf")
    course = service.extract_pages(store, course.id, max_batches=10)
    course = service.detect_structure(store, course.id, force=True)
    assert course.structure_state == "needs_review"
    course = service.persist_chunks(store, course.id)
    course = service.generate_outline(store, course.id, request_id="req-outline")[0]

    with pytest.raises(service.CourseFactoryError) as failure:
        service.approve_outline(store, course.id, request_id="req-approve")
    assert failure.value.code == "structure_review_required"

    course = service.approve_structure(store, course.id)
    course = service.approve_outline(store, course.id, request_id="req-approve")
    assert course.current().state == "outline_approved"


def test_approval_refuses_when_the_chunk_set_is_incomplete(course, store):
    """A durable checkpoint that has not caught up blocks approval."""

    course = _prepared(store, course)
    pin = course.sources[0]
    manifest = store.chunk_manifest(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        chunker_version=chunks.CHUNKER_VERSION,
    )
    assert manifest is not None and manifest.complete is True
    store.save_chunk_manifest(
        manifest.model_copy(
            update={"expected_chunks": manifest.expected_chunks + 1, "complete": False}
        )
    )

    with pytest.raises(service.CourseFactoryError) as failure:
        service.approve_outline(store, course.id, request_id="req-approve")
    assert failure.value.code == "chunks_incomplete"
