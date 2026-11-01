"""AI Course Factory HTTP boundary.

Mounted behind the same learning-surface guard as Mastery Path and Adaptive
Practice, and it never takes an account id: the store it resolves is already
the current account's workspace, so another account's course is simply absent.

The router is deliberately thin. Every rule lives in
:mod:`deeptutor.learning.course_factory.service`; here we only shape input,
guard obvious malformed ids, and turn a stable refusal code into a status the
UI can localize. Provider failure messages never cross this boundary — only
codes do.
"""

from __future__ import annotations

import asyncio
import re
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from deeptutor.learning.course_factory import generator as course_generator
from deeptutor.learning.course_factory import service, sources
from deeptutor.learning.course_factory.store import CourseStore

router = APIRouter()

_ID = re.compile(r"[A-Za-z0-9_.:-]{1,160}")


class _Strict(BaseModel):
    # Unknown fields (state, approved_at, published...) are refused rather than
    # silently ignored: a client must not be able to post its own state.
    model_config = {"extra": "forbid"}


class AddSourceRequest(_Strict):
    kb_ref: str = Field(min_length=1, max_length=200)
    document_key: str = Field(min_length=1, max_length=500)


class CreateCourseRequest(_Strict):
    kb_ref: str = Field(min_length=1, max_length=200)
    document_key: str = Field(min_length=1, max_length=500)
    title: str = Field(default="", max_length=200)
    language: str = Field(default="en", max_length=16)
    level: str = Field(default="", max_length=80)
    #: Additional documents chosen at creation time. The first source stays the
    #: top-level fields so an older client keeps working unchanged.
    sources: list[AddSourceRequest] = Field(default_factory=list, max_length=3)


class OutlineGenerateRequest(_Strict):
    request_id: str = Field(min_length=1, max_length=160)
    language: str = Field(default="", max_length=16)
    guidance: str = Field(default="", max_length=1000)


class OutlineUpdateRequest(_Strict):
    title: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=1200)
    level: str = Field(default="", max_length=80)
    modules: list[dict[str, Any]] = Field(default_factory=list)
    prerequisites: list[dict[str, Any]] = Field(default_factory=list)


class ApproveRequest(_Strict):
    request_id: str = Field(default="", max_length=160)


class LessonsGenerateRequest(_Strict):
    request_id: str = Field(min_length=1, max_length=160)
    module_ids: list[str] = Field(default_factory=list, max_length=24)


class PageExtractRequest(_Strict):
    #: Bounded on purpose: one request advances the book by a few batches and
    #: persists, so the UI polls rather than holding a request open for a book.
    request_id: str = Field(default="", max_length=160)
    max_batches: int = Field(default=4, ge=1, le=40)


class StructureUpdateRequest(_Strict):
    sections: list[dict[str, Any]] = Field(default_factory=list, max_length=400)


class LessonUpdateRequest(_Strict):
    title: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=2000)
    review_prompts: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=8
    )
    blocks: list[dict[str, Any]] = Field(default_factory=list)


def _store() -> CourseStore:
    return CourseStore()


def _check(value: str) -> str:
    if not value or not _ID.fullmatch(value):
        raise HTTPException(status_code=404, detail="Not found")
    return value


async def _run(func, *args, **kwargs) -> Any:
    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    except service.CourseFactoryError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "field": exc.field, "message": str(exc)},
        ) from exc
    except CourseStoreError as exc:
        raise HTTPException(status_code=exc.status, detail={"message": str(exc)}) from exc


def _import_store_error():
    from deeptutor.learning.course_factory.store import (
        CourseConflict,
        CourseNotFound,
        CourseStoreError,
    )

    return CourseConflict, CourseNotFound, CourseStoreError


CourseConflict, CourseNotFound, CourseStoreError = _import_store_error()


@router.get("/status")
async def generation_status() -> dict[str, Any]:
    """What the UI may say about generation. Never implies a model when there is none."""

    return course_generator.status()


def _visible_kb_manifests() -> list[tuple[str, str, Any]]:
    """Every knowledge base this account can see, with its manifest.

    Deliberately not a new source registry: visibility and inventory come from
    the same two functions the rest of the product uses.
    """

    from deeptutor.multi_user.knowledge_access import (
        list_visible_knowledge_bases,
        resolve_kb_manifest,
    )

    found: list[tuple[str, str, Any]] = []
    for entry in list_visible_knowledge_bases()[:40]:
        ref = str(entry.get("kb_ref") or entry.get("id") or "")
        if not ref:
            continue
        name = str(entry.get("name") or "")
        found.append((ref, name, resolve_kb_manifest(ref, limit=120)))
    return found


def _source_options() -> dict[str, Any]:
    """PDFs the account may already read, each with an explicit readiness state.

    A candidate that exists but is not usable yet is reported as ``preparing``
    (or ``unreadable``) with a reason code instead of being dropped. Dropping it
    is what made an empty list ambiguous right after an upload: the UI could not
    tell "you have no PDFs" from "your PDF is still arriving". Index state is
    reported separately and never upgraded: Course Factory reads native page
    text, so a failed embedding run does not make a document unusable here, and
    it is never misrepresented as successful indexing either.
    """

    options: list[dict[str, Any]] = []
    unavailable: list[dict[str, Any]] = []
    for ref, name, manifest in _visible_kb_manifests():
        if manifest is None:
            # The KB is visible but its inventory cannot be read right now.
            unavailable.append(
                {
                    "kb_ref": ref,
                    "kb_name": name,
                    "reason": "unavailable",
                    "indexing": "unknown",
                }
            )
            continue
        index_state = sources.indexing_state(getattr(manifest, "status", ""))
        kb_name = name or str(getattr(manifest, "name", "") or "")
        if not manifest.enumerable:
            # Not an empty KB: its document set is unknown, so reporting "no
            # documents" would be a lie about it.
            unavailable.append(
                {
                    "kb_ref": ref,
                    "kb_name": kb_name,
                    "reason": str(getattr(manifest, "unavailable", "") or "unavailable"),
                    "indexing": index_state,
                }
            )
            continue
        for document in manifest.documents:
            if not str(document.name).lower().endswith(".pdf"):
                continue
            readiness = sources.probe_source(ref, document.name, indexing=index_state)
            options.append({**readiness.as_dict(), "kb_name": kb_name})
            if len(options) >= 60:
                break
    options.sort(key=lambda item: (item["status"] != sources.READY, str(item["title"]).lower()))
    return {
        "sources": options,
        "unavailable_knowledge_bases": unavailable,
        "ready": sum(1 for item in options if item["status"] == sources.READY),
        "preparing": sum(1 for item in options if item["status"] == sources.PREPARING),
    }


def _document_counts() -> dict[str, Any]:
    """Cheap readiness probe: manifests only, no digest and no PDF parse.

    The UI polls this while a document is still being registered, so it has to
    stay inexpensive even for a large knowledge base. It reports counts, never
    metadata about a document it could not read.
    """

    total = 0
    unavailable: list[dict[str, Any]] = []
    for ref, name, manifest in _visible_kb_manifests():
        if manifest is None:
            unavailable.append({"kb_ref": ref, "kb_name": name, "reason": "unavailable"})
            continue
        if not manifest.enumerable:
            unavailable.append(
                {
                    "kb_ref": ref,
                    "kb_name": name or str(getattr(manifest, "name", "") or ""),
                    "reason": str(getattr(manifest, "unavailable", "") or "unavailable"),
                }
            )
            continue
        total += sum(
            1 for document in manifest.documents if str(document.name).lower().endswith(".pdf")
        )
    return {"pdf_count": total, "unavailable_knowledge_bases": unavailable}


@router.get("/sources")
async def list_sources() -> dict[str, Any]:
    """Documents the learner may build from, with readiness. Metadata only."""

    return await asyncio.to_thread(_source_options)


@router.get("/sources/pending")
async def pending_sources() -> dict[str, Any]:
    """Bounded-polling probe: PDFs present right now, and KBs that cannot be listed."""

    return await asyncio.to_thread(_document_counts)


@router.get("/courses")
async def list_courses() -> dict[str, Any]:
    return await _run(service.list_courses, _store())


@router.post("/courses", status_code=201)
async def create_course(body: CreateCourseRequest) -> dict[str, Any]:
    course = await _run(
        service.create_course,
        _store(),
        kb_ref=body.kb_ref,
        document_key=body.document_key,
        title=body.title,
        language=body.language,
        level=body.level,
        sources=[item.model_dump(mode="json") for item in body.sources],
    )
    return await _run(service.get_course, _store(), course.id)


@router.get("/courses/{course_id}")
async def get_course(course_id: str) -> dict[str, Any]:
    return await _run(service.get_course, _store(), _check(course_id))


@router.delete("/courses/{course_id}", status_code=204)
async def delete_course(course_id: str) -> None:
    await _run(service.delete_course, _store(), _check(course_id))


@router.post("/courses/{course_id}/outline/generate")
async def generate_outline(course_id: str, body: OutlineGenerateRequest) -> dict[str, Any]:
    course, job = await _run(
        service.generate_outline,
        _store(),
        _check(course_id),
        request_id=body.request_id,
        language=body.language,
        guidance=body.guidance,
    )
    payload = await _run(service.get_course, _store(), course.id)
    payload["job"] = job.model_dump(mode="json")
    return payload


@router.patch("/courses/{course_id}/outline")
async def update_outline(course_id: str, body: OutlineUpdateRequest) -> dict[str, Any]:
    course = await _run(
        service.update_outline,
        _store(),
        _check(course_id),
        payload=body.model_dump(mode="json"),
    )
    return await _run(service.get_course, _store(), course.id)


@router.post("/courses/{course_id}/outline/approve")
async def approve_outline(course_id: str, body: ApproveRequest) -> dict[str, Any]:
    course = await _run(
        service.approve_outline, _store(), _check(course_id), request_id=body.request_id
    )
    return await _run(service.get_course, _store(), course.id)


@router.post("/courses/{course_id}/lessons/generate")
async def generate_lessons(course_id: str, body: LessonsGenerateRequest) -> dict[str, Any]:
    course, job = await _run(
        service.generate_lessons,
        _store(),
        _check(course_id),
        request_id=body.request_id,
        module_ids=body.module_ids,
    )
    payload = await _run(service.get_course, _store(), course.id)
    payload["job"] = job.model_dump(mode="json")
    return payload


@router.post("/courses/{course_id}/lessons/discard-superseded")
async def discard_superseded_lessons(course_id: str) -> dict[str, Any]:
    """Explicitly drop lesson drafts kept for reference after an outline change."""

    course = await _run(service.discard_superseded_lessons, _store(), _check(course_id))
    return await _run(service.get_course, _store(), course.id)


@router.patch("/courses/{course_id}/lessons/{lesson_id}")
async def update_lesson(course_id: str, lesson_id: str, body: LessonUpdateRequest) -> dict[str, Any]:
    course = await _run(
        service.update_lesson,
        _store(),
        _check(course_id),
        lesson_id=_check(lesson_id),
        payload=body.model_dump(mode="json"),
    )
    return await _run(service.get_course, _store(), course.id)


@router.post("/courses/{course_id}/lessons/{lesson_id}/approve")
async def approve_lesson(course_id: str, lesson_id: str) -> dict[str, Any]:
    course = await _run(
        service.approve_lesson, _store(), _check(course_id), lesson_id=_check(lesson_id)
    )
    return await _run(service.get_course, _store(), course.id)


@router.post("/courses/{course_id}/lessons/{lesson_id}/reject")
async def reject_lesson(course_id: str, lesson_id: str) -> dict[str, Any]:
    course = await _run(
        service.reject_lesson, _store(), _check(course_id), lesson_id=_check(lesson_id)
    )
    return await _run(service.get_course, _store(), course.id)


@router.post("/courses/{course_id}/publish")
async def publish(course_id: str, body: ApproveRequest) -> dict[str, Any]:
    course = await _run(
        service.publish, _store(), _check(course_id), request_id=body.request_id
    )
    return await _run(service.get_course, _store(), course.id)


@router.post("/courses/{course_id}/revise")
async def revise(course_id: str) -> dict[str, Any]:
    course = await _run(service.revise, _store(), _check(course_id))
    return await _run(service.get_course, _store(), course.id)


@router.post("/courses/{course_id}/extract")
async def extract_pages(course_id: str, body: PageExtractRequest) -> dict[str, Any]:
    """Advance whole-book page extraction by a bounded number of batches."""

    await _run(
        service.extract_pages, _store(), _check(course_id), max_batches=body.max_batches
    )
    return await _run(service.get_course, _store(), _check(course_id))


@router.post("/courses/{course_id}/structure/detect")
async def detect_structure(course_id: str, force: bool = False) -> dict[str, Any]:
    await _run(service.detect_structure, _store(), _check(course_id), force=force)
    return await _run(service.get_course, _store(), _check(course_id))


@router.patch("/courses/{course_id}/structure")
async def update_structure(course_id: str, body: StructureUpdateRequest) -> dict[str, Any]:
    await _run(
        service.update_structure,
        _store(),
        _check(course_id),
        payload=body.sections,
    )
    return await _run(service.get_course, _store(), _check(course_id))


@router.post("/courses/{course_id}/structure/approve")
async def approve_structure(course_id: str) -> dict[str, Any]:
    await _run(service.approve_structure, _store(), _check(course_id))
    return await _run(service.get_course, _store(), _check(course_id))


@router.post("/courses/{course_id}/sources", status_code=201)
async def add_source(course_id: str, body: AddSourceRequest) -> dict[str, Any]:
    """Add one more authorized PDF. Each document keeps its own identity."""

    course = await _run(
        service.add_source,
        _store(),
        _check(course_id),
        kb_ref=body.kb_ref,
        document_key=body.document_key,
    )
    return await _run(service.get_course, _store(), course.id)


@router.delete("/courses/{course_id}/sources/{document_key}")
async def remove_source(course_id: str, document_key: str) -> dict[str, Any]:
    """Detach a document from a draft course. The knowledge-base PDF is untouched."""

    course = await _run(
        service.remove_source, _store(), _check(course_id), document_key=document_key
    )
    return await _run(service.get_course, _store(), course.id)


@router.post("/courses/{course_id}/chunks")
async def persist_chunks(course_id: str) -> dict[str, Any]:
    """Store this source version's chunk set. Idempotent, so retrying is safe."""

    await _run(service.persist_chunks, _store(), _check(course_id))
    return await _run(service.get_course, _store(), _check(course_id))


@router.get("/courses/{course_id}/lessons/{lesson_id}/evidence")
async def lesson_evidence(course_id: str, lesson_id: str) -> dict[str, Any]:
    """Resolve a lesson's citations to their document, page and stored chunks."""

    store = _store()
    course = await _run(store.load, _check(course_id))
    return await _run(service.lesson_evidence, store, course, lesson_id=_check(lesson_id))


@router.get("/courses/{course_id}/learner")
async def learner_course(course_id: str) -> dict[str, Any]:
    """Published content only; a draft has no representation here at all."""

    store = _store()
    course = await _run(store.load, _check(course_id))
    return await _run(service.learner_view, course)
