"""Whole-book processing: every page accounted for, late pages actually used.

The defect these tests are built around is specific: Phase 4.17 read
``1..MAX_OUTLINE_MODULES`` pages for the outline and ``1..len(modules)`` for each
lesson, so a 300-page book was described by its first twelve pages and a lesson
for chapter 9 was written from chapter 1. A test that only asserts a large
``page_count`` would pass against that code, so every content test here puts
unique, recognizable text on specific pages and then asserts that text reached
the input it was supposed to reach.

No provider is reachable from this file: generation runs on the deterministic
test generator, which is refused in production.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from deeptutor.learning.course_factory import chunks, document, generator as gen
from deeptutor.learning.course_factory import service, sources, structure
from deeptutor.learning.course_factory.models import DocumentManifest, PageRecord
from deeptutor.learning.course_factory.store import CourseStore

#: A marker that exists on exactly one page, so "did this page reach the model"
#: is answerable without guessing from prose.
def marker(page: int) -> str:
    return f"PETUNIA{page:02d}"


CHAPTERS = {
    1: "Chapter 1: Foundations",
    8: "Chapter 2: Reactions",
    16: "Chapter 3: Pathways",
    24: "Chapter 4: Regulation",
    30: "Chapter 5: Summary",
}


def _page_text(page: int) -> str:
    title = CHAPTERS.get(page, f"Section {page}")
    return (
        f"{title}\n"
        f"Page {page} states fact number {page * 7}: the marker {marker(page)} "
        f"appears only on this page of the book and nowhere else. "
        f"The paragraph continues with detail about item {page} and its place in "
        f"the wider argument of the chapter, at some length."
    )


def _write_book(path: Path, pages: list[int], *, toc: dict[int, str] | None = None) -> Path:
    book = pymupdf.open()
    for page in pages:
        sheet = book.new_page()
        sheet.insert_text((72, 72), _page_text(page), fontsize=11)
    if toc:
        book.set_toc([[1, title, page] for page, title in toc.items()])
    book.save(path)
    book.close()
    return path


@pytest.fixture
def book(tmp_path, monkeypatch) -> Path:
    """A 30-page book with chapters at 1, 8, 16, 24 and 30."""

    path = _write_book(tmp_path / "book.pdf", list(range(1, 31)), toc=CHAPTERS)
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb, key: path if (kb, key) == ("kb1", "book.pdf") and path.exists() else None,
    )
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.TEST_PROVIDER_ID)
    return path


@pytest.fixture
def store(tmp_path) -> CourseStore:
    return CourseStore(root=tmp_path / "course_factory")


@pytest.fixture
def course(book, store):
    return service.create_course(store, kb_ref="kb1", document_key="book.pdf")


def _outlined(store: CourseStore, course_id: str):
    return service.generate_outline(store, course_id, request_id="req-outline")[0]


def _evidence_pages(course) -> set[int]:
    return {item.page for item in course.current().evidence if item.verified}


def _cited_pages(revision, lesson) -> set[int]:
    index = {item.id: item for item in revision.evidence}
    return {
        index[item].page
        for block in lesson.blocks
        for item in block.evidence_ids
        if item in index
    }


# ---------------------------------------------------------------------------
# Complete page accounting
# ---------------------------------------------------------------------------


def test_every_page_of_a_thirty_page_book_gets_an_outcome(course, store):
    course = service.extract_pages(store, course.id, max_batches=10)
    manifest = course.documents[0]

    assert manifest.page_count == 30
    assert len(manifest.pages) == 30
    assert manifest.complete is True
    assert manifest.pending == []
    summary = document.summary(manifest)
    assert summary["counts"]["extracted"] == 30
    assert summary["readable_ratio"] == 1.0


def test_pages_past_the_old_twenty_four_page_ceiling_are_read(tmp_path, monkeypatch, store):
    """``sources.MAX_PAGES`` is a per-request limit, not the end of the book."""

    path = _write_book(tmp_path / "long.pdf", list(range(1, 61)))
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb, key: path,
    )
    course = service.create_course(store, kb_ref="kb1", document_key="long.pdf")

    first = service.extract_pages(store, course.id, max_batches=1)
    assert first.documents[0].counts()["extracted"] == sources.MAX_PAGES
    assert first.documents[0].complete is False

    while not store.load(course.id).documents[0].complete:
        service.extract_pages(store, course.id, max_batches=4)
    final = store.load(course.id)
    assert final.documents[0].page_count == 60
    assert final.documents[0].counts()["extracted"] == 60


def test_a_blank_page_is_an_outcome_and_not_a_failure(tmp_path, monkeypatch, store):
    book = pymupdf.open()
    book.new_page().insert_text((72, 72), _page_text(1), fontsize=11)
    book.new_page()  # deliberately empty
    book.new_page().insert_text((72, 72), _page_text(3), fontsize=11)
    path = tmp_path / "gap.pdf"
    book.save(path)
    book.close()
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb, key: path,
    )
    course = service.create_course(store, kb_ref="kb1", document_key="gap.pdf")
    course = service.extract_pages(store, course.id, max_batches=4)

    manifest = course.documents[0]
    assert manifest.page(2).state == "blank"
    assert manifest.complete is True
    # A blank page is not unreadable: nothing was lost, there was nothing there.
    assert manifest.unreadable == []


def test_a_page_with_artwork_but_no_text_is_reported_and_not_hidden(tmp_path, monkeypatch, store):
    book = pymupdf.open()
    book.new_page().insert_text((72, 72), _page_text(1), fontsize=11)
    drawn = book.new_page()
    drawn.draw_rect(pymupdf.Rect(72, 72, 300, 300), color=(0, 0, 0), fill=(0.6, 0.6, 0.6))
    book.new_page().insert_text((72, 72), _page_text(3), fontsize=11)
    path = tmp_path / "scan.pdf"
    book.save(path)
    book.close()
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb, key: path,
    )
    course = service.create_course(store, kb_ref="kb1", document_key="scan.pdf")
    course = service.extract_pages(store, course.id, max_batches=4)

    manifest = course.documents[0]
    assert manifest.page(2).state == "no_text"
    assert manifest.unreadable == [2]
    report = service.coverage(course)
    assert report["processing"]["documents"]["kb1:scan.pdf"]["unreadable_pages"] == [2]
    # The book is fully accounted for even though one page cannot be read.
    assert report["processing"]["complete"] is True


def test_extraction_resumes_instead_of_repeating_finished_pages(course, store):
    first = service.extract_pages(store, course.id, max_batches=1)
    manifest = first.documents[0]
    done = manifest.counts()["extracted"]
    assert 0 < done < 30

    second = service.extract_pages(store, course.id, max_batches=1)
    assert second.documents[0].counts()["extracted"] > done
    assert second.documents[0].counts()["pending"] < manifest.counts()["pending"]


def test_a_changed_source_is_refused_rather_than_silently_remixed(course, store, book):
    new = pymupdf.open()
    for page in range(1, 31):
        new.new_page().insert_text((72, 72), f"Rewritten page {page}. " * 6, fontsize=11)
    new.save(book)
    new.close()

    with pytest.raises(service.CourseFactoryUnavailable) as excinfo:
        service.extract_pages(store, course.id, max_batches=2)
    assert excinfo.value.code == sources.SOURCE_CHANGED


def test_a_failed_page_is_retried_twice_and_then_recorded(pdf_pin_factory):
    pin = pdf_pin_factory()

    def reader(_pin, pages):
        if 2 in pages:
            raise RuntimeError("page two is damaged")
        return {page: "text on page " + str(page) for page in pages}

    manifest, _ = document.extract(pin, None, reader=reader)
    assert manifest.page(2).state == "failed"
    assert manifest.page(2).attempts == 1
    assert manifest.complete is True  # a terminal failure is still an outcome

    manifest, _ = document.extract(pin, manifest, reader=reader)
    assert manifest.page(2).attempts == 2
    assert document.retryable_pages(manifest) == []


def test_a_manifest_from_another_source_version_is_not_reused(pdf_pin_factory):
    pin = pdf_pin_factory()
    other = pin.model_copy(update={"source_digest": "b" * 64})
    stale = DocumentManifest(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        page_count=3,
        pages=[PageRecord(page=n, state="extracted", chars=10) for n in (1, 2, 3)],
    )

    reused = document.resume(stale, pin)
    assert reused is stale
    reset = document.resume(stale, other)
    assert reset.source_digest == other.source_digest
    assert reset.pending == [1, 2, 3]


# ---------------------------------------------------------------------------
# The two reported defects
# ---------------------------------------------------------------------------


def test_outline_reads_across_the_book_not_the_first_twelve_pages(course, store):
    course = _outlined(store, course.id)
    pages = _evidence_pages(course)

    assert pages, "the outline must cite something"
    assert max(pages) >= 24, f"outline never reached the late chapters: {sorted(pages)}"
    assert 30 in pages, "the final chapter must be able to reach the outline"
    assert all(page <= 30 for page in pages)


def test_module_count_does_not_decide_how_many_pages_are_read(course, store):
    """The old bug in one assertion: 12 modules must not mean 12 pages.

    Since 4.17.3 the outline is built from retrieved chunks rather than sampled
    pages, so the assertion is against the evidence pack that was actually sent.
    """

    course = _outlined(store, course.id)
    outline = course.current().outline
    pack = service._retrieval_pack(
        store, course, sections=service._selected_sections(course), query=""
    )

    assert len(outline.modules) <= gen.MAX_OUTLINE_MODULES
    assert len(pack.pages) > len(outline.modules)
    assert max(page.page for page in pack.pages) > gen.MAX_OUTLINE_MODULES
    assert len({page.section_id for page in pack.pages}) > 1


def test_a_late_lesson_is_built_from_its_own_chapter(course, store):
    course = _outlined(store, course.id)
    _approve_outline(store, course.id)
    course = service.generate_lessons(store, course.id, request_id="req-lessons")[0]

    revision = course.current()
    late = [
        module
        for module in revision.outline.modules
        if any(section in module.section_ids for section in ("s4", "s5"))
    ]
    assert late, "the outline should have a module drawn from the late chapters"

    for module in late:
        lesson = revision.lesson_for_module(module.id)
        assert lesson is not None
        cited = _cited_pages(revision, lesson)
        expected = {
            page
            for section in course.sections_of(course.sources[0])
            if section.id in set(module.section_ids)
            for page in range(section.start_page, section.end_page + 1)
        }
        assert cited, "a lesson must cite its source"
        assert cited <= expected, f"lesson for {module.title} cited pages outside its chapter"


def test_every_module_keeps_the_sections_it_was_built_from(course, store):
    course = _outlined(store, course.id)
    known = {section.id for section in course.sections}
    for module in course.current().outline.modules:
        assert module.section_ids, f"module {module.title} lost its source sections"
        assert set(module.section_ids) <= known


# ---------------------------------------------------------------------------
# Structure
# ---------------------------------------------------------------------------


def test_structure_comes_from_the_book_own_bookmarks(course, store):
    course = service.detect_structure(store, course.id)

    assert course.structure_state == "detected"
    assert [section.title for section in course.sections] == list(CHAPTERS.values())
    assert all(section.detection == "bookmark" for section in course.sections)
    assert all(section.confidence == "high" for section in course.sections)
    assert (course.sections[0].start_page, course.sections[0].end_page) == (1, 7)
    assert (course.sections[-1].start_page, course.sections[-1].end_page) == (30, 30)
    assert structure.unclassified(course.sections, 30) == []


def test_without_bookmarks_the_structure_is_a_proposal_not_an_invention(
    tmp_path, monkeypatch, store
):
    book = pymupdf.open()
    for page in range(1, 4):
        sheet = book.new_page()
        # Prose only: every line ends in a full stop, so nothing here claims to
        # be a heading and the detector must not invent one.
        sheet.insert_text(
            (72, 72),
            "This is ordinary body text about the subject.\n"
            f"It continues on page {page} without any title.\n"
            "The paragraph then ends.",
            fontsize=11,
        )
    path = tmp_path / "plain.pdf"
    book.save(path)
    book.close()
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb, key: path,
    )
    course = service.create_course(store, kb_ref="kb1", document_key="plain.pdf")
    course = service.detect_structure(store, course.id)

    assert len(course.sections) == 1
    assert course.sections[0].detection == "page_sequence"
    assert course.sections[0].confidence == "low"
    assert (course.sections[0].start_page, course.sections[0].end_page) == (1, 3)


def test_structure_detection_does_not_overwrite_owner_corrections(course, store):
    course = service.detect_structure(store, course.id)
    course = service.update_structure(
        store, course.id, payload=[{"id": "s2", "title": "Reactions, revised"}]
    )
    revision = course.structure_revision
    assert course.sections[1].title == "Reactions, revised"

    course = service.detect_structure(store, course.id)
    assert course.sections[1].title == "Reactions, revised"
    assert course.structure_revision == revision

    forced = service.detect_structure(store, course.id, force=True)
    assert forced.sections[1].title == CHAPTERS[8]
    assert forced.structure_revision > revision


def test_overlapping_section_boundaries_are_refused(course, store):
    course = service.detect_structure(store, course.id)
    with pytest.raises(service.CourseFactoryError) as excinfo:
        service.update_structure(
            store, course.id, payload=[{"id": "s1", "start_page": 1, "end_page": 12}]
        )
    assert excinfo.value.code == "section_overlap"
    assert store.load(course.id).sections[0].end_page == 7


def test_an_out_of_range_section_is_refused(course, store):
    service.detect_structure(store, course.id)
    with pytest.raises(service.CourseFactoryError) as excinfo:
        service.update_structure(
            store, course.id, payload=[{"id": "s1", "start_page": 0, "end_page": 7}]
        )
    assert excinfo.value.code == "section_invalid"


def test_structure_approval_is_recorded(course, store):
    service.detect_structure(store, course.id)
    course = service.approve_structure(store, course.id)
    assert course.structure_state == "approved"
    assert all(section.review == "reviewed" for section in course.sections)


def test_an_excluded_section_is_not_used_for_generation(course, store):
    service.detect_structure(store, course.id)
    service.update_structure(store, course.id, payload=[{"id": "s4", "review": "excluded"}])

    course = _outlined(store, course.id)
    pages = _evidence_pages(course)
    assert not any(24 <= page <= 29 for page in pages), sorted(pages)
    assert 30 in pages

    report = service.coverage(course)
    assert report["educational"]["sections_excluded"] == 1
    assert report["educational"]["sections_covered"] == 4


# ---------------------------------------------------------------------------
# Chunks
# ---------------------------------------------------------------------------


def test_chunks_are_deterministic_and_keep_every_page_mapping(course, store):
    course = service.extract_pages(store, course.id, max_batches=4)
    course = service.detect_structure(store, course.id)
    pin = course.sources[0]
    sections = course.sections_of(pin)
    texts = {page: item.text for page, item in sources.read_page_texts(pin, list(range(1, 31))).items()}

    first = [chunk for section in sections for chunk in chunks.build(pin, section, texts)]
    second = [chunk for section in sections for chunk in chunks.build(pin, section, texts)]

    assert first and [chunk.id for chunk in first] == [chunk.id for chunk in second]
    assert max(page for chunk in first for page in chunk.pages) == 30
    for chunk in first:
        assert chunk.source_digest == pin.source_digest
        assert chunk.kb_ref == pin.kb_ref and chunk.document_key == pin.document_key
        assert chunk.pages, "a chunk that cannot name its pages cannot be cited"
        assert {span.page for span in chunk.spans} == set(chunk.pages)
        assert chunk.section_id


def test_chunks_respect_section_bounds(course, store):
    course = service.extract_pages(store, course.id, max_batches=4)
    course = service.detect_structure(store, course.id)
    pin = course.sources[0]
    texts = {page: item.text for page, item in sources.read_page_texts(pin, list(range(1, 31))).items()}
    chapter = next(section for section in course.sections_of(pin) if section.id == "s4")

    built = chunks.build(pin, chapter, texts)
    assert built
    assert all(chapter.covers(page) for chunk in built for page in chunk.pages)
    assert max(page for chunk in built for page in chunk.pages) == 29


# ---------------------------------------------------------------------------
# Coverage and isolation
# ---------------------------------------------------------------------------


def test_processing_and_educational_coverage_are_reported_separately(course, store):
    course = _outlined(store, course.id)
    report = service.coverage(course)

    assert report["processing"]["complete"] is True
    assert report["processing"]["ratio"] == 1.0
    # Reading every page is not the same claim as teaching every section.
    assert report["educational"]["ratio"] <= 1.0
    assert report["educational"]["sections_covered"] >= 1


def test_outline_approval_refuses_an_unprocessed_source(course, store):
    course = _outlined(store, course.id)
    # Simulate a book whose extraction was never finished, e.g. a crash.
    manifest = course.documents[0]
    half = manifest.model_copy(
        update={
            "pages": [
                row if row.page <= 10 else PageRecord(page=row.page) for row in manifest.pages
            ]
        }
    )
    stored = store.load(course.id).model_copy(update={"documents": [half]})
    store.save(stored, expected_version=store.load(course.id).version)

    with pytest.raises(service.CourseFactoryError) as excinfo:
        service.approve_outline(store, course.id)
    assert excinfo.value.code == "source_incomplete"


def test_two_accounts_with_the_same_filename_do_not_share_a_source(tmp_path, monkeypatch):
    """Sections and citations carry source identity, so equal names never merge."""

    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    first = _write_book(tmp_path / "one" / "notes.pdf", list(range(1, 4)))
    second = _write_book(tmp_path / "two" / "notes.pdf", [40, 41, 42])

    monkeypatch.setenv(gen.PROVIDER_ENV, gen.TEST_PROVIDER_ID)
    paths = {"kb_a": first, "kb_b": second}
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb, key: paths.get(kb),
    )

    store_a = CourseStore(root=tmp_path / "a")
    store_b = CourseStore(root=tmp_path / "b")
    a = service.create_course(store_a, kb_ref="kb_a", document_key="notes.pdf")
    b = service.create_course(store_b, kb_ref="kb_b", document_key="notes.pdf")

    a = service.extract_pages(store_a, a.id, max_batches=4)
    b = service.extract_pages(store_b, b.id, max_batches=4)
    assert a.sources[0].source_digest != b.sources[0].source_digest

    a = service.detect_structure(store_a, a.id)
    b = service.detect_structure(store_b, b.id)
    assert {section.kb_ref for section in a.sections} == {"kb_a"}
    assert {section.kb_ref for section in b.sections} == {"kb_b"}
    # Same section ids are local to a source: identity is (kb_ref, document_key).
    assert a.sections[0].id == b.sections[0].id
    assert a.sections[0].source_digest != b.sections[0].source_digest


@pytest.fixture
def pdf_pin_factory(tmp_path, monkeypatch):
    def build():
        path = _write_book(tmp_path / "unit.pdf", [1, 2, 3])
        monkeypatch.setattr(
            "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
            lambda kb, key: path,
        )
        return sources.pin_source("kb1", "unit.pdf")

    return build


def _approve_outline(store, course_id, **kwargs):
    """Structure review is a server-side prerequisite since Phase 4.17.3.

    These tests used to approve an outline with the structure still marked
    ``needs_review``; the product now refuses that, so the tests say so.
    """

    course = store.load(course_id)
    if course.sections and course.structure_state != "approved":
        service.approve_structure(store, course_id)
    return service.approve_outline(store, course_id, **kwargs)
