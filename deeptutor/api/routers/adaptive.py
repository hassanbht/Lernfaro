"""Learner-facing adaptive study recommendations.

The engine lives in :mod:`deeptutor.learning.adaptive` and the durable record in
:mod:`deeptutor.multi_user.adaptive_store`; this module is the HTTP boundary and
nothing else. It derives the learner from the authenticated session — there is
no account id parameter anywhere — and reads the learning store inside that
learner's identity context, so one account's paths can never appear in
another's recommendation.

Mounted with plain authentication on purpose. Advice about what to study next
belongs to the account, not to one learning surface: a learner whose policy
hides a surface must still be able to see why nothing is recommended.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from deeptutor.api.routers.auth import require_auth
from deeptutor.multi_user.adaptive_store import (
    AdaptiveStorageError,
    TransitionError,
    active_recommendation,
    history,
    refresh,
    respond,
)
from deeptutor.multi_user.context import user_from_token_payload
from deeptutor.multi_user.paths import user_context

router = APIRouter()


def _learner_context(payload: object):
    """The authenticated account's own identity, resolved from the session."""

    try:
        identity = user_from_token_payload(payload)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return identity


@router.get("/next")
async def next_recommendation(current: object = Depends(require_auth)) -> dict[str, Any]:
    """The current next step, created or re-evaluated from the learner's evidence.

    Idempotent per learner: at most one active recommendation exists, so two
    open tabs see the same advice instead of two competing prompts. Presenting
    it records ``presented``; it never marks anything completed.
    """

    identity = _learner_context(current)
    try:
        with user_context(identity):
            result = refresh(identity.id)
    except AdaptiveStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        **result,
        "learner": {"id": identity.id, "username": identity.username},
    }


@router.get("/recommendations")
async def recommendation_history(
    limit: int = Query(default=20, ge=1, le=50),
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """This learner's own advice and its recorded outcomes, newest first."""

    identity = _learner_context(current)
    try:
        records = history(identity.id, limit=limit)
    except AdaptiveStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"recommendations": records, "learner": {"id": identity.id}}


@router.get("/recommendation")
async def current_recommendation(current: object = Depends(require_auth)) -> dict[str, Any]:
    """Read the advice already on record without generating a new one."""

    identity = _learner_context(current)
    try:
        record = active_recommendation(identity.id)
    except AdaptiveStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"recommendation": record, "learner": {"id": identity.id}}


def _respond(
    recommendation_id: str, action: str, payload: object
) -> dict[str, Any]:
    identity = _learner_context(payload)
    try:
        record = respond(identity.id, recommendation_id, action)
    except LookupError as exc:
        # Another account's recommendation is indistinguishable from a missing
        # one: a wrong id must not confirm that some other learner has advice.
        raise HTTPException(status_code=404, detail="Recommendation not found") from exc
    except TransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AdaptiveStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"recommendation": record, "ok": True}


@router.post("/recommendations/{recommendation_id}/accept")
async def accept_recommendation(
    recommendation_id: str, current: object = Depends(require_auth)
) -> dict[str, Any]:
    """The learner says they are working on it. Changes no learning record."""

    return _respond(recommendation_id, "accepted", current)


@router.post("/recommendations/{recommendation_id}/dismiss")
async def dismiss_recommendation(
    recommendation_id: str, current: object = Depends(require_auth)
) -> dict[str, Any]:
    """Refuse this advice. The same objective is not re-proposed for a while."""

    return _respond(recommendation_id, "dismissed", current)
