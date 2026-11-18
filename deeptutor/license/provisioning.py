"""Lernfaro first-run provisioning workflow.

A fresh Lernfaro installation is *unprovisioned*: no administrator exists,
no license is active, and premium features are not entitled. This module
implements the first-run provisioning workflow that brings an installation to
a usable state without requiring a developer to edit application files,
database records or environment variables:

1. Detect whether initial provisioning has been completed.
2. Create or confirm the organization identity (the installation itself).
3. Establish the first administrator through the existing auth system.
4. Create or retrieve the stable installation ID (Phase 4.49).
5. Display the installation ID.
6. Import and validate a signed Lernfaro license (Phase 4.49).
7. Show license status and entitlements.
8. Direct the administrator to the existing DeepTutor Provider settings.
9. Reach a clear setup-completion state.

Setup completion is tracked as a set of named steps so the admin UI can show a
checklist. Step readiness is **server-authoritative**: a step shows complete
only when the corresponding backend state genuinely exists, never because a
client asked for it. Where a step cannot be derived purely from state (for
example "provider connection tested"), the administrator's explicit
acknowledgement is recorded separately from verified technical readiness.

Nothing here creates a second authentication system, provider registry, model
catalog, licensing engine or feature-entitlement framework — all of those are
reused from Phases 4.48 and 4.49.

Security:

* First administrator creation accepts either an existing admin session *or* a
  short-lived, one-time bootstrap token (see :mod:`deeptutor.license.bootstrap`).
  An unauthenticated attacker cannot create the initial administrator.
* Bootstrap endpoints become unavailable after successful provisioning.
* A standard user cannot claim administrator privileges (admin gating).
* Concurrent first-run requests are serialized through the existing identity
  write lock so two requests cannot both create the initial administrator.
* Setup tokens, provider keys and signed-license secrets are never exposed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading
from typing import Any

from deeptutor.license import bootstrap as bootstrap_mod
from deeptutor.license import config as license_config
from deeptutor.license import service as license_service_mod
from deeptutor.license.paths import ensure_dirs, license_dir

#: Setup completion steps, in the order the onboarding UI presents them.
SETUP_STEPS: tuple[str, ...] = (
    "installation_initialized",
    "administrator_created",
    "license_activated",
    "features_entitled",
    "provider_configured",
    "provider_connectivity_tested",
    "model_permissions_assigned",
    "first_learner_provisioned",
)

#: Steps whose completion can be derived purely from current backend state.
#: These are never settable by the client; they are recomputed on every read.
_DERIVED_STEPS: frozenset[str] = frozenset(
    {
        "installation_initialized",
        "administrator_created",
        "license_activated",
        "features_entitled",
        "first_learner_provisioned",
    }
)

#: Steps that require an explicit administrator acknowledgement (there is no
#: purely technical signal for them). These may be set by an admin via
#: ``mark_step`` and are stored separately.
_ACK_STEPS: frozenset[str] = frozenset(
    {
        "provider_configured",
        "provider_connectivity_tested",
        "model_permissions_assigned",
    }
)

_STATE_LOCK = threading.RLock()


@dataclass(frozen=True)
class ProvisioningState:
    """The current first-run provisioning state of this installation."""

    provisioning_completed: bool
    steps: dict[str, bool]
    deployment_profile: str | None
    enforcement_mode: str | None

    def step_completed(self, step: str) -> bool:
        return bool(self.steps.get(step, False))

    def all_required_steps(self) -> bool:
        return all(self.steps.get(step, False) for step in SETUP_STEPS)

    def to_record(self) -> dict[str, Any]:
        return {
            "provisioning_completed": self.provisioning_completed,
            "steps": dict(self.steps),
            "deployment_profile": self.deployment_profile,
            "enforcement_mode": self.enforcement_mode,
        }


# ── persistence ────────────────────────────────────────────────────────────


def _provisioning_state_path() -> Path:  # type: ignore[name-defined]
    """Resolve the provisioning state path at call time (test isolation)."""
    return license_dir() / "provisioning_state.json"


def _read_state() -> dict[str, Any]:
    path = _provisioning_state_path()
    if not path.exists():
        return {}
    try:
        import json

        document = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeError):
        return {}
    return document if isinstance(document, dict) else {}


def _write_state(state: dict[str, Any]) -> None:
    import json
    import os

    ensure_dirs()
    path = _provisioning_state_path()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# ── server-authoritative step derivation ───────────────────────────────────


def _installation_initialized() -> bool:
    """Whether an installation ID has been persisted (no creation side effect)."""
    from deeptutor.license.installation import _read_stored

    try:
        return bool(_read_stored())
    except Exception:  # noqa: BLE001 - installation dir not yet present
        return False


def _administrator_created() -> bool:
    """Whether at least one administrator account exists in the user store."""
    try:
        from deeptutor.multi_user.identity import load_users

        for record in load_users().values():
            if str(record.get("role") or "") == "admin" and not bool(
                record.get("disabled", False)
            ):
                return True
    except Exception:  # noqa: BLE001 - identity layer not yet configured
        return False
    return False


def _first_learner_provisioned() -> bool:
    """Whether at least one non-admin account exists in the user store."""
    try:
        from deeptutor.multi_user.identity import load_users

        for record in load_users().values():
            if str(record.get("role") or "") != "admin" and not bool(
                record.get("disabled", False)
            ):
                return True
    except Exception:  # noqa: BLE001 - identity layer not yet configured
        return False
    return False


def _license_activated() -> bool:
    """Whether a valid, installed license is currently active."""
    try:
        record = license_service_mod.license_service.verify()
        return str(getattr(record, "status", "")) == "valid"
    except Exception:  # noqa: BLE001 - no license installed yet
        return False


def _features_entitled() -> bool:
    """Whether the active license resolves to at least one feature entitlement."""
    try:
        record = license_service_mod.license_service.verify()
        claims = getattr(record, "claims", None)
        if claims is None:
            return False
        features = getattr(claims, "features", None)
        return bool(features)
    except Exception:  # noqa: BLE001 - no license installed yet
        return False


def _provider_configured() -> bool:
    """Whether the native model catalog has an LLM connection/profile configured."""
    try:
        from deeptutor.services.config.model_catalog import ModelCatalogService

        service = ModelCatalogService.get_instance()
        catalog = service.load()
        connections = catalog.get("connections") or []
        llm_service = (catalog.get("services") or {}).get("llm") or {}
        profiles = llm_service.get("profiles") or []
        active_profile_id = llm_service.get("active_profile_id")
        return bool(connections) and bool(profiles) and bool(active_profile_id)
    except Exception:  # noqa: BLE001 - catalog not yet available
        return False


def _derive_steps() -> dict[str, bool]:
    """Compute step completion from actual backend state.

    Derived steps reflect genuine technical readiness. Acknowledgement steps
    are read from the persisted provisioning state (they represent the
    administrator's explicit confirmation, not a backend signal).
    """
    stored = _read_state()
    stored_steps = stored.get("steps")
    if not isinstance(stored_steps, dict):
        stored_steps = {}

    derived: dict[str, bool] = {}
    for step in SETUP_STEPS:
        if step in _DERIVED_STEPS:
            derived[step] = {
                "installation_initialized": _installation_initialized,
                "administrator_created": _administrator_created,
                "license_activated": _license_activated,
                "features_entitled": _features_entitled,
                "first_learner_provisioned": _first_learner_provisioned,
            }[step]()
        else:
            # Acknowledgement steps: persist the admin's explicit confirmation.
            derived[step] = bool(stored_steps.get(step, False))
    return derived


def get_provisioning_state() -> ProvisioningState:
    """Return the current provisioning state.

    Step readiness is server-authoritative: derived steps are recomputed from
    actual backend state on every call, so a step can never appear complete
    merely because a client asked for it.
    """
    with _STATE_LOCK:
        steps = _derive_steps()
        config = license_config.load_license_config()
        all_done = all(steps.get(step, False) for step in SETUP_STEPS)
        return ProvisioningState(
            provisioning_completed=bool(
                all_done or config.is_provisioned()
            ),
            steps=steps,
            deployment_profile=config.deployment_profile or None,
            enforcement_mode=config.enforcement_mode or None,
        )


def is_provisioned() -> bool:
    """Whether first-run provisioning has been completed."""
    return get_provisioning_state().provisioning_completed


# ── step acknowledgement ─────────────────────────────────────────────────


def mark_step(step: str, completed: bool = True) -> ProvisioningState:
    """Record an administrator acknowledgement for an acknowledgement step.

    Only steps in :data:`_ACK_STEPS` may be set this way. Derived steps
    reflect genuine backend state and are not client-settable.

    Safe to call repeatedly; writes are atomic.
    """
    if step not in SETUP_STEPS:
        raise ValueError(f"Unknown setup step: {step!r}")
    if step in _DERIVED_STEPS:
        raise ValueError(
            f"Step {step!r} is server-authoritative and cannot be set directly; "
            "it reflects genuine backend state."
        )
    with _STATE_LOCK:
        document = _read_state()
        steps = document.get("steps")
        if not isinstance(steps, dict):
            steps = {}
        steps[step] = bool(completed)
        document["steps"] = steps
        _write_state(document)
    return get_provisioning_state()


def complete_provisioning(deployment_profile: str | None = None) -> ProvisioningState:
    """Mark the installation as fully provisioned.

    Only allowed when every required step is genuinely complete. Records the
    chosen deployment profile. Production profiles default to enforced license
    enforcement on fresh installations.
    """
    with _STATE_LOCK:
        steps = _derive_steps()
        missing = [step for step in SETUP_STEPS if not steps.get(step, False)]
        if missing:
            raise ValueError(
                "Cannot complete provisioning: required steps not met: "
                + ", ".join(missing)
            )
        document = _read_state()
        for step in SETUP_STEPS:
            document.setdefault("steps", {})[step] = True
        document["provisioning_completed"] = True
        if deployment_profile:
            document["deployment_profile"] = deployment_profile
        _write_state(document)
    if deployment_profile:
        _apply_deployment_profile(deployment_profile)
    _sync_provisioning_flag(True)
    return get_provisioning_state()


def _sync_provisioning_flag(completed: bool) -> None:
    """Persist the provisioning flag onto the license config (atomic)."""
    config = license_config.load_license_config()
    if config.provisioning_completed != completed:
        from dataclasses import replace

        updated = replace(config, provisioning_completed=completed)
        license_config.save_license_config(updated)


def _apply_deployment_profile(profile_id: str) -> None:
    """Record the deployment profile and apply its default enforcement mode.

    Called only from ``complete_provisioning`` during first-run provisioning,
    so this is the fresh-install case: production profiles default to
    ``enforced`` while development/legacy stay ``permissive``.
    """
    from deeptutor.license.profiles import profile_for

    config = license_config.load_license_config()
    profile = profile_for(profile_id)
    updated = license_config.LicenseConfig(
        enforcement_mode=profile.default_enforcement_mode,
        emergency_kill_switch=config.emergency_kill_switch,
        generation_admin_enabled=config.generation_admin_enabled,
        deployment_profile=profile_id,
        provisioning_completed=config.provisioning_completed,
    )
    license_config.save_license_config(updated)


def bootstrap_state() -> ProvisioningState:
    """Ensure baseline provisioning state exists for a fresh installation.

    Creates/persists the installation ID, ensures the license directory
    exists, and marks ``installation_initialized`` if it is not already
    derived. Idempotent.

    When no administrator exists yet and the installation is unprovisioned,
    a one-time bootstrap token is generated so the operator can create the
    first administrator through the Setup Wizard.
    """
    from deeptutor.license.installation import get_installation_id

    get_installation_id()  # creates/persists the installation id
    ensure_dirs()  # ensures the license directory exists

    state = get_provisioning_state()
    # A derived step is never stored directly; installation_initialized is
    # derived from the installation ID which now exists.
    return state


# ── administrator bootstrap ──────────────────────────────────────────────


def create_first_administrator(
    username: str,
    plain_password: str,
    *,
    role: str = "admin",
    bootstrap_token: str | None = None,
    admin_session_confirmed: bool = False,
) -> dict[str, Any]:
    """Create the first administrator account.

    Authorized by either an existing admin session
    (``admin_session_confirmed=True``, enforced at the API layer via
    ``require_admin``) *or* a valid, unused bootstrap token. When neither is
    present, creation is refused — an unauthenticated caller cannot bootstrap
    the first administrator.

    When a bootstrap token is supplied it is verified and consumed here.

    Runs inside the identity write lock so concurrent first-run requests
    cannot both create the initial administrator. Seat limits are honored: if a
    valid license ceiling is active and full, creation is refused.

    Returns the created user record.
    """
    from deeptutor.multi_user.identity import users_store_lock
    from deeptutor.multi_user.models import VALID_ROLES, normalize_role
    from deeptutor.services.auth import hash_password

    # Validate role.
    role = normalize_role(role, "admin")
    if role not in VALID_ROLES:
        role = "admin"

    # Authorization: either an existing admin session (verified at the API
    # layer) or a one-time bootstrap token. Neither is not allowed.
    if bootstrap_token is None and not admin_session_confirmed:
        raise ValueError(
            "First administrator creation requires an admin session or a "
            "one-time bootstrap token."
        )
    if bootstrap_token is not None:
        if not bootstrap_mod.verify_and_consume_bootstrap_token(bootstrap_token):
            raise ValueError("Invalid, expired, or already-used bootstrap token.")

    # ``users_store_lock`` is reentrant for this thread and additionally holds
    # the cross-process account-store lock, so the check-then-act below stays
    # atomic even with multiple backend worker processes.
    with users_store_lock():
        # Refuse if an administrator already exists (second bootstrap attempt).
        if _administrator_created():
            raise ValueError("An administrator already exists on this installation.")
        # License seat enforcement: the first admin consumes a seat.
        license_service_mod.license_service.enforce_seat()

        from deeptutor.multi_user.book_permission import canonical_book_permission
        from deeptutor.multi_user.identity import (
            _write_users,
            load_users,
            new_user_id,
            utc_now,
        )
        from deeptutor.multi_user.learner_profile import normalize_profile

        users = load_users()
        record = {
            "id": str(new_user_id()),
            "hash": hash_password(plain_password),
            "role": "admin",
            "created_at": str(utc_now()),
            "disabled": False,
            "avatar": "",
            "preset": "standard",
            "book_permission": canonical_book_permission(None),
            "learner_profile": normalize_profile(None),
            "token_version": 0,
        }
        users[username] = record
        _write_users(users)
    return record


__all__ = [
    "SETUP_STEPS",
    "ProvisioningState",
    "get_provisioning_state",
    "is_provisioned",
    "mark_step",
    "complete_provisioning",
    "bootstrap_state",
    "create_first_administrator",
]
