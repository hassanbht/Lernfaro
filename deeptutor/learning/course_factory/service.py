"""Course Factory lifecycle: source → outline → lessons → approval → publish.

The rules this module enforces, in order of how easily they are got wrong:

1. **Generation is not publication.** A generated outline and generated lessons
   land in a review state. ``approve_*`` and ``publish`` are the only paths to
   learner-visible content, and each is an explicit owner action.
2. **A revision is immutable.** Approving marks it read-only; editing a
   published course opens the next revision and leaves the published one
   serving. Nothing writes into an approved or published revision.
3. **Provenance is server-checked.** Every citation is re-verified against the
   digest-pinned source before approval and again before publication, and again
   whenever the revision is read for approval. A changed or revoked document
   turns the revision ``stale`` and refuses, rather than publishing text nobody
   can check any more.
4. **Suggestions stay suggestions.** A prerequisite edge generated from source
   order is labelled ``source_sequence``/``model_suggestion`` and only becomes
   ``accepted`` when the owner says so.
5. **No learning authority.** Nothing here creates an attempt, evidence,
   mastery value or review task. Assessments are a later phase's job.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from typing import Any

from deeptutor.learning.course_factory import chunks as chunker
from deeptutor.learning.course_factory import continuity
from deeptutor.learning.course_factory import document as doc
from deeptutor.learning.course_factory import generator as gen
from deeptutor.learning.course_factory import retrieval
from deeptutor.learning.course_factory import sources as src
from deeptutor.learning.course_factory import structure as struct
from deeptutor.learning.course_factory.models import (
    BookSection,
    Course,
    DocumentManifest,
    ChunkManifest,
    CourseGenerationJob,
    CourseOutline,
    CourseRevision,
    Evidence,
    EvidencePackRecord,
    Lesson,
    LessonBlock,
    LessonWarning,
    OutlineConcept,
    OutlineModule,
    OutlineObjective,
    PrerequisiteSuggestion,
    SourceChunk,
    SourcePin,
)
from deeptutor.learning.course_factory.store import CourseStore
from deeptutor.license import license_service as _license_service

MAX_MODULES = gen.MAX_OUTLINE_MODULES
MAX_TITLE = 200
MAX_DESCRIPTION = 1200
MAX_MODULE_TITLE = 200
MAX_PURPOSE = 600
MAX_OBJECTIVE = 400
MAX_CONCEPT = 160
MAX_BLOCK_BODY = 6000
MAX_SUMMARY = 2000
MAX_RATIONALE = 400
MAX_GUIDANCE = 1000


class CourseFactoryError(ValueError):
    """A refusal with a stable code the UI localizes. Never carries source text."""

    status = 422

    def __init__(self, code: str, message: str, field: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.field = field


class CourseFactoryNotFound(CourseFactoryError):
    status = 404


class CourseFactoryConflict(CourseFactoryError):
    status = 409


class CourseFactoryUnavailable(CourseFactoryError):
    status = 409


class CourseGenerationFailed(CourseFactoryError):
    status = 502


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

_ID = re.compile(r"^[A-Za-z0-9_-]{1,60}$")


def _clean(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _new_id(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def _base_store(store: CourseStore | None) -> CourseStore:
    return store if store is not None else CourseStore()


def _resolve_source_pin(course: Course) -> SourcePin:
    if not course.sources:
        raise CourseFactoryUnavailable("source_missing", "This course has no source document.")
    return course.sources[0]


def _source_title(course: Course) -> str:
    titles = [pin.title for pin in course.sources if pin.title]
    return " + ".join(titles[:2]) or course.title


#: Ceiling on extraction batches one call may run, so a corrupt file cannot hold
#: a request open indefinitely.
MAX_EXTRACTION_BATCHES = 400
#: Documents one course may combine. A course is a book-length teaching unit;
#: more than a handful of sources stops being one course.
MAX_SOURCES = 4


def _pin_texts(pin: SourcePin, pages: list[int]) -> dict[int, str]:
    return {page: item.text for page, item in src.read_page_texts(pin, pages).items()}


def _selected_sections(course: Course) -> list[BookSection]:
    """Every section a generation may draw on, in document then page order."""

    return struct.selected(course.sections)


def _module_sections(course: Course, module: "OutlineModule") -> list[BookSection]:
    """The sections a module was built from, falling back to its evidence pages."""

    known = {section.id: section for section in course.sections}
    chosen = [known[section_id] for section_id in module.section_ids if section_id in known]
    if chosen:
        return chosen
    evidence = {item.id: item for item in course.current().evidence}
    pairs = {
        (evidence[item].document_key, evidence[item].page)
        for item in (
            module.evidence_ids
            + [i for objective in module.objectives for i in objective.evidence_ids]
            + [i for concept in module.concepts for i in concept.evidence_ids]
        )
        if item in evidence
    }
    covering = [
        section
        for section in course.sections
        if section.review != "excluded"
        and any(
            section.document_key == document and section.covers(page)
            for document, page in pairs
        )
    ]
    return covering or _selected_sections(course)


def _module_query(module: "OutlineModule") -> str:
    """What the module is about, as retrieval text. Never a page range."""

    parts = [module.title, module.purpose]
    parts.extend(objective.text for objective in module.objectives)
    parts.extend(concept.name for concept in module.concepts)
    return " ".join(part for part in parts if part)


def _fingerprint(manifest: DocumentManifest) -> str:
    """One hash over every page outcome: changes when extraction changes."""

    seed = "|".join(
        f"{row.page}:{row.state}:{row.chars}"
        for row in sorted(manifest.pages, key=lambda row: row.page)
    )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def _persist_source_chunks(store: CourseStore, course: Course, pin: SourcePin) -> dict[str, int]:
    """Chunk one source version, insert idempotently, then verify the count.

    A crash between insert and manifest leaves stored chunks behind; the next
    call rebuilds the same deterministic set, `INSERT OR IGNORE` writes nothing,
    and the manifest only claims completeness once the count matches.
    """

    manifest = course.document_for(pin)
    if manifest is None or not manifest.complete:
        raise CourseFactoryError(
            "source_incomplete", "The source document has not been fully processed yet."
        )
    sections = course.sections_of(pin)
    if not sections:
        raise CourseFactoryConflict(
            "structure_required", "Detect the book structure before preparing evidence."
        )
    built: list[SourceChunk] = []
    for section in sections:
        if section.review == "excluded":
            continue
        texts = _pin_texts(pin, list(range(section.start_page, section.end_page + 1)))
        built.extend(chunker.build(pin, section, texts))
    inserted = store.put_chunks(
        built,
        chunker_version=chunker.CHUNKER_VERSION,
        extraction_fingerprint=_fingerprint(manifest),
        structure_revision=course.structure_revision,
    )
    expected = len(built)
    persisted = store.count_chunks(
        kb_ref=pin.kb_ref,
        document_key=pin.document_key,
        source_digest=pin.source_digest,
        chunker_version=chunker.CHUNKER_VERSION,
    )
    store.save_chunk_manifest(
        ChunkManifest(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=chunker.CHUNKER_VERSION,
            extraction_fingerprint=_fingerprint(manifest),
            structure_revision=course.structure_revision,
            expected_chunks=expected,
            persisted_chunks=persisted,
            complete=persisted >= expected and expected > 0,
        )
    )
    return {"expected": expected, "persisted": persisted, "inserted": inserted}


def ensure_chunks(store: CourseStore | None, course: Course) -> Course:
    """Make sure every source version has its chunk set stored, then return.

    Chunks belong to the source version, not to the course document, so they are
    stored beside it and verified by count rather than hoped for.
    """

    store = _base_store(store)
    for pin in course.sources:
        existing = store.chunk_manifest(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=chunker.CHUNKER_VERSION,
        )
        persisted = store.count_chunks(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=chunker.CHUNKER_VERSION,
        )
        if existing is not None and existing.complete and existing.expected_chunks == persisted:
            continue
        _persist_source_chunks(store, course, pin)
    return course


def _require_chunks(store: CourseStore, course: Course) -> None:
    """Every source version must have a complete, count-verified chunk set."""

    for pin in course.sources:
        manifest = store.chunk_manifest(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=chunker.CHUNKER_VERSION,
        )
        persisted = store.count_chunks(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=chunker.CHUNKER_VERSION,
        )
        if manifest is None or not manifest.complete or manifest.expected_chunks != persisted:
            raise CourseFactoryConflict(
                "chunks_incomplete",
                "This source's chunks have not been fully stored yet. Retry in a moment.",
            )


def _retrieval_pack(
    store: CourseStore,
    course: Course,
    *,
    sections: list[BookSection],
    query: str,
) -> retrieval.EvidencePack:
    """Retrieve evidence for one request, and refuse rather than send nothing."""

    pack = retrieval.retrieve(
        store,
        pins=course.sources,
        sections=sections or _selected_sections(course),
        query=query,
    )
    if not pack.pages or not pack.sections_with_evidence:
        raise CourseFactoryError(
            "retrieval_empty",
            "No source evidence could be retrieved for this part of the course.",
        )
    return pack


def extract_pages(
    store: CourseStore | None = None, course_id: str = "", *, max_batches: int = 4
) -> Course:
    """Advance whole-book extraction by a bounded number of batches, then persist.

    Persisting between calls is what makes this resumable: the manifest is part
    of the course, so a second call continues from the pages still pending and a
    process that dies loses at most one batch.
    """

    store = _base_store(store)
    course = store.load(course_id)
    if not course.sources:
        raise CourseFactoryUnavailable("source_missing", "This course has no source document.")
    budget = max(1, int(max_batches))
    manifests: list[DocumentManifest] = []
    for index, pin in enumerate(course.sources):
        existing = course.document_for(pin)
        if budget <= 0:
            manifests.append(existing if existing is not None else doc.start(pin))
            continue
        try:
            manifest, used = doc.extract(pin, existing, max_batches=budget)
        except src.SourceError as exc:
            raise CourseFactoryUnavailable(exc.code, str(exc)) from exc
        manifests.append(manifest)
        budget -= max(used, 1) if used else 0

    def apply(current: Course) -> tuple[Course, None]:
        merged = list(manifests)
        # Manifests of a source this call did not reach are kept as they were.
        for pin in current.sources:
            if not any(
                item.kb_ref == pin.kb_ref
                and item.document_key == pin.document_key
                and item.source_digest == pin.source_digest
                for item in merged
            ):
                existing = current.document_for(pin)
                merged.append(existing if existing is not None else doc.start(pin))
        return current.model_copy(update={"documents": merged}), None

    course, _ = store.mutate(course.id, apply)
    return course


def _ensure_extracted(store: CourseStore, course: Course) -> Course:
    """Extract until every page of every source has an outcome, or refuse."""

    spent = 0
    while True:
        manifests = [course.document_for(pin) for pin in course.sources]
        if manifests and all(item is not None and item.complete for item in manifests):
            return course
        if spent >= MAX_EXTRACTION_BATCHES:
            raise CourseFactoryUnavailable(
                "source_incomplete",
                "The source document could not be fully processed. Try again later.",
            )
        course = extract_pages(store, course.id, max_batches=8)
        spent += 8


def detect_structure(
    store: CourseStore | None = None, course_id: str = "", *, force: bool = False
) -> Course:
    """Propose the book's structure from its own evidence.

    Idempotent by design: an existing structure - especially an owner-corrected
    one - is kept unless ``force`` says to detect again, because reprocessing a
    book must not silently throw away manual corrections.
    """

    store = _base_store(store)
    course = store.load(course_id)
    if not course.sources:
        raise CourseFactoryUnavailable("source_missing", "This course has no source document.")
    if course.sections and not force:
        return course
    course = _ensure_extracted(store, course)
    revision = course.structure_revision + 1
    sections: list[BookSection] = []
    state = "detected"
    multiple = len(course.sources) > 1
    for index, pin in enumerate(course.sources):
        try:
            texts = _pin_texts(pin, list(range(1, pin.page_count + 1)))
        except src.SourceError as exc:
            raise CourseFactoryUnavailable(exc.code, str(exc)) from exc
        found = struct.detect(pin, texts, title=pin.title)
        if multiple:
            # A section id is the handle a module, a chunk and an evidence row
            # all use, and detection numbers each document from one. In a course
            # that combines books that means two "s1" sections, so a module
            # built from one book resolved its pages against the other.
            # Scope the id to its document; single-document ids are unchanged,
            # so no stored course needs migrating.
            prefix = f"d{index + 1}:"
            found = [
                item.model_copy(
                    update={
                        "id": prefix + item.id,
                        "parent_id": prefix + item.parent_id if item.parent_id else "",
                    }
                )
                for item in found
            ]
        found = [item.model_copy(update={"structure_revision": revision}) for item in found]
        if any(item.confidence == "low" and item.detection != "page_sequence" for item in found):
            state = "needs_review"
        sections.extend(found)

    def apply(current: Course) -> tuple[Course, None]:
        return (
            current.model_copy(
                update={
                    "sections": sections,
                    "structure_revision": revision,
                    "structure_state": state,
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def update_structure(
    store: CourseStore | None = None, course_id: str = "", *, payload: list[dict[str, Any]]
) -> Course:
    """Owner correction of section titles, ranges, nesting and exclusions."""

    store = _base_store(store)
    course = store.load(course_id)
    if not course.sections:
        raise CourseFactoryConflict(
            "structure_required", "Detect the book structure before editing it."
        )
    pin = _resolve_source_pin(course)
    revision = course.structure_revision + 1
    try:
        edited = struct.apply_edits(
            course.sections_of(pin), payload, page_count=pin.page_count, revision=revision
        )
    except struct.StructureError as exc:
        raise CourseFactoryError(exc.code, str(exc)) from exc
    others = [item for item in course.sections if item not in course.sections_of(pin)]

    def apply(current: Course) -> tuple[Course, None]:
        return (
            current.model_copy(
                update={
                    "sections": [*edited, *others],
                    "structure_revision": revision,
                    "structure_state": "needs_review",
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def approve_structure(
    store: CourseStore | None = None, course_id: str = ""
) -> Course:
    """Owner action: record that a human confirmed the structure."""

    store = _base_store(store)
    course = store.load(course_id)
    if not course.sections:
        raise CourseFactoryConflict(
            "structure_required", "Detect the book structure before approving it."
        )
    _require_sources_complete(course)
    approved = struct.approve(course.sections, revision=max(1, course.structure_revision))

    def apply(current: Course) -> tuple[Course, None]:
        return current.model_copy(update={"sections": approved, "structure_state": "approved"}), None

    course, _ = store.mutate(course.id, apply)
    return course


def _require_sources_complete(course: Course) -> None:
    manifests = [course.document_for(pin) for pin in course.sources]
    if not manifests or any(item is None or not item.complete for item in manifests):
        raise CourseFactoryError(
            "source_incomplete",
            "The source document has not been fully processed yet.",
        )


def _require_sources_unchanged(course: Course) -> None:
    """Refuse to generate from a document that changed under the course.

    Extraction and chunking are skipped once complete, so generation no longer
    re-reads the PDF and would otherwise quote stale chunks against a file that
    no longer matches them. The digest is cheap and decisive: check it first.
    """

    for pin in course.sources:
        src.ensure_unchanged(pin)


def _require_structure_reviewed(course: Course) -> None:
    """A structure that needs review blocks approval and publication.

    Generation is deliberately still allowed: a draft outline is a proposal a
    reviewer needs *in order to* judge the detected structure, and blocking it
    would leave them reviewing boundaries in the abstract.
    """

    if course.structure_state == "needs_review":
        raise CourseFactoryConflict(
            "structure_review_required",
            "Review and approve the detected book structure before this step.",
        )


def coverage(course: Course, *, store: CourseStore | None = None) -> dict[str, Any]:
    """Four measurements, because they answer four different questions.

    *processing*  - does every page have a terminal outcome?
    *chunks*      - is every selected section represented by stored chunks?
    *retrieval*   - can each selected section supply evidence at all?
    *representation* - does the outline actually draw on each selected section?

    Reading a page is not the same claim as teaching it, and storing a chunk is
    not the same claim as citing it, so they are never merged into one number.
    """

    documents: dict[str, Any] = {}
    total_pages = 0
    accounted = 0
    for manifest in course.documents:
        counts = manifest.counts()
        settled = sum(counts.values()) - counts["pending"]
        readable = counts["extracted"] + counts["blank"]
        documents[f"{manifest.kb_ref}:{manifest.document_key}"] = {
            "page_count": manifest.page_count,
            "accounted": settled,
            "pending": counts["pending"],
            "extracted": counts["extracted"],
            "blank": counts["blank"],
            "no_text": counts["no_text"],
            "failed": counts["failed"],
            "complete": manifest.complete,
            "readable_ratio": round(readable / manifest.page_count, 4)
            if manifest.page_count
            else 0.0,
            "unreadable_pages": manifest.unreadable[:20],
            "unreadable_count": len(manifest.unreadable),
        }
        total_pages += manifest.page_count
        accounted += settled

    revision = course.current()
    verified = [item for item in revision.evidence if item.verified]
    considered = [section for section in course.sections if section.review != "excluded"]
    covered = [
        section
        for section in considered
        if any(
            (item.kb_ref, item.document_key) == (section.kb_ref, section.document_key)
            and section.covers(item.page)
            for item in verified
        )
    ]

    chunk_sources: dict[str, Any] = {}
    searchable: list[str] = []
    unsearchable: list[str] = []
    selected_by_source: dict[tuple[str, str], list[BookSection]] = {}
    for section in considered:
        selected_by_source.setdefault((section.kb_ref, section.document_key), []).append(section)
    for pin in course.sources:
        key = (pin.kb_ref, pin.document_key)
        expected_sections = selected_by_source.get(key, [])
        if store is None:
            chunk_sources[f"{pin.kb_ref}:{pin.document_key}"] = {
                "known": False,
                "selected_sections": len(expected_sections),
            }
            searchable.extend(section.id for section in expected_sections)
            continue
        manifest = store.chunk_manifest(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=chunker.CHUNKER_VERSION,
        )
        persisted = store.count_chunks(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=chunker.CHUNKER_VERSION,
        )
        by_section = store.count_chunks_by_section(
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            chunker_version=chunker.CHUNKER_VERSION,
        )
        with_chunks = [
            section.id for section in expected_sections if by_section.get(section.id, 0) > 0
        ]
        without = [
            section.id for section in expected_sections if not by_section.get(section.id, 0)
        ]
        searchable.extend(with_chunks)
        unsearchable.extend(without)
        chunk_sources[f"{pin.kb_ref}:{pin.document_key}"] = {
            "known": True,
            "chunker_version": chunker.CHUNKER_VERSION,
            "expected": manifest.expected_chunks if manifest else 0,
            "persisted": persisted,
            "complete": bool(manifest and manifest.complete and manifest.expected_chunks == persisted),
            "extraction_fingerprint": manifest.extraction_fingerprint if manifest else "",
            "sections_with_chunks": len(with_chunks),
            "sections_without_chunks": len(without),
            "section_ids_without_chunks": without[:50],
        }

    representation = []
    for section in considered:
        represented = section in covered
        representation.append(
            {
                "section_id": section.id,
                "document_key": section.document_key,
                "title": section.title,
                "start_page": section.start_page,
                "end_page": section.end_page,
                "state": "represented" if represented else "not_represented",
                "has_chunks": section.id in set(searchable),
            }
        )

    return {
        "processing": {
            "documents": documents,
            "page_count": total_pages,
            "accounted": accounted,
            "complete": bool(course.documents)
            and len(course.documents) == len(course.sources)
            and all(item.complete for item in course.documents),
            "ratio": round(accounted / total_pages, 4) if total_pages else 0.0,
        },
        "chunks": {
            "sources": chunk_sources,
            "complete": bool(chunk_sources)
            and all(item.get("known") and item.get("complete") for item in chunk_sources.values()),
        },
        "retrieval": {
            "selected_sections": len(considered),
            "searchable_sections": len(searchable),
            "sections_without_chunks": len(unsearchable),
            "section_ids_without_chunks": unsearchable[:50],
            "ratio": round(len(searchable) / len(considered), 4) if considered else 0.0,
        },
        "educational": {
            "sections_considered": len(considered),
            "sections_covered": len(covered),
            "sections_excluded": sum(1 for item in course.sections if item.review == "excluded"),
            "ratio": round(len(covered) / len(considered), 4) if considered else 0.0,
            "covered_section_ids": [item.id for item in covered],
            "sections_without_evidence": [
                item.id for item in considered if item not in covered
            ][:50],
        },
        "representation": representation,
    }


def _revision(course: Course) -> CourseRevision:
    return course.current()


def _active_lessons(revision: CourseRevision) -> list[Lesson]:
    """Lessons that still belong to this revision's outline.

    A superseded lesson is kept for reference - its text, citations and any
    owner edits survive an outline change - but it is not part of the course any
    more: it never blocks publication and never reaches a learner.
    """

    return [lesson for lesson in revision.lessons if lesson.state != "superseded"]


def _revision_complete(revision: CourseRevision) -> bool:
    """Whether every lesson that still applies has been approved."""

    active = _active_lessons(revision)
    return bool(active) and all(lesson.state == "approved" for lesson in active)


def _require_editable(course: Course) -> CourseRevision:
    revision = _revision(course)
    if revision.state in ("approved", "published", "superseded"):
        raise CourseFactoryConflict(
            "revision_immutable",
            "This revision is approved. Start a new revision to change it.",
        )
    return revision


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------


def create_course(
    store: CourseStore | None = None,
    *,
    kb_ref: str,
    document_key: str,
    title: str = "",
    language: str = "en",
    level: str = "",
    sources: list[dict[str, str]] | None = None,
) -> Course:
    """Pin one or more authorized PDFs and open an empty draft. Nothing generated.

    Several documents can be chosen up front. Doing it in one request is not a
    convenience: if the UI created a course and then added the second book, a
    rejection on the second pin would leave a course behind that looks like the
    learner's choice but is not what they selected. Every source is pinned
    before the aggregate is written, so a rejected document leaves nothing to
    clean up.
    """

    store = _base_store(store)
    chosen: list[tuple[str, str]] = []
    for item in [{"kb_ref": kb_ref, "document_key": document_key}, *(sources or [])]:
        ref = str(item.get("kb_ref") or "").strip()
        key = str(item.get("document_key") or "").strip()
        if not ref or not key:
            raise CourseFactoryError("source_required", "Choose a document to build from.", "source")
        if (ref, key) not in chosen:
            chosen.append((ref, key))
    if not chosen:
        raise CourseFactoryError("source_required", "Choose a document to build from.", "source")
    if len(chosen) > MAX_SOURCES:
        raise CourseFactoryError(
            "too_many_sources",
            f"A course can combine at most {MAX_SOURCES} documents.",
            "sources",
        )
    if language not in gen.OUTLINE_LANGUAGES:
        raise CourseFactoryError("language_unsupported", "That language is not available.")
    pins: list[SourcePin] = []
    for ref, key in chosen:
        try:
            pins.append(src.pin_source(ref, key))
        except src.SourceError as exc:
            raise CourseFactoryNotFound(exc.code, str(exc)) from exc
    pin = pins[0]
    now = time.time()
    course = Course(
        id=f"course_{uuid.uuid4().hex[:16]}",
        title=_clean(title, MAX_TITLE) or _clean(pin.title, MAX_TITLE),
        state="created",
        sources=pins,
        current_revision=1,
        revisions=[
            CourseRevision(
                number=1,
                state="draft",
                language=language,
                outline=CourseOutline(level=_clean(level, 80)),
                created_at=now,
            )
        ],
        created_at=now,
        updated_at=now,
    )
    return store.create(course)


# ---------------------------------------------------------------------------
# Outline
# ---------------------------------------------------------------------------


def _parse_json(raw: str) -> dict[str, Any]:
    if gen.leaked_policy_canary(raw):
        raise CourseGenerationFailed(
            "prompt_leak", "The generator repeated its instructions and was refused."
        )
    text = str(raw or "").strip()
    if not text:
        raise CourseGenerationFailed("empty_response", "The generator returned nothing.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise CourseGenerationFailed(
                "invalid_response", "The generator did not return a JSON object."
            ) from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise CourseGenerationFailed(
                "invalid_response", "The generator did not return a JSON object."
            ) from exc
    if not isinstance(data, dict):
        raise CourseGenerationFailed("invalid_response", "The generator did not return an object.")
    return data


def _collect_evidence(
    pins: list[SourcePin], revision_evidence: list[Evidence], raw_items: Any, *, prefix: str
) -> tuple[list[str], list[Evidence]]:
    """Verify proposed citations and append the accepted ones to the revision.

    Unverified citations are stored too — with ``verified: false`` and a code —
    so the reviewer sees what the generator claimed and what the server found.
    They are, however, never counted as support: ``_outline_problems`` and
    ``publish`` refuse while any citation in use is unverified.
    """

    ids: list[str] = []
    extra: list[Evidence] = []
    if not isinstance(raw_items, list):
        return ids, extra
    for index, item in enumerate(raw_items[:8]):
        if not isinstance(item, dict):
            continue
        try:
            page = int(item.get("page"))
        except (TypeError, ValueError):
            continue
        document = str(item.get("document") or item.get("document_key") or "")
        if document:
            pin = next((candidate for candidate in pins if candidate.document_key == document), None)
        else:
            pin = pins[0] if len(pins) == 1 else None
        evidence = Evidence(
            id=f"{prefix}{index + 1}",
            kb_ref=pin.kb_ref if pin else "",
            document_key=pin.document_key if pin else document,
            page=page,
            quote=str(item.get("quote") or "")[: src.MAX_QUOTE_CHARS * 2],
        )
        if pin is None:
            # A citation naming a document this course does not hold is kept as
            # refused evidence, so the reviewer sees what was proposed and the
            # approval gate refuses it.
            extra.append(evidence.model_copy(update={"problem": "unknown_document"}))
            ids.append(evidence.id)
            continue
        verified = src.verify_evidence(evidence, pin)
        extra.append(verified)
        ids.append(verified.id)
    return ids, extra


def _normalize_modules(
    pins: list[SourcePin],
    raw_modules: Any,
    *,
    evidence_bucket: list[Evidence],
    sections: list[BookSection] | None = None,
) -> list[OutlineModule]:
    if not isinstance(raw_modules, list) or not raw_modules:
        raise CourseGenerationFailed(
            "outline_empty", "The generator proposed no modules for this source."
        )
    modules: list[OutlineModule] = []
    concept_index = 0
    for position, raw in enumerate(raw_modules[:MAX_MODULES]):
        if not isinstance(raw, dict):
            continue
        title = _clean(raw.get("title"), MAX_MODULE_TITLE)
        if not title:
            continue
        module_id = raw.get("id")
        module_id = module_id if isinstance(module_id, str) and _ID.match(module_id) else f"m{position + 1}"
        evidence_ids, extra = _collect_evidence(
            pins, evidence_bucket, raw.get("evidence"), prefix=f"{module_id}e"
        )
        evidence_bucket.extend(extra)
        objectives: list[OutlineObjective] = []
        for index, item in enumerate((raw.get("objectives") or [])[: gen.MAX_OBJECTIVES_PER_MODULE]):
            if not isinstance(item, dict):
                continue
            text = _clean(item.get("text"), MAX_OBJECTIVE)
            if not text:
                continue
            obj_evidence, obj_extra = _collect_evidence(
                pins, evidence_bucket, item.get("evidence"), prefix=f"{module_id}o{index + 1}e"
            )
            evidence_bucket.extend(obj_extra)
            objectives.append(
                OutlineObjective(
                    id=f"{module_id}o{index + 1}",
                    text=text,
                    evidence_ids=obj_evidence,
                )
            )
        concepts: list[OutlineConcept] = []
        for index, item in enumerate((raw.get("concepts") or [])[: gen.MAX_CONCEPTS_PER_MODULE]):
            if not isinstance(item, dict):
                continue
            name = _clean(item.get("name"), MAX_CONCEPT)
            if not name:
                continue
            concept_index += 1
            concept_evidence, concept_extra = _collect_evidence(
                pins, evidence_bucket, item.get("evidence"), prefix=f"{module_id}c{index + 1}e"
            )
            evidence_bucket.extend(concept_extra)
            concepts.append(
                OutlineConcept(
                    id=str(item.get("id") or f"c{concept_index}"),
                    name=name,
                    evidence_ids=concept_evidence,
                )
            )
        if not objectives and not concepts:
            # A module with no objective and no concept has nothing to teach and
            # nothing to cite; dropping it is better than showing an empty shell.
            continue
        cited_ids = (
            set(evidence_ids)
            | {item for objective in objectives for item in objective.evidence_ids}
            | {item for concept in concepts for item in concept.evidence_ids}
        )
        cited_pairs = {
            (item.document_key, item.page)
            for item in evidence_bucket
            if item.id in cited_ids and item.verified
        }
        module_sections = [
            section.id
            for section in (sections or [])
            if any(
                section.document_key == document and section.covers(page)
                for document, page in cited_pairs
            )
        ]
        modules.append(
            OutlineModule(
                id=module_id,
                title=title,
                order=len(modules),
                purpose=_clean(raw.get("purpose"), MAX_PURPOSE),
                objectives=objectives,
                concepts=concepts,
                evidence_ids=evidence_ids,
                section_ids=module_sections,
            )
        )
    if not modules:
        raise CourseGenerationFailed(
            "outline_empty", "The generator proposed no usable modules for this source."
        )
    return modules


def _normalize_prerequisites(raw: Any, modules: list[OutlineModule]) -> list[PrerequisiteSuggestion]:
    known = {concept.id for module in modules for concept in module.concepts}
    edges: list[PrerequisiteSuggestion] = []
    seen: set[tuple[str, str]] = set()
    for index, item in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(item, dict):
            continue
        left = str(item.get("from") or item.get("prerequisite_concept_id") or "")
        right = str(item.get("to") or item.get("dependent_concept_id") or "")
        if left not in known or right not in known or left == right:
            continue
        if (left, right) in seen:
            continue
        seen.add((left, right))
        edges.append(
            PrerequisiteSuggestion(
                id=f"p{index + 1}",
                prerequisite_concept_id=left,
                dependent_concept_id=right,
                rationale=_clean(item.get("rationale"), MAX_RATIONALE),
                basis="source_sequence",
            )
        )
    return edges


def _prerequisite_cycle(modules: list[OutlineModule], edges: list[PrerequisiteSuggestion]) -> list[str]:
    """Return one cycle as an id path, or an empty list when the graph is acyclic."""

    graph: dict[str, list[str]] = {concept.id: [] for module in modules for concept in module.concepts}
    for edge in edges:
        if edge.status == "rejected":
            continue
        graph.setdefault(edge.prerequisite_concept_id, []).append(edge.dependent_concept_id)
    visiting: set[str] = set()
    done: set[str] = set()
    stack: list[str] = []

    def walk(node: str) -> list[str]:
        if node in done:
            return []
        if node in visiting:
            return stack[stack.index(node) :] + [node]
        visiting.add(node)
        stack.append(node)
        for neighbour in graph.get(node, []):
            found = walk(neighbour)
            if found:
                return found
        stack.pop()
        visiting.discard(node)
        done.add(node)
        return []

    for node in graph:
        found = walk(node)
        if found:
            return found
    return []


def generate_outline(
    store: CourseStore | None = None,
    course_id: str = "",
    *,
    request_id: str,
    language: str = "",
    guidance: str = "",
) -> tuple[Course, CourseGenerationJob]:
    """Run the outline generator once per ``request_id``, in a review state."""

    store = _base_store(store)
    request_id = _clean(request_id, 160)
    if not request_id:
        raise CourseFactoryError("request_id_required", "A request id is required.")
    course = store.load(course_id)
    revision = _require_editable(course)
    pin = _resolve_source_pin(course)
    language = language or revision.language or "en"
    if language not in gen.OUTLINE_LANGUAGES:
        raise CourseFactoryError("language_unsupported", "That language is not available.")

    job, created = store.start_job(
        course_id=course.id,
        revision=revision.number,
        kind="outline",
        request_id=request_id,
        payload={"stage": "queued"},
    )
    if not created:
        return course, job
    course, _ = store.mutate(
        course.id, lambda current: (current.model_copy(update={"state": "outline_generating"}), None)
    )

    try:
        generator, reason = gen.resolve_generator()
        if generator is None:
            raise CourseFactoryUnavailable(
                reason or "provider_not_approved",
                "Course generation is not enabled in this deployment.",
            )
        if language not in generator.info.languages:
            raise CourseFactoryUnavailable(
                "language_not_approved", "That language is not approved for this generator."
            )
        # License entitlement + generation enablement (fail closed when enforced).
        provider_capable = bool(
            getattr(generator, "capabilities", None)
            and generator.capabilities.structured_output
        )
        if not _license_service.can_generate("course_factory", provider_capable=provider_capable):
            record = _license_service.verify()
            raise CourseFactoryUnavailable(
                "generation_not_licensed",
                record.reason or "Course generation is not licensed in this deployment.",
            )
        store.update_job(job.id, state="running", stage="reading_source")
        course = _ensure_extracted(store, course)
        _require_sources_unchanged(course)
        if not course.sections:
            course = detect_structure(store, course.id)
        course = ensure_chunks(store, course)
        sections = _selected_sections(course)
        pack = _retrieval_pack(
            store, course, sections=sections, query=_clean(guidance, MAX_GUIDANCE)
        )
        store.update_job(
            job.id,
            stage="generating",
            progress={
                "pages": len(pack.pages),
                "sections": len(sections),
                "chunks": len(pack.hits),
                "reduced": pack.reduced,
            },
        )
        raw = _run(generator.outline(gen.OutlineRequest(
            language=language,
            guidance=_clean(guidance, MAX_GUIDANCE),
            source_title=_source_title(course),
            pages=pack.pages,
            module_count=max(
                1,
                min(len(sections) or gen.MAX_OUTLINE_MODULES, gen.MAX_OUTLINE_MODULES),
            ),
            sections=tuple(section.title for section in sections),
        )))
        data = _parse_json(raw)
        store.update_job(job.id, stage="validating")
        bucket: list[Evidence] = []
        modules = _normalize_modules(
            course.sources, data.get("modules"), evidence_bucket=bucket, sections=sections
        )
        edges = _normalize_prerequisites(data.get("prerequisites"), modules)
        cycle = _prerequisite_cycle(modules, edges)
        if cycle:
            raise CourseGenerationFailed(
                "prerequisite_cycle", "The proposed prerequisites formed a cycle and were refused."
            )
        outline = CourseOutline(
            title=_clean(data.get("title"), MAX_TITLE) or _source_title(course),
            description=_clean(data.get("description"), MAX_DESCRIPTION),
            level=revision.outline.level,
            modules=modules,
            prerequisites=edges,
        )
        problems = _outline_problems(outline, bucket)
        if problems:
            raise CourseGenerationFailed(problems[0], "The outline could not be grounded in the source.")

        def apply(current: Course) -> tuple[Course, None]:
            draft = current.current()
            draft = draft.model_copy(
                update={
                    "state": "outline_needs_review",
                    "language": language,
                    "outline": outline,
                    "evidence": bucket,
                    "lessons": [],
                    "status_reason": "",
                    "structure_revision": current.structure_revision,
                    "evidence_packs": [
                        pack.record(pack_id="outline", created_at=time.time())
                    ],
                }
            )
            next_course = current.model_copy(
                update={
                    "state": "outline_needs_review",
                    "revisions": _replace_revision(current, draft),
                }
            )
            return next_course, None

        course, _ = store.mutate(course.id, apply)
        job = store.update_job(
            job.id,
            state="succeeded",
            stage="succeeded",
            progress={"modules": len(modules), "citations": len(bucket)},
        )
        return course, job
    except CourseFactoryError as exc:
        _fail(store, job.id, course.id, exc.code, str(exc))
        raise
    except src.SourceError as exc:
        _fail(store, job.id, course.id, exc.code, str(exc))
        raise CourseFactoryUnavailable(exc.code, str(exc)) from exc
    except Exception as exc:  # provider failure: keep only its type
        code = _failure_code(exc)
        _fail(store, job.id, course.id, code, "Generation failed.")
        raise CourseGenerationFailed(code, "Generation failed.") from exc


def _failure_code(exc: BaseException) -> str:
    if isinstance(exc, (TimeoutError,)):
        return "generation_timeout"
    from deeptutor.services.security.egress import ExternalProviderDenied

    if isinstance(exc, ExternalProviderDenied):
        return "provider_not_permitted"
    return "generation_error"


def _replace_revision(course: Course, revision: CourseRevision) -> list[CourseRevision]:
    return [revision if item.number == revision.number else item for item in course.revisions]


def _fail(store: CourseStore, job_id: str, course_id: str, code: str, _message: str) -> None:
    store.update_job(job_id, state="failed", stage="failed", error_code=code)
    try:
        course = store.load(course_id)

        def apply(current: Course) -> tuple[Course, None]:
            draft = current.current()
            # A failed generation never leaves a half-written revision behind:
            # the state names the failure and the previous content is untouched.
            draft = draft.model_copy(update={"status_reason": code})
            state = current.state
            if state in ("outline_generating", "lessons_generating"):
                state = "failed"
            return (
                current.model_copy(
                    update={"state": state, "revisions": _replace_revision(current, draft)}
                ),
                None,
            )

        store.mutate(course.id, apply)
    except Exception:  # pragma: no cover - the job record already carries the failure
        pass


def _run(coro):
    """Await a generator coroutine from synchronous service code."""

    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # The HTTP layer calls services in a worker thread, so this is a safety net
    # for direct callers only.
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _outline_problems(outline: CourseOutline, evidence: list[Evidence]) -> list[str]:
    """Codes for anything that would make the outline unapprovable."""

    problems: list[str] = []
    if not outline.modules:
        problems.append("outline_empty")
    verified = {item.id for item in evidence if item.verified}
    used: set[str] = set()
    for module in outline.modules:
        used.update(module.evidence_ids)
        for objective in module.objectives:
            used.update(objective.evidence_ids)
            if not objective.evidence_ids:
                problems.append("objective_without_evidence")
        for concept in module.concepts:
            used.update(concept.evidence_ids)
        if not module.objectives:
            problems.append("module_without_objective")
    for edge in outline.prerequisites:
        if edge.status != "rejected" and not edge.evidence_ids and edge.basis == "model_suggestion":
            problems.append("prerequisite_without_evidence")
    if used - verified:
        problems.append("unverified_evidence")
    if not used:
        problems.append("outline_without_evidence")
    return problems


# ---------------------------------------------------------------------------
# Owner editing
# ---------------------------------------------------------------------------


def _rebuild_outline(payload: dict[str, Any]) -> CourseOutline:
    """The owner's edited outline. Ids are reused where supplied, so citations
    that already point at an objective survive an edit of its text."""

    raw_modules = payload.get("modules")
    if not isinstance(raw_modules, list) or not raw_modules:
        raise CourseFactoryError("modules_required", "A course needs at least one module.", "modules")
    if len(raw_modules) > MAX_MODULES:
        raise CourseFactoryError("too_many_modules", f"At most {MAX_MODULES} modules.")
    modules: list[OutlineModule] = []
    for position, raw in enumerate(raw_modules):
        if not isinstance(raw, dict):
            raise CourseFactoryError("module_invalid", "A module must be an object.", "modules")
        title = _clean(raw.get("title"), MAX_MODULE_TITLE)
        if not title:
            raise CourseFactoryError("module_title_required", "A module needs a title.", "modules")
        module_id = raw.get("id")
        module_id = module_id if isinstance(module_id, str) and _ID.match(module_id) else f"m{position + 1}"
        objectives: list[OutlineObjective] = []
        for index, item in enumerate(raw.get("objectives") or []):
            if not isinstance(item, dict):
                continue
            text = _clean(item.get("text"), MAX_OBJECTIVE)
            if not text:
                continue
            obj_id = item.get("id")
            objectives.append(
                OutlineObjective(
                    id=obj_id if isinstance(obj_id, str) and _ID.match(obj_id) else f"{module_id}o{index + 1}",
                    text=text,
                    concept_ids=[c for c in _str_list(item.get("concept_ids"))],
                    evidence_ids=[e for e in _str_list(item.get("evidence_ids"))],
                )
            )
        concepts: list[OutlineConcept] = []
        for index, item in enumerate(raw.get("concepts") or []):
            if not isinstance(item, dict):
                continue
            name = _clean(item.get("name"), MAX_CONCEPT)
            if not name:
                continue
            concept_id = item.get("id")
            concepts.append(
                OutlineConcept(
                    id=concept_id if isinstance(concept_id, str) and _ID.match(concept_id) else f"{module_id}c{index + 1}",
                    name=name,
                    evidence_ids=_str_list(item.get("evidence_ids")),
                )
            )
        modules.append(
            OutlineModule(
                id=module_id,
                title=title,
                order=position,
                purpose=_clean(raw.get("purpose"), MAX_PURPOSE),
                objectives=objectives,
                concepts=concepts,
                evidence_ids=_str_list(raw.get("evidence_ids")),
                section_ids=_str_list(raw.get("section_ids")),
            )
        )
    ids = [module.id for module in modules]
    if len(set(ids)) != len(ids):
        raise CourseFactoryError("duplicate_module", "Two modules share an id.", "modules")
    edges: list[PrerequisiteSuggestion] = []
    known = {concept.id for module in modules for concept in module.concepts}
    for index, raw in enumerate(payload.get("prerequisites") or []):
        if not isinstance(raw, dict):
            continue
        left = str(raw.get("prerequisite_concept_id") or "")
        right = str(raw.get("dependent_concept_id") or "")
        if left not in known or right not in known or left == right:
            raise CourseFactoryError(
                "prerequisite_invalid", "A prerequisite refers to an unknown concept.", "prerequisites"
            )
        status = str(raw.get("status") or "suggested")
        if status not in ("suggested", "accepted", "rejected"):
            raise CourseFactoryError(
                "prerequisite_status_invalid", "That prerequisite status is not valid."
            )
        edge_id = raw.get("id")
        edges.append(
            PrerequisiteSuggestion(
                id=edge_id if isinstance(edge_id, str) and _ID.match(edge_id) else f"p{index + 1}",
                prerequisite_concept_id=left,
                dependent_concept_id=right,
                rationale=_clean(raw.get("rationale"), MAX_RATIONALE),
                basis="owner_edited",
                status=status,
                evidence_ids=_str_list(raw.get("evidence_ids")),
            )
        )
    cycle = _prerequisite_cycle(modules, edges)
    if cycle:
        raise CourseFactoryError(
            "prerequisite_cycle",
            "Those prerequisites form a cycle (" + " → ".join(cycle) + ").",
            "prerequisites",
        )
    return CourseOutline(
        title=_clean(payload.get("title"), MAX_TITLE),
        description=_clean(payload.get("description"), MAX_DESCRIPTION),
        level=_clean(payload.get("level"), 80),
        modules=modules,
        prerequisites=edges,
    )


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item) for item in value if isinstance(item, str) and item][:40]


def update_outline(
    store: CourseStore | None = None,
    course_id: str = "",
    *,
    payload: dict[str, Any],
) -> Course:
    """Save the owner's edited outline. Never touches an approved revision."""

    store = _base_store(store)
    course = store.load(course_id)
    revision = _require_editable(course)
    outline = _rebuild_outline(payload)
    evidence_ids = {item.id for item in revision.evidence}
    for module in outline.modules:
        for wanted in (
            module.evidence_ids
            + [item for objective in module.objectives for item in objective.evidence_ids]
            + [item for concept in module.concepts for item in concept.evidence_ids]
        ):
            if wanted not in evidence_ids:
                raise CourseFactoryError(
                    "evidence_unknown", "An outline item cites evidence this revision does not hold."
                )

    def apply(current: Course) -> tuple[Course, None]:
        draft = current.current().model_copy(
            update={"outline": outline, "state": "outline_needs_review", "status_reason": ""}
        )
        kept = {module.id for module in outline.modules}
        lessons: list[Lesson] = []
        for lesson in draft.lessons:
            if lesson.state == "superseded" or lesson.module_id in kept:
                lessons.append(lesson)
                continue
            # The module this lesson described is gone. Its text, citations and
            # the owner's edits are kept and marked superseded: an outline
            # revision must never silently destroy work someone did by hand.
            lessons.append(
                lesson.model_copy(
                    update={
                        "state": "superseded",
                        "superseded_at": time.time(),
                        "superseded_reason": "module_removed",
                    }
                )
            )
        if lessons != draft.lessons:
            draft = draft.model_copy(update={"lessons": lessons})
        return (
            current.model_copy(
                update={
                    "state": "outline_needs_review",
                    "title": outline.title or current.title,
                    "revisions": _replace_revision(current, draft),
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def approve_outline(
    store: CourseStore | None = None,
    course_id: str = "",
    *,
    request_id: str = "",
) -> Course:
    """Owner action: freeze the outline after re-verifying every citation."""

    store = _base_store(store)
    course = store.load(course_id)
    _require_sources_complete(course)
    if not course.sections:
        raise CourseFactoryConflict(
            "structure_required", "Detect the book structure before approving the outline."
        )
    report = coverage(course, store=store)
    if (
        report["educational"]["sections_considered"]
        and report["educational"]["sections_covered"] == 0
    ):
        raise CourseFactoryError(
            "coverage_incomplete",
            "This outline does not draw on any part of the selected source.",
        )
    revision = _revision(course)
    if revision.state == "outline_approved":
        return course
    if revision.state not in ("outline_needs_review", "draft"):
        raise CourseFactoryConflict(
            "outline_not_ready", "This outline is not waiting for approval."
        )
    pin = _resolve_source_pin(course)
    verified = _reverify(store, course, revision, pin)
    # Only now, with the source proven unchanged, does the review policy apply:
    # a changed document is a source problem, not a missing approval.
    _require_structure_reviewed(course)
    _require_chunks(store, course)
    problems = _outline_problems(revision.outline, verified)
    if problems:
        raise CourseFactoryError(problems[0], "The outline cannot be approved yet.")

    def apply(current: Course) -> tuple[Course, None]:
        draft = current.current().model_copy(
            update={
                "state": "outline_approved",
                "evidence": verified,
                "approved_at": time.time(),
                "status_reason": "",
                "structure_revision": current.structure_revision,
            }
        )
        # Re-approving an outline whose lessons are all still approved must not
        # strand the course: without this, preserved approved lessons would never
        # be counted again and the revision could never be published.
        if _revision_complete(draft):
            draft = draft.model_copy(update={"state": "approved", "approved_at": time.time()})
        return (
            current.model_copy(
                update={
                    "state": (
                        "ready_for_publication"
                        if draft.state == "approved"
                        else "outline_approved"
                    ),
                    "revisions": _replace_revision(current, draft),
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def _reverify(
    store: CourseStore,
    course: Course,
    revision: CourseRevision,
    pin: SourcePin,
) -> list[Evidence]:
    """Re-verify every citation now; a stale source marks the revision stale.

    ``store`` is threaded through so the stale marker lands in the caller's own
    workspace. A refusal must never write into a different account's store.
    """

    try:
        src.ensure_unchanged(pin)
        verified = src.verify_revision_evidence(revision, course.sources)
    except src.SourceError as exc:
        _mark_stale(store=store, course=course, reason=exc.code)
        raise CourseFactoryUnavailable(exc.code, str(exc)) from exc
    if any(not item.verified for item in verified):
        # Leave the verdicts on the revision so the reviewer can see exactly
        # which quote no longer matches, then refuse.
        raise CourseFactoryUnavailable(
            "unverified_evidence", "A citation no longer matches the stored source."
        )
    return verified


def _mark_stale(*, store: CourseStore, course: Course, reason: str) -> None:
    """Record why the revision can no longer be approved. Never raises upward."""

    def apply(current: Course) -> tuple[Course, None]:
        draft = current.current().model_copy(update={"state": "stale", "status_reason": reason})
        state = "published" if current.published_revision else "stale"
        return (
            current.model_copy(
                update={"state": state, "revisions": _replace_revision(current, draft)}
            ),
            None,
        )

    try:
        store.mutate(course.id, apply)
    except Exception:  # pragma: no cover - best effort, the refusal already happened
        pass


# ---------------------------------------------------------------------------
# Lessons
# ---------------------------------------------------------------------------


def generate_lessons(
    store: CourseStore | None = None,
    course_id: str = "",
    *,
    request_id: str,
    module_ids: list[str] | None = None,
) -> tuple[Course, CourseGenerationJob]:
    """Draft one lesson per approved module. Never publishes, never grades."""

    store = _base_store(store)
    request_id = _clean(request_id, 160)
    if not request_id:
        raise CourseFactoryError("request_id_required", "A request id is required.")
    course = store.load(course_id)
    revision = _revision(course)
    if revision.state not in (
        "outline_approved",
        "lessons_needs_review",
        "approved",
        "published",
    ):
        raise CourseFactoryConflict(
            "outline_not_approved", "Approve the outline before generating lessons."
        )
    if revision.state == "published":
        raise CourseFactoryConflict(
            "revision_immutable", "This revision is published. Start a new revision."
        )
    pin = _resolve_source_pin(course)
    wanted = [m for m in revision.outline.modules if not module_ids or m.id in set(module_ids)]
    if not wanted:
        raise CourseFactoryError("module_required", "Choose at least one module.")

    job, created = store.start_job(
        course_id=course.id,
        revision=revision.number,
        kind="lessons",
        request_id=request_id,
        payload={"stage": "queued", "modules": len(wanted)},
    )
    if not created:
        return course, job
    course, _ = store.mutate(
        course.id, lambda current: (current.model_copy(update={"state": "lessons_generating"}), None)
    )

    try:
        generator, reason = gen.resolve_generator()
        if generator is None:
            raise CourseFactoryUnavailable(
                reason or "provider_not_approved",
                "Course generation is not enabled in this deployment.",
            )
        # License entitlement + generation enablement (fail closed when enforced).
        provider_capable = bool(
            getattr(generator, "capabilities", None)
            and generator.capabilities.structured_output
        )
        if not _license_service.can_generate("course_factory", provider_capable=provider_capable):
            record = _license_service.verify()
            raise CourseFactoryUnavailable(
                "generation_not_licensed",
                record.reason or "Course generation is not licensed in this deployment.",
            )
        store.update_job(job.id, state="running", stage="reading_source")
        course = _ensure_extracted(store, course)
        _require_sources_unchanged(course)
        if not course.sections:
            course = detect_structure(store, course.id)
        course = ensure_chunks(store, course)
        lessons: list[Lesson] = []
        packs: list[EvidencePackRecord] = []
        bucket: list[Evidence] = list(revision.evidence)
        module_errors: list[tuple[str, str]] = []
        for module in wanted:
            sections = _module_sections(course, module)
            pack = _retrieval_pack(store, course, sections=sections, query=_module_query(module))
            packs.append(
                pack.record(pack_id=f"lesson:{module.id}", module_id=module.id, created_at=time.time())
            )
            store.update_job(
                job.id,
                stage="generating",
                progress={
                    "module": module.title,
                    "pages": len(pack.pages),
                    "chunks": len(pack.hits),
                },
            )
            try:
                raw = _run(generator.lesson(gen.LessonRequest(
                    language=revision.language,
                    source_title=_source_title(course),
                    module_title=module.title,
                    module_purpose=module.purpose,
                    objective_texts=tuple(objective.text for objective in module.objectives),
                    concept_names=tuple(concept.name for concept in module.concepts),
                    pages=pack.pages,
                    sections=tuple(section.title for section in sections),
                )))
                lessons.append(_build_lesson(module, _parse_json(raw), course.sources, bucket))
            except CourseGenerationFailed as exc:
                # One module without enough evidence must not discard every
                # other lesson. The failed module gets an explicit
                # ``unresolved`` placeholder so the owner can see which module
                # failed and retry; the course is not marked ready for
                # publication while any lesson remains unresolved.
                module_errors.append((module.id, exc.code))
                lessons.append(_unresolved_lesson(module, exc.code))
        store.update_job(job.id, stage="validating")
        cycle = _prerequisite_cycle(revision.outline.modules, revision.outline.prerequisites)
        if cycle:
            raise CourseGenerationFailed("prerequisite_cycle", "The outline prerequisites now cycle.")

        def apply(current: Course) -> tuple[Course, None]:
            draft = current.current()
            # A module that is regenerated replaces its previous draft; every
            # other lesson - including superseded ones kept for reference - is
            # left exactly where it is.
            regenerated = {lesson.module_id for lesson in lessons}
            merged = {
                item.id: item for item in draft.lessons if item.module_id not in regenerated
            }
            for lesson in lessons:
                merged[lesson.id] = lesson
            kept_packs = [
                item for item in draft.evidence_packs if item.module_id not in regenerated
            ]
            # When some modules produced unresolved lessons, the revision's
            # status_reason names the error so the UI can show which modules
            # need attention without the whole course showing as ``failed``.
            status_reason = ""
            if module_errors:
                status_reason = ",".join(code for _, code in module_errors)
            draft = draft.model_copy(
                update={
                    "state": "lessons_needs_review",
                    "lessons": [merged[key] for key in sorted(merged)],
                    "evidence": bucket,
                    "status_reason": status_reason,
                    "evidence_packs": [*kept_packs, *packs],
                }
            )
            return (
                current.model_copy(
                    update={
                        "state": "lessons_needs_review",
                        "revisions": _replace_revision(current, draft),
                    }
                ),
                None,
            )

        course, _ = store.mutate(course.id, apply)
        progress: dict[str, Any] = {"lessons": len(lessons)}
        if module_errors:
            progress["unresolved"] = [mid for mid, _ in module_errors]
        job = store.update_job(
            job.id,
            state="succeeded",
            stage="succeeded",
            progress=progress,
        )
        return course, job
    except CourseFactoryError as exc:
        _fail(store, job.id, course.id, exc.code, str(exc))
        raise
    except src.SourceError as exc:
        _fail(store, job.id, course.id, exc.code, str(exc))
        raise CourseFactoryUnavailable(exc.code, str(exc)) from exc
    except Exception as exc:
        code = _failure_code(exc)
        _fail(store, job.id, course.id, code, "Generation failed.")
        raise CourseGenerationFailed(code, "Generation failed.") from exc


def _unresolved_lesson(module: OutlineModule, error_code: str) -> Lesson:
    """A lesson placeholder for a module whose generation produced no content.

    The lesson carries the module's id and title so the owner can identify
    which module failed, and a warning naming the error code. It is not
    approvable and blocks publication of the revision.
    """

    return Lesson(
        id=f"l_{module.id}",
        module_id=module.id,
        title=module.title,
        state="unresolved",
        objectives=[objective.id for objective in module.objectives],
        blocks=[],
        warnings=[LessonWarning(
            code=error_code,
            detail=f"Lesson generation for {module.title} could not produce grounded content.",
        )],
        summary="",
    )


def _build_lesson(
    module: OutlineModule, data: dict[str, Any], pins: list[SourcePin], bucket: list[Evidence]
) -> Lesson:
    lesson_id = f"l_{module.id}"
    blocks: list[LessonBlock] = []
    warnings: list[LessonWarning] = []
    for index, raw in enumerate((data.get("blocks") or [])[: gen.MAX_LESSON_BLOCKS]):
        if not isinstance(raw, dict):
            continue
        body = _clean(raw.get("body"), MAX_BLOCK_BODY)
        if not body:
            continue
        evidence_ids, extra = _collect_evidence(
            pins, bucket, raw.get("evidence"), prefix=f"{lesson_id}b{index + 1}e"
        )
        bucket.extend(extra)
        block_id = f"b{index + 1}"
        if not evidence_ids:
            warnings.append(
                LessonWarning(
                    code="section_without_evidence",
                    detail=f"Section {block_id} has no citation to the source.",
                )
            )
        elif not any(item.verified for item in extra):
            warnings.append(
                LessonWarning(
                    code="unverified_citation",
                    detail=f"Section {block_id} cites text the server could not find.",
                )
            )
        blocks.append(
            LessonBlock(
                id=block_id,
                heading=_clean(raw.get("heading"), 200) or _clean(module.title, 200),
                body=body,
                evidence_ids=evidence_ids,
            )
        )
    if not blocks:
        raise CourseGenerationFailed("lesson_empty", "The generator proposed no lesson content.")
    return Lesson(
        id=lesson_id,
        module_id=module.id,
        title=_clean(data.get("title"), MAX_TITLE) or module.title,
        state="needs_review",
        objectives=[objective.id for objective in module.objectives],
        blocks=blocks,
        key_concepts=[_clean(item, MAX_CONCEPT) for item in _str_list(data.get("key_concepts"))],
        summary=_clean(data.get("summary"), MAX_SUMMARY),
        review_prompts=[_clean(item, 300) for item in _str_list(data.get("review_prompts"))],
        warnings=warnings,
    )


def update_lesson(
    store: CourseStore | None = None,
    course_id: str = "",
    *,
    lesson_id: str,
    payload: dict[str, Any],
) -> Course:
    """Owner edit of a lesson draft. Approved lessons are not editable."""

    store = _base_store(store)
    course = store.load(course_id)
    revision = _require_editable(course)
    lesson = next((item for item in revision.lessons if item.id == lesson_id), None)
    if lesson is None:
        raise CourseFactoryNotFound("lesson_not_found", "That lesson was not found.")
    if lesson.state == "approved":
        raise CourseFactoryConflict(
            "lesson_immutable",
            "This lesson is approved. Start a new revision to change it.",
        )
    if lesson.state == "superseded":
        raise CourseFactoryConflict(
            "lesson_superseded",
            "This lesson belongs to an earlier outline. It is kept for reference "
            "and cannot be edited.",
        )
    blocks: list[LessonBlock] = []
    raw_blocks = payload.get("blocks")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        raise CourseFactoryError("blocks_required", "A lesson needs at least one section.", "blocks")
    for index, raw in enumerate(raw_blocks[: gen.MAX_LESSON_BLOCKS]):
        if not isinstance(raw, dict):
            continue
        body = _clean(raw.get("body"), MAX_BLOCK_BODY)
        if not body:
            continue
        blocks.append(
            LessonBlock(
                id=f"b{index + 1}",
                heading=_clean(raw.get("heading"), 200),
                body=body,
                evidence_ids=_str_list(raw.get("evidence_ids")),
            )
        )
    if not blocks:
        raise CourseFactoryError("blocks_required", "A lesson needs at least one section.", "blocks")
    evidence_ids = {item.id for item in revision.evidence}
    for block in blocks:
        for wanted in block.evidence_ids:
            if wanted not in evidence_ids:
                raise CourseFactoryError(
                    "evidence_unknown", "A section cites evidence this revision does not hold."
                )
    updated = lesson.model_copy(
        update={
            "title": _clean(payload.get("title"), MAX_TITLE) or lesson.title,
            "blocks": blocks,
            "summary": _clean(payload.get("summary"), MAX_SUMMARY),
            "review_prompts": [p for p in _str_list(payload.get("review_prompts"))],
            "state": "needs_review",
            "updated_at": time.time(),
        }
    )

    def apply(current: Course) -> tuple[Course, None]:
        draft = current.current()
        draft = draft.model_copy(
            update={
                "lessons": [updated if item.id == lesson_id else item for item in draft.lessons],
                "status_reason": "",
            }
        )
        return (
            current.model_copy(update={"revisions": _replace_revision(current, draft)}),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def _lesson_problems(lesson: Lesson, evidence: list[Evidence]) -> list[str]:
    verified = {item.id for item in evidence if item.verified}
    problems: list[str] = []
    if not lesson.blocks:
        problems.append("lesson_empty")
    if any(not block.evidence_ids for block in lesson.blocks):
        problems.append("section_without_evidence")
    used = {item for block in lesson.blocks for item in block.evidence_ids}
    if not used:
        problems.append("lesson_without_evidence")
    if used - verified:
        problems.append("unverified_evidence")
    return problems


def approve_lesson(
    store: CourseStore | None = None,
    course_id: str = "",
    *,
    lesson_id: str,
) -> Course:
    """Owner action: approve one lesson after re-checking its citations."""

    store = _base_store(store)
    course = store.load(course_id)
    revision = _revision(course)
    lesson = next((item for item in revision.lessons if item.id == lesson_id), None)
    if lesson is None:
        raise CourseFactoryNotFound("lesson_not_found", "That lesson was not found.")
    if lesson.state == "approved":
        return course
    if lesson.state not in ("needs_review", "draft"):
        raise CourseFactoryConflict("lesson_not_ready", "This lesson is not waiting for approval.")
    pin = _resolve_source_pin(course)
    verified = _reverify(store, course, revision, pin)
    problems = _lesson_problems(lesson, verified)
    if problems:
        raise CourseFactoryError(problems[0], "This lesson cannot be approved yet.")

    def apply(current: Course) -> tuple[Course, None]:
        draft = current.current().model_copy(update={"evidence": verified})
        draft = draft.model_copy(
            update={
                "lessons": [
                    item.model_copy(update={"state": "approved", "approved_at": time.time()})
                    if item.id == lesson_id
                    else item
                    for item in draft.lessons
                ]
            }
        )
        all_approved = _revision_complete(draft)
        if all_approved:
            draft = draft.model_copy(update={"state": "approved", "approved_at": time.time()})
        return (
            current.model_copy(
                update={
                    "state": "ready_for_publication" if all_approved else "lessons_needs_review",
                    "revisions": _replace_revision(current, draft),
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def reject_lesson(
    store: CourseStore | None = None, course_id: str = "", *, lesson_id: str
) -> Course:
    """Owner action: keep the lesson out of publication, without deleting it."""

    store = _base_store(store)
    course = store.load(course_id)
    revision = _require_editable(course)
    if not any(item.id == lesson_id for item in revision.lessons):
        raise CourseFactoryNotFound("lesson_not_found", "That lesson was not found.")

    def apply(current: Course) -> tuple[Course, None]:
        draft = current.current()
        draft = draft.model_copy(
            update={
                "lessons": [
                    item.model_copy(update={"state": "rejected"})
                    if item.id == lesson_id
                    else item
                    for item in draft.lessons
                ],
                "state": "lessons_needs_review",
            }
        )
        return (
            current.model_copy(
                update={
                    "state": "lessons_needs_review",
                    "revisions": _replace_revision(current, draft),
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


# ---------------------------------------------------------------------------
# Publication and revisioning
# ---------------------------------------------------------------------------


def publish(store: CourseStore | None = None, course_id: str = "", *, request_id: str = "") -> Course:
    """Owner action: make one approved revision learner-visible.

    Idempotent: publishing an already-published revision returns it unchanged
    instead of writing a second publication event.
    """

    store = _base_store(store)
    course = store.load(course_id)
    revision = _revision(course)
    if revision.state == "published" and course.published_revision == revision.number:
        return course
    if revision.state != "approved":
        raise CourseFactoryConflict(
            "revision_not_approved", "Only an approved revision can be published."
        )
    _require_structure_reviewed(course)
    _require_chunks(store, course)
    if revision.structure_revision and revision.structure_revision != course.structure_revision:
        raise CourseFactoryConflict(
            "structure_changed",
            "The book structure changed after this outline was approved. Approve it again.",
        )
    pin = _resolve_source_pin(course)
    verified = _reverify(store, course, revision, pin)
    for lesson in _active_lessons(revision):
        problems = _lesson_problems(lesson, verified)
        if problems:
            raise CourseFactoryError(
                problems[0], "A lesson no longer matches the source and cannot be published."
            )

    def apply(current: Course) -> tuple[Course, None]:
        now = time.time()
        draft = current.current().model_copy(
            update={"state": "published", "published_at": now, "evidence": verified}
        )
        # The outgoing published revision, captured before it is superseded:
        # this publication's continuity is defined against it. The first
        # publication has nothing to map from and stores no mapping.
        outgoing = current.published()
        if outgoing is not None and outgoing.number != draft.number:
            draft = draft.model_copy(
                update={"continuity": continuity.map_revisions(outgoing, draft)}
            )
        revisions = [
            item.model_copy(update={"state": "superseded", "superseded_by": draft.number})
            if item.number != draft.number and item.state == "published"
            else (draft if item.number == draft.number else item)
            for item in current.revisions
        ]
        return (
            current.model_copy(
                update={
                    "state": "published",
                    "published_revision": draft.number,
                    "revisions": revisions,
                    "title": draft.outline.title or current.title,
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def ensure_learning_path(course: Course, revision: CourseRevision) -> tuple[str, bool]:
    """Create (or retrieve) the learning path a published course is learned on.

    One implementation, used by explicit enrollment and by practice authoring,
    because the item store is that same path aggregate. Building KnowledgePoints
    from the published revision is therefore never duplicated: each concept gets
    its stable ``CourseConceptRef`` here and nowhere else, and repeating the call
    is a no-op. It records no attempt, mastery or review state.
    """

    from deeptutor.learning.models import KnowledgePoint, LearningModule
    from deeptutor.learning.service import LearningService
    from deeptutor.learning.storage import LearningConflictError, LearningStore

    modules = []
    for i, mod in enumerate(revision.outline.modules):
        adaptive_module_id = f"{course.id}_m{i}"
        kps = []
        seen_concepts: set[str] = set()
        for j, concept in enumerate(mod.concepts):
            if concept.id in seen_concepts:
                continue
            seen_concepts.add(concept.id)
            kps.append(
                KnowledgePoint(
                    id=f"{adaptive_module_id}_kp{j}",
                    name=concept.name,
                    type="concept",
                    module_id=adaptive_module_id,
                    course_id=course.id,
                    course_module_id=mod.id,
                    course_concept_id=concept.id,
                )
            )
        if not kps:
            continue
        modules.append(
            LearningModule(
                id=adaptive_module_id,
                name=mod.title or f"Module {i + 1}",
                order=mod.order if hasattr(mod, "order") else i,
                pass_threshold=0.7,
                knowledge_points=kps,
            )
        )

    if not modules:
        raise CourseFactoryConflict("no_learnable_concepts", "Course has no learnable concepts.")

    path_id = f"course-{course.id}"
    learning_store = LearningStore()
    learning_service = LearningService(learning_store)
    created_flag = {"value": True}

    def mutation(tx):
        if tx.progress.source_course_id == course.id:
            created_flag["value"] = False
            return None
        learning_service._replace_module_set(
            tx,
            modules,
            name=course.title or course.id,
            identity_mode="explicit",
        )
        tx.progress.source_course_id = course.id
        tx.progress.source_course_revision = revision.number
        created_flag["value"] = True
        return None

    try:
        progress, _ = learning_store.mutate(path_id, mutation, create=True)
    except LearningConflictError:
        progress = learning_store.load(path_id)
        created_flag["value"] = False

    if progress is not None and progress.source_course_id != course.id:
        progress.source_course_id = course.id
        progress.source_course_revision = revision.number
        learning_store.save(progress)

    return path_id, bool(created_flag["value"])


def revise(store: CourseStore | None = None, course_id: str = "") -> Course:
    """Open the next revision from published content. The published one keeps serving."""

    store = _base_store(store)
    course = store.load(course_id)
    revision = _revision(course)
    if not course.published_revision:
        raise CourseFactoryConflict("not_published", "Publish this course before revising it.")
    if revision.state not in ("published",):
        raise CourseFactoryConflict(
            "revision_in_progress", "This course already has a draft revision in progress."
        )

    def apply(current: Course) -> tuple[Course, None]:
        published = current.published()
        if published is None:  # pragma: no cover - guarded above
            raise CourseFactoryConflict("not_published", "This course has no published revision.")
        number = max(item.number for item in current.revisions) + 1
        draft = published.model_copy(
            update={
                "number": number,
                "state": "outline_needs_review",
                "approved_at": 0.0,
                "published_at": 0.0,
                "superseded_by": 0,
                "created_at": time.time(),
                "status_reason": "",
                "lessons": [
                    lesson.model_copy(
                        update={
                            "state": "needs_review",
                            "approved_at": 0.0,
                            "superseded_at": 0.0,
                            "superseded_reason": "",
                        }
                    )
                    for lesson in _active_lessons(published)
                ],
            }
        )
        return (
            current.model_copy(
                update={
                    "current_revision": number,
                    "revisions": [*current.revisions, draft],
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def discard_superseded_lessons(store: CourseStore | None = None, course_id: str = "") -> Course:
    """Owner action: delete drafts kept for reference after an outline change.

    Nothing removes them implicitly. The UI has to ask first, and the revision
    has to still be editable, because a published or approved revision is
    evidence of what a learner was given.
    """

    store = _base_store(store)
    course = store.load(course_id)
    revision = _require_editable(course)
    if not any(lesson.state == "superseded" for lesson in revision.lessons):
        return course

    def apply(current: Course) -> tuple[Course, None]:
        draft = current.current()
        draft = draft.model_copy(
            update={
                "lessons": [
                    lesson for lesson in draft.lessons if lesson.state != "superseded"
                ]
            }
        )
        return (
            current.model_copy(update={"revisions": _replace_revision(current, draft)}),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course

def delete_course(store: CourseStore | None = None, course_id: str = "") -> None:
    store = _base_store(store)
    store.delete(course_id)


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def list_courses(store: CourseStore | None = None) -> dict[str, Any]:
    store = _base_store(store)
    courses = store.list_courses()
    return {
        "courses": [public_course(course, jobs=store.list_jobs(course.id, limit=1)) for course in courses],
        "count": len(courses),
    }


def get_course(store: CourseStore | None = None, course_id: str = "") -> dict[str, Any]:
    store = _base_store(store)
    course = store.load(course_id)
    return public_course(course, jobs=store.list_jobs(course.id), store=store)


def public_course(
    course: Course,
    *,
    jobs: list[CourseGenerationJob] | None = None,
    store: CourseStore | None = None,
) -> dict[str, Any]:
    """The owner's view. Includes drafts, warnings and job history."""

    revision = course.current()
    published = course.published()
    payload = course.model_dump(mode="json")
    payload["revision"] = revision.model_dump(mode="json")
    payload["has_unpublished_changes"] = bool(published) and revision.number != course.published_revision
    payload["published"] = published.model_dump(mode="json") if published else None
    payload["jobs"] = [job.model_dump(mode="json") for job in (jobs or [])]
    payload["allowed_actions"] = allowed_actions(course)
    payload["superseded_lessons"] = sum(
        1 for lesson in revision.lessons if lesson.state == "superseded"
    )
    pin = course.sources[0] if course.sources else None
    payload["documents"] = [doc.summary(manifest) for manifest in course.documents]
    payload["structure_state"] = course.structure_state
    payload["structure_revision"] = course.structure_revision
    payload["structure"] = struct.payload(
        course.sections, pin.page_count if pin is not None else 0
    )
    payload["coverage"] = coverage(course, store=store)
    payload["evidence_packs"] = [item.model_dump(mode="json") for item in revision.evidence_packs]
    payload["pending_evidence_problems"] = [
        {"id": item.id, "page": item.page, "problem": item.problem}
        for item in revision.evidence
        if not item.verified
    ]
    return payload


def allowed_actions(course: Course) -> list[str]:
    """What the UI may offer. Computed on the server so a draft cannot look
    publishable in one browser and not in another."""

    revision = course.current()
    actions: list[str] = []
    complete = bool(course.documents) and all(
        manifest.complete for manifest in course.documents
    )
    if course.sources and not complete:
        actions.append("extract_pages")
    if complete and not course.sections:
        actions.append("detect_structure")
    if course.sections and course.structure_state != "approved":
        actions.append("edit_structure")
        actions.append("approve_structure")
    if complete and course.sections and course.structure_state != "approved":
        actions.append("review_structure")
    if revision.state in ("draft", "outline_needs_review") and len(course.sources) < MAX_SOURCES:
        actions.append("add_source")
    if revision.state in ("draft", "outline_needs_review") and len(course.sources) > 1:
        actions.append("remove_source")
    if revision.state in ("draft",) and course.sources:
        actions.append("generate_outline")
    if revision.state in ("draft", "outline_needs_review", "outline_approved"):
        actions.append("edit_outline")
    if revision.state == "outline_needs_review" and not _outline_problems(
        revision.outline, revision.evidence
    ):
        actions.append("approve_outline")
    if revision.state == "outline_approved":
        actions.append("generate_lessons")
    if revision.state in ("lessons_needs_review", "outline_approved"):
        actions.append("edit_lessons")
        if any(lesson.state == "needs_review" for lesson in _active_lessons(revision)):
            actions.append("approve_lesson")
            actions.append("reject_lesson")
    if any(lesson.state == "superseded" for lesson in revision.lessons) and revision.state in (
        "draft",
        "outline_needs_review",
        "outline_approved",
        "lessons_needs_review",
    ):
        actions.append("discard_superseded_lessons")
    if revision.state == "approved" and course.published_revision != revision.number:
        actions.append("publish")
    if course.published_revision and revision.state == "published":
        actions.append("revise")
    if revision.state == "stale":
        actions.append("start_over")
    return actions


def learner_view(course: Course) -> dict[str, Any]:
    """Only the published revision, and only what a learner needs to read.

    Drafts, warnings, job history and unverified citations never appear here:
    an unapproved lesson must not be reachable by any URL this returns.
    """

    published = course.published()
    if published is None:
        raise CourseFactoryNotFound("not_published", "This course is not published.")
    evidence = {item.id: item for item in published.evidence if item.verified}
    modules = []
    for module in published.outline.modules:
        lesson = published.lesson_for_module(module.id)
        if lesson is None or lesson.state != "approved":
            continue
        citations = sorted(
            {
                item
                for block in lesson.blocks
                for item in block.evidence_ids
                if item in evidence
            }
        )
        modules.append(
            {
                "id": module.id,
                "title": module.title,
                "order": module.order,
                "purpose": module.purpose,
                "objectives": [objective.text for objective in module.objectives],
                "lesson": {
                    "id": lesson.id,
                    "title": lesson.title,
                    "summary": lesson.summary,
                    "blocks": [
                        {
                            "id": block.id,
                            "heading": block.heading,
                            "body": block.body,
                            "citations": [evidence[item].id for item in block.evidence_ids if item in evidence],
                        }
                        for block in lesson.blocks
                    ],
                    "key_concepts": lesson.key_concepts,
                    "review_prompts": lesson.review_prompts,
                },
                "citations": [
                    {
                        "id": evidence[item].id,
                        "document": evidence[item].document_key,
                        "source": next(
                            (
                                pin.title
                                for pin in course.sources
                                if pin.kb_ref == evidence[item].kb_ref
                                and pin.document_key == evidence[item].document_key
                            ),
                            "",
                        ),
                        "page": evidence[item].page,
                        "quote": evidence[item].quote,
                    }
                    for item in citations
                ],
            }
        )
    return {
        "id": course.id,
        "title": published.outline.title or course.title,
        "description": published.outline.description,
        "level": published.outline.level,
        "language": published.language,
        "published_at": published.published_at,
        "modules": modules,
    }


def add_source(
    store: CourseStore | None = None,
    course_id: str = "",
    *,
    kb_ref: str,
    document_key: str,
) -> Course:
    """Add one more authorized PDF to a course. IDs stay per document."""

    store = _base_store(store)
    course = store.load(course_id)
    _require_editable(course)
    if len(course.sources) >= MAX_SOURCES:
        raise CourseFactoryError(
            "too_many_sources", f"A course can combine at most {MAX_SOURCES} documents."
        )
    if not kb_ref.strip() or not document_key.strip():
        raise CourseFactoryError("source_required", "Choose a document to add.", "source")
    try:
        pin = src.pin_source(kb_ref.strip(), document_key.strip())
    except src.SourceError as exc:
        raise CourseFactoryNotFound(exc.code, str(exc)) from exc
    if any(
        item.kb_ref == pin.kb_ref and item.document_key == pin.document_key
        for item in course.sources
    ):
        return course

    def apply(current: Course) -> tuple[Course, None]:
        return current.model_copy(update={"sources": [*current.sources, pin]}), None

    course, _ = store.mutate(course.id, apply)
    return course


def remove_source(
    store: CourseStore | None = None,
    course_id: str = "",
    *,
    document_key: str,
) -> Course:
    """Detach one document from a *draft* course. The PDF is never deleted.

    Removing a source is a course-level act, not a library act: the knowledge
    base document, its page text and its stored chunks stay exactly where they
    are, because another course may be reading the same file and because the
    learner authorised that document, not this course.

    What cannot be kept is content generated from a document the course no
    longer holds. An outline whose objectives cite a removed book cannot be
    approved - its citations would resolve to nothing - so the draft's outline
    is cleared and its lesson drafts are preserved as superseded. Nothing is
    deleted: the revision keeps its evidence, its evidence packs and every
    lesson body, and the published revision is untouched.
    """

    store = _base_store(store)
    course = store.load(course_id)
    revision = course.current()
    pin = next(
        (item for item in course.sources if item.document_key == document_key),
        None,
    )
    if pin is None:
        raise CourseFactoryNotFound(
            "source_not_found", "That document is not part of this course."
        )
    if revision.state in ("approved", "published") or (
        course.published_revision and revision.number == course.published_revision
    ):
        raise CourseFactoryConflict(
            "revision_locked",
            "An approved or published revision keeps every source it was built from.",
        )
    if len(course.sources) <= 1:
        raise CourseFactoryError(
            "last_source", "A course needs at least one source document."
        )

    def apply(current: Course) -> tuple[Course, None]:
        draft = current.current()
        remaining = [
            item
            for item in current.sources
            if not (item.kb_ref == pin.kb_ref and item.document_key == pin.document_key)
        ]
        sections = [
            section
            for section in current.sections
            if not (
                section.kb_ref == pin.kb_ref and section.document_key == pin.document_key
            )
        ]
        documents = [
            manifest
            for manifest in current.documents
            if not (
                manifest.kb_ref == pin.kb_ref
                and manifest.document_key == pin.document_key
            )
        ]
        now = time.time()
        cleared = not draft.outline.modules
        next_draft = draft.model_copy(
            update={
                "state": "draft" if cleared else draft.state,
                "outline": (
                    draft.outline
                    if cleared
                    else draft.outline.model_copy(update={"modules": [], "prerequisites": []})
                ),
                "lessons": [
                    lesson
                    if lesson.state == "superseded"
                    else lesson.model_copy(
                        update={
                            "state": "superseded",
                            "superseded_at": now,
                            "superseded_reason": "source_removed",
                        }
                    )
                    for lesson in draft.lessons
                ],
                "status_reason": "source_removed",
                "structure_revision": 0,
            }
        )
        return (
            current.model_copy(
                update={
                    "sources": remaining,
                    "sections": sections,
                    "documents": documents,
                    "structure_revision": current.structure_revision + 1,
                    "revisions": _replace_revision(current, next_draft),
                }
            ),
            None,
        )

    course, _ = store.mutate(course.id, apply)
    return course


def persist_chunks(store: CourseStore | None = None, course_id: str = "") -> Course:
    """Read the whole source once and store its chunk set. Idempotent."""

    store = _base_store(store)
    course = store.load(course_id)
    course = _ensure_extracted(store, course)
    if not course.sections:
        course = detect_structure(store, course.id)
    for pin in course.sources:
        _persist_source_chunks(store, course, pin)
    return course


def lesson_evidence(
    store: CourseStore | None = None, course: Course | None = None, *, lesson_id: str
) -> dict[str, Any]:
    """Resolve one lesson's citations to their document, page and chunks.

    Owner-scoped by construction: the store is the caller's workspace, and a
    citation naming a document this course does not hold resolves to nothing.
    """

    if course is None:
        raise CourseFactoryNotFound("course_not_found", "That course was not found.")
    revision = course.current()
    lesson = next((item for item in revision.lessons if item.id == lesson_id), None)
    if lesson is None:
        raise CourseFactoryNotFound("lesson_not_found", "That lesson was not found.")
    store = _base_store(store)
    cache: dict[tuple[str, str, str], list[SourceChunk]] = {}
    citations: list[dict[str, Any]] = []
    for block in lesson.blocks:
        for evidence_id in block.evidence_ids:
            item = next((entry for entry in revision.evidence if entry.id == evidence_id), None)
            if item is None:
                continue
            pin = course.source_for(item.kb_ref, item.document_key)
            chunk_ids: list[str] = []
            section_id = ""
            if pin is not None:
                key = (pin.kb_ref, pin.document_key, pin.source_digest)
                if key not in cache:
                    cache[key] = store.chunks_for_source(
                        kb_ref=key[0],
                        document_key=key[1],
                        source_digest=key[2],
                        chunker_version=chunker.CHUNKER_VERSION,
                    )
                containing = [chunk for chunk in cache[key] if item.page in chunk.pages]
                chunk_ids = [chunk.id for chunk in containing]
                section_id = containing[0].section_id if containing else ""
            citations.append(
                {
                    "block_id": block.id,
                    "evidence_id": item.id,
                    "document": item.document_key,
                    "source_title": pin.title if pin is not None else "",
                    "page": item.page,
                    "quote": item.quote,
                    "verified": item.verified,
                    "problem": item.problem,
                    "section_id": section_id,
                    "chunk_ids": chunk_ids,
                }
            )
    return {
        "lesson_id": lesson.id,
        "module_id": lesson.module_id,
        "title": lesson.title,
        "state": lesson.state,
        "citations": citations,
        "pack": next(
            (
                pack.model_dump(mode="json")
                for pack in revision.evidence_packs
                if pack.module_id == lesson.module_id
            ),
            None,
        ),
        "sources": [
            {
                "kb_ref": pin.kb_ref,
                "document_key": pin.document_key,
                "title": pin.title,
                "digest": pin.source_digest,
            }
            for pin in course.sources
        ],
    }


__all__ = [
    "CourseFactoryConflict",
    "CourseFactoryError",
    "CourseFactoryNotFound",
    "CourseFactoryUnavailable",
    "CourseGenerationFailed",
    "add_source",
    "allowed_actions",
    "approve_lesson",
    "approve_structure",
    "coverage",
    "detect_structure",
    "ensure_chunks",
    "extract_pages",
    "approve_outline",
    "create_course",
    "delete_course",
    "discard_superseded_lessons",
    "generate_lessons",
    "generate_outline",
    "get_course",
    "learner_view",
    "lesson_evidence",
    "list_courses",
    "public_course",
    "persist_chunks",
    "publish",
    "reject_lesson",
    "revise",
    "update_lesson",
    "update_outline",
    "update_structure",
]
