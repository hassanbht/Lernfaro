"""Provider-independent Intelligent Visual Tutor foundation."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

PROVIDER_STATUS_UNCONFIGURED = "unconfigured"


def provider_status() -> Dict[str, Any]:
    return {
        "available": False,
        "status": PROVIDER_STATUS_UNCONFIGURED,
        "reason": "No approved AI provider is configured in this build.",
        "provider_dependent_features_blocked": True,
        "provider_independent_features_available": True,
    }
VALID_VISUAL_TYPES = {"concept_map", "process_flow", "comparison", "timeline", "hierarchy", "table", "chart"}
MAX_NODES = 60
MAX_EDGES = 120
MAX_LABEL_LEN = 120
MAX_TEXT_LEN = 500


@dataclass
class VisualNode:
    id: str
    label: str
    kind: str = "concept"
    evidence_refs: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "label": self.label, "kind": self.kind, "evidence_refs": list(self.evidence_refs)}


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
    )
    ctx.evidence_excerpts = [e[:MAX_TEXT_LEN] for e in ctx.evidence_excerpts[:10]]
    ctx.source_refs = ctx.source_refs[:25]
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

