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

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from deeptutor.learning.course_factory import generator as course_generator
from deeptutor.learning.course_factory import revision_update as revision_updates
from deeptutor.learning.course_factory import service, sources
from deeptutor.api.routers.auth import require_auth
from deeptutor.learning.course_factory.store import CourseStore, CourseNotFound
from deeptutor.learning import practice_authoring, question_drafting
from deeptutor.learning.course_factory import practice as course_practice
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.multi_user.context import get_current_user, user_from_token_payload
from deeptutor.multi_user.paths import user_context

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
    """Run a blocking call under the authenticated request owner.

    Course Factory work is moved off the event loop.  Bind the principal again
    in that worker so a reservation and settlement cannot become ``local-admin``
    merely because execution crossed an asynchronous boundary.
    """

    owner = get_current_user()

    def work() -> Any:
        with user_context(owner):
            return func(*args, **kwargs)

    try:
        return await asyncio.to_thread(work)
    except service.CourseFactoryError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "field": exc.field, "message": str(exc)},
        ) from exc
    except practice_authoring.AuthoringError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "field": exc.field, "message": str(exc)},
        ) from exc
    except CourseStoreError as exc:
        raise HTTPException(status_code=exc.status, detail={"message": str(exc)}) from exc


async def _run_coro(coro):
    """The same refusal mapping for an async service call."""

    try:
        with user_context(get_current_user()):
            return await coro
    except service.CourseFactoryError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "field": exc.field, "message": str(exc)},
        ) from exc
    except practice_authoring.AuthoringError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "field": exc.field, "message": str(exc)},
        ) from exc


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
        index_state = getattr(manifest, "indexing_state", "") or sources.indexing_state(
            getattr(manifest, "status", "")
        )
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



# --------------------------------------------------------------------------
# Practice authoring: drafts grounded in this course's own verified evidence
# --------------------------------------------------------------------------


class CoursePracticeGenerateRequest(_Strict):
    #: Stable course identities, not learning-path ids: the server resolves the
    #: KnowledgePoint itself, after checking the concept is unique.
    module_id: str = Field(min_length=1, max_length=160)
    concept_id: str = Field(min_length=1, max_length=160)
    language: str = Field(min_length=2, max_length=16)
    count: int = Field(default=2, ge=1, le=question_drafting.MAX_QUESTIONS)
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")


@router.get("/courses/{course_id}/practice/status")
async def course_practice_status(course_id: str) -> dict[str, Any]:
    """Whether practice generation is enabled here. Reads configuration only."""

    await _run(_store().load, _check(course_id))
    return question_drafting.drafting_status()


@router.get("/courses/{course_id}/practice/readiness")
async def course_practice_readiness(course_id: str) -> dict[str, Any]:
    """Which objectives have usable practice, derived from persisted state."""

    def work() -> dict[str, Any]:
        course = _store().load(_check(course_id))
        return course_practice.readiness(course, LearningService(LearningStore()))

    return await _run(work)


@router.post("/courses/{course_id}/practice/drafts", status_code=201)
async def generate_course_practice(
    course_id: str, body: CoursePracticeGenerateRequest
) -> dict[str, Any]:
    """Draft practice for one published objective. Nothing becomes learner-visible."""

    return await _run_coro(
        course_practice.generate(
            _store(),
            _check(course_id),
            module_id=body.module_id,
            concept_id=body.concept_id,
            language=body.language,
            count=body.count,
            request_id=body.request_id,
        )
    )


class CoursePracticeDraftUpdateRequest(_Strict):
    revision: int = Field(ge=1)
    objective_id: str = Field(default="", max_length=128)
    prompt: str = Field(max_length=practice_authoring.MAX_PROMPT * 2)
    options: list[dict[str, Any]] = Field(max_length=8)
    explanation: str = Field(max_length=practice_authoring.MAX_EXPLANATION * 2)
    hints: list[Annotated[str, Field(max_length=practice_authoring.MAX_HINT * 2)]] = Field(
        default_factory=list, max_length=4
    )
    difficulty: str | None = Field(default=None, max_length=16)
    evidence: list[dict[str, Any]] = Field(default_factory=list, max_length=3)


def _draft_work(course_id: str, draft_id: str, action):
    """Load this account's course, derive its path and run one canonical action."""

    course = _store().load(_check(course_id))
    path_id = course_practice.course_path_id(course.id)
    return action(LearningService(LearningStore()), path_id, draft_id)


@router.patch("/courses/{course_id}/practice/drafts/{draft_id}")
async def update_course_practice_draft(
    course_id: str, draft_id: str, body: CoursePracticeDraftUpdateRequest
) -> dict[str, Any]:
    """Save the creator's edits. Re-validated on the server like any authored item."""

    options = [
        (str(item.get("text") or ""), bool(item.get("correct")))
        for item in body.options
        if isinstance(item, dict)
    ]
    evidence = [
        (int(item.get("page") or 0), str(item.get("quote") or ""))
        for item in body.evidence
        if isinstance(item, dict)
    ]

    def work():
        def action(learning, path_id, wanted):
            draft = next(
                (d for d in (learning.store.load(path_id).question_drafts or []) if d.draft_id == wanted),
                None,
            )
            if draft is None:
                raise course_practice.CoursePracticeNotFound("draft_not_found", "That draft was not found.")
            return {
                "draft": question_drafting.update_draft(
                    learning,
                    path_id=path_id,
                    draft_id=wanted,
                    expected_revision=body.revision,
                    prompt=body.prompt,
                    options=options,
                    explanation=body.explanation,
                    hints=body.hints,
                    difficulty=body.difficulty,
                    objective_id=body.objective_id or draft.knowledge_point_id,
                    evidence=evidence,
                )
            }

        return _draft_work(course_id, draft_id, action)

    return await _run(work)


@router.post("/courses/{course_id}/practice/drafts/{draft_id}/approve")
async def approve_course_practice_draft(course_id: str, draft_id: str) -> dict[str, Any]:
    """Publish a reviewed draft as a practice item; no attempt and no mastery change."""

    return await _run(
        lambda: _draft_work(
            course_id,
            draft_id,
            lambda learning, path_id, wanted: question_drafting.approve_draft(
                learning, path_id=path_id, draft_id=wanted, expected_revision=None
            ),
        )
    )


@router.post("/courses/{course_id}/practice/drafts/{draft_id}/reject")
async def reject_course_practice_draft(course_id: str, draft_id: str) -> dict[str, Any]:
    return await _run(
        lambda: _draft_work(
            course_id,
            draft_id,
            lambda learning, path_id, wanted: {
                "draft": question_drafting.reject_draft(learning, path_id, wanted)
            },
        )
    )


@router.get("/courses/{course_id}/practice/drafts")
async def list_course_practice_drafts(
    course_id: str, include_closed: bool = False
) -> dict[str, Any]:
    """This course's drafts, with the proposed key: the creator reviews them."""

    def work() -> dict[str, Any]:
        course = _store().load(_check(course_id))
        path_id = course_practice.course_path_id(course.id)
        return {
            "path_id": path_id,
            "drafts": course_practice.list_course_drafts(
                LearningService(LearningStore()), path_id, course.id, include_closed=include_closed
            ),
        }

    return await _run(work)


class StartLearningRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: int | None = None


@router.post("/courses/{course_id}/learning-path")
async def start_course_learning(
    course_id: str, body: StartLearningRequest, current=Depends(require_auth)
) -> dict[str, Any]:
    """Explicitly start learning a published course (learner-initiated).

    Creates or retrieves the learner's course-linked Adaptive Learning path,
    building Knowledge Points with stable CourseConceptRefs from the published
    revision. Idempotent per (learner, course), including concurrent requests.
    """

    identity = user_from_token_payload(current)
    with user_context(identity):
        course_store = CourseStore()
        try:
            course = course_store.load(_check(course_id))
        except CourseNotFound:
            raise HTTPException(status_code=404, detail="Course not found.") from None

        # Published revision selection.
        if body.revision_id is not None:
            try:
                revision = course.revision(body.revision_id)
            except KeyError:
                raise HTTPException(status_code=422, detail="Revision not found.") from None
        else:
            revision = course.published()
        if revision is None or revision.state != "published" or not course.published_revision:
            raise HTTPException(status_code=409, detail="Course is not published.")
        if revision.number != course.published_revision:
            raise HTTPException(status_code=409, detail="Requested revision is not published.")

        path_id, created = service.ensure_learning_path(course, revision)
        return {
            "status": "ok",
            "path_id": path_id,
            "created": created,
            "source_course_id": course.id,
            "source_course_revision": revision.number,
        }


class RevisionUpdateConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_revision: int = Field(ge=1)
    #: Digest of the preview the learner reviewed. Recomputed server-side; a
    #: value the client made up never matches.
    preview_token: str = Field(min_length=1, max_length=128)
    update_id: str = Field(min_length=1, max_length=160)


def _revision_update_plan(course_id: str) -> dict[str, Any]:
    """Describe this learner's pending update. Reads only; writes nothing."""

    try:
        updater = revision_updates.RevisionUpdateService(LearningStore(), CourseStore())
        plan = updater.preview(
            _check(course_id), revision_updates.course_path_id(_check(course_id))
        )
    except revision_updates.RevisionUpdateError as exc:
        raise HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": str(exc)}
        ) from None
    return plan.model_dump(mode="json")


@router.get("/courses/{course_id}/learning-path/revision-update")
async def preview_revision_update(
    course_id: str, current=Depends(require_auth)
) -> dict[str, Any]:
    """What updating this learner's path to the published revision would change.

    No path is created, nothing is graded, no state is written: the learner has
    to confirm the returned token explicitly before anything moves.
    """

    identity = user_from_token_payload(current)
    with user_context(identity):
        plan = _revision_update_plan(course_id)
    return {"status": "ok", "plan": plan}


@router.post("/courses/{course_id}/learning-path/revision-update")
async def confirm_revision_update(
    course_id: str,
    body: RevisionUpdateConfirmRequest,
    current=Depends(require_auth),
) -> dict[str, Any]:
    """Apply a reviewed update atomically, or refuse and change nothing.

    Only the currently published revision may be the target. The token must
    still match the plan recomputed from persisted state, and repeating an
    update that already landed is a no-op rather than a second migration.
    """

    identity = user_from_token_payload(current)
    with user_context(identity):
        try:
            updater = revision_updates.RevisionUpdateService(
                LearningStore(), CourseStore()
            )
            progress, summary = updater.confirm(
                _check(course_id),
                revision_updates.course_path_id(_check(course_id)),
                target_revision=body.target_revision,
                preview_token=body.preview_token,
                update_id=body.update_id,
            )
        except revision_updates.RevisionUpdateError as exc:
            raise HTTPException(
                status_code=exc.status,
                detail={"code": exc.code, "message": str(exc)},
            ) from None
    return {"status": "ok", **summary, "path_revision": int(progress.version)}
