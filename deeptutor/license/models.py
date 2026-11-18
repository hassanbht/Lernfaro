"""Lernfaro license domain model.

A license is a versioned, Ed25519-signed artifact that binds a customer
organization to an installation and grants a bounded set of software features.
The application verifies licenses with trusted public keys only; private
signing keys never enter a customer installation.

The stored claims are intentionally narrow: organization identity, plan,
expiration, seat ceiling, feature entitlements, deployment type and a grace
period. Provider credentials and AI billing data are never part of a license.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

SCHEMA_VERSION = 1

#: Stable, machine-readable product identifier embedded in every signed license.
#:
#: PHASE 4.54 — the customer-facing brand is now ``Lernfaro``, but this value is
#: deliberately frozen at the pre-migration string. It is a *signed* claim: every
#: license already issued and installed serializes and signs these bytes, so
#: rewriting it would invalidate those licenses for a purely cosmetic reason.
#:
#: Display branding and this identifier are independent surfaces:
#: * :data:`PRODUCT_DISPLAY_NAME` is what customers read.
#: * :data:`PRODUCT` is what ``build_claims`` writes and what signatures cover.
#: * :data:`PRODUCT_ALIASES` is what the verifier accepts.
#:
#: Do not change this without a versioned, explicitly tested license migration.
PRODUCT = "SmartTutor"

#: Customer-facing product name. Never signed and never used for comparison.
PRODUCT_DISPLAY_NAME = "Lernfaro"

#: Product identifiers the verifier accepts.
#:
#: ``SmartTutor`` remains canonical and is the only value ``build_claims`` emits,
#: so pre-migration and post-migration licenses are cryptographically identical.
#: ``Lernfaro`` is accepted additively so a future issuer can adopt the display
#: identity without a schema version bump or a signature-format change.
PRODUCT_ALIASES: frozenset[str] = frozenset({PRODUCT, PRODUCT_DISPLAY_NAME})

#: Deployment types a license may authorize.
Deployment = Literal["self_hosted", "dedicated"]

#: Feature entitlement identifiers. These mirror the real Lernfaro
#: generation / capability surfaces and must not include placeholder or
#: out-of-scope features (avatar, voice, classroom, ...).
FEATURE_ENTITLEMENTS: frozenset[str] = frozenset(
    {"course_factory", "practice_draft", "adaptive_learning", "visual_tutor"}
)

LicenseStatus = Literal[
    "unlicensed",
    "valid",
    "not_yet_valid",
    "expired_grace_period",
    "expired_read_only",
    "invalid_signature",
    "installation_mismatch",
    "seat_limit_reached",
    "unsupported_license_version",
]


class LicenseError(RuntimeError):
    """Base class for license failures."""


class LicenseNotFound(LicenseError):
    """No license is installed."""


class LicenseValidationError(LicenseError, ValueError):
    """A candidate license is not well formed or cannot be trusted."""


class LicenseStorageError(LicenseError):
    """Stored license state exists but cannot be read safely."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def parse_moment(value: Any) -> datetime | None:
    """Parse a stored/ISO timestamp into an aware UTC datetime.

    Naive input is treated as UTC, matching every writer in this package.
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
            raise LicenseValidationError(f"Invalid timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def new_license_id() -> str:
    return f"st_{uuid4().hex}"


@dataclass(frozen=True, slots=True)
class LicenseClaims:
    """The verified claims of a signed license artifact."""

    schema_version: int
    product: str
    license_id: str
    organization_id: str
    organization_name: str
    installation_id: str
    plan: str
    issued_at: datetime
    not_before: datetime | None
    expires_at: datetime | None
    max_users: int
    deployment: Deployment
    features: tuple[str, ...]
    grace_period_days: int
    kid: str | None = None
    not_before_explicit: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "features", tuple(str(f) for f in self.features))
        for feature in self.features:
            if feature not in FEATURE_ENTITLEMENTS:
                raise LicenseValidationError(
                    f"Unknown feature entitlement: {feature!r}"
                )
        if self.schema_version != SCHEMA_VERSION:
            raise LicenseValidationError(
                f"Unsupported license schema version: {self.schema_version!r}"
            )
        if self.product not in PRODUCT_ALIASES:
            raise LicenseValidationError(f"Unknown product: {self.product!r}")
        if not self.organization_id or not self.organization_id.strip():
            raise LicenseValidationError("organization_id is required")
        if not self.installation_id or not self.installation_id.strip():
            raise LicenseValidationError("installation_id is required")
        if not self.plan or not self.plan.strip():
            raise LicenseValidationError("plan is required")
        if self.max_users < 1:
            raise LicenseValidationError("max_users must be at least 1")
        if self.deployment not in {"self_hosted", "dedicated"}:
            raise LicenseValidationError(
                f"Invalid deployment type: {self.deployment!r}"
            )
        if self.grace_period_days < 0:
            raise LicenseValidationError("grace_period_days must be non-negative")
        if self.expires_at is not None and self.expires_at <= self.issued_at:
            raise LicenseValidationError("expires_at must be after issued_at")

    def grants(self, feature: str, now: datetime | None = None) -> bool:
        moment = now or utc_now()
        return str(feature) in self.features and self.is_valid_for(moment)

    def is_valid_for(self, now: datetime | None = None) -> bool:
        """Whether the license is within its signed validity window (ignoring grace)."""
        moment = now or utc_now()
        if self.not_before is not None and moment < self.not_before:
            return False
        if self.expires_at is not None and moment >= self.expires_at:
            return False
        return True

    def to_record(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "product": self.product,
            "license_id": self.license_id,
            "organization_id": self.organization_id,
            "organization_name": self.organization_name,
            "installation_id": self.installation_id,
            "plan": self.plan,
            "issued_at": iso(self.issued_at),
            "not_before": iso(self.not_before) if self.not_before else None,
            "expires_at": iso(self.expires_at) if self.expires_at else None,
            "max_users": self.max_users,
            "deployment": self.deployment,
            "features": list(self.features),
            "grace_period_days": self.grace_period_days,
            "kid": self.kid,
        }

    @classmethod
    def from_record(cls, data: Any) -> "LicenseClaims":
        if not isinstance(data, dict):
            raise LicenseValidationError("A license record must be a JSON object")
        return cls(
            schema_version=int(data.get("schema_version") or 0),
            product=str(data.get("product") or ""),
            license_id=str(data.get("license_id") or ""),
            organization_id=str(data.get("organization_id") or ""),
            organization_name=str(data.get("organization_name") or ""),
            installation_id=str(data.get("installation_id") or ""),
            plan=str(data.get("plan") or ""),
            issued_at=parse_moment(data.get("issued_at")) or utc_now(),
            not_before=parse_moment(data.get("not_before")),
            expires_at=parse_moment(data.get("expires_at")),
            max_users=int(data.get("max_users") or 0),
            deployment=str(data.get("deployment") or "self_hosted"),  # type: ignore[arg-type]
            features=tuple(data.get("features") or []),
            grace_period_days=int(data.get("grace_period_days") or 0),
            kid=str(data.get("kid") or "") or None,
        )


@dataclass(frozen=True, slots=True)
class LicenseRecord:
    """The installed license together with its derived runtime status."""

    claims: LicenseClaims
    status: LicenseStatus
    reason: str = ""
    seats_used: int = 0
    seats_available: int = 0
    verified_at: datetime | None = None

    def public_dict(self, now: datetime | None = None) -> dict[str, Any]:
        """Administrator-safe view: no private keys, no signature material."""
        moment = now or utc_now()
        if self.claims is None:
            return {
                "license_id": "",
                "organization_id": "",
                "organization_name": "",
                "plan": "",
                "deployment": "",
                "status": self.status,
                "reason": self.reason,
                "issued_at": None,
                "not_before": None,
                "expires_at": None,
                "max_users": 0,
                "seats_used": self.seats_used,
                "seats_available": 0,
                "features": [],
                "grace_period_days": 0,
                "valid_until": None,
                "verified_at": iso(self.verified_at) if self.verified_at else None,
            }
        return {
            "license_id": self.claims.license_id,
            "organization_id": self.claims.organization_id,
            "organization_name": self.claims.organization_name,
            "plan": self.claims.plan,
            "deployment": self.claims.deployment,
            "status": self.status,
            "reason": self.reason,
            "issued_at": iso(self.claims.issued_at),
            "not_before": iso(self.claims.not_before) if self.claims.not_before else None,
            "expires_at": iso(self.claims.expires_at) if self.claims.expires_at else None,
            "max_users": self.claims.max_users,
            "seats_used": self.seats_used,
            "seats_available": self.seats_available,
            "features": list(self.claims.features),
            "grace_period_days": self.claims.grace_period_days,
            "valid_until": iso(self.claims.expires_at)
            if self.claims.expires_at
            else None,
            "verified_at": iso(self.verified_at) if self.verified_at else None,
        }


def build_claims(
    *,
    license_id: str,
    organization_id: str,
    organization_name: str,
    installation_id: str,
    plan: str,
    issued_at: datetime,
    not_before: datetime | None,
    expires_at: datetime | None,
    max_users: int,
    deployment: Deployment,
    features: tuple[str, ...] | list[str],
    grace_period_days: int,
    kid: str | None = None,
) -> LicenseClaims:
    """Construct and validate a license claims object."""
    return LicenseClaims(
        schema_version=SCHEMA_VERSION,
        product=PRODUCT,
        license_id=license_id,
        organization_id=organization_id,
        organization_name=organization_name,
        installation_id=installation_id,
        plan=plan,
        issued_at=issued_at,
        not_before=not_before,
        expires_at=expires_at,
        max_users=max_users,
        deployment=deployment,
        features=tuple(features),
        grace_period_days=grace_period_days,
        kid=kid,
    )


__all__ = [
    "SCHEMA_VERSION",
    "PRODUCT",
    "PRODUCT_DISPLAY_NAME",
    "PRODUCT_ALIASES",
    "Deployment",
    "FEATURE_ENTITLEMENTS",
    "LicenseStatus",
    "LicenseError",
    "LicenseNotFound",
    "LicenseValidationError",
    "LicenseStorageError",
    "utc_now",
    "iso",
    "parse_moment",
    "new_license_id",
    "LicenseClaims",
    "LicenseRecord",
    "build_claims",
]
