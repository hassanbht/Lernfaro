"""Product entitlement domain model.

An entitlement grants one account access to the features of one plan for a
bounded period. It is the only object that answers "may this account use this
paid feature", and it is always addressed by the account's stable id — never by
a username, e-mail address or anything else a customer can rename.

The stored status is the operator/provider decision (``pending``, ``active``,
``cancelled``, ``revoked``). The *effective* status is derived for a given
instant and additionally reports ``expired``; nothing has to run a scheduler
for an entitlement to stop granting access.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

StoredStatus = Literal["pending", "active", "cancelled", "revoked"]
EffectiveStatus = Literal["pending", "active", "expired", "cancelled", "revoked"]
Renewal = Literal["none", "manual", "auto"]
Source = Literal["admin-grant", "provider", "migration"]

STORED_STATUSES: frozenset[str] = frozenset({"pending", "active", "cancelled", "revoked"})
RENEWALS: frozenset[str] = frozenset({"none", "manual", "auto"})
SOURCES: frozenset[str] = frozenset({"admin-grant", "provider", "migration"})

#: Only these transitions are legal. ``revoked`` is terminal: an administrative
#: mistake is corrected by granting a new entitlement, never by reviving a
#: revoked one, so the audit trail stays unambiguous.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"active", "cancelled", "revoked"}),
    "active": frozenset({"cancelled", "revoked"}),
    "cancelled": frozenset({"revoked"}),
    "revoked": frozenset(),
}

#: Statuses that still grant access (subject to the time window).
GRANTING_STATUSES: frozenset[str] = frozenset({"active"})


class EntitlementError(RuntimeError):
    """Base class for entitlement failures."""


class EntitlementNotFound(EntitlementError):
    """No entitlement with that id is recorded for the account."""


class EntitlementConflict(EntitlementError):
    """The request contradicts an existing record or a lifecycle rule."""


class EntitlementValidationError(EntitlementError, ValueError):
    """Submitted entitlement data is not well formed."""


class EntitlementStorageError(EntitlementError):
    """Stored entitlement data exists but cannot be read safely."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def parse_moment(value: Any) -> datetime | None:
    """Parse a stored/ISO timestamp into an aware UTC datetime.

    Naive input is treated as UTC: every writer in this package stores UTC, so
    a missing offset is a legacy artefact rather than local time.
    """
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if text.endswith(("Z", "z")):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise EntitlementValidationError(f"Invalid timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def new_entitlement_id() -> str:
    return f"ent_{uuid4().hex}"


@dataclass(frozen=True, slots=True)
class Entitlement:
    id: str
    user_id: str
    plan_id: str
    features: tuple[str, ...] = ()
    status: StoredStatus = "active"
    starts_at: datetime | None = None
    expires_at: datetime | None = None
    renewal: Renewal = "none"
    cancel_at_period_end: bool = False
    cancelled_at: datetime | None = None
    revoked_at: datetime | None = None
    source: Source = "admin-grant"
    provider_event_id: str = ""
    note: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def effective_status(self, now: datetime | None = None) -> EffectiveStatus:
        """Derive the status that actually governs access at ``now``."""
        moment = now or utc_now()
        if self.status == "revoked":
            return "revoked"
        if self.status == "cancelled":
            return "cancelled"
        if self.starts_at is not None and self.starts_at > moment:
            return "pending"
        if self.expires_at is not None and self.expires_at <= moment:
            return "expired"
        return "active"

    def is_active(self, now: datetime | None = None) -> bool:
        return self.effective_status(now) in GRANTING_STATUSES

    def grants(self, feature: str, now: datetime | None = None) -> bool:
        return self.is_active(now) and str(feature) in self.features

    def with_transition(self, status: str, now: datetime | None = None) -> "Entitlement":
        """Validate ``status`` against the state machine and apply it."""
        target = str(status)
        if target not in STORED_STATUSES:
            raise EntitlementValidationError(f"Unknown entitlement status: {target!r}")
        if target == self.status:
            return replace(self, updated_at=now or utc_now())
        allowed = ALLOWED_TRANSITIONS.get(self.status, frozenset())
        if target not in allowed:
            raise EntitlementConflict(
                f"An entitlement cannot go from {self.status!r} to {target!r}."
            )
        moment = now or utc_now()
        updated = replace(self, status=target, updated_at=moment)  # type: ignore[arg-type]
        if target == "cancelled":
            updated = replace(updated, cancelled_at=moment)
        elif target == "revoked":
            updated = replace(updated, revoked_at=moment)
        return updated

    # ── serialisation ────────────────────────────────────────────────────────

    def to_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "plan_id": self.plan_id,
            "features": list(self.features),
            "status": self.status,
            "starts_at": iso(self.starts_at) if self.starts_at else None,
            "expires_at": iso(self.expires_at) if self.expires_at else None,
            "renewal": self.renewal,
            "cancel_at_period_end": bool(self.cancel_at_period_end),
            "cancelled_at": iso(self.cancelled_at) if self.cancelled_at else None,
            "revoked_at": iso(self.revoked_at) if self.revoked_at else None,
            "source": self.source,
            "provider_event_id": self.provider_event_id,
            "note": self.note,
            "created_at": iso(self.created_at) if self.created_at else None,
            "updated_at": iso(self.updated_at) if self.updated_at else None,
        }

    @classmethod
    def from_record(cls, data: Any, *, expected_user_id: str | None = None) -> "Entitlement":
        if not isinstance(data, dict):
            raise EntitlementStorageError("An entitlement record must be a JSON object")
        entitlement_id = str(data.get("id") or "")
        user_id = str(data.get("user_id") or "")
        plan_id = str(data.get("plan_id") or "")
        if not entitlement_id or not user_id or not plan_id:
            raise EntitlementStorageError("An entitlement record is missing id/user_id/plan_id")
        if expected_user_id is not None and user_id != expected_user_id:
            raise EntitlementStorageError(
                "An entitlement record was stored under the wrong account file"
            )
        status = str(data.get("status") or "")
        if status not in STORED_STATUSES:
            raise EntitlementStorageError(f"Stored entitlement status is invalid: {status!r}")
        renewal = str(data.get("renewal") or "none")
        if renewal not in RENEWALS:
            raise EntitlementStorageError(f"Stored renewal is invalid: {renewal!r}")
        source = str(data.get("source") or "admin-grant")
        if source not in SOURCES:
            raise EntitlementStorageError(f"Stored entitlement source is invalid: {source!r}")
        raw_features = data.get("features")
        if raw_features is None:
            features: tuple[str, ...] = ()
        elif isinstance(raw_features, list):
            features = tuple(str(item).strip() for item in raw_features if str(item).strip())
        else:
            raise EntitlementStorageError("Stored entitlement features must be a list")
        return cls(
            id=entitlement_id,
            user_id=user_id,
            plan_id=plan_id,
            features=features,
            status=status,  # type: ignore[arg-type]
            starts_at=parse_moment(data.get("starts_at")),
            expires_at=parse_moment(data.get("expires_at")),
            renewal=renewal,  # type: ignore[arg-type]
            cancel_at_period_end=bool(data.get("cancel_at_period_end")),
            cancelled_at=parse_moment(data.get("cancelled_at")),
            revoked_at=parse_moment(data.get("revoked_at")),
            source=source,  # type: ignore[arg-type]
            provider_event_id=str(data.get("provider_event_id") or ""),
            note=str(data.get("note") or ""),
            created_at=parse_moment(data.get("created_at")),
            updated_at=parse_moment(data.get("updated_at")),
        )

    def public_dict(
        self,
        *,
        now: datetime | None = None,
        plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Customer-safe view: no store paths, no internal identifiers beyond ids."""
        moment = now or utc_now()
        payload: dict[str, Any] = {
            "id": self.id,
            "plan_id": self.plan_id,
            "features": list(self.features),
            "status": self.effective_status(moment),
            "starts_at": iso(self.starts_at) if self.starts_at else None,
            "expires_at": iso(self.expires_at) if self.expires_at else None,
            "renewal": self.renewal,
            "cancel_at_period_end": bool(self.cancel_at_period_end),
            "cancelled_at": iso(self.cancelled_at) if self.cancelled_at else None,
            "source": self.source,
        }
        if plan is not None:
            payload["plan"] = plan
        return payload


def build_entitlement(
    *,
    user_id: str,
    plan_id: str,
    features: tuple[str, ...] | list[str],
    starts_at: datetime,
    expires_at: datetime | None,
    renewal: str = "none",
    source: str = "admin-grant",
    provider_event_id: str = "",
    note: str = "",
    status: str = "active",
    now: datetime | None = None,
) -> Entitlement:
    """Construct a validated entitlement.

    ``status="active"`` with a future ``starts_at`` is legal and reports
    ``pending`` until that instant, so a scheduled activation needs no job.
    """
    moment = now or utc_now()
    if status not in STORED_STATUSES:
        raise EntitlementValidationError(f"Unknown entitlement status: {status!r}")
    if renewal not in RENEWALS:
        raise EntitlementValidationError(f"Unknown renewal mode: {renewal!r}")
    if source not in SOURCES:
        raise EntitlementValidationError(f"Unknown entitlement source: {source!r}")
    if expires_at is not None and expires_at <= starts_at:
        raise EntitlementValidationError("An entitlement must expire after it starts.")
    return Entitlement(
        id=new_entitlement_id(),
        user_id=user_id,
        plan_id=plan_id,
        features=tuple(str(feature) for feature in features),
        status=status,  # type: ignore[arg-type]
        starts_at=starts_at,
        expires_at=expires_at,
        renewal=renewal,  # type: ignore[arg-type]
        source=source,  # type: ignore[arg-type]
        provider_event_id=provider_event_id,
        note=note,
        created_at=moment,
        updated_at=moment,
    )
