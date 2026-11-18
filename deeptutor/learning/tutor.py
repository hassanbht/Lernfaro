"""Provider-independent Intelligent Visual Tutor foundation."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from deeptutor.learning.course_factory.retrieval import tokenize

PROVIDER_STATUS_UNCONFIGURED = "unconfigured"


def provider_status() -> Dict[str, Any]:
    return {
        "available": False,
        "status": PROVIDER_STATUS_UNCONFIGURED,
        "reason": "No approved AI provider is configured in this build.",
        "provider_dependent_features_blocked": True,
        "provider_independent_features_available": True,
    }
VALID_VISUAL_TYPES = {"concept_map", "process_flow", "comparison_matrix", "timeline", "hierarchy", "table", "chart"}
MAX_NODES = 60
MAX_EDGES = 120
MAX_LABEL_LEN = 120
MAX_TEXT_LEN = 500
# Comparison matrix bounds: keep every matrix small enough to render and verify
# cell by cell, and deterministic so a truncated matrix keeps its provenance.
MAX_ENTITIES = 10
MAX_DIMENSIONS = 10
MAX_CELLS = 100
MAX_CELL_VALUE_LEN = 200
MAX_CELL_REFS = 3


@dataclass
class VisualNode:
    id: str
    label: str
    kind: str = "concept"
    evidence_refs: List[str] = field(default_factory=list)
    citation: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {"id": self.id, "label": self.label, "kind": self.kind, "evidence_refs": list(self.evidence_refs)}
        if self.citation is not None:
            result["citation"] = self.citation
        return result


@dataclass
class VisualEdge:
    source: str
    target: str
    label: str = ""
    relation: str = "relates"

    def to_dict(self) -> Dict[str, Any]:
        return {"source": self.source, "target": self.target, "label": self.label, "relation": self.relation}


@dataclass
class VisualSpec:
    visual_type: str
    title: str
    description: str = ""
    nodes: List[VisualNode] = field(default_factory=list)
    edges: List[VisualEdge] = field(default_factory=list)
    steps: List[str] = field(default_factory=list)
    rows: List[List[str]] = field(default_factory=list)
    columns: List[str] = field(default_factory=list)
    entities: List[Dict[str, Any]] = field(default_factory=list)
    dimensions: List[Dict[str, Any]] = field(default_factory=list)
    cells: List[Dict[str, Any]] = field(default_factory=list)
    accessibility_text: str = ""

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self.visual_type not in VALID_VISUAL_TYPES:
            errors.append(f"unknown visual_type: {self.visual_type}")
        if not self.title or len(self.title) > MAX_LABEL_LEN:
            errors.append("invalid title")
        if len(self.nodes) > MAX_NODES:
            errors.append("too many nodes")
        if len(self.edges) > MAX_EDGES:
            errors.append("too many edges")
        ids = {n.id for n in self.nodes}
        for n in self.nodes:
            if not n.id or not re.match(r"^[A-Za-z0-9_\-]+$", n.id):
                errors.append(f"invalid node id: {n.id!r}")
            if not n.label or len(n.label) > MAX_LABEL_LEN:
                errors.append(f"invalid node label: {n.id!r}")
        for e in self.edges:
            if e.source not in ids:
                errors.append(f"edge source unknown: {e.source}")
            if e.target not in ids:
                errors.append(f"edge target unknown: {e.target}")
            if len(e.label) > MAX_LABEL_LEN:
                errors.append("edge label too long")
        if len(self.description) > MAX_TEXT_LEN:
            errors.append("description too long")
        if len(self.accessibility_text) > MAX_TEXT_LEN * 2:
            errors.append("accessibility_text too long")
        for s in self.steps:
            if len(s) > MAX_LABEL_LEN:
                errors.append("step too long")
        if self.visual_type == "comparison_matrix":
            errors.extend(self._validate_comparison_matrix())
        return errors

    def _validate_comparison_matrix(self) -> List[str]:
        errors: List[str] = []
        if len(self.entities) < 2:
            errors.append("comparison matrix needs at least two entities")
        if len(self.entities) > MAX_ENTITIES:
            errors.append("too many entities")
        if len(self.dimensions) > MAX_DIMENSIONS:
            errors.append("too many dimensions")
        if len(self.cells) > MAX_CELLS:
            errors.append("too many cells")
        entity_ids = {e.get("id") for e in self.entities if isinstance(e, dict)}
        dimension_ids = {d.get("id") for d in self.dimensions if isinstance(d, dict)}
        seen_entities: set[str] = set()
        for e in self.entities:
            if not isinstance(e, dict):
                errors.append("invalid entity")
                continue
            eid = e.get("id")
            if not eid or not re.match(r"^[A-Za-z0-9_\-]+$", str(eid)):
                errors.append(f"invalid entity id: {eid!r}")
            if eid in seen_entities:
                errors.append(f"duplicate entity id: {eid!r}")
            seen_entities.add(eid)
            if not e.get("label") or len(str(e.get("label"))) > MAX_LABEL_LEN:
                errors.append("invalid entity label")
        seen_dimensions: set[str] = set()
        for d in self.dimensions:
            if not isinstance(d, dict):
                errors.append("invalid dimension")
                continue
            did = d.get("id")
            if not did or not re.match(r"^[A-Za-z0-9_\-]+$", str(did)):
                errors.append(f"invalid dimension id: {did!r}")
            if did in seen_dimensions:
                errors.append(f"duplicate dimension id: {did!r}")
            seen_dimensions.add(did)
            if not d.get("label") or len(str(d.get("label"))) > MAX_LABEL_LEN:
                errors.append("invalid dimension label")
        seen_cells: set[tuple[str, str]] = set()
        for c in self.cells:
            if not isinstance(c, dict):
                errors.append("invalid cell")
                continue
            eid = c.get("entity_id")
            did = c.get("dimension_id")
            if eid not in entity_ids:
                errors.append(f"cell references unknown entity: {eid!r}")
            if did not in dimension_ids:
                errors.append(f"cell references unknown dimension: {did!r}")
            key = (eid, did)
            if key in seen_cells:
                errors.append(f"duplicate cell: {eid} x {did}")
            seen_cells.add(key)
            value = c.get("value")
            if value is not None and (not isinstance(value, str) or len(value) > MAX_CELL_VALUE_LEN):
                errors.append("invalid cell value")
            refs = c.get("evidence_refs") or []
            if len(refs) > MAX_CELL_REFS:
                errors.append("too many cell references")
            status = c.get("status", "supported")
            if status not in ("supported", "conflict"):
                errors.append(f"invalid cell status: {status!r}")
            if status == "conflict":
                values = c.get("values") or []
                if not values:
                    errors.append("conflict cell needs at least one value")
                for entry in values:
                    if not isinstance(entry, dict):
                        errors.append("invalid conflict value entry")
                        continue
                    v = entry.get("value")
                    if not isinstance(v, str) or not v or len(v) > MAX_CELL_VALUE_LEN:
                        errors.append("invalid conflict value")
                    entry_refs = entry.get("evidence_refs") or []
                    if len(entry_refs) > MAX_CELL_REFS:
                        errors.append("too many conflict references")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "visual_type": self.visual_type,
            "title": self.title,
            "description": self.description,
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "steps": list(self.steps),
            "columns": list(self.columns),
            "rows": [list(r) for r in self.rows],
            "entities": [dict(e) for e in self.entities],
            "dimensions": [dict(d) for d in self.dimensions],
            "cells": [dict(c) for c in self.cells],
            "accessibility_text": self.accessibility_text,
        }

def _safe_id(value: Any) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\-]", "_", str(value))[:40]
    return cleaned or "node"


@dataclass
class TutorContext:
    learner_id: str
    course_id: str
    revision_id: str
    module_id: Optional[str] = None
    lesson_id: Optional[str] = None
    objective_ids: List[str] = field(default_factory=list)
    concept_ids: List[str] = field(default_factory=list)
    prerequisite_ids: List[str] = field(default_factory=list)
    mastery_states: Dict[str, str] = field(default_factory=dict)
    knowledge_gaps: List[str] = field(default_factory=list)
    recommended_next: Optional[str] = None
    source_refs: List[Dict[str, Any]] = field(default_factory=list)
    evidence_excerpts: List[str] = field(default_factory=list)
    #: The selected objective's own statement, taken from the course revision.
    #: Empty when the request named no objective (or the objective has no text).
    objective_text: str = ""
    #: The objective's concepts as the course authored them, each carrying the
    #: chunk ids retrieval found for it. Never client-supplied: the whole point
    #: is that the visual can be built from what the course actually says.
    concepts: List[Dict[str, Any]] = field(default_factory=list)
    #: Chunk ids that retrieval considers evidence for the objective. Opaque
    #: identifiers only — the passages themselves never leave the server.
    evidence_refs: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "learner_id": self.learner_id,
            "course_id": self.course_id,
            "revision_id": self.revision_id,
            "module_id": self.module_id,
            "lesson_id": self.lesson_id,
            "objective_ids": list(self.objective_ids),
            "concept_ids": list(self.concept_ids),
            "prerequisite_ids": list(self.prerequisite_ids),
            "mastery_states": dict(self.mastery_states),
            "knowledge_gaps": list(self.knowledge_gaps),
            "recommended_next": self.recommended_next,
            "source_refs": [dict(r) for r in self.source_refs],
            "evidence_excerpts": list(self.evidence_excerpts),
            "objective_text": self.objective_text,
            "concepts": [dict(c) for c in self.concepts],
            "evidence_refs": list(self.evidence_refs),
        }


def build_tutor_context(**kwargs: Any) -> TutorContext:
    ctx = TutorContext(
        learner_id=str(kwargs.get("learner_id")),
        course_id=str(kwargs.get("course_id")),
        revision_id=str(kwargs.get("revision_id")),
        module_id=kwargs.get("module_id"),
        lesson_id=kwargs.get("lesson_id"),
        objective_ids=list(kwargs.get("objective_ids") or []),
        concept_ids=list(kwargs.get("concept_ids") or []),
        prerequisite_ids=list(kwargs.get("prerequisite_ids") or []),
        mastery_states=dict(kwargs.get("mastery_states") or {}),
        knowledge_gaps=list(kwargs.get("knowledge_gaps") or []),
        recommended_next=kwargs.get("recommended_next"),
        source_refs=list(kwargs.get("source_refs") or []),
        evidence_excerpts=list(kwargs.get("evidence_excerpts") or []),
        objective_text=str(kwargs.get("objective_text") or ""),
        concepts=list(kwargs.get("concepts") or []),
        evidence_refs=list(kwargs.get("evidence_refs") or []),
    )
    ctx.evidence_excerpts = [e[:MAX_TEXT_LEN] for e in ctx.evidence_excerpts[:10]]
    ctx.source_refs = ctx.source_refs[:25]
    ctx.objective_text = ctx.objective_text[:MAX_TEXT_LEN]
    ctx.concepts = ctx.concepts[:MAX_NODES]
    ctx.evidence_refs = ctx.evidence_refs[:MAX_NODES]
    return ctx


def build_concept_map(title, concepts, relations, evidence_refs=None):
    ev = list(evidence_refs or [])
    nodes = []
    seen_ids = set()
    for c in (concepts or [])[:MAX_NODES]:
        cid = _safe_id(c.get("id") or c.get("name") or "")
        if not cid or cid in seen_ids:
            continue
        seen_ids.add(cid)
        nodes.append(VisualNode(id=cid, label=str(c.get("label") or c.get("name") or cid)[:MAX_LABEL_LEN],
                               kind=str(c.get("kind") or "concept"), evidence_refs=list(c.get("evidence_refs") or ev)))
    ids = {n.id for n in nodes}
    edges = []
    for r in (relations or [])[:MAX_EDGES]:
        s = _safe_id(r.get("source") or "")
        t = _safe_id(r.get("target") or "")
        if s in ids and t in ids and s != t:
            edges.append(VisualEdge(source=s, target=t, label=str(r.get("label") or "")[:MAX_LABEL_LEN],
                                   relation=str(r.get("relation") or "relates")))
    return VisualSpec(visual_type="concept_map", title=str(title)[:MAX_LABEL_LEN],
                      description="Concept relationships from the published course.", nodes=nodes, edges=edges,
                      accessibility_text=f"Concept map with {len(nodes)} concepts and {len(edges)} relationships.")


def build_process_flow(title, steps, evidence_refs=None):
    ev = list(evidence_refs or [])
    nodes = []
    edges = []
    ids = []
    for i, s in enumerate((steps or [])[:MAX_NODES]):
        nid = f"step_{i}"
        ids.append(nid)
        nodes.append(VisualNode(id=nid, label=str(s)[:MAX_LABEL_LEN], kind="step", evidence_refs=ev))
    for i in range(len(ids) - 1):
        edges.append(VisualEdge(source=ids[i], target=ids[i + 1], label="", relation="next"))
    return VisualSpec(visual_type="process_flow", title=str(title)[:MAX_LABEL_LEN],
                      description="Ordered steps from the published course.", nodes=nodes, edges=edges,
                      steps=[str(s)[:MAX_LABEL_LEN] for s in (steps or [])[:MAX_NODES]],
                      accessibility_text=f"Process flow with {len(steps or [])} steps.")


def build_process_flow_from_steps(title, step_specs):
    """Build a process flow from per-step specifications.

    Each entry in ``step_specs`` is a dict with a ``label`` and optional
    ``evidence_refs``.  Steps keep their own evidence references so every step
    cites its own passage, and ``next`` edges link consecutive steps in the
    source-declared block order.  An empty ``step_specs`` yields an honest
    empty process flow rather than fabricating steps from unrelated material.
    """
    nodes = []
    edges = []
    ids = []
    for i, spec in enumerate((step_specs or [])[:MAX_NODES]):
        nid = f"step_{i}"
        ids.append(nid)
        nodes.append(
            VisualNode(
                id=nid,
                label=str(spec.get("label") or "")[:MAX_LABEL_LEN],
                kind="step",
                evidence_refs=list(spec.get("evidence_refs") or []),
            )
        )
    for i in range(len(ids) - 1):
        edges.append(VisualEdge(source=ids[i], target=ids[i + 1], label="", relation="next"))
    labels = [str(spec.get("label") or "")[:MAX_LABEL_LEN] for spec in (step_specs or [])[:MAX_NODES]]
    return VisualSpec(visual_type="process_flow", title=str(title)[:MAX_LABEL_LEN],
                      description="Ordered steps from the published course.", nodes=nodes, edges=edges,
                      steps=labels,
                      accessibility_text=f"Process flow with {len(labels)} steps.")


def build_hierarchy(title, root, children):
    nodes = []
    edges = []
    seen = set()

    def ensure(nid, label):
        if nid not in seen:
            seen.add(nid)
            nodes.append(VisualNode(id=nid, label=str(label)[:MAX_LABEL_LEN], kind="node"))

    rid = _safe_id(root)
    ensure(rid, root)
    for parent, kids in list((children or {}).items())[:MAX_NODES]:
        pid = _safe_id(parent)
        ensure(pid, parent)
        for k in (kids or [])[:MAX_NODES]:
            kid = _safe_id(k)
            ensure(kid, k)
            edges.append(VisualEdge(source=pid, target=kid, label="", relation="contains"))
    return VisualSpec(visual_type="hierarchy", title=str(title)[:MAX_LABEL_LEN],
                      description="Hierarchical structure from the published course.", nodes=nodes, edges=edges,
                      accessibility_text=f"Hierarchy with {len(nodes)} nodes.")


def build_table(title, columns, rows):
    cols = [str(c)[:MAX_LABEL_LEN] for c in (columns or [])[:10]]
    rws = [[str(x)[:MAX_LABEL_LEN] for x in (row or [])[:10]] for row in (rows or [])[:MAX_NODES]]
    return VisualSpec(visual_type="table", title=str(title)[:MAX_LABEL_LEN],
                      description="Structured comparison from the published course.", columns=cols, rows=rws,
                      accessibility_text=f"Table with {len(cols)} columns and {len(rws)} rows.")


@dataclass
class ComparisonEntity:
    """One thing being compared: a course concept the outline authorizes."""

    id: str
    label: str
    evidence_refs: List[str] = field(default_factory=list)
    description: str = ""


@dataclass
class ComparisonDimension:
    """One comparable property: a structured lesson block heading."""

    id: str
    label: str
    explanation: str = ""


@dataclass
class ComparisonCell:
    """One populated comparison cell: entity x dimension, grounded in evidence.

    A ``supported`` cell carries a single ``value``.  A ``conflict`` cell
    carries no single value; instead ``values`` lists each conflicting statement
    with its own evidence references so both source identities survive.
    Missing cells are simply absent from ``cells``.
    """

    entity_id: str
    dimension_id: str
    value: str = ""
    evidence_refs: List[str] = field(default_factory=list)
    status: str = "supported"  # "supported" | "conflict"
    values: List[Dict[str, Any]] = field(default_factory=list)  # [{value, evidence_refs}]


@dataclass
class ComparisonMatrix:
    """The server-authoritative comparison matrix payload.

    Every populated cell carries its own evidence references; missing cells are
    simply absent, never filled with general knowledge.
    """

    title: str
    entities: List[ComparisonEntity]
    dimensions: List[ComparisonDimension]
    cells: List[ComparisonCell]


def _dimension_keywords(dimension_label: str, dimension_explanation: str = "") -> set[str]:
    """Content tokens a passage should share with a comparison dimension.

    Built from the dimension heading only (the explanation is displayed to the
    learner but is not used for matching, so generic body words such as
    ``process`` cannot turn an unrelated sentence into a comparison value).
    Purely lexical: tokenise, drop stopwords, no stemming, no synonyms, no
    semantic claim.
    """
    return {token for token in tokenize(dimension_label) if token}


def _extract_candidate_values(
    text: str, entity_name: str, dimension_label: str, dimension_explanation: str = ""
) -> List[str]:
    """Return every grounded statement in *text* for the (entity, dimension) pair.

    A sentence qualifies only when it names the entity *and* shares at least one
    content token with the dimension heading/explanation.  A sentence that
    merely mentions the entity (``"Photosynthesis is a famous biological
    process."`` for the light requirement) does not qualify, so an unrelated
    entity mention can never be substituted for a comparison value.  Negation
    is preserved verbatim (``"does not need light"`` is not flipped to a
    positive).  Order is sentence order, so results are deterministic.
    """
    if not text or not entity_name:
        return []
    keywords = _dimension_keywords(dimension_label, dimension_explanation)
    entity_key = entity_name.lower()
    values: List[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        sentence = sentence.strip()
        if not sentence:
            continue
        if entity_key not in sentence.lower():
            continue
        if keywords and not any(token in sentence.lower() for token in keywords):
            continue
        value = sentence[:MAX_CELL_VALUE_LEN]
        if value and value not in values:
            values.append(value)
    return values


def _extract_cell_value(
    text: str, entity_name: str, dimension_label: str, dimension_explanation: str = ""
) -> Optional[str]:
    """Return the first grounded statement for the (entity, dimension) pair, or
    ``None`` when the passage does not clearly establish a value.

    Thin wrapper over :func:`_extract_candidate_values` kept for callers that
    need a single value.  Nothing is invented: when no qualifying sentence
    exists the cell stays missing.
    """
    candidates = _extract_candidate_values(text, entity_name, dimension_label, dimension_explanation)
    return candidates[0] if candidates else None


def build_comparison_matrix(title, entities, dimensions, cells):
    """Build a comparison matrix visual spec from server-resolved evidence.

    ``entities`` and ``dimensions`` are the authorized compared items and
    comparable properties. ``cells`` carries only populated cells; each cell's
    ``evidence_refs`` name the persisted chunks that ground its value. Cells
    referencing unknown entities or dimensions, duplicate cells, and over-long
    values are dropped by validation rather than fabricated.
    """
    ents: List[Dict[str, Any]] = []
    for e in (entities or [])[:MAX_ENTITIES]:
        eid = _safe_id(e.get("id") or "")
        if not eid:
            continue
        ents.append({
            "id": eid,
            "label": str(e.get("label") or eid)[:MAX_LABEL_LEN],
            "evidence_refs": list(e.get("evidence_refs") or [])[:MAX_CELL_REFS],
            "description": str(e.get("description") or "")[:MAX_TEXT_LEN],
        })

    dims: List[Dict[str, Any]] = []
    for d in (dimensions or [])[:MAX_DIMENSIONS]:
        did = _safe_id(d.get("id") or "")
        if not did:
            continue
        dims.append({
            "id": did,
            "label": str(d.get("label") or did)[:MAX_LABEL_LEN],
            "explanation": str(d.get("explanation") or "")[:MAX_TEXT_LEN],
        })

    entity_ids = {e["id"] for e in ents}
    dimension_ids = {d["id"] for d in dims}
    cell_list: List[Dict[str, Any]] = []
    for c in (cells or [])[:MAX_CELLS]:
        status = str(c.get("status") or "supported")
        if status == "conflict":
            values = c.get("values") or []
            clean_values: List[Dict[str, Any]] = []
            for entry in values[:MAX_CELLS]:
                v = str(entry.get("value") or "")
                if not v:
                    continue
                clean_values.append({
                    "value": v[:MAX_CELL_VALUE_LEN],
                    "evidence_refs": list(entry.get("evidence_refs") or [])[:MAX_CELL_REFS],
                })
            if not clean_values:
                continue  # conflict with no resolvable value stays missing
            cell_list.append({
                "entity_id": c.get("entity_id"),
                "dimension_id": c.get("dimension_id"),
                "value": "",
                "evidence_refs": [],
                "status": "conflict",
                "values": clean_values,
            })
            continue
        value = str(c.get("value") or "")
        if not value:
            continue  # empty value: the cell stays missing, never fabricated
        cell_list.append({
            "entity_id": c.get("entity_id"),
            "dimension_id": c.get("dimension_id"),
            "value": value[:MAX_CELL_VALUE_LEN],
            "evidence_refs": list(c.get("evidence_refs") or [])[:MAX_CELL_REFS],
            "status": "supported",
            "values": [],
        })

    matrix = ComparisonMatrix(
        title=str(title)[:MAX_LABEL_LEN],
        entities=[ComparisonEntity(**e) for e in ents],
        dimensions=[ComparisonDimension(**d) for d in dims],
        cells=[ComparisonCell(**c) for c in cell_list],
    )
    return VisualSpec(
        visual_type="comparison_matrix",
        title=matrix.title,
        description="Evidence-grounded comparison from the published course.",
        entities=[{"id": e.id, "label": e.label, "evidence_refs": list(e.evidence_refs), "description": e.description} for e in matrix.entities],
        dimensions=[{"id": d.id, "label": d.label, "explanation": d.explanation} for d in matrix.dimensions],
        cells=[{
            "entity_id": c.entity_id,
            "dimension_id": c.dimension_id,
            "value": c.value,
            "evidence_refs": list(c.evidence_refs),
            "status": c.status,
            "values": [dict(v) for v in c.values],
        } for c in matrix.cells],
        accessibility_text=f"Comparison matrix with {len(matrix.entities)} entities and {len(matrix.dimensions)} dimensions.",
    )

