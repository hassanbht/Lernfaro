"""Entitlement operations: granting, lifecycle, and the feature gate.

Every function here is server-side authority. Nothing in this module accepts a
plan, a price, a status or an expiry from the caller's request body without
validating it against the operator catalog and the stored record.

Two deliberate properties:

* **Account-scoped by construction.** Records are stored per stable account id,
  so one account cannot address another account's entitlements by supplying a
  different id: the store is addressed with the authenticated id.
* **Fail closed.** :func:`evaluate_feature` returns "denied" when entitlement
  data cannot be read, rather than assuming an unpaid account is fine.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import logging
from typing import Any

from deeptutor.multi_user.audit import log_admin_action

from .catalog import CatalogError, Plan, PlanCatalog, load_catalog
from .models import (
    Entitlement,
    EntitlementConflict,
    EntitlementError,
    EntitlementNotFound,
    EntitlementStorageError,
    EntitlementValidationError,
    build_entitlement,
    parse_moment,
    utc_now,
)
from .store import mutate_entitlements, read_entitlements, stored_account_ids

logger = logging.getLogger(__name__)

DEFAULT_PERIOD_DAYS = 30
MAX_PERIOD_DAYS = 3660


class CatalogNotConfigured(EntitlementError):
    """No plan catalog exists, so there is no plan that may be granted."""


class PlanUnknown(EntitlementValidationError):
    """The requested plan is not in the operator catalog."""


class DuplicateEntitlement(EntitlementConflict):
    """The account already holds this plan for an overlapping period."""


@dataclass(frozen=True, slots=True)
class FeatureDecision:
    feature: str
    allowed: bool
    #: ``allowed`` | ``not-enforced`` | ``entitlement-required`` |
    #: ``entitlements-unavailable`` | ``configuration-unavailable``
    reason: str


def _audit(action: str, *, target_user_id: str, summary: dict[str, Any]) -> None:
    """Record a privileged change; auditing never breaks the operation."""
    try:
        log_admin_action(action, target_user_id=target_user_id, summary=summary)
    except Exception:  # pragma: no cover - defensive
        logger.warning("Could not record the commerce audit event %s", action, exc_info=True)


def _catalog_or_raise() -> PlanCatalog:
    try:
        catalog = load_catalog()
    except CatalogError as exc:
        raise CatalogNotConfigured(str(exc)) from exc
    if not catalog.configured:
        raise CatalogNotConfigured(
            "No plan catalog is configured, so no plan can be granted yet."
        )
    return catalog


def _require_plan(catalog: PlanCatalog, plan_id: str) -> Plan:
    plan = catalog.find(plan_id)
    if plan is None:
        raise PlanUnknown(f"Unknown plan: {plan_id!r}")
    return plan


def _normalize_reason(reason: str | None) -> str:
    text = " ".join(str(reason or "").split())
    if not text:
        raise EntitlementValidationError("A reason is required for this change.")
    if len(text) > 500:
        raise EntitlementValidationError("The reason must be 500 characters or fewer.")
    return text


def _bounded_period(starts_at: datetime, expires_at: datetime | None) -> datetime:
    if expires_at is None:
        # Subscriptions in this phase are always time-bounded: an entitlement
        # with no expiry would be an untracked perpetual grant.
        raise EntitlementValidationError("An entitlement needs an expiry date.")
    if expires_at <= starts_at:
        raise EntitlementValidationError("The expiry must be after the start.")
    if expires_at - starts_at > timedelta(days=MAX_PERIOD_DAYS):
        raise EntitlementValidationError(
            f"An entitlement cannot run longer than {MAX_PERIOD_DAYS} days."
        )
    return expires_at


def account_entitlements(user_id: str) -> list[Entitlement]:
    return read_entitlements(user_id)


def account_features(user_id: str, *, now: datetime | None = None) -> set[str]:
    moment = now or utc_now()
    features: set[str] = set()
    for entitlement in read_entitlements(user_id):
        if entitlement.is_active(moment):
            features.update(entitlement.features)
    return features


def plan_display(catalog: PlanCatalog, plan_id: str, locale: str | None = None) -> dict[str, Any]:
    plan = catalog.find(plan_id)
    if plan is None:
        return {"id": plan_id, "name": plan_id, "description": "", "features": [], "price": None}
    return plan.public_dict(locale)


def customer_snapshot(
    user_id: str, *, locale: str | None = None, now: datetime | None = None
) -> dict[str, Any]:
    """Everything the subscription page needs, and nothing it must not see."""
    moment = now or utc_now()
    try:
        catalog = load_catalog()
        catalog_error = ""
    except CatalogError as exc:
        catalog = PlanCatalog(configured=False)
        catalog_error = str(exc)
    entitlements = read_entitlements(user_id)
    ordered = sorted(
        entitlements,
        key=lambda item: (item.starts_at or moment),
        reverse=True,
    )
    active = [item for item in ordered if item.is_active(moment)]
    features: set[str] = set()
    for item in active:
        features.update(item.features)
    return {
        "account_id": user_id,
        "catalog_configured": catalog.configured,
        "catalog_error": catalog_error or None,
        "currency": catalog.currency or None,
        "entitlements": [
            item.public_dict(now=moment, plan=plan_display(catalog, item.plan_id, locale))
            for item in ordered
        ],
        "active_plan_ids": [item.plan_id for item in active],
        "features": sorted(features),
        "enforcement": {
            "enabled": bool(catalog.enforcement_enabled),
            "features": sorted(catalog.enforced_features),
        },
    }


def grant_manual(
    *,
    user_id: str,
    plan_id: str,
    starts_at: datetime | None = None,
    expires_at: datetime | None = None,
    period_days: int | None = None,
    renewal: str = "none",
    reason: str,
    now: datetime | None = None,
) -> Entitlement:
    """Grant a plan by administrative decision, with a recorded reason."""
    moment = now or utc_now()
    catalog = _catalog_or_raise()
    plan = _require_plan(catalog, plan_id)
    note = _normalize_reason(reason)
    start = parse_moment(starts_at) or moment
    end = parse_moment(expires_at)
    if end is None:
        days = DEFAULT_PERIOD_DAYS if period_days is None else int(period_days)
        if days <= 0 or days > MAX_PERIOD_DAYS:
            raise EntitlementValidationError(
                f"period_days must be between 1 and {MAX_PERIOD_DAYS}"
            )
        end = start + timedelta(days=days)
    _bounded_period(start, end)

    def apply(current: list[Entitlement]) -> list[Entitlement]:
        for existing in current:
            if existing.plan_id != plan_id or not existing.is_active(moment):
                continue
            raise DuplicateEntitlement(
                f"This account already holds an active '{plan_id}' entitlement."
            )
        record = build_entitlement(
            user_id=user_id,
            plan_id=plan_id,
            features=plan.features,
            starts_at=start,
            expires_at=end,
            renewal=renewal,
            source="admin-grant",
            note=note,
            now=moment,
        )
        return [*current, record]

    updated = mutate_entitlements(user_id, apply)
    record = updated[-1]
    _audit(
        "commerce.entitlement.grant",
        target_user_id=user_id,
        summary={
            "entitlement_id": record.id,
            "plan_id": record.plan_id,
            "starts_at": record.to_record()["starts_at"],
            "expires_at": record.to_record()["expires_at"],
            "reason": note,
        },
    )
    return record


def _find_index(records: list[Entitlement], entitlement_id: str) -> int:
    for index, record in enumerate(records):
        if record.id == entitlement_id:
            return index
    raise EntitlementNotFound(f"No entitlement {entitlement_id!r} for this account.")


def revoke(
    *, user_id: str, entitlement_id: str, reason: str, now: datetime | None = None
) -> Entitlement:
    moment = now or utc_now()
    note = _normalize_reason(reason)

    def apply(current: list[Entitlement]) -> list[Entitlement]:
        index = _find_index(current, entitlement_id)
        current[index] = current[index].with_transition("revoked", moment)
        return current

    updated = mutate_entitlements(user_id, apply)
    record = updated[_find_index(updated, entitlement_id)]
    _audit(
        "commerce.entitlement.revoke",
        target_user_id=user_id,
        summary={
            "entitlement_id": record.id,
            "plan_id": record.plan_id,
            "previous_status": "active",
            "reason": note,
        },
    )
    return record


def cancel(
    *,
    user_id: str,
    entitlement_id: str,
    at_period_end: bool,
    reason: str,
    now: datetime | None = None,
) -> Entitlement:
    moment = now or utc_now()
    note = _normalize_reason(reason)

    def apply(current: list[Entitlement]) -> list[Entitlement]:
        index = _find_index(current, entitlement_id)
        record = current[index]
        if at_period_end:
            if record.expires_at is None:
                raise EntitlementConflict(
                    "An entitlement without an expiry cannot be cancelled at period end."
                )
            if not record.is_active(moment):
                raise EntitlementConflict("Only an active entitlement can be cancelled.")
            current[index] = replace(
                record,
                cancel_at_period_end=True,
                renewal="none",
                updated_at=moment,
            )
            return current
        current[index] = record.with_transition("cancelled", moment)
        return current

    updated = mutate_entitlements(user_id, apply)
    record = updated[_find_index(updated, entitlement_id)]
    _audit(
        "commerce.entitlement.cancel",
        target_user_id=user_id,
        summary={
            "entitlement_id": record.id,
            "plan_id": record.plan_id,
            "at_period_end": bool(at_period_end),
            "reason": note,
        },
    )
    return record


def renew(
    *,
    user_id: str,
    entitlement_id: str,
    expires_at: datetime,
    reason: str,
    now: datetime | None = None,
) -> Entitlement:
    """Extend one entitlement's expiry (the renewal transition)."""
    moment = now or utc_now()
    note = _normalize_reason(reason)
    new_expiry = parse_moment(expires_at)
    if new_expiry is None:
        raise EntitlementValidationError("A renewal needs a new expiry date.")

    def apply(current: list[Entitlement]) -> list[Entitlement]:
        index = _find_index(current, entitlement_id)
        record = current[index]
        if record.status == "revoked":
            raise EntitlementConflict("A revoked entitlement cannot be renewed.")
        if record.status == "cancelled":
            raise EntitlementConflict("A cancelled entitlement cannot be renewed.")
        current_expiry = record.expires_at
        if current_expiry is not None and new_expiry <= current_expiry:
            raise EntitlementConflict(
                "A renewal must extend the expiry beyond the current one."
            )
        starts_at = record.starts_at or moment
        _bounded_period(starts_at, new_expiry)
        current[index] = replace(
            record,
            expires_at=new_expiry,
            cancel_at_period_end=False,
            status="active",
            renewal="manual" if record.renewal == "none" else record.renewal,
            updated_at=moment,
        )
        return current

    updated = mutate_entitlements(user_id, apply)
    record = updated[_find_index(updated, entitlement_id)]
    _audit(
        "commerce.entitlement.renew",
        target_user_id=user_id,
        summary={
            "entitlement_id": record.id,
            "plan_id": record.plan_id,
            "expires_at": record.to_record()["expires_at"],
            "reason": note,
        },
    )
    return record


def record_provider_activation(
    *,
    user_id: str,
    plan_id: str,
    provider_event_id: str,
    starts_at: datetime | None = None,
    expires_at: datetime | None = None,
    reason: str,
    now: datetime | None = None,
) -> Entitlement:
    """Activate a plan from a *verified* provider event.

    Only :mod:`deeptutor.commerce.checkout` calls this, and only after a
    registered provider has verified the event's signature. The provider event
    id makes the write idempotent: replaying the same event returns the record
    that already exists instead of extending access twice.
    """
    moment = now or utc_now()
    event_id = str(provider_event_id or "").strip()
    if not event_id:
        raise EntitlementValidationError("A provider activation needs an event id.")
    catalog = _catalog_or_raise()
    plan = _require_plan(catalog, plan_id)
    note = _normalize_reason(reason)
    start = parse_moment(starts_at) or moment
    end = parse_moment(expires_at) or (start + timedelta(days=DEFAULT_PERIOD_DAYS))
    _bounded_period(start, end)

    def apply(current: list[Entitlement]) -> list[Entitlement]:
        for existing in current:
            if existing.provider_event_id and existing.provider_event_id == event_id:
                return current
        for existing in current:
            if existing.plan_id == plan_id and existing.is_active(moment):
                raise DuplicateEntitlement(
                    f"This account already holds an active '{plan_id}' entitlement."
                )
        record = build_entitlement(
            user_id=user_id,
            plan_id=plan_id,
            features=plan.features,
            starts_at=start,
            expires_at=end,
            renewal="auto",
            source="provider",
            provider_event_id=event_id,
            note=note,
            now=moment,
        )
        return [*current, record]

    updated = mutate_entitlements(user_id, apply)
    for record in updated:
        if record.provider_event_id == event_id:
            _audit(
                "commerce.entitlement.provider-activation",
                target_user_id=user_id,
                summary={
                    "entitlement_id": record.id,
                    "plan_id": record.plan_id,
                    "provider_event_id": event_id,
                },
            )
            return record
    raise EntitlementStorageError("The provider activation was not persisted.")  # pragma: no cover


def evaluate_feature(
    user_id: str,
    feature: str,
    *,
    now: datetime | None = None,
    catalog: PlanCatalog | None = None,
) -> FeatureDecision:
    """Server-side gate for an entitlement-protected capability.

    Default posture: a feature is gated only when the operator catalog lists it
    under ``enforcement.features`` *and* turns enforcement on. With no catalog
    (the state of this repository), every feature is unlimited, exactly as
    before this phase — attaching the gate does not quietly revoke access.
    """
    feature_id = str(feature or "").strip()
    moment = now or utc_now()
    if not feature_id:
        return FeatureDecision(feature=feature_id, allowed=False, reason="unknown-feature")
    try:
        active_catalog = catalog if catalog is not None else load_catalog()
    except CatalogError:
        return FeatureDecision(
            feature=feature_id, allowed=False, reason="configuration-unavailable"
        )
    if (
        not active_catalog.enforcement_enabled
        or feature_id not in active_catalog.enforced_features
    ):
        return FeatureDecision(feature=feature_id, allowed=True, reason="not-enforced")
    try:
        granted = account_features(user_id, now=moment)
    except EntitlementStorageError:
        # Paid state that cannot be verified must never be treated as paid.
        return FeatureDecision(
            feature=feature_id, allowed=False, reason="entitlements-unavailable"
        )
    if feature_id in granted:
        return FeatureDecision(feature=feature_id, allowed=True, reason="allowed")
    return FeatureDecision(feature=feature_id, allowed=False, reason="entitlement-required")


def admin_directory(
    *,
    query: str = "",
    limit: int = 50,
    offset: int = 0,
    now: datetime | None = None,
    locale: str | None = None,
) -> dict[str, Any]:
    """Accounts plus their entitlement state, for the admin console.

    Reads are per account, so a single unreadable document is reported on that
    row instead of failing the whole page.
    """
    from deeptutor.services.auth import list_users

    moment = now or utc_now()
    bounded_limit = max(1, min(int(limit), 200))
    bounded_offset = max(0, int(offset))
    needle = str(query or "").strip().lower()
    try:
        catalog = load_catalog()
    except CatalogError as exc:
        catalog = PlanCatalog(configured=False)
        catalog_error = str(exc)
    else:
        catalog_error = ""

    accounts: list[dict[str, Any]] = []
    for record in list_users():
        account_id = str(record.get("id") or "")
        username = str(record.get("username") or "")
        if not account_id:
            continue
        if needle and needle not in username.lower() and needle not in account_id.lower():
            continue
        accounts.append(
            {
                "id": account_id,
                "username": username,
                "role": str(record.get("role") or "user"),
                "disabled": bool(record.get("disabled")),
                "created_at": str(record.get("created_at") or ""),
            }
        )
    accounts.sort(key=lambda item: item["username"].lower())
    total = len(accounts)
    window = accounts[bounded_offset : bounded_offset + bounded_limit]

    rows: list[dict[str, Any]] = []
    for account in window:
        try:
            entitlements = read_entitlements(account["id"])
            error = None
        except EntitlementStorageError as exc:
            entitlements = []
            error = str(exc)
        rows.append(
            {
                **account,
                "error": error,
                "entitlements": [
                    item.public_dict(
                        now=moment, plan=plan_display(catalog, item.plan_id, locale)
                    )
                    for item in sorted(
                        entitlements, key=lambda item: item.starts_at or moment, reverse=True
                    )
                ],
            }
        )

    return {
        "total": total,
        "limit": bounded_limit,
        "offset": bounded_offset,
        "catalog_configured": catalog.configured,
        "catalog_error": catalog_error or None,
        "plans": [plan.public_dict(locale) for plan in catalog.plans],
        "rows": rows,
        "accounts_with_records": len(stored_account_ids()),
    }
