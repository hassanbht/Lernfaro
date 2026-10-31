"""Commerce router — plan catalog, subscription state, admin grants, webhooks.

Three routers with deliberately different trust:

* ``router`` — authenticated customer surface (own catalog and own records).
  It is included with ``require_auth`` only, *not* ``require_learning_surface``:
  a restricted learning account still owns its subscription and must be able to
  read it.
* ``admin_router`` — administrator-only entitlement operations, each of which
  requires an explicit reason and is written to the audit log.
* ``webhook_router`` — public provider callback. It never trusts the body: an
  unknown provider is refused and a registered one must verify the request
  before any entitlement is written. With no provider registered (the current
  state) every callback is rejected.

Account identity always comes from the authenticated token. A ``user_id`` in a
request body is only ever honoured on the admin router, where
``require_admin`` has already run.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from deeptutor.api.routers.auth import require_admin, require_auth
from deeptutor.commerce import catalog as catalog_module
from deeptutor.commerce import service
from deeptutor.commerce.catalog import CatalogError, load_catalog
from deeptutor.commerce.checkout import (
    CheckoutRejected,
    CheckoutUnavailable,
    checkout_availability,
    handle_provider_event,
    start_checkout,
)
from deeptutor.commerce.models import (
    EntitlementConflict,
    EntitlementNotFound,
    EntitlementStorageError,
    EntitlementValidationError,
)
from deeptutor.multi_user.audit import read_admin_actions
from deeptutor.multi_user.identity import get_user_by_id
from deeptutor.services.auth import TokenPayload

logger = logging.getLogger(__name__)

router = APIRouter()
admin_router = APIRouter()
webhook_router = APIRouter()

_SLUG_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
#: Interface locales the catalog may be displayed in. An unknown value is
#: dropped rather than echoed back, so the response stays bounded.
DISPLAY_LOCALES: frozenset[str] = frozenset(
    {"en", "fa-IR", "de-AT", "de", "zh", "fr", "uk", "pl"}
)


def _clean_locale(raw: str | None) -> str | None:
    value = str(raw or "").strip()
    if not value or len(value) > 16:
        return None
    normalized = value.replace("_", "-")
    if normalized in DISPLAY_LOCALES:
        return normalized
    base = normalized.split("-")[0].lower()
    for candidate in DISPLAY_LOCALES:
        if candidate.lower() == normalized.lower():
            return candidate
    return base if base in {"en", "de", "zh", "fr", "uk", "pl"} else None


def _raise_for(exc: Exception) -> None:
    """Map a domain failure to a safe HTTP response."""
    if isinstance(exc, service.PlanUnknown):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "unknown-plan", "message": str(exc)},
        ) from exc
    if isinstance(exc, EntitlementValidationError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid-entitlement", "message": str(exc)},
        ) from exc
    if isinstance(exc, service.CatalogNotConfigured):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "catalog-unconfigured", "message": str(exc)},
        ) from exc
    if isinstance(exc, service.DuplicateEntitlement):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "entitlement-exists", "message": str(exc)},
        ) from exc
    if isinstance(exc, EntitlementConflict):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "transition-refused", "message": str(exc)},
        ) from exc
    if isinstance(exc, EntitlementNotFound):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "entitlement-not-found", "message": str(exc)},
        ) from exc
    if isinstance(exc, EntitlementStorageError):
        # Paid state that cannot be read is an outage, not "no entitlement".
        logger.error("Entitlement storage failure: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "entitlement-storage-unavailable",
                "message": "Subscription records are temporarily unavailable.",
            },
        ) from exc
    raise exc


class CheckoutRequest(BaseModel):
    plan_id: str = Field(min_length=1, max_length=64)
    locale: str | None = Field(default=None, max_length=16)

    @field_validator("plan_id")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError("plan_id must be a lowercase slug")
        return value


class GrantRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)
    plan_id: str = Field(min_length=1, max_length=64)
    starts_at: str | None = Field(default=None, max_length=40)
    expires_at: str | None = Field(default=None, max_length=40)
    period_days: int | None = Field(default=None, ge=1, le=service.MAX_PERIOD_DAYS)
    renewal: str = Field(default="none", max_length=16)
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("plan_id")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError("plan_id must be a lowercase slug")
        return value

    @field_validator("renewal")
    @classmethod
    def _renewal(cls, value: str) -> str:
        if value not in {"none", "manual", "auto"}:
            raise ValueError("renewal must be one of none, manual, auto")
        return value

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("reason must contain at least 3 characters")
        return cleaned


class RevokeRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("reason must contain at least 3 characters")
        return cleaned


class CancelRequest(RevokeRequest):
    at_period_end: bool = True


class RenewRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)
    expires_at: str = Field(min_length=1, max_length=40)
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("reason must contain at least 3 characters")
        return cleaned


# ── customer surface ─────────────────────────────────────────────────────────


@router.get("/catalog")
async def get_catalog(
    locale: str | None = None,
    _: TokenPayload | None = Depends(require_auth),
) -> dict[str, Any]:
    """Approved plans and whether purchasing is open.

    ``configured: false`` with an empty plan list is the honest answer while no
    prices or terms exist — the client shows a "not yet available" state.
    """
    display_locale = _clean_locale(locale)
    try:
        plan_catalog = load_catalog()
        catalog_error = None
    except CatalogError as exc:
        plan_catalog = catalog_module.EMPTY_CATALOG
        catalog_error = str(exc)
    available, reason = checkout_availability(plan_catalog)
    payload = plan_catalog.public_dict(display_locale)
    payload["checkout"] = {"available": available, "reason": reason or None}
    payload["catalog_error"] = catalog_error
    return payload


@router.get("/me")
async def get_my_subscription(
    locale: str | None = None,
    current: TokenPayload | None = Depends(require_auth),
) -> dict[str, Any]:
    """The caller's own entitlement state. Never another account's."""
    account_id = _account_id(current)
    try:
        return service.customer_snapshot(account_id, locale=_clean_locale(locale))
    except EntitlementStorageError as exc:
        _raise_for(exc)
    raise AssertionError("unreachable")  # pragma: no cover


@router.post("/checkout")
async def create_checkout(
    body: CheckoutRequest,
    current: TokenPayload | None = Depends(require_auth),
) -> dict[str, Any]:
    """Start a hosted checkout. Closed until a provider is approved."""
    account_id = _account_id(current)
    try:
        session = start_checkout(
            account_id=account_id,
            plan_id=body.plan_id,
            locale=_clean_locale(body.locale),
        )
    except CheckoutUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    return {
        "provider": session.provider,
        "session_id": session.session_id,
        "redirect_url": session.redirect_url,
    }


def _account_id(current: TokenPayload | None) -> str:
    account_id = str(getattr(current, "user_id", "") or "")
    if not account_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "unauthenticated", "message": "Not authenticated"},
        )
    return account_id


# ── administrator surface ────────────────────────────────────────────────────


@admin_router.get("/entitlements")
async def list_entitlements(
    query: str = "",
    limit: int = 50,
    offset: int = 0,
    locale: str | None = None,
    _: TokenPayload = Depends(require_admin),
) -> dict[str, Any]:
    """Accounts with their entitlement state, for the admin console."""
    return service.admin_directory(
        query=query,
        limit=limit,
        offset=offset,
        locale=_clean_locale(locale),
    )


@admin_router.get("/audit")
async def list_commerce_audit(
    user_id: str | None = None,
    limit: int = 50,
    _: TokenPayload = Depends(require_admin),
) -> dict[str, Any]:
    """Recent privileged commerce actions, newest first."""
    return {
        "entries": read_admin_actions(
            prefix="commerce.",
            target_user_id=user_id or None,
            limit=limit,
        )
    }


@admin_router.post("/entitlements", status_code=status.HTTP_201_CREATED)
async def grant_entitlement(
    body: GrantRequest,
    _: TokenPayload = Depends(require_admin),
) -> dict[str, Any]:
    """Grant a plan to one account. Requires an approved plan and a reason."""
    _require_account(body.user_id)
    try:
        record = service.grant_manual(
            user_id=body.user_id,
            plan_id=body.plan_id,
            starts_at=body.starts_at,
            expires_at=body.expires_at,
            period_days=body.period_days,
            renewal=body.renewal,
            reason=body.reason,
        )
    except (EntitlementValidationError, EntitlementConflict, EntitlementNotFound) as exc:
        _raise_for(exc)
    except service.CatalogNotConfigured as exc:
        _raise_for(exc)
    return {"entitlement": record.public_dict()}


@admin_router.post("/entitlements/{entitlement_id}/revoke")
async def revoke_entitlement(
    entitlement_id: str,
    body: RevokeRequest,
    _: TokenPayload = Depends(require_admin),
) -> dict[str, Any]:
    _require_account(body.user_id)
    try:
        record = service.revoke(
            user_id=body.user_id, entitlement_id=entitlement_id, reason=body.reason
        )
    except (EntitlementValidationError, EntitlementConflict, EntitlementNotFound) as exc:
        _raise_for(exc)
    return {"entitlement": record.public_dict()}


@admin_router.post("/entitlements/{entitlement_id}/cancel")
async def cancel_entitlement(
    entitlement_id: str,
    body: CancelRequest,
    _: TokenPayload = Depends(require_admin),
) -> dict[str, Any]:
    _require_account(body.user_id)
    try:
        record = service.cancel(
            user_id=body.user_id,
            entitlement_id=entitlement_id,
            at_period_end=body.at_period_end,
            reason=body.reason,
        )
    except (EntitlementValidationError, EntitlementConflict, EntitlementNotFound) as exc:
        _raise_for(exc)
    return {"entitlement": record.public_dict()}


@admin_router.post("/entitlements/{entitlement_id}/renew")
async def renew_entitlement(
    entitlement_id: str,
    body: RenewRequest,
    _: TokenPayload = Depends(require_admin),
) -> dict[str, Any]:
    _require_account(body.user_id)
    try:
        record = service.renew(
            user_id=body.user_id,
            entitlement_id=entitlement_id,
            expires_at=body.expires_at,
            reason=body.reason,
        )
    except (EntitlementValidationError, EntitlementConflict, EntitlementNotFound) as exc:
        _raise_for(exc)
    return {"entitlement": record.public_dict()}


def _require_account(user_id: str) -> None:
    """Refuse an entitlement for an account that does not exist."""
    if get_user_by_id(str(user_id or "")) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "unknown-account", "message": "No such account."},
        )


# ── provider callbacks ───────────────────────────────────────────────────────


@webhook_router.post("/webhooks/{provider_id}")
async def provider_webhook(provider_id: str, request: Request) -> dict[str, Any]:
    """Reconcile one payment-provider callback.

    Unauthenticated by design (providers cannot hold a session cookie) and
    therefore signature-verified by the registered provider. Nothing in the
    request body is trusted before that verification succeeds.
    """
    body = await request.body()
    headers = {key.lower(): value for key, value in request.headers.items()}
    try:
        return handle_provider_event(provider_id, headers=headers, body=body)
    except CheckoutRejected as exc:
        logger.warning("Rejected %s payment event: %s", provider_id, exc.code)
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
