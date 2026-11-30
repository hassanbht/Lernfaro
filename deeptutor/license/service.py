"""Lernfaro license service.

Authoritative server-side license state: verification, activation, renewal,
seat counting, feature entitlement, and the generation enablement rule.

All failure modes are fail-closed: an unreadable, invalid, or altered license
denies licensed operations rather than assuming the customer is licensed.
Provider credentials and AI billing data are never part of license state.
"""

from __future__ import annotations

from datetime import timedelta
import json
import logging
import os
from typing import Any, Callable

from deeptutor.license import config as license_config
from deeptutor.license import crypto
from deeptutor.license.clock import license_clock
from deeptutor.license.installation import get_installation_id
from deeptutor.license.models import (
    FEATURE_ENTITLEMENTS,
    LicenseClaims,
    LicenseError,
    LicenseNotFound,
    LicenseRecord,
    LicenseStatus,
    build_claims,
    parse_moment,
    utc_now,
)
from deeptutor.license.paths import license_path

logger = logging.getLogger(__name__)

#: Statuses that still permit licensed feature use.
_LICENSED_STATUSES: frozenset[str] = frozenset({"valid", "expired_grace_period"})

#: A seat-consuming account is one whose account is not disabled. The existing
#: user model carries no explicit "service account" marker, so every enabled
#: human account (administrators included) consumes a seat. If a future
#: deployment marks explicit system accounts, they can be excluded here.


class SeatLimitReached(LicenseError):
    """A seat-consuming operation would exceed the license's max_users."""


class LicenseService:
    """Verify and manage the installed Lernfaro license."""

    def __init__(self, clock: Any | None = None, seat_counter: Callable[[], int] | None = None):
        self.clock = clock or license_clock
        self._seat_counter = seat_counter

    # ── installation & stored license ──────────────────────────────────────

    def _load_installed_artifact(self) -> dict[str, Any]:
        path = license_path()
        if not path.exists():
            raise LicenseNotFound("No license is installed.")
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise LicenseError(f"The installed license cannot be read: {exc}") from exc
        try:
            artifact = json.loads(text)
        except ValueError as exc:
            raise LicenseError("The installed license is not valid JSON.") from exc
        if not isinstance(artifact, dict):
            raise LicenseError("The installed license must be a JSON object.")
        return artifact

    # ── seats ──────────────────────────────────────────────────────────────

    def count_seats(self) -> int:
        """Count enabled human user accounts (administrators included).

        Reuses the existing account store; no parallel user model is created.
        """
        if self._seat_counter is not None:
            return int(self._seat_counter())
        # Lazy import to avoid a hard coupling at module import time.
        from deeptutor.services.auth import list_users

        users = list_users()
        return sum(1 for user in users if not bool(user.get("disabled", False)))

    def seats_available(self, claims: LicenseClaims) -> int:
        return max(0, int(claims.max_users) - self.count_seats())

    def can_consume_seat(self) -> bool:
        """Whether a new seat-consuming account may be created right now.

        Returns False only when a license with a seat ceiling is active and its
        max_users ceiling has been reached. No license installed (or no ceiling)
        means no limit.
        """
        try:
            record = self.verify()
        except LicenseError:
            return True
        if record.claims is None:
            return True
        return record.seats_available > 0

    def enforce_seat(self) -> None:
        """Refuse a seat-consuming action when the license ceiling is reached.

        No-op when no valid license ceiling is active (permissive mode or no
        license installed).
        """
        try:
            record = self.verify()
        except LicenseError:
            return
        if record.claims is None:
            return
        if record.seats_available <= 0:
            raise SeatLimitReached(
                f"The license seat limit ({record.claims.max_users}) has been "
                "reached. Disable an existing account to free a seat."
            )

    # ── verification & status ──────────────────────────────────────────────

    def verify(self, now: Any | None = None) -> LicenseRecord:
        """Return the installed license's current status and seat accounting.

        Fail closed: any verification problem yields a non-licensed status
        rather than granting access.
        """
        moment = self.clock.now() if now is None else now
        config = license_config.load_license_config()

        try:
            artifact = self._load_installed_artifact()
        except LicenseNotFound:
            return LicenseRecord(
                claims=None,
                status="unlicensed",
                reason="No license is installed.",
                seats_used=self.count_seats(),
                seats_available=0,
                verified_at=moment,
            )
        except LicenseError as exc:
            # A stored license that cannot be read is not a licensed
            # installation. This is a status, not an exception: the admin
            # surface must be able to say what is wrong instead of failing with
            # a 500 while a corrupt file sits on disk.
            return LicenseRecord(
                claims=None,
                status="unlicensed",
                reason=f"The installed license cannot be read: {exc}",
                seats_used=self.count_seats(),
                seats_available=0,
                verified_at=moment,
            )

        # Cryptographic verification (fail closed).
        try:
            claims = crypto.verify_artifact(artifact)
        except crypto.UnsupportedAlgorithm:
            return LicenseRecord(
                claims=None,
                status="unsupported_license_version",
                reason="The license uses an unsupported signature algorithm.",
                seats_used=self.count_seats(),
                seats_available=0,
                verified_at=moment,
            )
        except (crypto.UnknownKeyId, crypto.LicenseCryptoError):
            return LicenseRecord(
                claims=None,
                status="invalid_signature",
                reason="The license signature could not be verified.",
                seats_used=self.count_seats(),
                seats_available=0,
                verified_at=moment,
            )

        # Installation binding.
        installation_id = get_installation_id()
        if claims.installation_id != installation_id:
            return LicenseRecord(
                claims=claims,
                status="installation_mismatch",
                reason=(
                    "The license was issued for a different installation. "
                    "Reissue it for this installation id."
                ),
                seats_used=self.count_seats(),
                seats_available=self.seats_available(claims),
                verified_at=moment,
            )

        # Validity window.
        if claims.not_before is not None and moment < claims.not_before:
            status: LicenseStatus = "not_yet_valid"
            reason = "The license is not yet valid."
        elif claims.expires_at is not None and moment >= claims.expires_at:
            grace_end = claims.expires_at + timedelta(days=int(claims.grace_period_days))
            if claims.grace_period_days > 0 and moment <= grace_end:
                status = "expired_grace_period"
                reason = (
                    "The license has expired and is in its configured grace period. "
                    "Renew to restore full entitlements."
                )
            else:
                status = "expired_read_only"
                reason = (
                    "The license has expired. Existing data is preserved and "
                    "read-only access remains; new licensed operations are blocked."
                )
        else:
            status = "valid"
            reason = ""

        # Seat ceiling overlays a licensed status.
        seats_used = self.count_seats()
        seats_available = self.seats_available(claims)
        if status in _LICENSED_STATUSES and seats_available <= 0:
            status = "seat_limit_reached"
            reason = (
                f"The license seat limit ({claims.max_users}) has been reached. "
                "Disable an existing account to free a seat."
            )

        return LicenseRecord(
            claims=claims,
            status=status,
            reason=reason,
            seats_used=seats_used,
            seats_available=seats_available,
            verified_at=moment,
        )

    def status(self, now: Any | None = None) -> LicenseRecord:
        return self.verify(now=now)

    # ── activation / replacement / renewal ─────────────────────────────────

    def activate(self, artifact: Any, now: Any | None = None) -> LicenseRecord:
        """Install a candidate license, failing closed.

        The artifact is cryptographically verified *before* any stored state is
        touched, so an invalid replacement can never destroy a valid active
        license. The license must bind to this installation id.
        """
        moment = self.clock.now() if now is None else now
        # Verify first: never touch storage on an invalid artifact.
        claims = crypto.verify_artifact(artifact)  # raises on invalid

        # Installation binding: refuse licenses issued for another installation.
        installation_id = get_installation_id()
        if claims.installation_id != installation_id:
            raise LicenseError(
                "The license was issued for a different installation and cannot "
                "be activated here."
            )

        # Do not silently downgrade: a replacement must itself be a valid,
        # verifiable license (already established above). Persist atomically.
        self._persist_artifact(artifact)

        return self.verify(now=moment)

    def renew(self, artifact: Any, now: Any | None = None) -> LicenseRecord:
        """Renew the license with a new signed artifact (same rules as activate)."""
        return self.activate(artifact, now=now)

    def _persist_artifact(self, artifact: Any) -> None:
        from deeptutor.license.paths import ensure_dirs

        ensure_dirs()
        path = license_path()
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(artifact, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        os.replace(tmp, path)

    # ── feature entitlement ────────────────────────────────────────────────

    def feature_entitled(self, feature: str, now: Any | None = None) -> bool:
        """Whether the installed license grants *feature* at *now*."""
        moment = self.clock.now() if now is None else now
        try:
            record = self.verify(now=moment)
        except LicenseError:
            return False
        if record.claims is None or record.status not in _LICENSED_STATUSES:
            return False
        return record.claims.grants(feature, now=moment)

    def entitled_features(self, now: Any | None = None) -> set[str]:
        moment = self.clock.now() if now is None else now
        try:
            record = self.verify(now=moment)
        except LicenseError:
            return set()
        if record.claims is None or record.status not in _LICENSED_STATUSES:
            return set()
        return set(record.claims.features)

    # ── generation enablement rule ─────────────────────────────────────────

    def can_generate(
        self,
        feature: str,
        *,
        provider_capable: bool,
        now: Any | None = None,
    ) -> bool:
        """Whether Lernfaro may run a licensed generation for *feature*.

        Rule:

            generation_enabled =
              valid_license
              AND required_feature_entitled
              AND organization_admin_enabled
              AND provider_capable
              AND NOT emergency_kill_switch_active

        When license enforcement is permissive (the default), the license is
        not required and the existing environment-variable gate governs
        generation unchanged — an existing installation is not silently
        disabled or newly enabled.
        """
        moment = self.clock.now() if now is None else now
        config = license_config.load_license_config()

        # Emergency kill switch always takes precedence.
        if config.emergency_kill_switch:
            return False

        # Permissive mode: legacy behavior preserved (env-var gate governs).
        if not config.is_enforced():
            return True

        # Enforced mode: every condition must hold.
        if not config.generation_admin_enabled:
            return False
        if not provider_capable:
            return False
        if not self.feature_entitled(feature, now=moment):
            return False
        record = self.verify(now=moment)
        return record.status in _LICENSED_STATUSES


#: Process-wide license service. Tests may replace it or inject a FixedClock.
license_service = LicenseService()


__all__ = [
    "LicenseService",
    "SeatLimitReached",
    "license_service",
    "FEATURE_ENTITLEMENTS",
]
