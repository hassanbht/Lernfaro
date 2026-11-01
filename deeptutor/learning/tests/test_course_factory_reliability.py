"""Course Factory reliability: source readiness and non-destructive revisions.

Two behaviours added in Phase 4.17.1, exercised over the real store, the real
service, the real citation validator and a real synthetic PDF:

* A source that exists but is not usable *yet* is reported as ``preparing`` with
  a reason code instead of being dropped from the list, so an empty list can no
  longer mean "no PDFs" and "your PDF is still arriving" at the same time.
* An outline revision preserves lesson drafts. A lesson whose module no longer
  exists is kept and marked ``superseded``; nothing deletes the owner's work
  implicitly, and only an explicit discard removes it.

The knowledge-base layer is faked in exactly two places - visibility and the
manifest - because that is where "this document is still arriving" actually
lives. No provider is reachable from this file, and nothing here scores teaching
quality.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pymupdf
import pytest

from deeptutor.api.routers import course_factory as router_module
from deeptutor.knowledge.manifest import KbDocument, KbManifest
from deeptutor.learning.course_factory import generator as gen
from deeptutor.learning.course_factory import service, sources
from deeptutor.learning.course_factory.store import CourseConflict, CourseNotFound, CourseStore

PAGE_ONE = (
    "Glycolysis\n"
    "Cell respiration begins when glucose is split in the cytoplasm during glycolysis."
)
PAGE_TWO = (
    "The Krebs cycle\n"
    "The Krebs cycle runs in the mitochondrial matrix and releases carbon dioxide."
)
PAGE_THREE = (
    "Electron transport\n"
    "Electron transport proteins sit in the inner mitochondrial membrane of the cell."
)


def _write_pdf(path: Path, pages: list[str]) -> None:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text, fontsize=11)
    document.save(path)
    document.close()


@pytest.fixture
def pdf(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "notes.pdf"
    _write_pdf(path, [PAGE_ONE, PAGE_TWO, PAGE_THREE])

    def resolve(kb_ref: str, document_key: str):
        if kb_ref == "kb1" and document_key == "notes.pdf" and path.exists():
            return path
        return None

    monkeypatch.setattr("deeptutor.multi_user.knowledge_access.resolve_kb_document_path", resolve)
    monkeypatch.delenv("DEEPTUTOR_COURSE_FACTORY_PROVIDER", raising=False)
    return path


@pytest.fixture
def store(tmp_path) -> CourseStore:
    return CourseStore(root=tmp_path / "course_factory")


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv(gen.PROVIDER_ENV, gen.TEST_PROVIDER_ID)


@pytest.fixture
def course(pdf, store):
    return service.create_course(store, kb_ref="kb1", document_key="notes.pdf")


@pytest.fixture
def outlined(course, store, fake):
    return service.generate_outline(store, course.id, request_id="req-outline")[0]


def _to_lessons(store: CourseStore, course_id: str):
    _approve_outline(store, course_id)
    return service.generate_lessons(store, course_id, request_id="req-lessons")[0]


def _approve_all(store: CourseStore, course_id: str):
    course = store.load(course_id)
    for lesson in course.current().lessons:
        if lesson.state != "superseded":
            course = service.approve_lesson(store, course_id, lesson_id=lesson.id)
    return course


def _outline_payload(course, *, title: str = "", drop_module: str = "") -> dict:
    """The owner's outline payload, optionally without one module."""

    revision = course.current()
    modules = []
    for module in revision.outline.modules:
        if drop_module and module.id == drop_module:
            continue
        modules.append(
            {
                "id": module.id,
                "title": module.title,
                "purpose": module.purpose,
                "objectives": [
                    {
                        "id": objective.id,
                        "text": objective.text,
                        "concept_ids": objective.concept_ids,
                        "evidence_ids": objective.evidence_ids,
                    }
                    for objective in module.objectives
                ],
                "concepts": [
                    {
                        "id": concept.id,
                        "name": concept.name,
                        "evidence_ids": concept.evidence_ids,
                    }
                    for concept in module.concepts
                ],
                "evidence_ids": module.evidence_ids,
            }
        )
    known = {concept["id"] for module in modules for concept in module["concepts"]}
    prerequisites = [
        {
            "id": edge.id,
            "prerequisite_concept_id": edge.prerequisite_concept_id,
            "dependent_concept_id": edge.dependent_concept_id,
            "rationale": edge.rationale,
            "status": edge.status,
            "evidence_ids": edge.evidence_ids,
        }
        for edge in revision.outline.prerequisites
        if edge.prerequisite_concept_id in known and edge.dependent_concept_id in known
    ]
    return {
        "title": title or revision.outline.title,
        "description": revision.outline.description,
        "level": revision.outline.level,
        "modules": modules,
        "prerequisites": prerequisites,
    }


def _manifest(
    name: str = "kb1",
    documents: tuple[str, ...] = ("notes.pdf",),
    *,
    status: str = "ready",
    unavailable: str = "",
) -> KbManifest:
    return KbManifest(
        name=name,
        provider="llamaindex",
        status=status,
        kb_type="local",
        total=len(documents),
        matched=len(documents),
        documents=tuple(KbDocument(name=document, size=12) for document in documents),
        unavailable=unavailable,
    )


def _listing(monkeypatch, manifests: dict, visible: list[dict]) -> None:
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.list_visible_knowledge_bases", lambda: visible
    )
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_manifest",
        lambda ref, limit=120: manifests.get(ref),
    )


# ---------------------------------------------------------------------------
# Source readiness: an empty list is never ambiguous
# ---------------------------------------------------------------------------


def test_a_page_readable_pdf_is_ready_even_when_its_index_failed(pdf):
    readiness = sources.probe_source("kb1", "notes.pdf", indexing="error")
    assert readiness.status == sources.READY
    assert readiness.usable is True
    # The two states are reported separately and neither is upgraded.
    assert readiness.indexing == "error"
    assert readiness.page_count == 3
    assert len(readiness.source_digest) == 64


def test_a_document_that_cannot_be_resolved_yet_is_preparing_not_missing(pdf):
    readiness = sources.probe_source("kb2", "notes.pdf")
    assert readiness.status == sources.PREPARING
    assert readiness.reason == "source_unavailable"
    assert readiness.page_count == 0
    assert readiness.usable is False


def test_a_file_written_moments_ago_is_preparing_rather_than_broken(tmp_path, monkeypatch):
    path = tmp_path / "partial.pdf"
    path.write_bytes(b"%PDF-1.4 truncated upload")
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb_ref, document_key: path,
    )
    readiness = sources.probe_source("kb1", "partial.pdf")
    assert readiness.status == sources.PREPARING
    assert readiness.usable is False


def test_an_old_unreadable_file_is_reported_unreadable(tmp_path, monkeypatch):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"this is not a pdf at all")
    os.utime(path, (time.time() - 3600, time.time() - 3600))
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
        lambda kb_ref, document_key: path,
    )
    readiness = sources.probe_source("kb1", "broken.pdf")
    assert readiness.status == sources.UNREADABLE
    assert readiness.usable is False


def test_a_revoked_source_is_never_reported_ready(pdf):
    pdf.unlink()
    readiness = sources.probe_source("kb1", "notes.pdf")
    assert readiness.status != sources.READY
    assert readiness.usable is False


def test_index_state_is_never_upgraded_to_ready(pdf):
    assert sources.indexing_state("initializing") == "processing"
    assert sources.indexing_state("processing") == "processing"
    assert sources.indexing_state("error") == "error"
    assert sources.indexing_state("needs_reindex") == "needs_reindex"
    assert sources.indexing_state("") == "unknown"


def test_the_source_list_reports_a_preparing_document_instead_of_dropping_it(pdf, monkeypatch):
    _listing(
        monkeypatch,
        {"kb1": _manifest("kb1", ("notes.pdf", "scan.pdf"))},
        [{"kb_ref": "kb1", "name": "Reading list"}],
    )
    payload = router_module._source_options()
    by_key = {item["document_key"]: item for item in payload["sources"]}
    assert by_key["notes.pdf"]["status"] == sources.READY
    assert by_key["scan.pdf"]["status"] == sources.PREPARING
    assert payload["ready"] == 1
    assert payload["preparing"] == 1
    # What can be used now comes first.
    assert payload["sources"][0]["document_key"] == "notes.pdf"


def test_only_pdf_documents_are_offered(pdf, monkeypatch):
    _listing(
        monkeypatch,
        {"kb1": _manifest("kb1", ("notes.pdf", "notes.docx", "cover.png"))},
        [{"kb_ref": "kb1", "name": "Reading list"}],
    )
    payload = router_module._source_options()
    assert [item["document_key"] for item in payload["sources"]] == ["notes.pdf"]


def test_an_unlistable_knowledge_base_is_not_reported_as_empty(pdf, monkeypatch):
    _listing(
        monkeypatch,
        {"kb1": _manifest("kb1", (), unavailable="missing")},
        [{"kb_ref": "kb1", "name": "New KB"}],
    )
    payload = router_module._source_options()
    assert payload["sources"] == []
    # Not "you have no documents": the inventory itself is unknown.
    assert payload["unavailable_knowledge_bases"][0]["reason"] == "missing"


def test_the_pending_probe_counts_documents_without_reading_any_pdf(pdf, monkeypatch):
    _listing(
        monkeypatch,
        {"kb1": _manifest("kb1", ("notes.pdf", "scan.pdf"))},
        [{"kb_ref": "kb1", "name": "Reading list"}],
    )

    def explode(*args, **kwargs):
        raise AssertionError("the pending probe must not open or hash a document")

    monkeypatch.setattr(sources, "pin_source", explode)
    monkeypatch.setattr(sources, "read_pages", explode)
    assert router_module._document_counts()["pdf_count"] == 2


def test_a_second_account_is_never_offered_another_accounts_document(pdf, monkeypatch):
    _listing(
        monkeypatch,
        {"kb_other": _manifest("kb_other", ("notes.pdf",))},
        [{"kb_ref": "kb_other", "name": "Someone else"}],
    )
    payload = router_module._source_options()
    assert payload["ready"] == 0
    assert payload["sources"][0]["status"] == sources.PREPARING
    assert "source_digest" not in payload["sources"][0]


# ---------------------------------------------------------------------------
# Outline revisions preserve lesson drafts
# ---------------------------------------------------------------------------


def test_editing_an_outline_keeps_every_lesson_draft(outlined, store, fake):
    course = _to_lessons(store, outlined.id)
    before = {lesson.id: lesson.model_dump() for lesson in course.current().lessons}
    assert len(before) == 3

    edited = service.update_outline(
        store, course.id, payload=_outline_payload(course, title="A clearer course")
    )
    after = {lesson.id: lesson.model_dump() for lesson in edited.current().lessons}
    assert after.keys() == before.keys()
    for lesson_id, original in before.items():
        assert after[lesson_id]["blocks"] == original["blocks"]
        assert after[lesson_id]["summary"] == original["summary"]
        assert after[lesson_id]["state"] == original["state"]


def test_a_removed_module_supersedes_its_lesson_instead_of_deleting_it(outlined, store, fake):
    course = _to_lessons(store, outlined.id)
    target = course.current().outline.modules[-1]
    lesson = next(item for item in course.current().lessons if item.module_id == target.id)

    edited = service.update_outline(
        store, course.id, payload=_outline_payload(course, drop_module=target.id)
    )
    kept = next(item for item in edited.current().lessons if item.id == lesson.id)
    assert kept.state == "superseded"
    assert kept.superseded_reason == "module_removed"
    assert kept.superseded_at > 0
    assert kept.blocks == lesson.blocks
    assert kept.summary == lesson.summary
    # The citations are still there and still resolve inside the revision.
    evidence_ids = {item.id for item in edited.current().evidence}
    assert all(block.evidence_ids for block in kept.blocks)
    assert {item for block in kept.blocks for item in block.evidence_ids} <= evidence_ids
    assert service.public_course(edited)["superseded_lessons"] == 1


def test_a_superseded_lesson_is_read_only_history(outlined, store, fake):
    course = _to_lessons(store, outlined.id)
    target = course.current().outline.modules[-1]
    edited = service.update_outline(
        store, course.id, payload=_outline_payload(course, drop_module=target.id)
    )
    superseded = next(item for item in edited.current().lessons if item.state == "superseded")
    with pytest.raises(service.CourseFactoryConflict) as excinfo:
        service.update_lesson(
            store,
            course.id,
            lesson_id=superseded.id,
            payload={
                "blocks": [
                    {"heading": "x", "body": "A rewritten section.", "evidence_ids": []}
                ]
            },
        )
    assert excinfo.value.code == "lesson_superseded"


def test_editing_an_outline_after_some_lessons_were_approved_keeps_them_approved(
    outlined, store, fake
):
    course = _to_lessons(store, outlined.id)
    first = course.current().lessons[0]
    service.approve_lesson(store, course.id, lesson_id=first.id)

    edited = service.update_outline(store, course.id, payload=_outline_payload(course))
    assert edited.state == "outline_needs_review"
    states = {item.id: item.state for item in edited.current().lessons}
    assert states[first.id] == "approved"
    assert sorted(states.values()) == ["approved", "needs_review", "needs_review"]

    for lesson_id, state in states.items():
        if state == "needs_review":
            service.approve_lesson(store, course.id, lesson_id=lesson_id)
    assert store.load(course.id).state == "ready_for_publication"
    assert service.publish(store, course.id).state == "published"


def test_removing_the_last_unreviewed_module_leaves_a_publishable_revision(
    outlined, store, fake
):
    """Preserved approved lessons must be counted again, not stranded."""

    course = _to_lessons(store, outlined.id)
    lessons = course.current().lessons
    for lesson in lessons[:2]:
        service.approve_lesson(store, course.id, lesson_id=lesson.id)
    target = course.current().outline.modules[-1]

    edited = service.update_outline(
        store, course.id, payload=_outline_payload(course, drop_module=target.id)
    )
    # Only approved lessons remain active, so approving the outline completes it.
    assert edited.current().state == "outline_needs_review"
    reapproved = _approve_outline(store, course.id)
    assert reapproved.current().state == "approved"
    assert reapproved.state == "ready_for_publication"
    assert service.publish(store, course.id).state == "published"


def test_superseded_drafts_do_not_block_publication_and_never_reach_a_learner(
    outlined, store, fake
):
    course = _to_lessons(store, outlined.id)
    target = course.current().outline.modules[-1]

    service.update_outline(store, course.id, payload=_outline_payload(course, drop_module=target.id))
    for lesson in store.load(course.id).current().lessons:
        if lesson.state == "needs_review":
            service.approve_lesson(store, course.id, lesson_id=lesson.id)
    published = service.publish(store, course.id)

    modules = service.learner_view(published)["modules"]
    assert target.id not in {module["id"] for module in modules}
    assert len(modules) == 2
    superseded = [item for item in published.current().lessons if item.state == "superseded"]
    assert len(superseded) == 1
    # Its text never appears in learner output.
    for module in modules:
        for block in module["lesson"]["blocks"]:
            assert superseded[0].summary not in block["body"]


def test_discarding_superseded_drafts_is_an_explicit_action(outlined, store, fake):
    course = _to_lessons(store, outlined.id)
    target = course.current().outline.modules[-1]
    edited = service.update_outline(
        store, course.id, payload=_outline_payload(course, drop_module=target.id)
    )
    assert "discard_superseded_lessons" in service.allowed_actions(edited)

    trimmed = service.discard_superseded_lessons(store, course.id)
    assert [item.state for item in trimmed.current().lessons].count("superseded") == 0
    assert len(trimmed.current().lessons) == 2
    assert trimmed.current().evidence  # citations survive the discard
    assert "discard_superseded_lessons" not in service.allowed_actions(trimmed)


def test_discarding_is_refused_once_the_revision_is_approved(outlined, store, fake):
    course = _to_lessons(store, outlined.id)
    target = course.current().outline.modules[-1]
    service.update_outline(store, course.id, payload=_outline_payload(course, drop_module=target.id))
    for lesson in store.load(course.id).current().lessons:
        if lesson.state == "needs_review":
            service.approve_lesson(store, course.id, lesson_id=lesson.id)
    assert store.load(course.id).current().state == "approved"

    with pytest.raises(service.CourseFactoryConflict) as excinfo:
        service.discard_superseded_lessons(store, course.id)
    assert excinfo.value.code == "revision_immutable"


def test_a_superseded_revision_is_never_published_again(outlined, store, fake):
    _approve_all(store, _to_lessons(store, outlined.id).id)
    service.publish(store, outlined.id)
    service.revise(store, outlined.id)
    _approve_all(store, outlined.id)
    service.publish(store, outlined.id)

    reloaded = store.load(outlined.id)
    assert reloaded.revisions[0].state == "superseded"
    assert reloaded.published_revision == 2
    # Publishing again returns the same publication instead of rolling back.
    assert service.publish(store, outlined.id).published_revision == 2
    with pytest.raises(service.CourseFactoryConflict) as excinfo:
        service.update_outline(store, outlined.id, payload={"modules": [{"title": "Sneaky"}]})
    assert excinfo.value.code == "revision_immutable"


def test_repeating_the_same_edit_neither_duplicates_nor_deletes_drafts(outlined, store, fake):
    course = _to_lessons(store, outlined.id)
    target = course.current().outline.modules[-1]
    payload = _outline_payload(course, drop_module=target.id)

    once = service.update_outline(store, course.id, payload=payload)
    twice = service.update_outline(store, course.id, payload=payload)
    assert len(twice.current().lessons) == len(once.current().lessons)
    assert sum(1 for item in twice.current().lessons if item.state == "superseded") == 1


def test_a_stale_writer_cannot_drop_preserved_drafts(outlined, store, fake):
    course = _to_lessons(store, outlined.id)
    stale = store.load(course.id)
    service.update_outline(store, course.id, payload=_outline_payload(course, title="One"))

    with pytest.raises(CourseConflict):
        store.save(stale.model_copy(update={"title": "stale"}), expected_version=stale.version)
    assert len(store.load(course.id).current().lessons) == 3


def test_preserved_drafts_are_never_visible_to_another_account(outlined, store, fake, tmp_path):
    course = _to_lessons(store, outlined.id)
    target = course.current().outline.modules[-1]
    service.update_outline(store, course.id, payload=_outline_payload(course, drop_module=target.id))

    other = CourseStore(root=tmp_path / "other_account")
    assert other.list_courses() == []
    with pytest.raises(CourseNotFound):
        other.load(course.id)


def _approve_outline(store, course_id, **kwargs):
    """Structure review is a server-side prerequisite since Phase 4.17.3.

    These tests used to approve an outline with the structure still marked
    ``needs_review``; the product now refuses that, so the tests say so.
    """

    course = store.load(course_id)
    if course.sections and course.structure_state != "approved":
        service.approve_structure(store, course_id)
    return service.approve_outline(store, course_id, **kwargs)
