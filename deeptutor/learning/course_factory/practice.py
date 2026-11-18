"""Evidence-grounded practice generation for a published Course Factory course.

This module is the only place that turns a course objective into practice
questions. It does not generate anything itself and it does not store a second
kind of question: it resolves *which* concept and *which* authorised evidence a
request may use, then hands the same reviewed-draft pipeline the learner
feature already owns (:mod:`deeptutor.learning.question_drafting`), which in
turn publishes through :mod:`deeptutor.learning.practice_authoring` — one
store, one approval path, one item type.

What is server-authoritative here:

* the course must exist for *this* account and be published at the revision the
  draft is pinned to;
* the module and concept ids are looked up in that published revision, never
  trusted from the client beyond naming a target;
* every evidence id must be a verified citation of that revision, and all of it
  must come from one pinned document (a concept spanning two documents is
  reported as ambiguous rather than silently grounded in one of them);
* the pages sent to the generator are the pages of that evidence, re-read from
  the pinned digest, so a changed PDF refuses instead of shifting the question.

Readiness is derived from persisted drafts and items only. Nothing here writes
learning state: generating, editing, rejecting or approving a draft records no
attempt, no mastery and no review schedule.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from deeptutor.learning import practice_authoring as authoring
from deeptutor.learning import question_drafting as drafting
from deeptutor.learning.course_factory import service as course_service
from deeptutor.learning.course_factory.models import (
    Course,
    CourseRevision,
    Evidence,
    OutlineConcept,
    OutlineModule,
    SourcePin,
)
from deeptutor.learning.course_factory.store import CourseStore
from deeptutor.learning.models import KnowledgePoint, LearningProgress
from deeptutor.learning.policy import find_knowledge_point
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore

#: Readiness states. Each is derived from persisted entities, and each is
#: reported as-is: a draft is never counted as coverage, and an item pinned to
#: an older course revision is never counted as current.
STATE_NO_PRACTICE = "no_practice"
STATE_NO_EVIDENCE = "no_evidence"
STATE_AMBIGUOUS = "ambiguous"
STATE_DRAFT_PENDING = "draft_pending"
STATE_DRAFT_REJECTED = "draft_rejected"
STATE_PUBLISHED = "published"
STATE_NEEDS_REVISION_REVIEW = "needs_revision_review"


class CoursePracticeError(authoring.AuthoringError):
    """A refusal the HTTP boundary turns into a stable code and status."""


class CoursePracticeNotFound(CoursePracticeError):
    status = 404


class CoursePracticeConflict(CoursePracticeError):
    status = 409


class CoursePracticeUnavailable(CoursePracticeError):
    status = 409


@dataclass(frozen=True)
class Target:
    """One learnable concept of the published revision, with its evidence."""

    module: OutlineModule
    concept: OutlineConcept
    objective_texts: list[str]
    evidence: list[Evidence]
    pin: SourcePin
    pages: list[int]
    omitted_pages: list[int] = field(default_factory=list)

    @property
    def objective_name(self) -> str:
        first = self.objective_texts[0] if self.objective_texts else ""
        base = f"{self.module.title}: {self.concept.name}"
        return (f"{base} — {first}" if first else base)[:300]

    @property
    def focus(self) -> str:
        return " ".join([self.concept.name, *self.objective_texts])[: drafting.MAX_FOCUS_CHARS]


def course_path_id(course_id: str) -> str:
    """The learning path a course's practice items live on (same id as enrollment)."""

    return f"course-{course_id}"


def _published(course: Course) -> CourseRevision:
    revision = course.published()
    if revision is None:
        raise CoursePracticeNotFound("not_published", "This course is not published.")
    return revision


def _find_module(revision: CourseRevision, module_id: str) -> OutlineModule:
    for module in revision.outline.modules:
        if module.id == module_id:
            return module
    raise CoursePracticeNotFound("module_not_found", "That module was not found.")


def _concepts_with_id(revision: CourseRevision, concept_id: str) -> list[tuple[OutlineModule, OutlineConcept]]:
    """Every ``(module, concept)`` carrying this stable concept id."""

    found: list[tuple[OutlineModule, OutlineConcept]] = []
    for module in revision.outline.modules:
        for concept in module.concepts:
            if concept.id == concept_id:
                found.append((module, concept))
    return found


def resolve_target(course: Course, module_id: str, concept_id: str) -> Target:
    """The concept to draft for, resolved entirely from the published revision.

    Fails closed on anything that could silently ground a question in the wrong
    place: a missing module, a concept that is absent, duplicated, or that the
    revision holds without a single verified source document behind it.
    """

    revision = _published(course)
    module = _find_module(revision, module_id)
    duplicates = _concepts_with_id(revision, concept_id)
    if not duplicates:
        raise CoursePracticeNotFound("concept_not_found", "That concept was not found.")
    if len(duplicates) > 1 or duplicates[0][0].id != module.id:
        raise CoursePracticeConflict(
            "ambiguous_concept",
            "This concept is not unique inside the published revision, so it cannot be assessed.",
        )
    concept = duplicates[0][1]

    objectives = [item for item in module.objectives if concept.id in item.concept_ids]
    evidence_ids = set(concept.evidence_ids) | set(module.evidence_ids)
    for objective in objectives:
        evidence_ids.update(objective.evidence_ids)
    # No explicit ids means "wherever this concept is cited", not "no evidence";
    # an explicit set is authoritative, so a citation that does not support this
    # concept is never swept in merely because the revision holds it.
    verified = {
        item.id: item
        for item in revision.evidence
        if item.verified and (not evidence_ids or item.id in evidence_ids)
    }
    if not verified:
        raise CoursePracticeConflict(
            "insufficient_evidence",
            "This concept has no verified source evidence, so no question can be grounded in it.",
        )

    documents = {(item.kb_ref, item.document_key) for item in verified.values()}
    if len(documents) != 1:
        raise CoursePracticeConflict(
            "ambiguous_evidence",
            "This concept is supported by more than one document; practice cannot pick one silently.",
        )
    kb_ref, document_key = next(iter(documents))
    pin = course.source_for(kb_ref, document_key)
    if pin is None:
        raise CoursePracticeConflict(
            "source_unavailable", "The source this concept cites is no longer attached to the course."
        )

    pages = sorted({item.page for item in verified.values()})
    omitted = pages[drafting.MAX_PAGES :]
    return Target(
        module=module,
        concept=concept,
        objective_texts=[item.text for item in objectives],
        evidence=sorted(verified.values(), key=lambda item: (item.page, item.id)),
        pin=pin,
        pages=pages[: drafting.MAX_PAGES],
        omitted_pages=omitted,
    )


def resolve_source(target: Target):
    """Re-read the pinned pages of the target's evidence, refusing a changed PDF."""

    try:
        return drafting.resolve_pdf_pages(
            target.pin.kb_ref,
            target.pin.document_key,
            target.pages,
            expected_digest=target.pin.source_digest,
            focus=target.focus,
        )
    except authoring.AuthoringError as exc:
        raise CoursePracticeConflict(exc.code, str(exc), exc.field) from exc


def context_for(course: Course, revision: CourseRevision, target: Target) -> dict[str, Any]:
    """The provenance a draft and its approved item both carry."""

    return {
        "course_id": course.id,
        "course_title": course.title,
        "course_revision": revision.number,
        "course_module_id": target.module.id,
        "course_module_title": target.module.title,
        "course_concept_id": target.concept.id,
        "course_concept_name": target.concept.name,
        "objective_ids": [item.id for item in target.module.objectives if target.concept.id in item.concept_ids],
        "kb_ref": target.pin.kb_ref,
        "document_key": target.pin.document_key,
        "source_digest": target.pin.source_digest,
        "evidence_ids": [item.id for item in target.evidence],
        "pages": list(target.pages),
        "omitted_pages": list(target.omitted_pages),
    }


def require_current_revision(
    context: dict[str, Any], store: CourseStore | None = None
) -> dict[str, Any]:
    """Refuse an approval whose course moved on since the draft was generated.

    Loaded from this account's own course store, so a context naming someone
    else's course is simply not found.
    """

    if not context:
        return {}
    course_id = str(context.get("course_id") or "")
    try:
        course = (store or CourseStore()).load(course_id)
    except Exception as exc:  # CourseNotFound and unreadable aggregates alike
        raise CoursePracticeConflict(
            "course_unavailable", "The course this draft belongs to is no longer available."
        ) from exc
    if not course.published_revision or int(course.published_revision) != int(
        context.get("course_revision") or 0
    ):
        raise CoursePracticeConflict(
            "stale_revision",
            "The course was revised after this draft was generated. Generate it again for the current revision.",
        )
    return dict(context)


def knowledge_point_for(
    progress: LearningProgress, course_id: str, module_id: str, concept_id: str
) -> KnowledgePoint:
    """The path's KnowledgePoint bound to this stable concept identity.

    The ref must be complete and belong to this course: a partial or conflicting
    binding is refused rather than matched by display name.
    """

    matches: list[KnowledgePoint] = []
    for module in progress.modules:
        for kp in module.knowledge_points:
            ref = kp.course_concept_ref
            if ref is None:
                continue
            if ref.course_id != course_id:
                continue
            if ref.course_module_id == module_id and ref.course_concept_id == concept_id:
                matches.append(kp)
    if not matches:
        raise CoursePracticeConflict(
            "concept_not_learnable",
            "This concept has no KnowledgePoint on the course's learning path.",
        )
    if len(matches) > 1:
        raise CoursePracticeConflict(
            "ambiguous_concept",
            "More than one KnowledgePoint claims this concept, so it cannot be assessed.",
        )
    return matches[0]


async def generate(
    course_store: CourseStore,
    course_id: str,
    *,
    module_id: str,
    concept_id: str,
    language: str,
    count: int,
    request_id: str,
) -> dict[str, Any]:
    """Draft practice for one published objective, grounded in its own evidence.

    The creator's learning path is created on first use (the same idempotent
    operation as starting the course) because drafts and items live on that one
    aggregate. Creating it records no attempt and no mastery.
    """

    course = course_store.load(course_id)
    revision = _published(course)
    target = resolve_target(course, module_id, concept_id)
    context = context_for(course, revision, target)

    path_id, created = course_service.ensure_learning_path(course, revision)
    learning = LearningService(LearningStore())
    progress = learning.store.load(path_id)
    if progress is None:  # pragma: no cover - ensure_learning_path just created it
        raise CoursePracticeConflict("path_unavailable", "The course learning path is unavailable.")
    if progress.source_course_id != course.id:
        raise CoursePracticeConflict(
            "path_conflict", "This learning path belongs to a different course."
        )
    kp = knowledge_point_for(progress, course.id, module_id, concept_id)
    context["knowledge_point_id"] = kp.id
    context["path_id"] = path_id

    result = await drafting.generate_drafts(
        learning,
        path_id=path_id,
        objective_id=kp.id,
        language=language,
        count=count,
        request_id=request_id,
        resolve_source=lambda: resolve_source(target),
        course_context=context,
    )
    return {**result, "path_id": path_id, "created_path": created, "course_context": context}


def list_course_drafts(
    learning: LearningService, path_id: str, course_id: str, *, include_closed: bool = False
) -> list[dict[str, Any]]:
    """This course's drafts only, reviewed through the ordinary draft view."""

    progress = learning.store.load(path_id)
    if progress is None:
        return []
    cache: dict = {}
    rows: list[dict[str, Any]] = []
    for draft in progress.question_drafts:
        if str((draft.course_context or {}).get("course_id") or "") != course_id:
            continue
        status = drafting.effective_status(draft)
        if not include_closed and status not in ("needs_review", "stale_source"):
            continue
        rows.append(drafting.public_draft(draft, cache))
    return rows


def readiness(
    course: Course, learning: LearningService | None = None
) -> dict[str, Any]:
    """Per-concept practice state, derived from persisted drafts and items.

    A concept is ``published`` only when an item pinned to the *current*
    revision exists. Drafts awaiting review are counted separately and never as
    coverage; a concept supported by two documents is ``ambiguous`` even if a
    draft exists, because that draft cannot be regenerated reliably.
    """

    revision = _published(course)
    path_id = course_path_id(course.id)
    progress = learning.store.load(path_id) if learning is not None else None
    items = [
        item
        for item in (progress.practice_items if progress is not None else [])
        if str((item.course_context or {}).get("course_id") or "") == course.id
        and item.status == "published"
    ]
    drafts = [
        draft
        for draft in (progress.question_drafts if progress is not None else [])
        if str((draft.course_context or {}).get("course_id") or "") == course.id
    ]
    current_revision = int(progress.source_course_revision or 0) if progress is not None else 0

    units: list[dict[str, Any]] = []
    counts = {
        STATE_NO_PRACTICE: 0,
        STATE_NO_EVIDENCE: 0,
        STATE_AMBIGUOUS: 0,
        STATE_DRAFT_PENDING: 0,
        STATE_DRAFT_REJECTED: 0,
        STATE_PUBLISHED: 0,
        STATE_NEEDS_REVISION_REVIEW: 0,
    }
    for module in revision.outline.modules:
        for concept in module.concepts:
            duplicates = _concepts_with_id(revision, concept.id)
            concept_items = [
                item
                for item in items
                if str((item.course_context or {}).get("course_concept_id") or "") == concept.id
                and str((item.course_context or {}).get("course_module_id") or "") == module.id
            ]
            concept_drafts = [
                draft
                for draft in drafts
                if str((draft.course_context or {}).get("course_concept_id") or "") == concept.id
                and str((draft.course_context or {}).get("course_module_id") or "") == module.id
            ]
            pending = [d for d in concept_drafts if drafting.effective_status(d) == "needs_review"]
            rejected = [d for d in concept_drafts if drafting.effective_status(d) == "rejected"]
            stale_items = [
                item
                for item in concept_items
                if int((item.course_context or {}).get("course_revision") or 0) != current_revision
            ]
            current_items = [item for item in concept_items if item not in stale_items]

            evidence_count = 0
            state = STATE_NO_PRACTICE
            if len(duplicates) > 1 or (duplicates and duplicates[0][0].id != module.id):
                state = STATE_AMBIGUOUS
            else:
                try:
                    target = resolve_target(course, module.id, concept.id)
                    evidence_count = len(target.evidence)
                except authoring.AuthoringError:
                    evidence_count = 0
                if not evidence_count:
                    state = STATE_NO_EVIDENCE
                elif current_items:
                    state = STATE_PUBLISHED
                elif stale_items:
                    state = STATE_NEEDS_REVISION_REVIEW
                elif pending:
                    state = STATE_DRAFT_PENDING
                elif rejected:
                    state = STATE_DRAFT_REJECTED

            counts[state] += 1
            units.append(
                {
                    "module_id": module.id,
                    "module_title": module.title,
                    "concept_id": concept.id,
                    "concept_name": concept.name,
                    "objective_texts": [
                        item.text for item in module.objectives if concept.id in item.concept_ids
                    ],
                    "knowledge_point_id": (
                        concept_items[0].knowledge_point_id if concept_items else ""
                    ),
                    "evidence_count": evidence_count,
                    "published_count": len(current_items),
                    "stale_count": len(stale_items),
                    "draft_count": len(pending),
                    "state": state,
                }
            )

    return {
        "course_id": course.id,
        "course_revision": revision.number,
        "path_id": path_id,
        "path_exists": progress is not None,
        "total_concepts": len(units),
        "with_published": counts[STATE_PUBLISHED],
        # Drafts are counted independently of the unit's single state: a concept
        # can already have published coverage and still have a newer draft in
        # review, and reporting zero there would hide work awaiting review.
        "awaiting_review": sum(unit["draft_count"] for unit in units),
        "without_evidence": counts[STATE_NO_EVIDENCE],
        "ambiguous": counts[STATE_AMBIGUOUS],
        "needs_revision_review": counts[STATE_NEEDS_REVISION_REVIEW],
        "counts": counts,
        "units": units,
    }
