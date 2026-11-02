"""Finding 38: a module with insufficient evidence must not abort every lesson.

Before the fix, ``lesson_empty`` from one module raised
``CourseGenerationFailed``, which was caught by the outer handler, marked the
whole job as ``failed``, and discarded every other module's lesson — even the
ones that generated successfully.

After the fix, a module whose generator produces no grounded content gets an
explicit ``unresolved`` lesson placeholder. Other modules are unaffected, the
job succeeds, and the unresolved lesson blocks publication until the owner
regenerates it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest

from deeptutor.learning.course_factory import generator as gen
from deeptutor.learning.course_factory import service, sources
from deeptutor.learning.course_factory.generator import (
    CourseGenerator,
    DeterministicCourseGenerator,
    GeneratorInfo,
    LessonRequest,
    OutlineRequest,
)
from deeptutor.learning.course_factory.store import CourseStore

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


class PartialFailureGenerator:
    """A scripted generator whose outline always succeeds but whose lesson
    returns empty blocks for one named module.

    This reproduces the Finding 38 scenario: an LLM (or the deterministic
    generator on a terse page) proposes no lesson content for a module whose
    outline was otherwise fine. Every other module gets a real lesson.
    """

    info = GeneratorInfo(
        provider_id=gen.TEST_PROVIDER_ID,
        model_id="partial-failure-test",
        languages=gen.OUTLINE_LANGUAGES,
        test_only=True,
    )

    def __init__(self, fail_module_title: str = "The Krebs cycle") -> None:
        self._fail_title = fail_module_title
        self._base = DeterministicCourseGenerator()

    async def outline(self, request: OutlineRequest) -> str:
        return await self._base.outline(request)

    async def lesson(self, request: LessonRequest) -> str:
        if request.module_title == self._fail_title:
            return json.dumps({"title": request.module_title, "blocks": []})
        return await self._base.lesson(request)


@pytest.fixture
def pdf(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "notes.pdf"
    _write_pdf(path, [PAGE_ONE, PAGE_TWO, PAGE_THREE])

    def resolve(kb_ref: str, document_key: str):
        if kb_ref == "kb1" and document_key == "notes.pdf" and path.exists():
            return path
        return None

    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.resolve_kb_document_path", resolve
    )
    monkeypatch.delenv("DEEPTUTOR_COURSE_FACTORY_PROVIDER", raising=False)
    return path


@pytest.fixture
def store(tmp_path) -> CourseStore:
    return CourseStore(root=tmp_path / "course_factory")


@pytest.fixture
def fake_partial(monkeypatch):
    """Install the partial-failure generator so the service uses it."""

    monkeypatch.setenv(gen.PROVIDER_ENV, gen.TEST_PROVIDER_ID)
    instance = PartialFailureGenerator()
    monkeypatch.setattr(
        "deeptutor.learning.course_factory.generator.resolve_generator",
        lambda: (instance, ""),
    )


@pytest.fixture
def outlined(pdf, store, fake_partial):
    course = service.create_course(store, kb_ref="kb1", document_key="notes.pdf")
    course = service.generate_outline(store, course.id, request_id="req-outline")[0]
    if course.sections and course.structure_state != "approved":
        service.approve_structure(store, course.id)
    service.approve_outline(store, course.id)
    return store.load(course.id)


def test_one_empty_module_does_not_abort_other_lessons(outlined, store):
    """The central claim: one ``lesson_empty`` leaves the other lessons intact."""

    course, job = service.generate_lessons(
        store, outlined.id, request_id="req-lessons"
    )

    # The job succeeded, not failed — partial success is success.
    assert job.state == "succeeded"
    assert job.stage == "succeeded"

    revision = course.current()
    lessons = revision.lessons
    assert len(lessons) == 3

    # Two lessons should have content.
    contentful = [lesson for lesson in lessons if lesson.blocks]
    assert len(contentful) == 2, "Two modules should have generated content"

    # The failed module gets an explicit ``unresolved`` lesson.
    unresolved = [lesson for lesson in lessons if lesson.state == "unresolved"]
    assert len(unresolved) == 1, "Exactly one module should be unresolved"

    # The unresolved lesson has no blocks but carries a warning naming the error.
    lesson = unresolved[0]
    assert not lesson.blocks
    assert lesson.warnings
    assert any(w.code == "lesson_empty" for w in lesson.warnings)

    # The course state is ``lessons_needs_review``, not ``failed``.
    assert course.state == "lessons_needs_review"

    # The status_reason records which error occurred.
    assert revision.status_reason
    assert "lesson_empty" in revision.status_reason

    # The job progress reports the unresolved modules.
    assert "unresolved" in (job.progress or {})


def test_unresolved_lesson_cannot_be_approved(outlined, store):
    """An unresolved lesson blocks publication: it cannot be approved."""

    course, _ = service.generate_lessons(
        store, outlined.id, request_id="req-lessons"
    )
    revision = course.current()
    unresolved = next(
        (lesson for lesson in revision.lessons if lesson.state == "unresolved"), None
    )
    assert unresolved is not None

    with pytest.raises(service.CourseFactoryConflict) as excinfo:
        service.approve_lesson(store, course.id, lesson_id=unresolved.id)
    assert excinfo.value.code == "lesson_not_ready"


def test_unresolved_lesson_blocks_revision_completion(outlined, store):
    """A revision with an unresolved lesson is not complete even if every
    other lesson is approved."""

    course, _ = service.generate_lessons(
        store, outlined.id, request_id="req-lessons"
    )
    revision = course.current()
    assert not service._revision_complete(revision)

    # Approve every contentful lesson — the revision is still not complete.
    contentful = [
        lesson for lesson in revision.lessons if lesson.state == "needs_review"
    ]
    for lesson in contentful:
        service.approve_lesson(store, course.id, lesson_id=lesson.id)

    course = store.load(course.id)
    revision = course.current()
    assert not service._revision_complete(revision)
    assert revision.state != "approved"


def test_regeneration_of_only_the_failed_module_preserves_others(outlined, store):
    """The owner can retry just the failed module without losing the others."""

    # First generation: one module is unresolved.
    course, _ = service.generate_lessons(
        store, outlined.id, request_id="req-lessons-1"
    )
    revision = course.current()
    unresolved = next(
        (lesson for lesson in revision.lessons if lesson.state == "unresolved"), None
    )
    assert unresolved is not None
    module_id = unresolved.module_id

    # The owner retries just that module. It is still unresolved (the scripted
    # generator still returns empty blocks), but the other lessons are intact.
    course, job = service.generate_lessons(
        store, course.id, request_id="req-lessons-2", module_ids=[module_id]
    )
    assert job.state == "succeeded"

    revision = course.current()
    retried = next(
        (lesson for lesson in revision.lessons if lesson.module_id == module_id), None
    )
    assert retried is not None
    assert retried.state == "unresolved"

    # The other lessons are untouched (still needs_review).
    others = [
        lesson for lesson in revision.lessons if lesson.module_id != module_id
    ]
    assert all(lesson.state == "needs_review" for lesson in others)
