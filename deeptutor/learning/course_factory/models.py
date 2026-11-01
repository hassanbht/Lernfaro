"""Entities for source-grounded course generation.

Two rules shape this module:

* A course is a stack of **immutable revisions**. Editing an approved revision
  never mutates it; it opens the next revision instead. That is why the whole
  revision payload is stored as one JSON document per revision number: an
  approved revision cannot be half-overwritten by a stray field assignment.
* Generated content is always a *draft*. ``CourseState.PUBLISHED`` and
  ``LessonState.APPROVED`` are only reachable through an explicit owner action,
  which re-checks every citation against the stored source first.

Nothing here grades, records an attempt, moves mastery or schedules review.
Those authorities stay with ``LearningService``.
"""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

#: How a revision may be edited. ``SUPERSEDED`` is set on the older revision
#: when a new one opens, so history stays readable without being editable.
RevisionState = Literal[
    "draft",
    "outline_needs_review",
    "outline_approved",
    "lessons_needs_review",
    "approved",
    "published",
    "superseded",
    "stale",
]

#: ``superseded`` is set when the outline this lesson was built from changed in a
#: way that left the lesson without a module. The lesson is kept — its text,
#: citations and any owner edits survive — but it is no longer part of the
#: course: it cannot be approved into publication and never reaches a learner.
LessonState = Literal[
    "draft", "needs_review", "approved", "rejected", "stale", "superseded"
]

JobKind = Literal["outline", "lessons"]

JobState = Literal["queued", "running", "succeeded", "failed", "cancelled", "interrupted"]

#: The course-level status the UI shows. It is derived from the current
#: revision's state plus whether a revision was ever published, so a course can
#: stay readable to its owner while a newer draft is in review.
CourseState = Literal[
    "created",
    "outline_generating",
    "outline_needs_review",
    "outline_approved",
    "lessons_generating",
    "lessons_needs_review",
    "ready_for_publication",
    "published",
    "stale",
    "failed",
]


class SourcePin(BaseModel):
    """One authorized source document, pinned to the digest it was read at."""

    model_config = ConfigDict(extra="forbid")

    kb_ref: str
    document_key: str
    title: str = ""
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    page_count: int = Field(ge=1, le=20000)
    pinned_at: float = Field(default_factory=time.time)


class Evidence(BaseModel):
    """A quote the server itself located on a page of the pinned source.

    ``verified`` and ``problem`` are server-owned: a generator can propose a
    quote, but only :mod:`deeptutor.learning.course_factory.sources` decides
    whether it is real. Unverified evidence is kept so a reviewer can see what
    was refused, never as support for approved content.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    #: Which pinned document this quote came from. A revision can hold more
    #: than one source later; the citation has to say which one it means rather
    #: than relying on there being a single document in the course.
    kb_ref: str = ""
    document_key: str = ""
    page: int = Field(ge=1)
    quote: str = ""
    verified: bool = False
    problem: str = ""


class OutlineConcept(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str = Field(min_length=1, max_length=160)
    evidence_ids: list[str] = Field(default_factory=list)


class OutlineObjective(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    text: str = Field(min_length=1, max_length=400)
    concept_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class PrerequisiteSuggestion(BaseModel):
    """A proposed ordering edge. Never presented as an established fact.

    Generated edges start as ``suggested`` and stay that way unless the owner
    accepts them; ``basis`` records where the claim came from so the UI can say
    "suggested from page 4" instead of implying the source states it.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    prerequisite_concept_id: str
    dependent_concept_id: str
    rationale: str = Field(default="", max_length=400)
    basis: Literal["source_sequence", "model_suggestion", "owner_edited"] = "model_suggestion"
    status: Literal["suggested", "accepted", "rejected"] = "suggested"
    evidence_ids: list[str] = Field(default_factory=list)


class OutlineModule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str = Field(min_length=1, max_length=200)
    order: int = Field(ge=0, le=500)
    purpose: str = Field(default="", max_length=600)
    objectives: list[OutlineObjective] = Field(default_factory=list)
    concepts: list[OutlineConcept] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class CourseOutline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=1200)
    #: Only ever what the owner entered or what the outline was asked for.
    #: Nothing infers a level from the source.
    level: str = Field(default="", max_length=80)
    modules: list[OutlineModule] = Field(default_factory=list)
    prerequisites: list[PrerequisiteSuggestion] = Field(default_factory=list)


class LessonBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    heading: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=6000)
    evidence_ids: list[str] = Field(default_factory=list)


class LessonWarning(BaseModel):
    """A claim the server could not tie to the source, kept for the reviewer."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=60)
    detail: str = Field(default="", max_length=300)


class Lesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    module_id: str
    title: str = Field(default="", max_length=200)
    state: LessonState = "draft"
    objectives: list[str] = Field(default_factory=list)
    blocks: list[LessonBlock] = Field(default_factory=list)
    key_concepts: list[str] = Field(default_factory=list)
    summary: str = Field(default="", max_length=2000)
    review_prompts: list[str] = Field(default_factory=list)
    warnings: list[LessonWarning] = Field(default_factory=list)
    approved_at: float = 0.0
    updated_at: float = Field(default_factory=time.time)
    #: When and why this lesson stopped belonging to the current outline.
    #: ``superseded_reason`` is a stable code (``module_removed`` today), never
    #: free text, so the UI can localize it.
    superseded_at: float = 0.0
    superseded_reason: str = Field(default="", max_length=60)


class CourseRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1)
    state: RevisionState = "draft"
    language: str = "en"
    outline: CourseOutline = Field(default_factory=CourseOutline)
    lessons: list[Lesson] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    created_at: float = Field(default_factory=time.time)
    approved_at: float = 0.0
    published_at: float = 0.0
    superseded_by: int = 0
    status_reason: str = ""

    def evidence_map(self) -> dict[str, Evidence]:
        return {item.id: item for item in self.evidence}

    def lesson_for_module(self, module_id: str) -> Lesson | None:
        return next((lesson for lesson in self.lessons if lesson.module_id == module_id), None)


class Course(BaseModel):
    """The owner-scoped aggregate. ``version`` is the compare-and-swap token."""

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str = Field(default="", max_length=200)
    state: CourseState = "created"
    sources: list[SourcePin] = Field(default_factory=list)
    current_revision: int = 1
    published_revision: int = 0
    revisions: list[CourseRevision] = Field(default_factory=list)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    version: int = 1

    def revision(self, number: int = 0) -> CourseRevision:
        wanted = number or self.current_revision
        for revision in self.revisions:
            if revision.number == wanted:
                return revision
        raise KeyError(f"no revision {wanted}")

    def current(self) -> CourseRevision:
        return self.revision(self.current_revision)

    def published(self) -> CourseRevision | None:
        if not self.published_revision:
            return None
        try:
            return self.revision(self.published_revision)
        except KeyError:  # pragma: no cover - defensive
            return None

    def source_for(self, kb_ref: str, document_key: str) -> SourcePin | None:
        return next(
            (
                source
                for source in self.sources
                if source.kb_ref == kb_ref and source.document_key == document_key
            ),
            None,
        )


class CourseGenerationJob(BaseModel):
    """Durable job record. ``request_id`` makes a retry idempotent."""

    model_config = ConfigDict(extra="forbid")

    id: str
    course_id: str
    revision: int = Field(ge=1)
    kind: JobKind
    state: JobState = "queued"
    stage: str = Field(default="queued", max_length=60)
    request_id: str = Field(min_length=1, max_length=160)
    created_at: float = Field(default_factory=time.time)
    started_at: float = 0.0
    updated_at: float = Field(default_factory=time.time)
    finished_at: float = 0.0
    #: A stable, content-free code. Provider messages may echo private source
    #: text, so only the failure *kind* is ever stored.
    error_code: str = Field(default="", max_length=60)
    progress: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "Course",
    "CourseGenerationJob",
    "CourseOutline",
    "CourseRevision",
    "CourseState",
    "Evidence",
    "JobKind",
    "JobState",
    "Lesson",
    "LessonBlock",
    "LessonState",
    "LessonWarning",
    "OutlineConcept",
    "OutlineModule",
    "OutlineObjective",
    "PrerequisiteSuggestion",
    "RevisionState",
    "SourcePin",
]
