"""Tutor API — provider-independent Visual Tutor foundation (server-authoritative context).

The trust boundary lives here. A client may say *which* course, revision and
objective it is looking at; it may not say what the learner knows, which chunks
are evidence, or what a citation claims. Every one of those is resolved on the
server from the caller's own workspace:

* the course is loaded from the authenticated learner's own ``CourseStore``, so
  another account's course is structurally absent rather than denied by a check;
* the objective is validated against the course's own revision outline;
* eligible evidence is produced by the existing retrieval path over the course's
  pinned sources, and a client-supplied reference is only kept when retrieval
  agrees it is evidence for *this* objective;
* citation metadata is resolved from the persisted chunk, so a node cannot show
  a document, page or section the source does not have.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from deeptutor.api.routers.auth import require_auth
from deeptutor.learning.chat_practice import (
    ChatPracticeConflict,
    ChatPracticeNotFound,
    build_course_practice_event,
    course_path_id,
    match_knowledge_points,
    objective_for,
    resolve_card as resolve_chat_practice_card,
    resolve_practice_item,
    select_concept,
)
from deeptutor.learning.course_factory.models import SourcePin
from deeptutor.learning.course_factory.retrieval import resolve_chunk, retrieve
from deeptutor.learning.course_factory.store import CourseNotFound, CourseStore
from deeptutor.learning.policy import find_knowledge_point
from deeptutor.learning.practice import (
    SESSION_PREFIX,
    PracticeConflict,
    PracticeExpired,
    PracticeNoQuestion,
    PracticeNotFound,
    PracticeSourceChanged,
    PracticeUnavailable,
    start as practice_start,
)
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.learning.tutor import (
    _extract_cell_value,
    _extract_candidate_values,
    build_comparison_matrix,
    build_concept_map,
    build_hierarchy,
    build_process_flow,
    build_process_flow_from_steps,
    build_table,
    build_tutor_context,
    MAX_ENTITIES,
    MAX_CELL_REFS,
    provider_status,
    VisualSpec,
)
from deeptutor.multi_user.context import user_from_token_payload
from deeptutor.multi_user.paths import user_context
from deeptutor.services.session import get_session_store

router = APIRouter()

#: A citation reference must be a short, opaque identifier: a chunk id or a
#: document-qualified reference.  It never carries source text, page numbers,
#: or fabricated metadata — those are server-authoritative.
_CITATION_REF = re.compile(r"^[A-Za-z0-9_\-:\.]{1,120}$")

#: Chunks one concept may carry into a visual before the list stops growing.
MAX_CONCEPT_REFS = 3


def _learner(payload):
    try:
        return user_from_token_payload(payload)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


class ContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str
    revision_id: str
    lesson_id: Optional[str] = None
    objective_id: Optional[str] = None
    concept_id: Optional[str] = None
    interaction_mode: str = "explain"
    question: Optional[str] = None


@router.get("/provider-status")
async def get_provider_status(current=Depends(require_auth)) -> Dict[str, Any]:
    return provider_status()


# ---- Course / revision / objective resolution -----------------------------


def _revision_for_request(course, requested_revision: Any):
    """The revision the caller asked for, if this course may be read at it.

    A learner reads the published revision; an owner reads the current one.
    Both are legitimate targets, and nothing else is: a superseded or invented
    revision number is refused instead of being silently swapped for "whatever
    is current", so a request can never be answered about a different revision
    than the one it named.
    """
    try:
        wanted = int(requested_revision)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="Invalid revision_id.") from None

    readable = {course.current_revision}
    if course.published_revision:
        readable.add(course.published_revision)
    if wanted not in readable:
        raise HTTPException(
            status_code=422,
            detail="Requested revision is not a readable revision of this course.",
        ) from None
    try:
        return course.revision(wanted)
    except KeyError:  # pragma: no cover - defensive
        raise HTTPException(status_code=422, detail="Invalid revision_id.") from None


def _find_objective(revision, objective_id: str):
    """The module and objective carrying this id, or ``(None, None)``."""
    for module in revision.outline.modules:
        for obj in module.objectives:
            if obj.id == objective_id:
                return module, obj
    return None, None


def _objective_revision(course, objective_id: str):
    """The revision that actually defines this objective.

    The current revision is searched first, then the published one: an owner who
    opened a new draft revision keeps reading a published objective, and the
    visual must be grounded in the revision that states it rather than in a
    lookalike id from somewhere else.
    """
    seen: set[int] = set()
    for revision in (course.current(), course.published()):
        if revision is None or revision.number in seen:
            continue
        seen.add(revision.number)
        module, objective = _find_objective(revision, objective_id)
        if objective is not None:
            return revision, module, objective
    return None, None, None


def _require_objective(revision, objective_id: Optional[str]):
    """Validate an objective id against one revision outline."""
    if not objective_id:
        return None, None
    module, objective = _find_objective(revision, objective_id)
    if objective is None:
        raise HTTPException(
            status_code=422,
            detail="Objective does not belong to this course.",
        ) from None
    return module, objective


def _sections_for_objective(course, module) -> list:
    """The book sections this objective was built from.

    The module's own section ids are authoritative when present; a course
    without section structure falls back to its whole (pinned) section list, so
    retrieval is still scoped to this course's own sources.
    """
    if module is not None and module.section_ids:
        wanted = set(module.section_ids)
        picked = [
            section
            for section in course.sections
            if section.id in wanted and section.review != "excluded"
        ]
        if picked:
            return picked
    return [section for section in course.sections if section.review != "excluded"]


def _retrievable_chunk_ids(store: CourseStore, course, sections: list, query: str) -> List[str]:
    """Chunk ids retrieval returns for this query, in the pack's own order.

    This is the existing retrieval architecture — per-section BM25 over the
    course's pinned sources — not a second ranking. A pack with no hits is an
    honest empty answer, never padded with an unrelated passage.
    """
    try:
        pack = retrieve(store, pins=course.sources, sections=sections, query=query)
    except Exception:
        return []
    ordered: List[str] = []
    seen: set[str] = set()
    for hit in pack.hits:
        if hit.chunk_id in seen:
            continue
        seen.add(hit.chunk_id)
        ordered.append(hit.chunk_id)
    return ordered


def _authoritative_concept_ids(module, objective) -> List[str]:
    """The concept ids this objective authoritatively owns.

    An objective that declares its own ``concept_ids`` owns exactly those.  An
    objective that declares none is attributed its module's concept set **only
    when that module states a single objective**: there is then one objective in
    the scope the concepts were authored for, so the association is the course's
    own.  With several objectives in one module nothing in the model says which
    concept belongs to which objective, and handing every objective the whole
    module would invent associations the course never made — so the answer is
    the honest empty set instead of a shared superset.
    """
    declared = [cid for cid in (getattr(objective, "concept_ids", []) or []) if cid]
    if declared:
        return declared
    if module is None:
        return []
    if len(getattr(module, "objectives", []) or []) > 1:
        return []
    return [concept.id for concept in module.concepts]


def _objective_evidence(store: CourseStore, course, module, objective):
    """Concepts and evidence for one objective, resolved server-side.

    Each concept is looked up in the module outline and retrieved for on its own
    terms, so a node's citation names a passage that actually shares terms with
    *that* concept. A concept with no matching passage keeps an empty evidence
    list: the UI must not attach a neighbour's citation to it.
    """
    sections = _sections_for_objective(course, module)
    named = {concept.id: concept.name for concept in (module.concepts if module else [])}
    concepts: List[Dict[str, Any]] = []
    union: List[str] = []
    seen: set[str] = set()

    concept_ids = _authoritative_concept_ids(module, objective)

    for concept_id in concept_ids:
        name = named.get(concept_id)
        if not name:
            continue
        refs = _retrievable_chunk_ids(
            store, course, sections, f"{name} {getattr(objective, 'text', '')}"
        )[:MAX_CONCEPT_REFS]
        concepts.append({"id": concept_id, "name": name, "evidence_refs": list(refs)})
        for ref in refs:
            if ref not in seen:
                seen.add(ref)
                union.append(ref)

    for ref in _retrievable_chunk_ids(store, course, sections, getattr(objective, "text", "")):
        if ref not in seen:
            seen.add(ref)
            union.append(ref)
    return concepts, union


# ---- Citation integrity ---------------------------------------------------


def _validate_evidence_refs(refs: List[str]) -> List[str]:
    """Reject citation references that cannot resolve to real evidence.

    Each ref must be a short opaque identifier.  Any ref that fails this check
    is dropped rather than attached to a visual node, so the UI never displays
    a citation the server cannot vouch for.
    """
    safe: List[str] = []
    for ref in refs or []:
        if not isinstance(ref, str):
            continue
        if _CITATION_REF.match(ref):
            safe.append(ref)
    return safe


def _admissible_refs(refs: Any, *, allowed: set[str] | None) -> List[str]:
    """Syntactically valid refs, and — when an objective is in scope — eligible ones.

    ``allowed is not None`` means the request named an objective, so retrieval
    produced the authoritative evidence set for it. A reference outside that set
    is dropped even when the chunk exists elsewhere in the course: being real
    evidence is not the same claim as being evidence *for this objective*.
    """
    safe = _validate_evidence_refs(refs if isinstance(refs, list) else [])
    if allowed is None:
        return safe
    return [ref for ref in safe if ref in allowed]


def _resolve_evidence(
    store: CourseStore,
    pins: List[SourcePin],
    refs: List[str],
    section_titles: Optional[Dict[str, str]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Resolve chunk refs against persisted chunks for these pins.

    Returns a dict mapping chunk_id -> citation metadata (document title, page,
    section, digest). Only refs that resolve to real chunks belonging to one of
    these pins are included — a ref from another course or a forged id is
    simply absent, never fabricated. The chunk's text is never part of the
    result: a citation names where a claim came from, it does not quote it.
    """
    titles = section_titles or {}
    citations: Dict[str, Dict[str, Any]] = {}
    for ref in refs:
        if not isinstance(ref, str):
            continue
        hit = resolve_chunk(store, pins=pins, chunk_id=ref)
        if hit is None:
            continue
        pages = hit.page_slices()
        citations[ref] = {
            "chunk_id": hit.chunk_id,
            "document_title": hit.source_title or "",
            "document_key": hit.document_key,
            "source_digest": hit.source_digest,
            "section_title": titles.get(hit.section_id, "") or hit.section_title or "",
            "page": pages[0].page if pages else None,
        }
    return citations


def _collect_node_refs(spec: VisualSpec) -> List[str]:
    """Collect all unique evidence refs carried by nodes in the spec.

    Concepts and steps can each carry their own refs; the top-level list is
    only a default.  Resolution must see every ref that reached a node, and for
    comparison matrices every ref carried by a cell or a conflict value.
    """
    seen: set[str] = set()
    refs: List[str] = []
    for node in spec.nodes:
        for ref in node.evidence_refs:
            if ref not in seen:
                seen.add(ref)
                refs.append(ref)
    if spec.visual_type == "comparison_matrix":
        for cell in spec.cells:
            for ref in cell.get("evidence_refs") or []:
                if ref not in seen:
                    seen.add(ref)
                    refs.append(ref)
            for entry in cell.get("values") or []:
                for ref in entry.get("evidence_refs") or []:
                    if ref not in seen:
                        seen.add(ref)
                        refs.append(ref)
    return refs


def _attach_citations(spec: VisualSpec, citations: Dict[str, Dict[str, Any]]) -> None:
    """Attach the first resolvable citation to each node that carries refs."""
    for node in spec.nodes:
        for ref in node.evidence_refs:
            citation = citations.get(ref)
            if citation is not None:
                node.citation = citation
                break


def _attach_cell_citations(spec: VisualSpec, citations: Dict[str, Dict[str, Any]]) -> None:
    """Attach the first resolvable citation to each comparison cell that carries refs.

    A supported cell's citation names exactly the passage that grounds *that*
    cell's value.  A conflict cell attaches a citation to each conflicting
    value separately, so both source identities stay independently resolvable.
    A cell's citation is never borrowed by a neighbour's cell.
    """
    for cell in spec.cells:
        if cell.get("status") == "conflict":
            for entry in cell.get("values") or []:
                for ref in entry.get("evidence_refs") or []:
                    citation = citations.get(ref)
                    if citation is not None:
                        entry["citation"] = citation
                        break
            continue
        for ref in cell.get("evidence_refs") or []:
            citation = citations.get(ref)
            if citation is not None:
                cell["citation"] = citation
                break


def _comparison_evidence(
    store: CourseStore,
    course,
    revision,
    module,
    objective,
    client_entity_ids: List[str],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Server-authoritative entities, dimensions and cells for one comparison.

    * Entities are the module's concepts (or the client-named subset, verified
      against the course outline). Client labels and facts are never trusted.
    * Dimensions are the objective's lesson block headings, in source-declared
      order.  A dimension is kept only when at least one entity has a supported
      or conflicting value for it: lesson headings are never padded into
      comparison dimensions merely to reach a count.
    * Each cell is produced by retrieving a passage for the dimension and
      keeping only statements that name the entity *and* share a content token
      with the dimension heading/explanation.  A sentence that merely mentions
      the entity is never substituted for a comparison value.  Pairs with no
      supporting passage stay missing (absent from ``cells``).
    * When two retrieved passages support different values for the same entity
      x dimension, the cell is reported as an explicit conflict with both
      evidence identities preserved; the first hit is never silently preferred.
    """
    sections = _sections_for_objective(course, module)
    named = {concept.id: concept.name for concept in (module.concepts if module else [])}
    if client_entity_ids:
        wanted = set(client_entity_ids)
        concept_ids = [
            c.id for c in (module.concepts if module else []) if c.id in wanted
        ]
    else:
        concept_ids = [c.id for c in (module.concepts if module else [])]

    entities: List[Dict[str, Any]] = []
    for cid in concept_ids[:MAX_ENTITIES]:
        name = named.get(cid)
        if not name:
            continue
        refs = _retrievable_chunk_ids(
            store, course, sections, f"{name} {getattr(objective, 'text', '')}"
        )[:MAX_CELL_REFS]
        entities.append({"id": cid, "label": name, "evidence_refs": refs})

    dimensions: List[Dict[str, Any]] = []
    lesson = revision.lesson_for_module(module.id) if module is not None else None
    if lesson is not None:
        for block in lesson.blocks:
            label = block.heading or (block.body.split(".", 1)[0] if block.body else "")
            if label:
                dimensions.append(
                    {"id": block.id, "label": label, "explanation": block.body or ""}
                )

    cells: List[Dict[str, Any]] = []
    for entity in entities:
        for dimension in dimensions:
            # Retrieve passages relevant to the dimension, then keep only those
            # that speak to this entity.  Querying with the entity name would
            # always return that entity's own chunks, so no cell could ever be
            # honestly missing; dimension-first retrieval preserves the
            # limitation.
            pack = retrieve(store, pins=course.sources, sections=sections, query=dimension["label"])
            candidate_values: List[str] = []
            candidate_refs: List[str] = []
            for hit in pack.hits[:6]:  # bounded, deterministic
                if entity["label"].lower() not in hit.text.lower():
                    continue
                for value in _extract_candidate_values(
                    hit.text,
                    entity["label"],
                    dimension["label"],
                    dimension.get("explanation") or "",
                ):
                    if value not in candidate_values:
                        candidate_values.append(value)
                        candidate_refs.append(hit.chunk_id)
            if not candidate_values:
                continue  # missing cell: no passage supports this entity x dimension
            if len(candidate_values) == 1:
                cells.append(
                    {
                        "entity_id": entity["id"],
                        "dimension_id": dimension["id"],
                        "value": candidate_values[0],
                        "evidence_refs": [candidate_refs[0]],
                        "status": "supported",
                    }
                )
            else:
                # Conflict: distinct supported values, both identities preserved.
                cells.append(
                    {
                        "entity_id": entity["id"],
                        "dimension_id": dimension["id"],
                        "status": "conflict",
                        "values": [
                            {"value": value, "evidence_refs": [ref]}
                            for value, ref in zip(candidate_values, candidate_refs)
                        ],
                    }
                )

    # Dimension eligibility: keep only dimensions with at least one populated
    # (supported or conflicting) cell.  A heading with no supporting evidence
    # for any entity is not a comparison dimension.
    kept_dimension_ids = {c["dimension_id"] for c in cells}
    dimensions = [d for d in dimensions if d["id"] in kept_dimension_ids]

    return entities, dimensions, cells


@router.post("/context")
async def post_context(body: ContextRequest, current=Depends(require_auth)) -> Dict[str, Any]:
    identity = _learner(current)
    with user_context(identity):
        # Resolve the course from the caller's own user-scoped store.  Another
        # user's course is simply absent here — ownership is structural, not
        # a client-supplied claim.
        store = CourseStore()
        try:
            course = store.load(body.course_id)
        except CourseNotFound:
            raise HTTPException(status_code=404, detail="Course not found.") from None

        # Validate the requested revision against what this course may be read at.
        revision = _revision_for_request(course, body.revision_id)

        # Validate that the requested objective belongs to this exact revision.
        module, objective = _require_objective(revision, body.objective_id)

        # Concepts and evidence come from the course itself, through the same
        # retrieval the visual will use. Nothing here is client-supplied.
        concepts: List[Dict[str, Any]] = []
        evidence_refs: List[str] = []
        if objective is not None:
            concepts, evidence_refs = _objective_evidence(store, course, module, objective)

        # Server-authoritative source references: only the course's own pinned
        # sources, never client-supplied excerpts or claims.
        source_refs = [
            {
                "kb_ref": pin.kb_ref,
                "document_key": pin.document_key,
                "source_digest": pin.source_digest,
                "title": pin.title,
            }
            for pin in course.sources
        ]

        ctx = build_tutor_context(
            learner_id=identity.id,
            course_id=course.id,
            revision_id=str(revision.number),
            lesson_id=body.lesson_id,
            objective_ids=[objective.id] if objective is not None else [],
            concept_ids=(
                list(objective.concept_ids)
                if objective is not None
                else ([body.concept_id] if body.concept_id else [])
            ),
            mastery_states={},
            knowledge_gaps=[],
            recommended_next=None,
            source_refs=source_refs,
            evidence_excerpts=[],
            objective_text=objective.text if objective is not None else "",
            concepts=concepts,
            evidence_refs=evidence_refs,
        )
    return {"context": ctx.to_dict(), "learner": {"id": identity.id}}


class VisualRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str
    visual_type: str
    title: str = Field(..., max_length=120)
    revision_id: Optional[str] = None
    objective_id: Optional[str] = None
    concepts: List[Dict[str, Any]] = Field(default_factory=list)
    relations: List[Dict[str, Any]] = Field(default_factory=list)
    steps: List[str] = Field(default_factory=list)
    root: str = ""
    children: Dict[str, List[str]] = Field(default_factory=dict)
    columns: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    entities: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)


@router.post("/visual")
async def post_visual(body: VisualRequest, current=Depends(require_auth)) -> Dict[str, Any]:
    identity = _learner(current)

    # Course context is mandatory: a visual without an authorized course cannot
    # produce source-grounded citations.  There is no silent syntax-only fallback.
    if not body.course_id:
        raise HTTPException(status_code=422, detail="course_id is required.")

    # Resolve the course from the caller's own user-scoped store.  Another
    # user's course is simply absent here — ownership is structural.
    with user_context(identity):
        store = CourseStore()
        try:
            course = store.load(body.course_id)
        except CourseNotFound:
            raise HTTPException(status_code=404, detail="Course not found.") from None

        # Validate the requested objective against the revision that defines it.
        # An explicit revision is honoured strictly; without one, the current
        # revision is tried first and the published one second, so a learner
        # reading a published objective is not refused by a newer draft.
        module = objective = None
        if body.objective_id:
            if body.revision_id:
                revision = _revision_for_request(course, body.revision_id)
                module, objective = _require_objective(revision, body.objective_id)
            else:
                revision, module, objective = _objective_revision(course, body.objective_id)
                if objective is None:
                    raise HTTPException(
                        status_code=422, detail="Objective does not belong to this course."
                    ) from None
        elif body.revision_id:
            revision = _revision_for_request(course, body.revision_id)

        # Build the trusted evidence collection server-side for this request.
        # An objective request is *strict*: client refs outside the set retrieval
        # produced for this objective are dropped, so a real chunk from another
        # part of the book cannot be presented as support for this objective.
        allowed: Optional[set[str]] = None
        if objective is not None:
            _, eligible = _objective_evidence(store, course, module, objective)
            allowed = set(eligible)

        safe_refs = _admissible_refs(body.evidence_refs, allowed=allowed)

        # Concepts, relationships and process steps are built server-side from
        # the authorised course material.  Client-supplied labels, concepts,
        # relationships and steps are never authoritative for an objective
        # request: the backend constructs the visual from what the course
        # actually states, resolved through the same retrieval path used by
        # ``/context``.
        concepts: List[Dict[str, Any]] = []
        relations: List[Dict[str, Any]] = []
        step_specs: List[Dict[str, Any]] = []
        if objective is not None:
            concepts, _evidence_union = _objective_evidence(store, course, module, objective)

            # Edges only from accepted, source-grounded prerequisite
            # suggestions.  Model suggestions are explicitly not established
            # facts ("Never presented as an established fact"), so they never
            # become visual edges.  Edges referencing concepts that are not
            # nodes are dropped by the builder.
            for suggestion in (revision.outline.prerequisites if revision is not None else []):
                if suggestion.status != "accepted":
                    continue
                if suggestion.basis not in ("source_sequence", "owner_edited"):
                    continue
                relations.append(
                    {
                        "source": suggestion.prerequisite_concept_id,
                        "target": suggestion.dependent_concept_id,
                        "label": suggestion.rationale,
                        "relation": suggestion.basis,
                    }
                )

            # Process steps come from the objective's lesson, in the
            # source-declared block order.  An arbitrary list of unrelated
            # facts is not a process: without an ordered lesson there are no
            # steps, which is an honest empty result rather than a fabricated
            # flow.
            lesson = revision.lesson_for_module(module.id) if module is not None else None
            if lesson is not None and objective.id in lesson.objectives:
                for block in lesson.blocks:
                    label = block.heading or (block.body.split(".", 1)[0] if block.body else "")
                    step_specs.append(
                        {
                            "label": label,
                            "evidence_refs": list(block.evidence_ids or []),
                        }
                    )
        else:
            # No objective: fall back to the (sanitised) client payload.
            for concept in body.concepts:
                if not isinstance(concept, dict):
                    continue
                clean = dict(concept)
                clean["evidence_refs"] = _admissible_refs(
                    concept.get("evidence_refs"), allowed=allowed
                )
                concepts.append(clean)
            relations = [dict(r) for r in (body.relations or []) if isinstance(r, dict)]
            step_specs = [
                {"label": str(s), "evidence_refs": safe_refs} for s in (body.steps or [])
            ]

        section_titles = {section.id: section.title for section in course.sections}

    spec: VisualSpec | None = None
    vt = body.visual_type
    if vt == "concept_map":
        spec = build_concept_map(body.title, concepts, relations, safe_refs)
    elif vt == "process_flow":
        spec = build_process_flow_from_steps(body.title, step_specs)
    elif vt == "hierarchy":
        spec = build_hierarchy(body.title, body.root or "root", body.children)
    elif vt == "table":
        spec = build_table(body.title, body.columns, body.rows)
    elif vt == "comparison_matrix":
        if objective is None:
            raise HTTPException(status_code=422, detail="comparison_matrix requires an objective_id")
        client_entity_ids = [e.get("id") for e in (body.entities or []) if isinstance(e, dict) and e.get("id")]
        entities, dimensions, cells = _comparison_evidence(
            store, course, revision, module, objective, client_entity_ids
        )
        spec = build_comparison_matrix(body.title, entities, dimensions, cells)
    else:
        raise HTTPException(status_code=400, detail="unsupported visual_type")
    errors = spec.validate()
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    # Resolve every ref that reached a node or a comparison cell against the
    # course's own pinned sources and attach server-resolved citation metadata.
    all_refs = _collect_node_refs(spec)
    if spec.visual_type == "comparison_matrix":
        for cell in spec.cells:
            for ref in cell.get("evidence_refs") or []:
                if ref not in all_refs:
                    all_refs.append(ref)
    citations = _resolve_evidence(store, course.sources, all_refs, section_titles)

    if citations:
        _attach_citations(spec, citations)
        if spec.visual_type == "comparison_matrix":
            _attach_cell_citations(spec, citations)

    return {"visual": spec.to_dict(), "valid": True}


# ---------------------------------------------------------------------------
# Guided Practice: Visual Tutor → Adaptive Practice bridge
# ---------------------------------------------------------------------------


class PracticeStartRequest(BaseModel):
    """Request to start a guided practice session from a Visual Tutor element.

    The client names the course, revision, objective and the visual element
    (concept node, process step or comparison entity).  The server resolves
    the element to a knowledge point in the learner's own path and starts a
    practice session against it.  Nothing here is client-trusted: course
    ownership, revision validity, objective membership and element identity
    are all re-checked server-side.
    """

    model_config = ConfigDict(extra="forbid")

    course_id: str
    revision_id: str
    objective_id: str
    visual_element_id: str
    visual_element_type: Literal["concept", "step", "entity"]


def _objective_concept_ids(module, objective) -> set[str]:
    """The concept ids this objective actually declares.

    Resolution is the same one ``/visual`` builds a concept map from (see
    :func:`_authoritative_concept_ids`), so an element can never start practice
    for a concept the objective's own visual does not show. The ids are the
    course's own, never a client-supplied label, and an ambiguous module yields
    none.
    """
    return set(_authoritative_concept_ids(module, objective))


def _objective_step_labels(revision, module, objective) -> List[tuple[str, str]]:
    """``(block_id, label)`` for the process flow this objective renders.

    Built from the same lesson blocks ``/visual`` turns into steps, so a step id
    can only name a step the authoritative flow actually shows.
    """
    lesson = revision.lesson_for_module(module.id) if module is not None else None
    if lesson is None or objective.id not in lesson.objectives:
        return []
    labelled: List[tuple[str, str]] = []
    for block in lesson.blocks:
        label = block.heading or (block.body.split(".", 1)[0] if block.body else "")
        if label:
            labelled.append((block.id, label))
    return labelled


def _resolve_element_concept_name(
    course_store: CourseStore,
    course,
    revision,
    module,
    objective,
    element_id: str,
    element_type: str,
) -> tuple[str, str | None]:
    """The authoritative concept name (and stable concept id when available)
    behind a selected visual element.

    Returns ``(concept_name, concept_id_or_None)``. For concept/entity elements
    the concept id is the element id and a stable course-concept reference can
    be built. For process-flow steps there is no authoritative concept id, so
    the second value is ``None`` and resolution falls back to the controlled
    legacy name path.

    Every branch fails closed: an element outside the objective, an unknown id,
    a step label the flow does not display, a duplicated step label, or a
    comparison entity with no populated cell is refused rather than mapped to a
    nearby objective. Nothing here accepts client text as an identity.
    """
    named = {concept.id: concept.name for concept in (module.concepts if module else [])}
    # Build a section title -> concept id mapping so that visual element ids
    # that are section ids (rather than concept ids) can still be resolved.
    # Sections and concepts share titles but have different ids; the visual
    # renderer emits section ids as node ids, while the knowledge path uses
    # concept ids.  Matching by title bridges the two namespaces.
    section_title_to_concept_id: dict[str, str] = {}
    if module is not None:
        sections = getattr(module, "sections", None) or []
        for section in sections:
            section_title = getattr(section, "title", "")
            if section_title:
                for concept in (module.concepts if module else []):
                    if concept.name == section_title:
                        section_title_to_concept_id[section.id] = concept.id
                        break

    if element_type in ("concept", "entity"):
        if element_id not in _objective_concept_ids(module, objective):
            # Try resolving a section id to its concept id via matching titles.
            concept_id_from_section = section_title_to_concept_id.get(element_id)
            if concept_id_from_section is None:
                raise HTTPException(
                    status_code=404, detail="Visual element does not belong to this objective."
                )
            element_id = concept_id_from_section
        name = named.get(element_id)
        if not name:
            raise HTTPException(
                status_code=404, detail="Visual element does not belong to this objective."
            )
        if element_type == "entity":
            # A comparison cell exists only where the server-authoritative
            # matrix has a populated cell for this entity in this dimension
            # set; an entity the matrix does not place cannot start practice.
            _entities, _dimensions, cells = _comparison_evidence(
                course_store, course, revision, module, objective, [element_id]
            )
            if not any(cell.get("entity_id") == element_id for cell in cells):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This comparison has no supported cell, so practice cannot "
                        "be resolved for it."
                    ),
                )
        return name, element_id

    if element_type != "step":
        raise HTTPException(status_code=422, detail="Unsupported visual element type.")

    wanted = (element_id or "").strip()
    matches = [
        block_id
        for block_id, label in _objective_step_labels(revision, module, objective)
        if label.strip() == wanted
    ]
    if not wanted or not matches:
        raise HTTPException(
            status_code=404, detail="Visual element does not belong to this objective."
        )
    if len(matches) > 1:
        # Two blocks sharing one label cannot be told apart by label alone.
        raise HTTPException(
            status_code=409,
            detail="This step label is ambiguous in this objective; refusing to guess.",
        )
    return wanted, None


class ChatPracticeCardRequest(BaseModel):
    """A concept the learner is looking at in Chat. Nothing else is trusted."""

    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=120)
    concept_id: str = Field(min_length=1, max_length=120)


@router.post("/practice/chat-card")
async def chat_practice_card(
    body: ChatPracticeCardRequest, current=Depends(require_auth)
) -> Dict[str, Any]:
    """Resolve the Chat practice card for one published course concept.

    Read-only: it never starts an interaction, grades anything or writes
    learning state. The learner's explicit action goes through the existing
    ``/practice/start`` and ``/practice/sessions/.../answer`` routes, so the
    card and the Guided Practice panel share one session.
    """

    identity = _learner(current)
    with user_context(identity):
        try:
            return resolve_chat_practice_card(
                course_id=body.course_id, concept_id=body.concept_id
            )
        except ChatPracticeNotFound as exc:
            raise HTTPException(
                status_code=404, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        except ChatPracticeConflict as exc:
            raise HTTPException(
                status_code=409, detail={"code": exc.code, "message": str(exc)}
            ) from exc


class ChatPracticeCardAttachRequest(BaseModel):
    """Attach a server-originated course_practice card to a Chat session.

    The client names the session, course and concept.  Every identity that
    matters (course ownership, revision, concept, knowledge point, practice
    item, path) is resolved server-side; nothing here is client-trusted.
    """

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=120)
    course_id: str = Field(min_length=1, max_length=120)
    concept_id: str = Field(min_length=1, max_length=120)
    # Client nonce for retries.  Durable dedup is keyed on
    # (session_id, path_id, item_id), so a repeated attach returns the same
    # card instead of appending a duplicate.
    request_id: str | None = Field(default=None, max_length=120)


async def _existing_course_practice_card(
    store, session_id: str, path_id: str, item_id: str
) -> str | None:
    """Return the card_id of an already-attached course_practice card, if any.

    Dedup key is (session_id, path_id, item_id): the same course concept on
    the same session yields one card, no matter how many times the client
    retries or reloads.
    """
    messages = await store.get_messages(session_id)
    for message in messages:
        for event in (message.get("events") or []):
            if not isinstance(event, dict) or event.get("type") != "course_practice":
                continue
            metadata = event.get("metadata") or {}
            if not isinstance(metadata, dict):
                continue
            payload = metadata.get("course_practice") or {}
            if not isinstance(payload, dict):
                continue
            if payload.get("learning_path_id") == path_id and payload.get(
                "practice_item_id"
            ) == item_id:
                return str(payload.get("card_id") or "")
    return None


@router.post("/practice/chat-card/attach")
async def chat_practice_card_attach(
    body: ChatPracticeCardAttachRequest, current=Depends(require_auth)
) -> Dict[str, Any]:
    """Attach a server-originated course_practice card to a Chat session.

    Read-only with respect to learning state: it never starts an interaction,
    grades anything or touches mastery.  The learner's explicit Start/Submit
    actions go through the existing ``/practice/start`` and answer routes.
    Idempotent on (session_id, path_id, item_id): repeating the attach returns
    the existing card identity without appending a duplicate.
    """

    identity = _learner(current)
    with user_context(identity):
        store = get_session_store()

        # 1-2. The session must exist and belong to the caller.  Session
        # storage is user-scoped inside ``user_context``, so a row that exists
        # here is structurally the caller's own conversation.  A course-aware
        # entry that has no session yet (a brand-new course-aware chat) is
        # established here as a real server session.
        session = await store.get_session(body.session_id)
        if session is None or session.get("deleted_at") is not None:
            session = await store.create_session(session_id=body.session_id)

        # 3-4. Resolve the course from the caller's own store and require a
        #    currently published revision.
        course_store = CourseStore()
        try:
            course = course_store.load(body.course_id)
        except CourseNotFound:
            raise HTTPException(status_code=404, detail="Course not found.") from None

        revision = course.published()
        if revision is None:
            raise HTTPException(
                status_code=409,
                detail={"code": "not_published", "message": "This course is not published."},
            ) from None

        # 5-6. Resolve the concept by stable id against the published outline.
        try:
            module, concept = select_concept(revision, body.concept_id)
        except ChatPracticeNotFound as exc:
            raise HTTPException(
                status_code=404, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        except ChatPracticeConflict as exc:
            raise HTTPException(
                status_code=409, detail={"code": exc.code, "message": str(exc)}
            ) from exc

        # 9. Canonical learning path for this course.
        path_id = course_path_id(course.id)

        # 7-8. Resolve the learner's knowledge point and the valid current
        #    published PracticeItem for this course concept.
        progress = LearningStore().load(path_id)
        if progress is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_enrolled",
                    "message": "You are not enrolled in this course yet.",
                },
            ) from None

        matched = match_knowledge_points(progress, (course.id, module.id, concept.id))
        if not matched:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_learnable",
                    "message": (
                        "This concept has no learning objective on your path, "
                        "so it cannot be practised."
                    ),
                },
            ) from None
        if len(matched) > 1:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ambiguous_concept",
                    "message": (
                        "This concept matches more than one objective on your path."
                    ),
                },
            ) from None
        knowledge_point = matched[0]

        objective = objective_for(module, concept.id)
        if objective is None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "no_objective",
                    "message": (
                        "This course does not assess the concept through "
                        "exactly one objective, so practice is unavailable."
                    ),
                },
            ) from None

        practice_item = resolve_practice_item(
            progress, knowledge_point, course, revision, module, concept
        )
        if practice_item is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "no_practice_item",
                    "message": (
                        "This concept has no published practice item for the "
                        "current course revision."
                    ),
                },
            ) from None

        item_id = practice_item.item_id

        # Build the candidate event before the atomic dedup: when a card already
        # exists its identity wins and this event is discarded; when none exists
        # this event's card_id is the one persisted.
        card_id = f"cp_{uuid.uuid4().hex[:16]}"
        event = build_course_practice_event(
            card_id=card_id,
            course=course,
            revision=revision,
            module=module,
            concept=concept,
            objective_id=objective.id,
            knowledge_point=knowledge_point,
            practice_item=practice_item,
            path_id=path_id,
        )

        # Idempotency: lookup and append are a single ``BEGIN IMMEDIATE``
        # transaction, so concurrent attaches cannot both observe "absent" and
        # both append.  Returns the persisted card_id and whether it was created.
        card_id, created = await store.ensure_course_practice_card(
            body.session_id,
            path_id,
            item_id,
            event,
        )

        return {
            "card_id": card_id,
            "session_id": body.session_id,
            "created": created,
            "context": {
                "course_id": course.id,
                "course_title": course.title,
                "course_revision": revision.number,
                "module_id": module.id,
                "module_title": module.title,
                "concept_id": concept.id,
                "concept_name": concept.name,
                "objective_id": knowledge_point.id,
                "objective_name": objective.text if objective is not None else knowledge_point.name,
            },
            "available": objective is not None,
        }


@router.post("/practice/start")
async def start_tutor_practice(
    body: PracticeStartRequest, current=Depends(require_auth)
) -> Dict[str, Any]:
    """Start a guided practice session for a Visual Tutor element.

    Resolves the visual element to a knowledge point in the learner's own
    learning path, then starts a practice session through the existing
    ``practice.start()`` path.  The learner's course ownership, the revision
    and the objective are all re-checked server-side; nothing is client-trusted.

    Returns the practice session (or ``{"session": null, ...}`` when no
    eligible practice content exists for the element).
    """

    identity = _learner(current)
    with user_context(identity):
        # 1. Load the course from the caller's own user-scoped store.
        course_store = CourseStore()
        try:
            course = course_store.load(body.course_id)
        except CourseNotFound:
            raise HTTPException(status_code=404, detail="Course not found.") from None

        # 2. Validate the requested revision.
        revision = _revision_for_request(course, body.revision_id)

        # 3. Validate that the objective belongs to this exact course/revision.
        module, objective = _require_objective(revision, body.objective_id)

        # 4. Resolve the visual element against the server-authoritative visual
        #    data for this objective: an objective concept id, a step label the
        #    objective's flow actually displays, or a comparison entity that the
        #    authoritative matrix places. A forged or out-of-objective element
        #    is refused (404), an ambiguous one is refused (409).
        concept_name, concept_id = _resolve_element_concept_name(
            course_store,
            course,
            revision,
            module,
            objective,
            body.visual_element_id,
            body.visual_element_type,
        )

        # Stable course-concept reference for this element (when available).
        # Process-flow steps have no authoritative concept id, so this stays
        # None and resolution uses the controlled legacy name path.
        stable_ref = None
        if concept_id is not None:
            stable_ref = (course.id, module.id, concept_id)

        # 5. Find the learner's own knowledge point for that concept.
        #    Paths are per-learner (the store resolves inside ``user_context``),
        #    so another learner's paths are structurally absent.
        #    An exact-name match in more than one place is ambiguous and is
        #    refused rather than resolved by whichever path happened to sort first.
        #
        #    Element → objective mapping is by exact name because a course
        #    objective and a learning-path knowledge point are separate records;
        #    once matched, every identity below is the knowledge point's stable
        #    id, never a display label.
        learning_store = LearningStore()
        service = LearningService(learning_store)

        def _kp_ref(kp):
            cid = getattr(kp, "course_id", "") or ""
            mid = getattr(kp, "course_module_id", "") or ""
            cpid = getattr(kp, "course_concept_id", "") or ""
            ref = getattr(kp, "course_concept_ref", None)
            if ref is not None:
                cid = cid or getattr(ref, "course_id", "") or ""
                mid = mid or getattr(ref, "course_module_id", "") or ""
                cpid = cpid or getattr(ref, "course_concept_id", "") or ""
            if cid or mid or cpid:
                return (cid, mid, cpid)
            return None

        stable_candidates: list[tuple[str, str]] = []
        legacy_candidates: list[tuple[str, str]] = []
        for path_id in learning_store.list_all():
            candidate_progress = learning_store.load(path_id)
            if candidate_progress is None:
                continue
            for candidate_module in candidate_progress.modules:
                for kp in candidate_module.knowledge_points:
                    kp_ref = _kp_ref(kp)
                    if kp_ref is not None:
                        if stable_ref is not None and kp_ref == stable_ref:
                            stable_candidates.append((path_id, kp.id))
                    else:
                        if kp.name == concept_name:
                            legacy_candidates.append((path_id, kp.id))

        if stable_ref is not None and stable_candidates:
            candidates = stable_candidates
        else:
            candidates = legacy_candidates

        if not candidates:
            raise HTTPException(
                status_code=404,
                detail=(
                    "Practice not available for this concept yet. "
                    "No learning path includes this objective."
                ),
            )
        if len(candidates) > 1:
            raise HTTPException(
                status_code=409,
                detail=(
                    "This concept matches more than one objective in your "
                    "learning paths. Practice the objective directly instead."
                ),
            )
        resolved_path_id, resolved_kp_id = candidates[0]
        progress = learning_store.load(resolved_path_id)
        selected_kp = (
            find_knowledge_point(progress, resolved_kp_id)[0]
            if progress is not None
            else None
        )
        if progress is None or selected_kp is None:  # pragma: no cover - defensive
            raise HTTPException(status_code=404, detail="That objective was not found.")
        selected_objective = {"id": resolved_kp_id, "name": selected_kp.name}

        # 6. Inspect the path's active interaction before starting. This is a
        #    pre-flight refusal for the common case; the post-start identity
        #    check below is what makes the contract race-safe.
        #
        #    Only interactions registered by Adaptive Practice
        #    (``practice:`` sessions) take part: a tutor question waiting on the
        #    path is left to the existing generic refusal, which reports it as a
        #    blocked path rather than as a cross-objective practice conflict.
        resume_session_id = ""
        active = learning_store.get_active_interaction(resolved_path_id)
        if active is not None and active.session_id.startswith(SESSION_PREFIX):
            active_kp_id = str(active.question.knowledge_point_id or "").strip()
            active_kp = (
                find_knowledge_point(progress, active_kp_id)[0] if active_kp_id else None
            )
            if not active_kp_id or active_kp is None:
                # An interaction whose objective cannot be proven must never be
                # resumed or presented: fail closed and leave it untouched.
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "pending_ambiguous",
                        "message": (
                            "An unfinished practice question on this learning path "
                            "cannot be matched to an objective, so it was not resumed. "
                            "Finish it in Adaptive Practice before starting a new one."
                        ),
                        "selected_objective": selected_objective,
                    },
                )
            if active_kp_id != resolved_kp_id:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "pending_elsewhere",
                        "message": (
                            "You have an unfinished practice question for another "
                            "objective. Complete or resume that practice before "
                            "starting a new one."
                        ),
                        "active_objective": {
                            "id": active_kp.id,
                            "name": active_kp.name,
                        },
                        "selected_objective": selected_objective,
                    },
                )
            # Same objective: normal resume is safe and explicit.
            resume_session_id = active.interaction_id

        # 7. Start (or resume) through the existing practice authority. The
        #    generic behaviour is intentionally unchanged; this route owns the
        #    Tutor-specific conflict policy.
        try:
            result = practice_start(
                service, path_id=resolved_path_id, objective_id=resolved_kp_id
            )
        except PracticeNotFound as exc:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": str(exc)}
            ) from exc
        except PracticeConflict as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "practice_conflict", "message": str(exc)},
            ) from exc
        except PracticeSourceChanged as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "source_changed", "message": str(exc)},
            ) from exc
        except PracticeNoQuestion as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "needs_question", "message": str(exc)},
            ) from exc
        except PracticeExpired as exc:
            raise HTTPException(
                status_code=410,
                detail={"code": "expired", "message": str(exc)},
            ) from exc
        except PracticeUnavailable as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "practice_conflict", "message": str(exc)},
            ) from exc

        # 8. Verify what the authority actually returned. ``practice.start()``
        #    can only cross an objective boundary by resuming an interaction
        #    that another request created between our pre-check and its
        #    ``BEGIN IMMEDIATE`` transaction. A resume is read-only (no attempt,
        #    no evidence, no schedule change), so refusing here preserves the
        #    other learner-visible session unchanged and guarantees this route
        #    never returns a question belonging to a different objective.
        session = result.get("session") if isinstance(result, dict) else None
        if session is not None:
            returned_objective = session.get("objective") or {}
            returned_card = session.get("question") or {}
            card_objective = returned_card.get("objective") or {}
            returned_kp_id = str(returned_objective.get("id") or "")
            card_kp_id = str(card_objective.get("id") or "")
            if returned_kp_id != resolved_kp_id or card_kp_id != resolved_kp_id:
                if not returned_kp_id:
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "code": "pending_ambiguous",
                            "message": (
                                "The active practice question cannot be matched to an "
                                "objective, so it was not presented. Finish it in "
                                "Adaptive Practice before starting a new one."
                            ),
                            "selected_objective": selected_objective,
                        },
                    )
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "pending_elsewhere",
                        "message": (
                            "Another objective's practice question became active while "
                            "this request started. Complete or resume that practice "
                            "before starting a new one."
                        ),
                        "active_objective": {
                            "id": returned_kp_id,
                            "name": str(returned_objective.get("name") or ""),
                        },
                        "selected_objective": selected_objective,
                    },
                )
            # Explicit continuation indicator. A new question is never labelled
            # as resumed, and a resumed question never claims to be new.
            session["resumed"] = bool(session.get("resumed")) or (
                bool(resume_session_id)
                and session.get("session_id") == resume_session_id
            )
        return result
