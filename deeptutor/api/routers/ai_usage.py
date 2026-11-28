"""Read-only AI usage reporting API.

Two routers, two audiences:

* ``router`` (``/api/ai/usage``) — an authenticated learner inspecting **their
  own** consumption. The owner is taken from authenticated server context; no
  request parameter can name another account.
* ``admin_router`` (``/api/admin/ai/usage``) — an installation administrator
  inspecting the whole deployment, including per-user aggregates and ledger
  diagnostics.

Nothing here writes to the ledger except the reconciliation POST, which is
admin-only, evidence-gated and audited. Every reporting handler delegates to
``deeptutor.services.llm.usage_reporting``, which opens SQLite ``mode=ro``. A
reporting request therefore cannot release a reservation, re-settle a row, or
create a database file.

Categories are returned separately (``confirmed``, ``estimated``,
``held_conservative``, ``outstanding_reserved``, ``released``) because they mean
different things: only ``confirmed`` is provider-reported consumption, and a
response never presents a reserved or estimated figure as measured spend.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

router = APIRouter()
admin_router = APIRouter()


def _caller_owner() -> str:
    """The authenticated account id, from server context only.

    ``current_owner_id`` resolves a partner's synthetic scope to the human who
    owns it, so a partner turn cannot read a workspace's isolated numbers as if
    they were a separate person's.
    """
    from deeptutor.multi_user.paths import current_owner_id

    owner = str(current_owner_id() or "")
    if not owner:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No authenticated account is associated with this request.",
        )
    return owner


def _require_admin_caller() -> None:
    """Second gate behind the router's admin dependency.

    The route already carries ``Depends(require_admin)`` from the mount. Re-asserting
    it here keeps the handler safe if the router is ever mounted by another
    assembly (a test, an embedding, a future profile) that forgets the
    dependency.
    """
    from deeptutor.multi_user.context import get_current_user

    if not get_current_user().is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="AI usage reporting for the installation requires an administrator.",
        )


def _window(period: str, start: str | None, end: str | None) -> Any:
    from deeptutor.services.llm.usage_reporting import resolve_window

    try:
        return resolve_window(period, start=_parse_date(start), end=_parse_date(end))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None


def _parse_date(value: str | None) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="dates must be ISO calendar dates (YYYY-MM-DD)",
        ) from None


def _request(owner_id: str, window: Any, stale_seconds: float = 900.0) -> Any:
    from deeptutor.services.llm.usage_reporting import ReportRequest

    return ReportRequest(
        window=window,
        owner_id=owner_id,
        stale_seconds=max(60.0, float(stale_seconds)),
    )


_PERIOD_DOC = (
    "Reporting period: today, yesterday, last7, last30, or range. "
    "Windows are half-open UTC intervals bucketed by dispatch (reservation) time."
)

_START_DOC = "range start, YYYY-MM-DD (UTC)"
_END_DOC = "range end, YYYY-MM-DD (UTC, inclusive)"


# --------------------------------------------------------------------------- #
# learner


@router.get("/me")
async def my_usage(
    period: str = Query("today", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
) -> dict[str, Any]:
    """The caller's own consumption for one window.

    Returns confirmed, estimated, held and reserved figures separately. Only
    ``confirmed`` is provider-reported; ``outstanding_reserved`` is a claim that
    has not been spent yet.
    """
    from deeptutor.services.llm import usage_reporting

    owner = _caller_owner()
    window = _window(period, start, end)
    report = await asyncio.to_thread(usage_reporting.summary, _request(owner, window))
    report.pop("by_user", None)  # installation-only field, never for a learner
    return report


@router.get("/me/requests")
async def my_requests(
    period: str = Query("today", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
    limit: int = Query(50, ge=1, le=200, description="page size"),
    offset: int = Query(0, ge=0, le=100_000, description="rows to skip"),
) -> dict[str, Any]:
    """Bounded request history for the caller's own dispatches."""
    from deeptutor.services.llm import usage_reporting

    owner = _caller_owner()
    window = _window(period, start, end)
    return await asyncio.to_thread(
        usage_reporting.history,
        _request(owner, window),
        limit=limit,
        offset=offset,
    )


# --------------------------------------------------------------------------- #
# administrator


@admin_router.get("/summary")
async def installation_usage(
    period: str = Query("today", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
) -> dict[str, Any]:
    """Installation-wide consumption, split by category, capability, model and user."""
    from deeptutor.services.llm import usage_reporting

    _require_admin_caller()
    window = _window(period, start, end)
    return await asyncio.to_thread(usage_reporting.summary, _request("", window))


@admin_router.get("/users")
async def per_user_usage(
    period: str = Query("today", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
) -> dict[str, Any]:
    """User-by-user aggregate, addressed by account id.

    Usernames and profile data are deliberately absent: usage reporting does not
    need personal information to be useful.
    """
    from deeptutor.services.llm import usage_reporting

    _require_admin_caller()
    window = _window(period, start, end)
    report = await asyncio.to_thread(usage_reporting.summary, _request("", window))
    return {
        "window": report["window"],
        "scope": report["scope"],
        "users": report.get("by_user") or {},
        "truncated": report["truncated"],
        "sampled_requests": report["sampled_requests"],
    }


@admin_router.get("/capabilities")
async def per_capability_usage(
    period: str = Query("today", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
) -> dict[str, Any]:
    """Consumption per capability (chat, deep_research, course_factory, ...)."""
    from deeptutor.services.llm import usage_reporting

    _require_admin_caller()
    window = _window(period, start, end)
    report = await asyncio.to_thread(usage_reporting.summary, _request("", window))
    return {
        "window": report["window"],
        "capabilities": report["by_capability"],
        "truncated": report["truncated"],
    }


@admin_router.get("/models")
async def per_model_usage(
    period: str = Query("today", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
) -> dict[str, Any]:
    """Consumption per resolved model and per provider."""
    from deeptutor.services.llm import usage_reporting

    _require_admin_caller()
    window = _window(period, start, end)
    report = await asyncio.to_thread(usage_reporting.summary, _request("", window))
    return {
        "window": report["window"],
        "models": report["by_model"],
        "providers": report["by_provider"],
        "truncated": report["truncated"],
    }


@admin_router.get("/requests")
async def request_history(
    period: str = Query("today", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
    limit: int = Query(50, ge=1, le=200, description="page size"),
    offset: int = Query(0, ge=0, le=100_000, description="rows to skip"),
    category: str | None = Query(
        None,
        description="filter: confirmed, estimated, held, reserved or released",
    ),
    user_id: str = Query("", description="filter: account id"),
    capability: str = Query("", description="filter: capability name"),
    model: str = Query("", description="filter: requested or actually served model"),
    request_status: str = Query("", description="filter: terminal or in-flight status"),
) -> dict[str, Any]:
    """Bounded installation history, optionally filtered by usage category."""
    from deeptutor.services.llm import usage_reporting

    _require_admin_caller()
    window = _window(period, start, end)
    wanted = (category or "").strip().lower()
    allowed = {"", "confirmed", "estimated", "held", "reserved", "released"}
    if wanted not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="category must be one of confirmed, estimated, held, reserved, released",
        )
    return await asyncio.to_thread(
        usage_reporting.history,
        _request("", window),
        limit=limit,
        offset=offset,
        category=wanted or None,
        user_id=user_id.strip(),
        capability=capability.strip(),
        model=model.strip(),
        status=request_status.strip(),
    )


@admin_router.get("/diagnostics")
async def ledger_diagnostics(
    period: str = Query("last7", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
    stale_seconds: float = Query(
        900.0,
        ge=60.0,
        le=604_800.0,
        description="age after which an active reservation counts as stale",
    ),
) -> dict[str, Any]:
    """Reconciliation diagnostics. Detection only: nothing is repaired here."""
    from deeptutor.services.llm import usage_reporting

    _require_admin_caller()
    window = _window(period, start, end)
    return await asyncio.to_thread(
        usage_reporting.integrity, _request("", window, stale_seconds)
    )


# --------------------------------------------------------------------------- #
# reconciliation (evidence first)


class ReconcileBody(BaseModel):
    """One operator decision, with the evidence that justifies it."""

    action: str = Field(
        description=(
            "mark_reviewed_hold_retained (keeps the charge) or "
            "release_proven_non_dispatched (only for a reservation with no proof "
            "of dispatch and no reported usage)"
        )
    )
    owner_id: str = Field(default="", description="account whose ledger holds the reservation")
    reason_code: str = Field(default="operator_policy", description="why the operator acted")
    justification: str = Field(default="", max_length=500, description="short operator note")
    evidence_ref: str = Field(
        default="",
        max_length=200,
        description=(
            "reference to the evidence (ticket id, receipt id); never a credential or prompt"
        ),
    )
    idempotency_key: str = Field(
        min_length=1,
        max_length=200,
        description="unique per intended decision; a replay returns the original result",
    )


@admin_router.get("/reconciliation")
async def reconciliation_queue(
    period: str = Query("last30", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
    limit: int = Query(50, ge=1, le=200, description="page size"),
    offset: int = Query(0, ge=0, le=100_000, description="rows to skip"),
    owner_id: str = Query("", description="narrow to one account's ledger"),
) -> dict[str, Any]:
    """Unresolved reservations with the actions each one actually supports.

    Read-only. Every row carries its own proposal list, so the interface cannot
    offer an action the server would refuse.
    """
    from deeptutor.services.llm import reconciliation

    _require_admin_caller()
    window = _window(period, start, end)
    try:
        return await asyncio.to_thread(
            reconciliation.queue,
            _request("", window),
            limit=limit,
            offset=offset,
            owner_id=owner_id.strip(),
        )
    except reconciliation.ReservationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@admin_router.get("/reconciliation/{reservation_id}")
async def reconciliation_detail(
    reservation_id: str,
    period: str = Query("last30", description=_PERIOD_DOC),
    start: str | None = Query(None, description=_START_DOC),
    end: str | None = Query(None, description=_END_DOC),
    owner_id: str = Query("", description="account whose ledger holds the reservation"),
) -> dict[str, Any]:
    """Canonical state, evidence and audit trail for one reservation."""
    from deeptutor.services.llm import reconciliation

    _require_admin_caller()
    window = _window(period, start, end)
    try:
        return await asyncio.to_thread(
            reconciliation.detail,
            _request("", window),
            reservation_id,
            owner_id=owner_id.strip(),
        )
    except reconciliation.ReservationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@admin_router.post("/reconciliation/{reservation_id}")
async def reconcile_reservation(reservation_id: str, body: ReconcileBody) -> dict[str, Any]:
    """Apply one narrowly scoped operator decision, transactionally.

    No action here can edit consumed tokens, and capacity is only released when
    the canonical ledger shows no proof of dispatch.
    """
    from deeptutor.multi_user.context import get_current_user
    from deeptutor.services.llm import reconciliation

    _require_admin_caller()
    actor = get_current_user()
    if not body.owner_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="owner_id is required: reconciliation targets one account's ledger",
        )
    try:
        result = await asyncio.to_thread(
            reconciliation.reconcile,
            owner_id=body.owner_id.strip(),
            reservation_id=reservation_id,
            action=body.action,
            actor_id=str(actor.id),
            actor_username=str(actor.username),
            reason_code=body.reason_code,
            idempotency_key=body.idempotency_key,
            justification=body.justification,
            evidence_ref=body.evidence_ref,
        )
    except reconciliation.ReservationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except reconciliation.ReconciliationRejected as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "allowed_actions": list(exc.allowed)},
        ) from None
    return result


__all__ = ["admin_router", "router"]
