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
#: A lesson whose generation produced no usable content. Distinct from
#: ``draft`` (never run) and ``rejected`` (reviewer decision): the generator
#: ran but could not ground the module in the source. The lesson is kept so
#: the owner can see which module failed and retry; it blocks publication.
LessonState = Literal[
    "draft", "needs_review", "approved", "rejected", "stale", "superseded",
    "unresolved",
]

JobKind = Literal["outline", "lessons"]

#: A page's extraction outcome. ``blank`` and ``no_text`` are outcomes, not
#: failures: a blank page is accounted for, and a page that draws artwork but
#: carries no native text is a scan this product does not OCR.
PageState = Literal["pending", "extracted", "blank", "no_text", "failed"]

#: Structure review, separate from course review: the book's shape is confirmed
#: before anything is generated from it.
StructureState = Literal["none", "detected", "needs_review", "approved"]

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
    #: The detected sections this module was built from. Lesson generation reads
    #: these pages rather than the head of the document, which is what stops the
    #: module count from deciding which pages exist.
    section_ids: list[str] = Field(default_factory=list)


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


class SourceIdentity(BaseModel):
    """Who a piece of evidence belongs to: one pinned document at one digest."""

    model_config = ConfigDict(extra="forbid")

    kb_ref: str
    document_key: str
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    title: str = Field(default="", max_length=200)


class EvidencePackRecord(BaseModel):
    """What retrieval supplied to one generation request, durably recorded.

    It stores chunk ids and section ids, never chunk text: the evidence itself
    lives in the chunk store against the source version, so a record cannot
    drift from it and cannot leak source text into a payload.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=80)
    module_id: str = Field(default="", max_length=80)
    chunk_ids: list[str] = Field(default_factory=list)
    section_ids: list[str] = Field(default_factory=list)
    sections_without_evidence: list[str] = Field(default_factory=list)
    sources: list[SourceIdentity] = Field(default_factory=list)
    chars: int = 0
    pages: int = 0
    reduced: bool = False
    omitted_chunks: int = 0
    created_at: float = Field(default_factory=time.time)


#: How one objective of a superseded revision relates to the new revision.
#: ``unchanged`` / ``compatible`` are the only kinds that may carry a
#: learner's prior evidence forward; everything else refuses the carry-over
#: explicitly (``materially_changed``, ``new``, ``removed``) or is refused
#: as ambiguous rather than guessed (``review_required``).
ContinuityKind = Literal[
    "unchanged",
    "compatible",
    "materially_changed",
    "new",
    "removed",
    "review_required",
]


class ObjectiveContinuity(BaseModel):
    """The verdict for one objective id across a revision boundary."""

    model_config = ConfigDict(extra="forbid")

    objective_id: str
    kind: ContinuityKind
    #: Whether evidence recorded against this id in the previous revision may
    #: be treated as evidence for the same objective in the new revision.
    #: True only when the same id still carries the same statement and the
    #: same required knowledge — never on a text-similarity judgement.
    transfer: bool = False
    previous_text: str = ""
    current_text: str = ""
    previous_module_id: str = ""
    current_module_id: str = ""
    #: Stable codes for what changed without breaking identity
    #: (``module_changed``, ``grounding_changed``, ``dependencies_changed``)
    #: or why a carry-over was refused (``statement_changed``,
    #: ``concept_changed``, ``possible_reidentification``). Never free text.
    notes: list[str] = Field(default_factory=list)


class ContinuityMapping(BaseModel):
    """Objective-level map from one published revision to its successor.

    Computed once, at publication, and stored with the revision it describes:
    a revision is immutable, so the mapping is immutable too. ``None`` on the
    first publication (there is nothing to map from) and on revisions created
    before this field existed — readers treat both the same way, so no
    migration is needed.
    """

    model_config = ConfigDict(extra="forbid")

    policy_version: str = "continuity.v1"
    from_revision: int = Field(ge=1)
    to_revision: int = Field(ge=1)
    created_at: float = Field(default_factory=time.time)
    objectives: list[ObjectiveContinuity] = Field(default_factory=list)

    def kind_of(self, objective_id: str) -> ContinuityKind | None:
        for entry in self.objectives:
            if entry.objective_id == objective_id:
                return entry.kind
        return None

    def transferable_ids(self) -> list[str]:
        return [entry.objective_id for entry in self.objectives if entry.transfer]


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
    #: The structure revision this revision was approved against. Publishing
    #: refuses when the book's structure has moved on since.
    structure_revision: int = 0
    #: One record per generation request: which chunks supplied the outline and
    #: each lesson. Empty for revisions created before retrieval existed.
    evidence_packs: list[EvidencePackRecord] = Field(default_factory=list)
    #: How this revision's objectives map back to the revision it superseded.
    #: Set at publication (never edited afterwards); ``None`` on a first
    #: publication and on revisions written before continuity existed.
    continuity: ContinuityMapping | None = None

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
    #: Per-source page accounting, keyed by the pinned digest. Persisted between
    #: batches so a large book resumes instead of restarting.
    documents: list[DocumentManifest] = Field(default_factory=list)
    #: The book's shape. Empty until structure detection has run.
    sections: list[BookSection] = Field(default_factory=list)
    structure_revision: int = 0
    structure_state: StructureState = "none"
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

    def document_for(self, pin: SourcePin) -> DocumentManifest | None:
        return next(
            (
                item
                for item in self.documents
                if item.kb_ref == pin.kb_ref
                and item.document_key == pin.document_key
                and item.source_digest == pin.source_digest
            ),
            None,
        )

    def sections_of(self, pin: SourcePin) -> list[BookSection]:
        return [
            item
            for item in self.sections
            if item.kb_ref == pin.kb_ref
            and item.document_key == pin.document_key
            and item.source_digest == pin.source_digest
        ]

    def source_for(self, kb_ref: str, document_key: str) -> SourcePin | None:
        return next(
            (
                source
                for source in self.sources
                if source.kb_ref == kb_ref and source.document_key == document_key
            ),
            None,
        )


class PageRecord(BaseModel):
    """One page of one pinned document, with what happened to it.

    ``attempts`` is stored rather than inferred, so retry policy survives a
    restart without a second bookkeeping field.
    """

    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1, le=20000)
    state: PageState = "pending"
    chars: int = 0
    attempts: int = 0
    reason: str = Field(default="", max_length=60)


class DocumentManifest(BaseModel):
    """Every page of a pinned document, and the outcome of each one.

    Completion is derived from this list, never from a job having returned: a
    document is complete when no page is still ``pending``. It is *not* the same
    as fully readable - a book with scanned pages is complete and partly
    unreadable, and the caller is told which pages those are.
    """

    model_config = ConfigDict(extra="forbid")

    kb_ref: str
    document_key: str
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    page_count: int = Field(ge=1, le=20000)
    pages: list[PageRecord] = Field(default_factory=list)
    batches: int = 0
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

    @property
    def pending(self) -> list[int]:
        return [row.page for row in self.pages if row.state == "pending"]

    @property
    def complete(self) -> bool:
        return not self.pending and len(self.pages) == self.page_count

    @property
    def unreadable(self) -> list[int]:
        return [row.page for row in self.pages if row.state in ("no_text", "failed")]

    def page(self, number: int) -> PageRecord | None:
        return next((row for row in self.pages if row.page == number), None)

    def counts(self) -> dict[str, int]:
        tally = {"extracted": 0, "blank": 0, "no_text": 0, "failed": 0, "pending": 0}
        for row in self.pages:
            tally[row.state] = tally.get(row.state, 0) + 1
        return tally


class PageSpan(BaseModel):
    """Where one page's text sits inside a multi-page chunk."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1, le=20000)
    start: int = Field(ge=0)
    end: int = Field(ge=0)


class BookSection(BaseModel):
    """A detected (or owner-corrected) part of the book, in PDF pages.

    ``detection`` and ``confidence`` are categorical on purpose: the product can
    say *how* a boundary was found and whether it needs review, but must not
    dress a heuristic up as a measured probability.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=60)
    kb_ref: str
    document_key: str
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_id: str = ""
    title: str = Field(default="", max_length=200)
    level: int = Field(default=1, ge=1, le=4)
    start_page: int = Field(ge=1, le=20000)
    end_page: int = Field(ge=1, le=20000)
    detection: Literal["bookmark", "toc", "heading", "page_sequence"] = "page_sequence"
    confidence: Literal["high", "low"] = "low"
    review: Literal["detected", "reviewed", "excluded"] = "detected"
    structure_revision: int = Field(default=1, ge=1)

    def covers(self, page: int) -> bool:
        return self.start_page <= page <= self.end_page


class SourceChunk(BaseModel):
    """A deterministic slice of one section, traceable to every page it uses."""

    model_config = ConfigDict(extra="forbid")

    id: str
    kb_ref: str
    document_key: str
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    section_id: str
    ordinal: int = Field(ge=0)
    pages: list[int] = Field(default_factory=list)
    spans: list[PageSpan] = Field(default_factory=list)
    chars: int = 0
    #: The chunk's own text. Stored so retrieval never has to re-read a PDF, and
    #: so a persisted chunk is a complete retrieval unit rather than a pointer
    #: into a document that might have changed.
    text: str = Field(default="", max_length=20000)


class SourcePage(BaseModel):
    """One page of one retrieved chunk, qualified by its document.

    A page number alone is not an identity - two books both have a page 7 - so
    every page that reaches a generator carries its document and its version.
    """

    model_config = ConfigDict(extra="forbid")

    kb_ref: str
    document_key: str
    page: int = Field(ge=1, le=20000)
    text: str = Field(default="", max_length=20000)
    section_id: str = Field(default="", max_length=60)
    source_title: str = Field(default="", max_length=200)


class ChunkManifest(BaseModel):
    """Durable checkpoint: how many chunks one source version should have.

    ``complete`` is derived from persisted against expected, so a failed batch
    can never leave a manifest claiming the chunk set exists.
    """

    model_config = ConfigDict(extra="forbid")

    kb_ref: str
    document_key: str
    source_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    chunker_version: int = Field(default=1, ge=1)
    extraction_fingerprint: str = Field(default="", max_length=64)
    structure_revision: int = Field(default=0, ge=0)
    expected_chunks: int = 0
    persisted_chunks: int = 0
    complete: bool = False
    updated_at: float = Field(default_factory=time.time)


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
    "ContinuityKind",
    "ContinuityMapping",
    "CourseRevision",
    "ObjectiveContinuity",
    "BookSection",
    "CourseState",
    "DocumentManifest",
    "ChunkManifest",
    "Evidence",
    "EvidencePackRecord",
    "SourceIdentity",
    "SourcePage",
    "PageRecord",
    "PageSpan",
    "PageState",
    "SourceChunk",
    "StructureState",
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
