"""Multi-source courses: choosing several PDFs, and taking one back.

The distinction this file exists to hold: detaching a document from a *course*
is not deleting it from the learner's library. A course is one reading of
documents the account may already open, so removing a source must leave the
file, its page text and its stored chunks exactly where they are while the
course stops claiming to teach from it - and it must never touch a revision
that has already been approved or published.

Everything here runs on synthetic PDFs and the deterministic test generator. No
provider is reachable and no network call is made.
"""

from __future__ import annotations

import pytest
import pymupdf

from deeptutor.learning.course_factory import chunks, generator as gen, service
from deeptutor.learning.course_factory.store import CourseNotFound, CourseStore


CHAPTERS = {1: "Chapter 1: Alpha Basics", 4: "Chapter 2: Beta Method", 7: "Chapter 3: Gamma Review"}


def _page_text(name: str, page: int) -> str:
    return (
        f"{CHAPTERS.get(page, f'Section {page}')}\n"
        f"{name} page {page} discusses topic {name.upper()}{page} at length and nowhere "
        f"else in this document does that exact phrase appear. It continues with "
        f"supporting detail for the chapter's argument."
    )


def _write_book(path, name: str, *, toc=CHAPTERS):
    book = pymupdf.open()
    for page in range(1, 8):
        book.new_page().insert_text((72, 72), _page_text(name, page), fontsize=11)
    if toc:
        book.set_toc([[1, title, page] for page, title in toc.items()])
    book.save(path)
    book.close()
    return path


@pytest.fixture
def books(tmp_path, monkeypatch):
    names = ["alpha.pdf", "beta.pdf", "gamma.pdf", "delta.pdf"]
    mapping = {}
    for name in names:
        mapping[("kb1", name)] = _write_book(tmp_path / name, name.split(".")[0])
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb, key: mapping.get((kb, key)) if mapping.get((kb, key)) is not None and mapping[(kb, key)].exists() else None,
    )
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.TEST_PROVIDER_ID)
    return mapping


@pytest.fixture
def store(tmp_path) -> CourseStore:
    return CourseStore(root=tmp_path / "course_factory")


def _two_source_course(store):
    return service.create_course(
        store,
        kb_ref="kb1",
        document_key="alpha.pdf",
        sources=[{"kb_ref": "kb1", "document_key": "beta.pdf"}],
    )


def _prepared(store, course):
    course = service.extract_pages(store, course.id, max_batches=20)
    course = service.detect_structure(store, course.id)
    course = service.persist_chunks(store, course.id)
    return service.generate_outline(store, course.id, request_id="req-outline")[0]


# ---------------------------------------------------------------------------
# Choosing several documents
# ---------------------------------------------------------------------------


def test_a_course_can_start_from_two_documents(store, books):
    course = _two_source_course(store)

    assert [pin.document_key for pin in course.sources] == ["alpha.pdf", "beta.pdf"]
    assert all(pin.source_digest for pin in course.sources)
    persisted = store.load(course.id)
    assert len(persisted.sources) == 2


def test_the_same_document_twice_is_one_source(store, books):
    course = service.create_course(
        store,
        kb_ref="kb1",
        document_key="alpha.pdf",
        sources=[
            {"kb_ref": "kb1", "document_key": "alpha.pdf"},
            {"kb_ref": "kb1", "document_key": "beta.pdf"},
        ],
    )

    assert [pin.document_key for pin in course.sources] == ["alpha.pdf", "beta.pdf"]


def test_four_documents_are_allowed_and_a_fifth_is_refused(store, books):
    allowed = service.create_course(
        store,
        kb_ref="kb1",
        document_key="alpha.pdf",
        sources=[
            {"kb_ref": "kb1", "document_key": "beta.pdf"},
            {"kb_ref": "kb1", "document_key": "gamma.pdf"},
            {"kb_ref": "kb1", "document_key": "delta.pdf"},
        ],
    )
    assert len(allowed.sources) == 4

    with pytest.raises(service.CourseFactoryError) as refused:
        service.create_course(
            store,
            kb_ref="kb1",
            document_key="alpha.pdf",
            sources=[{"kb_ref": "kb1", "document_key": f"extra-{index}.pdf"} for index in range(4)],
        )
    assert refused.value.code == "too_many_sources"


def test_a_document_the_account_cannot_read_creates_no_course(store, books):
    with pytest.raises(service.CourseFactoryNotFound):
        service.create_course(
            store,
            kb_ref="kb1",
            document_key="alpha.pdf",
            sources=[{"kb_ref": "kb1", "document_key": "not-mine.pdf"}],
        )

    assert store.list_courses() == [], "a rejected second pin must not leave a course behind"


def test_adding_a_source_again_is_idempotent(store, books):
    course = service.create_course(store, kb_ref="kb1", document_key="alpha.pdf")
    once = service.add_source(store, course.id, kb_ref="kb1", document_key="beta.pdf")
    twice = service.add_source(store, once.id, kb_ref="kb1", document_key="beta.pdf")

    assert len(once.sources) == len(twice.sources) == 2


def test_both_documents_supply_evidence_with_their_own_page_numbers(store, books):
    course = _prepared(store, _two_source_course(store))
    revision = course.current()

    documents = {item.document_key for item in revision.evidence}
    assert documents == {"alpha.pdf", "beta.pdf"}, "each document must be cited by its own key"
    for item in revision.evidence:
        assert item.document_key in {"alpha.pdf", "beta.pdf"}
    # Every document keeps its own sections, both starting around page 1.
    assert {section.document_key for section in course.sections} == {"alpha.pdf", "beta.pdf"}
    assert len(course.sections) == 6

    pack = revision.evidence_packs[0]
    assert {source.document_key for source in pack.sources} == {"alpha.pdf", "beta.pdf"}


# ---------------------------------------------------------------------------
# Taking a document back
# ---------------------------------------------------------------------------


def test_removing_a_source_keeps_the_pdf_and_its_chunks(store, books):
    course = _prepared(store, _two_source_course(store))
    removed = next(pin for pin in course.sources if pin.document_key == "beta.pdf")
    stored_before = store.chunks_for_source(
        kb_ref=removed.kb_ref,
        document_key=removed.document_key,
        source_digest=removed.source_digest,
        chunker_version=chunks.CHUNKER_VERSION,
    )
    assert stored_before

    course = service.remove_source(store, course.id, document_key="beta.pdf")

    assert [pin.document_key for pin in course.sources] == ["alpha.pdf"]
    assert books[("kb1", "beta.pdf")].exists(), "the learner's PDF is not the course's to delete"
    remaining = store.chunks_for_source(
        kb_ref=removed.kb_ref,
        document_key=removed.document_key,
        source_digest=removed.source_digest,
        chunker_version=chunks.CHUNKER_VERSION,
    )
    assert [chunk.id for chunk in remaining] == [chunk.id for chunk in stored_before]


def test_removing_a_source_drops_only_its_structure_and_manifest(store, books):
    course = _prepared(store, _two_source_course(store))
    before_revision = course.structure_revision

    course = service.remove_source(store, course.id, document_key="beta.pdf")

    assert {section.document_key for section in course.sections} == {"alpha.pdf"}
    assert {manifest.document_key for manifest in course.documents} == {"alpha.pdf"}
    assert course.structure_revision > before_revision, "the book changed shape"


def test_removing_a_source_requires_new_content_but_keeps_evidence(store, books):
    course = _prepared(store, _two_source_course(store))
    revision = course.current()
    packs = [pack.id for pack in revision.evidence_packs]
    assert revision.outline.modules

    course = service.remove_source(store, course.id, document_key="beta.pdf")
    draft = course.current()

    assert draft.outline.modules == [], "a module may not outlive the document it was built from"
    assert draft.status_reason == "source_removed"
    assert [pack.id for pack in draft.evidence_packs] == packs, "history is not rewritten"
    assert draft.evidence, "the citations a reviewer already saw are kept"


def test_removing_the_only_source_is_refused(store, books):
    course = service.create_course(store, kb_ref="kb1", document_key="alpha.pdf")

    with pytest.raises(service.CourseFactoryError) as refused:
        service.remove_source(store, course.id, document_key="alpha.pdf")
    assert refused.value.code == "last_source"


def test_removing_a_document_the_course_does_not_hold_is_refused(store, books):
    course = service.create_course(store, kb_ref="kb1", document_key="alpha.pdf")

    with pytest.raises(service.CourseFactoryNotFound):
        service.remove_source(store, course.id, document_key="beta.pdf")


def test_an_approved_or_published_revision_keeps_its_sources(store, books):
    course = _two_source_course(store)

    def approve(current):
        revision = current.current().model_copy(update={"state": "approved"})
        return (
            current.model_copy(
                update={
                    "revisions": [
                        revision if item.number == revision.number else item
                        for item in current.revisions
                    ]
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, approve)

    with pytest.raises(service.CourseFactoryConflict) as refused:
        service.remove_source(store, course.id, document_key="beta.pdf")
    assert refused.value.code == "revision_locked"


def test_another_account_cannot_remove_a_source(tmp_path, store, books):
    course = _two_source_course(store)
    other = CourseStore(root=tmp_path / "somebody_else")

    with pytest.raises(CourseNotFound):
        service.remove_source(other, course.id, document_key="beta.pdf")


def test_removal_is_offered_only_when_it_is_possible(store, books):
    single = service.create_course(store, kb_ref="kb1", document_key="alpha.pdf")
    assert "remove_source" not in service.allowed_actions(single)

    pair = _two_source_course(store)
    assert "remove_source" in service.allowed_actions(pair)
    assert "add_source" in service.allowed_actions(pair)


# ---------------------------------------------------------------------------
# Section identity across documents
#
# Structure detection numbers each document from one, so a two-book course used
# to hold two "s1" sections. Every later step resolves a section by its id - the
# outline records `module.section_ids`, chunks carry `section_id`, and evidence
# rows name one - so a duplicate id silently pointed one book's module at the
# other book's pages.
# ---------------------------------------------------------------------------


def test_two_documents_never_share_a_section_id(store, books):
    course = _two_source_course(store)
    course = service.extract_pages(store, course.id, max_batches=20)
    course = service.detect_structure(store, course.id)

    ids = [section.id for section in course.sections]
    assert ids, "structure detection found no sections"
    assert len(ids) == len(set(ids)), f"section ids are not unique: {ids}"

    by_document: dict[str, set[str]] = {}
    for section in course.sections:
        by_document.setdefault(section.document_key, set()).add(section.id)
    assert set(by_document) == {"alpha.pdf", "beta.pdf"}
    assert not by_document["alpha.pdf"] & by_document["beta.pdf"]


def test_a_single_document_keeps_its_original_section_ids(store, books):
    """The disambiguation must not rename the ids a stored course already holds."""

    course = service.create_course(store, kb_ref="kb1", document_key="alpha.pdf")
    course = service.extract_pages(store, course.id, max_batches=20)
    course = service.detect_structure(store, course.id)

    assert [section.id for section in course.sections] == [
        f"s{index}" for index in range(1, len(course.sections) + 1)
    ]


def test_a_module_reads_only_the_document_it_was_built_from(store, books):
    from deeptutor.learning.course_factory import retrieval

    course = _two_source_course(store)
    course = _prepared(store, course)

    revision = course.current()
    cited_by_id = {item.id: item for item in revision.evidence}
    assert revision.outline.modules, "no modules were proposed"
    for module in revision.outline.modules:
        # The document this module was actually generated from, taken from the
        # citations the server recorded for it rather than from the id alone.
        own_documents = {
            cited_by_id[evidence_id].document_key
            for evidence_id in [
                *module.evidence_ids,
                *(i for objective in module.objectives for i in objective.evidence_ids),
                *(i for concept in module.concepts for i in concept.evidence_ids),
            ]
            if evidence_id in cited_by_id
        }
        assert len(own_documents) == 1, (
            f"module {module.id} cites several documents: {sorted(own_documents)}"
        )
        sections = service._module_sections(course, module)
        assert sections, f"module {module.id} resolved to no section"
        documents = {section.document_key for section in sections}
        assert len(documents) == 1, (
            f"module {module.id} spans several documents: {sorted(documents)}"
        )
        assert documents == own_documents, (
            f"module {module.id} cites {sorted(own_documents)} but its sections "
            f"resolve to {sorted(documents)}"
        )
        pack = retrieval.retrieve(
            store,
            pins=course.sources,
            sections=sections,
            query=service._module_query(module),
        )
        cited = {page.document_key for page in pack.pages}
        assert cited <= documents, (
            f"module {module.id} was given pages from {sorted(cited)} "
            f"but was built from {sorted(documents)}"
        )
