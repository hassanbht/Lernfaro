"""Tutor API — provider-independent Visual Tutor foundation."""
from __future__ import annotations

from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from deeptutor.api.routers.auth import require_auth
from deeptutor.learning.tutor import (
    build_concept_map,
    build_hierarchy,
    build_process_flow,
    build_table,
    build_tutor_context,
    provider_status,
    VisualSpec,
)
from deeptutor.multi_user.context import user_from_token_payload
from deeptutor.multi_user.paths import user_context

router = APIRouter()


def _learner(payload):
    try:
        return user_from_token_payload(payload)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


class ContextRequest(BaseModel):
    course_id: str
    revision_id: str
    module_id: str | None = None
    lesson_id: str | None = None
    objective_ids: List[str] = []
    concept_ids: List[str] = []
    prerequisite_ids: List[str] = []
    mastery_states: Dict[str, str] = {}
    knowledge_gaps: List[str] = []
    recommended_next: str | None = None
    source_refs: List[Dict[str, Any]] = []
    evidence_excerpts: List[str] = []


@router.get("/provider-status")
async def get_provider_status(current=Depends(require_auth)) -> Dict[str, Any]:
    return provider_status()


@router.post("/context")
async def post_context(body: ContextRequest, current=Depends(require_auth)) -> Dict[str, Any]:
    identity = _learner(current)
    with user_context(identity):
        ctx = build_tutor_context(
            learner_id=identity.id,
            course_id=body.course_id,
            revision_id=body.revision_id,
            module_id=body.module_id,
            lesson_id=body.lesson_id,
            objective_ids=body.objective_ids,
            concept_ids=body.concept_ids,
            prerequisite_ids=body.prerequisite_ids,
            mastery_states=body.mastery_states,
            knowledge_gaps=body.knowledge_gaps,
            recommended_next=body.recommended_next,
            source_refs=body.source_refs,
            evidence_excerpts=body.evidence_excerpts,
        )
    return {"context": ctx.to_dict(), "learner": {"id": identity.id}}


class VisualRequest(BaseModel):
    visual_type: str
    title: str
    concepts: List[Dict[str, Any]] = []
    relations: List[Dict[str, Any]] = []
    steps: List[str] = []
    root: str = ""
    children: Dict[str, List[str]] = {}
    columns: List[str] = []
    rows: List[List[str]] = []
    evidence_refs: List[str] = []


@router.post("/visual")
async def post_visual(body: VisualRequest, current=Depends(require_auth)) -> Dict[str, Any]:
    _learner(current)
    spec: VisualSpec | None = None
    vt = body.visual_type
    if vt == "concept_map":
        spec = build_concept_map(body.title, body.concepts, body.relations, body.evidence_refs)
    elif vt == "process_flow":
        spec = build_process_flow(body.title, body.steps, body.evidence_refs)
    elif vt == "hierarchy":
        spec = build_hierarchy(body.title, body.root or "root", body.children)
    elif vt == "table":
        spec = build_table(body.title, body.columns, body.rows)
    else:
        raise HTTPException(status_code=400, detail="unsupported visual_type")
    errors = spec.validate()
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})
    return {"visual": spec.to_dict(), "valid": True}
