"""Request-local current user context.

Identity policy
---------------
A protected HTTP request or WebSocket installs the authenticated account here
before any handler runs. Code that asks for the current user without one has
no identity, and must never be treated as the local administrator by default:

* ``AUTH_ENABLED=false`` single-user local runs (and nothing else) keep the
  historical behaviour: an unset context resolves to the local admin, because
  there is exactly one operator and no account to confuse them with.
* When authentication is enabled, or in production mode, an unset context
  raises :class:`MissingIdentityError`. Deployment-level work that really has
  no human actor (API lifespan, scheduler start-up, the CLI) enters one of the
  named :func:`system_actor` contexts instead, which is explicit, logged, and
  limited to :data:`SYSTEM_ACTOR_PURPOSES`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
import logging
from typing import Any

from .models import LOCAL_ADMIN_ID, CurrentUser, normalize_role
from .paths import admin_scope, local_admin_user, scope_for_user

logger = logging.getLogger(__name__)

_current_user: ContextVar[CurrentUser | None] = ContextVar("deeptutor_current_user", default=None)
_system_purpose: ContextVar[str] = ContextVar("deeptutor_system_actor_purpose", default="")

#: The only deployment-level purposes that may run without a human actor.
#: Adding one is a security decision: it grants admin-workspace scope.
SYSTEM_ACTOR_PURPOSES: frozenset[str] = frozenset({"api-lifespan", "bootstrap", "cli"})


class MissingIdentityError(PermissionError):
    """No authenticated identity (or system actor) is bound to this context."""


class AccountUnavailableError(PermissionError):
    """The account behind an identity was deleted, disabled or cannot be verified."""


def identity_required() -> bool:
    """Whether an unset identity must fail closed instead of resolving to admin."""
    from deeptutor.services.security.production import production_mode

    if production_mode():
        return True
    try:
        from deeptutor.services import auth as auth_service

        return bool(auth_service.AUTH_ENABLED)
    except Exception:  # pragma: no cover - unreadable auth settings must not grant admin
        return True


_serving = False


def mark_serving(value: bool) -> None:
    """Arm (or disarm) strict identity-less path resolution.

    Process start-up (settings bootstrap, logging, import-time constants) runs
    before any account exists and legitimately resolves the deployment's own
    paths. Once the server is serving, identity-less resolution is an error.
    """
    global _serving
    _serving = bool(value)


def strict_path_resolution() -> bool:
    """Whether an unset identity must fail closed when resolving workspace paths."""
    return _serving and identity_required()


def set_current_user(user: CurrentUser) -> Token[CurrentUser | None]:
    return _current_user.set(user)


def reset_current_user(token: Token[CurrentUser | None]) -> None:
    _current_user.reset(token)


def get_current_user() -> CurrentUser:
    user = _current_user.get()
    if user is not None:
        return user
    if identity_required():
        raise MissingIdentityError(
            "No authenticated identity is bound to this operation; refusing to act as an "
            "administrator."
        )
    return local_admin_user()


def get_current_user_or_none() -> CurrentUser | None:
    return _current_user.get()


def current_system_purpose() -> str:
    """The active system-actor purpose, or ``""`` for a human/request identity."""
    return _system_purpose.get()


@contextmanager
def system_actor(purpose: str) -> Iterator[CurrentUser]:
    """Run deployment-level work under a named, logged system identity.

    The actor has the administrator workspace scope (where deployment state
    lives) but is not a human account: its username is ``system:<purpose>``.
    It cannot be entered from a user-scoped context, so a request handler can
    never escalate itself through a service that happens to call this.
    """
    if purpose not in SYSTEM_ACTOR_PURPOSES:
        raise ValueError(f"Unknown system actor purpose: {purpose!r}")
    if _current_user.get() is not None and not _system_purpose.get():
        raise PermissionError("A system actor cannot be entered from a user-scoped context.")
    actor = CurrentUser(
        id=LOCAL_ADMIN_ID,
        username=f"system:{purpose}",
        role="admin",
        scope=admin_scope(),
    )
    user_token = _current_user.set(actor)
    purpose_token = _system_purpose.set(purpose)
    logger.info("Entered system actor '%s'", purpose)
    try:
        yield actor
    finally:
        _system_purpose.reset(purpose_token)
        _current_user.reset(user_token)


@contextmanager
def bootstrap_identity() -> Iterator[None]:
    """Process start-up work (settings/catalog bootstrap) that precedes any account.

    Enters the ``bootstrap`` system actor only when nothing is bound yet, so a
    CLI or request identity that is already present is left untouched.
    """
    if _current_user.get() is not None:
        yield
        return
    with system_actor("bootstrap"):
        yield


@contextmanager
def detached_identity() -> Iterator[None]:
    """Drop any ambient identity (e.g. the CLI's) before serving requests in-process."""
    user_token = _current_user.set(None)
    purpose_token = _system_purpose.set("")
    try:
        yield
    finally:
        _system_purpose.reset(purpose_token)
        _current_user.reset(user_token)


def user_from_token_payload(payload: Any | None) -> CurrentUser:
    if payload is None:
        # No credential was required. Only the single-user local mode may resolve
        # this to the local admin; it is never a fallback for a failed lookup.
        if identity_required():
            raise MissingIdentityError("An authenticated identity is required.")
        return local_admin_user()
    user_id = str(getattr(payload, "user_id", "") or "")
    username = str(getattr(payload, "username", "") or "local")
    role = normalize_role(str(getattr(payload, "role", "user") or "user"))
    if not user_id:
        user_id = "local-admin" if role == "admin" and username == "local" else username
    return CurrentUser(
        id=user_id,
        username=username,
        role=role,  # type: ignore[arg-type]
        scope=scope_for_user(user_id, is_admin=role == "admin"),
    )


def account_active(user_id: str) -> bool:
    """Whether *user_id* may still have background work run on its behalf.

    Always true when identity is not required (single-user local mode) and for
    the deployment's own admin-workspace owner, PocketBase accounts and partner
    users, which have no local account record. An unreadable account store
    answers ``False``: background work does not run on unverifiable authority.
    """
    if not identity_required() or user_id == LOCAL_ADMIN_ID:
        return True
    from deeptutor.services.auth import (
        POCKETBASE_ENABLED,
        AuthBackendUnavailable,
        current_account,
    )
    from deeptutor.services.partners.scope import is_partner_user_id

    if POCKETBASE_ENABLED or is_partner_user_id(user_id):
        return True
    try:
        return current_account(user_id) is not None
    except AuthBackendUnavailable:
        return False


def revalidated_actor(owner: CurrentUser) -> CurrentUser:
    """Re-resolve a captured account at execution time (background jobs).

    A job created by a request carries the creator's identity explicitly, but
    the account may have been deleted, disabled or demoted since. The returned
    user has the *current* role and scope; an unavailable account raises
    :class:`AccountUnavailableError` and the job must not run. System actors
    and the local single-user admin are not accounts and are returned as-is.
    """
    if _system_purpose.get() or owner.username.startswith("system:"):
        return owner
    if not identity_required():
        return owner
    if owner.id == LOCAL_ADMIN_ID:
        # The deployment's own admin-workspace owner is not a stored account.
        return owner
    from deeptutor.services.auth import (
        POCKETBASE_ENABLED,
        AuthBackendUnavailable,
        current_account,
    )
    from deeptutor.services.partners.scope import is_partner_user_id

    if POCKETBASE_ENABLED or is_partner_user_id(owner.id):
        # PocketBase has no local account store (its tokens are validated per
        # request); a partner is a synthetic user whose owner is checked elsewhere.
        return owner
    try:
        account = current_account(owner.id, owner.username)
    except AuthBackendUnavailable as exc:
        raise AccountUnavailableError("The account store is unavailable.") from exc
    if account is None:
        raise AccountUnavailableError("The account is no longer available.")
    role = normalize_role(str(account.get("role") or "user"))
    return CurrentUser(
        id=owner.id,
        username=owner.username,
        role=role,  # type: ignore[arg-type]
        scope=scope_for_user(owner.id, is_admin=role == "admin"),
    )
