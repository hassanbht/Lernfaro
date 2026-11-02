"""Tutor API — provider-independent Visual Tutor foundation (server-authoritative context)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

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
    lesson_id: Optional[str] = None
    objective_id: Optional[str] = None
    concept_id: Optional[str] = None
    interaction_mode: str = "explain"
    question: Optional[str] = None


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
            lesson_id=body.lesson_id,
            objective_ids=[body.objective_id] if body.objective_id else [],
            concept_ids=[body.concept_id] if body.concept_id else [],
            mastery_states={},
            knowledge_gaps=[],
            recommended_next=None,
            source_refs=[],
            evidence_excerpts=[],
        )
    return {"context": ctx.to_dict(), "learner": {"id": identity.id}}


class VisualRequest(BaseModel):
    visual_type: str
    title: str = Field(..., max_length=120)
    concepts: List[Dict[str, Any]] = Field(default_factory=list)
    relations: List[Dict[str, Any]] = Field(default_factory=list)
    steps: List[str] = Field(default_factory=list)
    root: str = ""
    children: Dict[str, List[str]] = Field(default_factory=dict)
    columns: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)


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
