"""Guardian dashboard: consensual linking, learner progress and feedback.

This module is the customer-facing half of the guardian feature. The
administrator half (direct authorization, material assignment, policy
restrictions) stays in :mod:`deeptutor.api.routers.multi_user`; both read the
same relationship records, so there is exactly one authority for who may see
what.

Two rules shape every endpoint here:

* A relationship authorizes nothing until its status is ``active``. Creating a
  request only produces a one-time code; the learner's own authenticated
  acceptance is the grant.
* A guardian scope is not an administrator scope. These endpoints deliberately
  have no admin bypass: an administrator already has the account report, and
  reading a learner's progress should require that learner's consent.
"""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from deeptutor.api.routers.auth import require_auth
from deeptutor.multi_user.audit import log_guardian_action
from deeptutor.multi_user.guardian_feedback import (
    FeedbackStorageError,
    acknowledge_feedback,
    create_feedback,
    list_feedback_for_learner,
    list_feedback_from_guardian,
)
from deeptutor.multi_user.guardian_progress import collect_progress
from deeptutor.multi_user.guardians import (
    GUARDIAN_PERMISSIONS,
    LINK_STATUS_ACTIVE,
    accept_guardian_link,
    active_guardians_for_learner,
    cancel_guardian_request,
    decline_guardian_link,
    guardian_can_access,
    list_relationships,
    pending_requests_for_guardian,
    pending_requests_for_learner,
    public_relationship,
    relationship_by_id,
    request_guardian_link,
)
from deeptutor.multi_user.identity import get_user_by_id
from deeptutor.multi_user.models import CurrentUser, Role, normalize_role
from deeptutor.multi_user.paths import scope_for_user, user_context

router = APIRouter()

#: Feedback is part of the reporting relationship: a guardian who may read a
#: learner's progress may comment on it, and nothing more. It is not a separate
#: grant, so existing relationships do not silently gain a new scope.
FEEDBACK_REQUIRED_PERMISSION = "view_reports"


class GuardianLinkPayload(BaseModel):
    learner_user_id: str = Field(min_length=1, max_length=64)
    permissions: list[str] = Field(default_factory=lambda: ["view_reports"])

    @field_validator("permissions")
    @classmethod
    def _known_permissions(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("At least one guardian permission is required")
        unknown = sorted(set(value) - GUARDIAN_PERMISSIONS)
        if unknown:
            raise ValueError(f"Unknown guardian permission: {', '.join(unknown)}")
        return value


class GuardianCodePayload(BaseModel):
    code: str = Field(min_length=1, max_length=256)


class GuardianFeedbackPayload(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    #: Optional structured request: "more practice on this path". It is a
    #: separate field rather than an interpretation of the message, so the
    #: adaptive engine can consume a validated value and never the prose.
    focus_path_id: str | None = Field(default=None, max_length=128)


def _actor(current: object) -> str:
    return str(getattr(current, "user_id", "") or "")


def _account(user_id: str) -> tuple[str, dict[str, Any]]:
    found = get_user_by_id(user_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return found


def _username_of(user_id: str) -> str:
    found = get_user_by_id(user_id)
    return found[0] if found else ""


def _relationship_view(relationship: dict[str, Any]) -> dict[str, Any]:
    """Public shape: no invitation verifier, but the names needed to decide."""
    view = public_relationship(relationship)
    view["guardian_username"] = _username_of(relationship["guardian_user_id"])
    view["learner_username"] = _username_of(relationship["learner_user_id"])
    return view


def _active_relationship(
    actor_user_id: str, learner_user_id: str, permission: str
) -> dict[str, Any]:
    if not guardian_can_access(actor_user_id, learner_user_id, permission):
        raise HTTPException(status_code=403, detail="Guardian authorization required")
    # Checked after the scope: an unrelated account must not learn whether a
    # given learner is disabled, which is account state, not their business.
    _username, learner_record = _account(learner_user_id)
    if bool(learner_record.get("disabled", False)):
        raise HTTPException(status_code=409, detail="This learner account is disabled.")
    relationships = [
        record
        for record in list_relationships(
            guardian_user_id=actor_user_id, learner_user_id=learner_user_id
        )
        if record["status"] == LINK_STATUS_ACTIVE
        and record["revoked_at"] is None
        and permission in record["permissions"]
    ]
    if not relationships:  # pragma: no cover - guardian_can_access just agreed
        raise HTTPException(status_code=403, detail="Guardian authorization required")
    return relationships[0]


def _learner_identity(learner_user_id: str) -> CurrentUser:
    username, record = _account(learner_user_id)
    return CurrentUser(
        id=learner_user_id,
        username=username,
        role=cast(Role, normalize_role(str(record.get("role") or "user"))),
        scope=scope_for_user(learner_user_id, is_admin=False),
    )


@router.get("/me/learners")
async def my_learners(current: object = Depends(require_auth)) -> dict[str, Any]:
    """Learners this account is an active guardian of, plus its open requests."""
    actor_user_id = _actor(current)
    active = [
        record
        for record in list_relationships(guardian_user_id=actor_user_id)
        if record["status"] == LINK_STATUS_ACTIVE and record["revoked_at"] is None
    ]
    pending = pending_requests_for_guardian(actor_user_id)
    return {
        "learners": [
            {
                "relationship": _relationship_view(record),
                "learner": {
                    "id": record["learner_user_id"],
                    "username": _username_of(record["learner_user_id"]),
                    "preset": str(
                        (get_user_by_id(record["learner_user_id"]) or ("", {}))[1].get("preset")
                        or ""
                    ),
                },
            }
            for record in active
        ],
        "pending": [_relationship_view(record) for record in pending],
    }


@router.post("/guardian-links", status_code=201)
async def create_guardian_link(
    payload: GuardianLinkPayload,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """Ask a learner to confirm a guardian link. The code is returned once."""
    actor_user_id = _actor(current)
    _account(actor_user_id)
    learner = get_user_by_id(payload.learner_user_id)
    if learner is None or str(learner[1].get("preset") or "standard") != "learner":
        # One answer for "no such account" and "not a learning account": a
        # guardian should not be able to probe the account directory.
        raise HTTPException(status_code=400, detail="That account cannot be linked as a learner")
    try:
        relationship, code = request_guardian_link(
            actor_user_id, payload.learner_user_id, payload.permissions
        )
    except ValueError as exc:
        message = str(exc)
        status_code = (
            429 if "Too many open" in message else 409 if "already authorized" in message else 400
        )
        raise HTTPException(status_code=status_code, detail=message) from exc
    log_guardian_action(
        "guardian_link_request",
        guardian_user_id=actor_user_id,
        learner_user_id=payload.learner_user_id,
        summary={"relationship_id": relationship["id"], "permissions": relationship["permissions"]},
    )
    return {
        "relationship": _relationship_view(relationship),
        "code": code,
        "learner": {"id": payload.learner_user_id, "username": learner[0]},
    }


@router.get("/me/guardian-links")
async def my_guardian_links(current: object = Depends(require_auth)) -> dict[str, Any]:
    """The learner's own view: who has access, and who is asking for it."""
    actor_user_id = _actor(current)
    _account(actor_user_id)
    return {
        "guardians": [
            {
                "relationship": _relationship_view(record),
                "guardian": {
                    "id": record["guardian_user_id"],
                    "username": _username_of(record["guardian_user_id"]),
                },
            }
            for record in active_guardians_for_learner(actor_user_id)
        ],
        "requests": [
            {
                "relationship": _relationship_view(record),
                "guardian": {
                    "id": record["guardian_user_id"],
                    "username": _username_of(record["guardian_user_id"]),
                },
            }
            for record in pending_requests_for_learner(actor_user_id)
        ],
    }


@router.post("/guardian-links/{relationship_id}/accept")
async def accept_link(
    relationship_id: str,
    payload: GuardianCodePayload,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """The learner confirms a request with the code the guardian shared."""
    actor_user_id = _actor(current)
    try:
        relationship = accept_guardian_link(actor_user_id, relationship_id, payload.code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_guardian_action(
        "guardian_link_accept",
        guardian_user_id=relationship["guardian_user_id"],
        learner_user_id=actor_user_id,
        summary={"relationship_id": relationship["id"]},
    )
    return {"relationship": _relationship_view(relationship), "ok": True}


@router.delete("/guardian-links/{relationship_id}")
async def withdraw_link(
    relationship_id: str,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """Decline a request, end an active link, or withdraw an open request."""
    actor_user_id = _actor(current)
    record = relationship_by_id(relationship_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Guardian link not found")

    if actor_user_id == record["learner_user_id"]:
        revoked = decline_guardian_link(actor_user_id, relationship_id)
        action = (
            "guardian_link_decline"
            if record["status"] != LINK_STATUS_ACTIVE
            else "guardian_link_end"
        )
    elif actor_user_id == record["guardian_user_id"]:
        revoked = cancel_guardian_request(actor_user_id, relationship_id)
        action = "guardian_link_withdraw"
    else:
        # Another account's relationship is indistinguishable from a missing one.
        raise HTTPException(status_code=404, detail="Guardian link not found")

    if revoked is None:
        raise HTTPException(status_code=404, detail="Guardian link not found")
    log_guardian_action(
        action,
        guardian_user_id=revoked["guardian_user_id"],
        learner_user_id=revoked["learner_user_id"],
        summary={"relationship_id": relationship_id},
    )
    return {"relationship": _relationship_view(revoked), "ok": True}


@router.get("/learners/{learner_user_id}/progress")
async def learner_progress(
    learner_user_id: str,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """Aggregate learning state for a linked learner.

    Read inside the learner's own identity context, so every store resolves to
    that learner's workspace. Only counts, statuses and timestamps leave this
    endpoint; conversation text and journal notes never do.
    """
    actor_user_id = _actor(current)
    _active_relationship(actor_user_id, learner_user_id, "view_reports")
    _username, learner_record = _account(learner_user_id)
    identity = _learner_identity(learner_user_id)
    with user_context(identity):
        progress = await collect_progress()
    log_guardian_action(
        "guardian_progress_view",
        guardian_user_id=actor_user_id,
        learner_user_id=learner_user_id,
        summary={"unavailable": progress.get("unavailable", [])},
    )
    return {
        "learner": {
            "id": learner_user_id,
            "username": identity.username,
            "disabled": bool(learner_record.get("disabled", False)),
        },
        **progress,
    }


@router.get("/learners/{learner_user_id}/feedback")
async def guardian_feedback_outbox(
    learner_user_id: str,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """Notes this guardian wrote — never another guardian's notes."""
    actor_user_id = _actor(current)
    _active_relationship(actor_user_id, learner_user_id, FEEDBACK_REQUIRED_PERMISSION)
    try:
        feedback = list_feedback_from_guardian(learner_user_id, actor_user_id)
    except FeedbackStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"feedback": feedback}


@router.post("/learners/{learner_user_id}/feedback", status_code=201)
async def send_feedback(
    learner_user_id: str,
    payload: GuardianFeedbackPayload,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """Send one educational note to a linked learner."""
    actor_user_id = _actor(current)
    relationship = _active_relationship(
        actor_user_id, learner_user_id, FEEDBACK_REQUIRED_PERMISSION
    )
    try:
        feedback = create_feedback(
            guardian_user_id=actor_user_id,
            learner_user_id=learner_user_id,
            relationship_id=relationship["id"],
            message=payload.message,
            focus_path_id=payload.focus_path_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FeedbackStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    # The note's text is the learner's educational record, not log material.
    log_guardian_action(
        "guardian_feedback_send",
        guardian_user_id=actor_user_id,
        learner_user_id=learner_user_id,
        summary={"feedback_id": feedback["id"]},
    )
    if feedback.get("kind") == "practice_focus":
        # The path is a routing hint, not learner content; the note itself is
        # still never logged.
        log_guardian_action(
            "guardian_focus_request",
            guardian_user_id=actor_user_id,
            learner_user_id=learner_user_id,
            summary={"feedback_id": feedback["id"], "path_id": feedback["focus_path_id"]},
        )
    return {"feedback": feedback}


@router.get("/me/feedback")
async def my_feedback(current: object = Depends(require_auth)) -> dict[str, Any]:
    """The learner's feedback inbox, including notes kept after a revocation."""
    actor_user_id = _actor(current)
    _account(actor_user_id)
    try:
        feedback = list_feedback_for_learner(actor_user_id)
    except FeedbackStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "feedback": [
            {**entry, "guardian_username": _username_of(entry["guardian_user_id"])}
            for entry in feedback
        ],
        "unacknowledged": sum(1 for entry in feedback if not entry.get("acknowledged_at")),
    }


@router.post("/me/feedback/{feedback_id}/acknowledge")
async def acknowledge_my_feedback(
    feedback_id: str,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """Mark a note as seen. Only the learner it was sent to can do this."""
    actor_user_id = _actor(current)
    try:
        feedback = acknowledge_feedback(actor_user_id, feedback_id)
    except FeedbackStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if feedback is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    return {"feedback": feedback, "ok": True}
