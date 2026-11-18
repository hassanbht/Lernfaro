"""
Authentication service for DeepTutor.

Disabled by default (auth.enabled=false) so localhost users are unaffected.
When enabled, guards all API routes with JWT bearer tokens.

Quick setup (single user via data/user/settings/auth.json):
    1. Set enabled=true
    2. Set username=<your username>
    3. Generate a password hash:
           python -c "from deeptutor.services.auth import hash_password; print(hash_password('yourpassword'))"
       Paste the output into password_hash=<hash>

Multi-user setup (recommended):
    Enable auth and leave username/password_hash empty.
    Navigate to /register in the browser. The first user to register is granted
    admin privileges and can manage other users from /admin/users.

    Users are stored in data/user/auth_users.json:
        {
            "alice": {"hash": "$2b$12$...", "role": "admin", "created_at": "2026-..."},
            "bob":   {"hash": "$2b$12$...", "role": "user",  "created_at": "2026-..."}
        }
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from deeptutor.multi_user.models import AccountPreset, Role
from deeptutor.services.config import load_auth_settings, load_integrations_settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration — read once at import time from runtime JSON settings
# ---------------------------------------------------------------------------

_AUTH_SETTINGS = load_auth_settings()
_INTEGRATIONS_SETTINGS = load_integrations_settings()

AUTH_ENABLED: bool = bool(_AUTH_SETTINGS["enabled"])
AUTH_USERNAME: str = str(_AUTH_SETTINGS["username"])
AUTH_PASSWORD_HASH: str = str(_AUTH_SETTINGS["password_hash"])
AUTH_SECRET: str = ""
TOKEN_EXPIRE_HOURS: int = int(_AUTH_SETTINGS["token_expire_hours"])

# PocketBase auth mode — active when integrations.pocketbase_url is set and auth is enabled.
# When enabled, login/register proxy to PocketBase and token validation uses
# PocketBase's auth-refresh endpoint (cached in memory — no static secret needed).
POCKETBASE_BASE_URL: str = str(_INTEGRATIONS_SETTINGS["pocketbase_url"]).rstrip("/")
POCKETBASE_ENABLED: bool = bool(POCKETBASE_BASE_URL) and AUTH_ENABLED

_ALGORITHM = "HS256"


if AUTH_ENABLED and not POCKETBASE_ENABLED and not AUTH_SECRET:
    from deeptutor.multi_user.identity import load_or_create_auth_secret

    AUTH_SECRET = load_or_create_auth_secret()


# ---------------------------------------------------------------------------
# Token payload
# ---------------------------------------------------------------------------


@dataclass
class TokenPayload:
    """Decoded JWT payload."""

    username: str
    role: str
    user_id: str = ""
    device_credential_id: str = ""
    device_session_nonce: str = ""
    token_version: int = 0


# ---------------------------------------------------------------------------
# Password hashing — uses bcrypt directly (passlib is unmaintained for bcrypt 4+)
# ---------------------------------------------------------------------------


def hash_password(plain: str) -> str:
    """Hash a plaintext password. Use this to generate password hashes."""
    import bcrypt

    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    import bcrypt

    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except Exception:
        return False


# ---------------------------------------------------------------------------
# User store — multi-user JSON store plus optional auth.json bootstrap user
# ---------------------------------------------------------------------------


def _make_user_record(
    hashed: str,
    role: str = "user",
    created_at: str = "",
    preset: str = "standard",
) -> dict[str, Any]:
    """Build a canonical user record dict for legacy callers/tests."""
    from deeptutor.multi_user.identity import new_user_id

    return {
        "id": new_user_id(),
        "hash": hashed,
        "role": role,
        "created_at": created_at or datetime.now(timezone.utc).isoformat(),
        "disabled": False,
        "avatar": "",
        "preset": preset,
    }


def _load_users() -> dict[str, dict]:
    """
    Load the user store, migrating old flat format if needed.

    Priority:
      1. multi-user identity store
      2. auth.json username + password_hash — single-user bootstrap user

    Old format: {"alice": "$2b$12$..."}
    New format: {"alice": {"hash": "...", "role": "admin", "created_at": "..."}}
    """
    from deeptutor.multi_user.identity import load_users

    return load_users(AUTH_USERNAME, AUTH_PASSWORD_HASH)


def is_first_user() -> bool:
    """Return True when no users exist yet (first registration will become admin)."""
    return len(_load_users()) == 0


def add_user(
    username: str,
    plain_password: str,
    role: Role = "user",
    preset: AccountPreset = "standard",
) -> None:
    """
    Add or update a user in data/user/auth_users.json.

    The role defaults to 'user'. Pass role='admin' to elevate. When the store
    is empty the first user is automatically promoted to 'admin' regardless of
    the role argument.

    Creates the file (and parent directories) if they don't exist.
    """
    # License seat enforcement: refuse to create a seat-consuming account when
    # a valid license ceiling is active and full. The check runs inside the
    # identity write lock so two concurrent creations cannot both consume the
    # last available seat. Permissive mode (or no license installed) leaves
    # account creation unchanged.
    from deeptutor.multi_user.identity import save_user, users_store_lock
    from deeptutor.license import license_service as _license_service

    with users_store_lock():
        _license_service.enforce_seat()
        record = save_user(
            username,
            hash_password(plain_password),
            role=role,
            preset=preset,
        )
    logger.info(
        "User '%s' saved with role=%r preset=%r",
        username,
        record.get("role", "user"),
        record.get("preset", "standard"),
    )


def list_users() -> list[dict]:
    """Return a list of user info dicts (username, role, created_at) — no hashes."""
    from deeptutor.multi_user.identity import list_user_info

    return list_user_info(AUTH_USERNAME, AUTH_PASSWORD_HASH)


def delete_user(username: str) -> bool:
    """
    Remove a user from the store. Returns True if the user existed.

    """
    from deeptutor.multi_user.identity import delete_user as _delete_user

    if not _delete_user(username):
        return False
    logger.info("User '%s' deleted", username)
    return True


def set_role(username: str, role: str) -> bool:
    """
    Change the role for an existing user. Returns True on success.

    Valid roles are the entries of ``VALID_ROLES``.
    """
    from deeptutor.multi_user.models import VALID_ROLES

    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role: {role!r}. Must be one of {sorted(VALID_ROLES)}.")

    from deeptutor.multi_user.identity import set_role as _set_role

    if not _set_role(username, role):  # type: ignore[arg-type]
        return False
    logger.info(f"User '{username}' role updated to {role!r}")
    return True


def set_avatar(username: str, avatar: str) -> bool:
    """
    Update the avatar marker for an existing user. Returns True on success.

    The marker is either '' (deterministic fallback), 'icon:<name>:<color>',
    or 'img:<version>' (managed by the avatar upload endpoint).
    """
    from deeptutor.multi_user.identity import set_avatar as _set_avatar

    if not _set_avatar(username, avatar):
        return False
    logger.info("User '%s' avatar updated", username)
    return True


def get_user_info(username: str) -> dict | None:
    """Return the public info dict for a single user, or None if unknown."""
    for item in list_users():
        if item.get("username") == username:
            return item
    return None


def get_learner_profile(username: str) -> dict[str, Any] | None:
    """Return the structured learner profile for an existing account."""
    from deeptutor.multi_user.identity import get_learner_profile as _get_profile

    return _get_profile(username)


def set_learner_profile(username: str, profile: dict[str, Any] | None) -> dict[str, Any] | None:
    """Replace the structured learner profile for an existing account."""
    from deeptutor.multi_user.identity import set_learner_profile as _set_profile

    return _set_profile(username, profile)


# ---------------------------------------------------------------------------
# JWT
# ---------------------------------------------------------------------------


def create_token(
    username: str,
    role: str = "user",
    user_id: str | None = None,
    device_credential_id: str = "",
    device_session_nonce: str = "",
    token_version: int | None = None,
) -> str:
    """Create a signed JWT for the given username and role."""
    from jose import jwt

    record = {}
    if not user_id or token_version is None:
        record = _load_users().get(username) or {}
    if not user_id:
        user_id = str(record.get("id") or "")
    if token_version is None:
        token_version = int(record.get("token_version") or 0)

    payload = {
        "sub": username,
        "role": role,
        "uid": user_id,
        "dcid": device_credential_id,
        "dcs": device_session_nonce,
        "tv": token_version,
        "token_version": token_version,
        "exp": datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRE_HOURS),
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, AUTH_SECRET, algorithm=_ALGORITHM)


def _verify_token(token: str) -> TokenPayload | None:
    """
    Verify a token's signature/expiry and return its *claims*, or None if invalid.

    The claims are only what the token said when it was issued. Never authorize
    from this directly: :func:`decode_token` resolves them to the account's
    current state.

    - PocketBase mode: calls PocketBase's auth-refresh endpoint (cached in
      memory for 60 s, so only the first request per token per minute makes
      a network call). No static JWT secret required.
    - Standard mode: local in-memory jwt.decode() using AUTH_SECRET — zero
      network calls, same as before.
    """
    if not token:
        return None

    if POCKETBASE_ENABLED:
        from deeptutor.services.pocketbase_client import validate_pb_token

        payload = validate_pb_token(token)
        if payload is None:
            return None
        return TokenPayload(
            username=payload["username"],
            role=payload.get("role", "user"),
            user_id=str(payload.get("id") or payload.get("uid") or payload.get("user_id") or ""),
        )

    # Standard JWT + bcrypt mode
    from jose import JWTError, jwt

    if not AUTH_SECRET:
        return None

    try:
        payload = jwt.decode(token, AUTH_SECRET, algorithms=[_ALGORITHM])
        username = payload.get("sub")
        if not username:
            return None
        user_id = str(payload.get("uid") or "")
        if not user_id:
            record = _load_users().get(str(username)) or {}
            user_id = str(record.get("id") or "")
        device_credential_id = str(payload.get("dcid") or "")
        device_session_nonce = str(payload.get("dcs") or "")
        token_version_raw = payload.get("tv", payload.get("token_version", 0))
        try:
            token_version = int(token_version_raw or 0)
        except (TypeError, ValueError):
            token_version = 0
        if device_credential_id:
            from deeptutor.multi_user.device_credentials import validate_device_token

            if not validate_device_token(
                user_id,
                device_credential_id,
                device_session_nonce,
            ):
                return None
        return TokenPayload(
            username=username,
            role=payload.get("role", "user"),
            user_id=user_id,
            device_credential_id=device_credential_id,
            device_session_nonce=device_session_nonce,
            token_version=token_version,
        )
    except JWTError:
        return None


# ---------------------------------------------------------------------------
# Current-account revalidation
# ---------------------------------------------------------------------------


class AuthBackendUnavailable(RuntimeError):
    """The authoritative account state could not be read.

    Callers must fail closed (HTTP 503 / WebSocket 1013): an unreadable account
    store is neither proof that an account is valid nor proof that it was deleted.
    """


def current_account(user_id: str, username: str = "") -> dict[str, Any] | None:
    """Return the *current* stored account, or ``None`` if it may not act.

    ``None`` means the account was deleted, is disabled, or the stored id no
    longer matches (a username that was deleted and re-created is a different
    account). Raises :class:`AuthBackendUnavailable` when the store itself
    cannot be read. The returned dict has no password hash.
    """
    try:
        users = _load_users()
    except Exception as exc:
        logger.error("Account store unavailable during revalidation (%s)", type(exc).__name__)
        raise AuthBackendUnavailable("The account store is unavailable.") from exc

    record: dict[str, Any] | None = None
    if username:
        candidate = users.get(username)
        if isinstance(candidate, dict):
            record = candidate
    else:
        for candidate in users.values():
            if isinstance(candidate, dict) and str(candidate.get("id") or "") == user_id:
                record = candidate
                break
    if record is None or not user_id or str(record.get("id") or "") != user_id:
        return None
    if bool(record.get("disabled", False)):
        return None
    from deeptutor.multi_user.models import normalize_role

    return {
        "id": user_id,
        "role": normalize_role(str(record.get("role") or "user")),
        "preset": str(record.get("preset") or "standard"),
        "token_version": int(record.get("token_version") or 0),
    }


def revalidate_payload(payload: TokenPayload) -> TokenPayload | None:
    """Replace a token's claims by the account's current state.

    The signed token proves only that this service once issued it. Role and
    enablement come from the account store on every protected operation, so a
    deleted, disabled or demoted account loses access on its very next call.
    Raises :class:`AuthBackendUnavailable` when the state cannot be read.
    """
    if POCKETBASE_ENABLED:
        # PocketBase validated the token against its own record in decode_token
        # (bounded by the validation cache TTL); there is no local account here.
        return payload
    account = current_account(payload.user_id, payload.username)
    if account is None:
        return None
    if int(account.get("token_version") or 0) != int(payload.token_version or 0):
        return None
    return TokenPayload(
        username=payload.username,
        role=str(account["role"]),
        user_id=payload.user_id,
        device_credential_id=payload.device_credential_id,
        device_session_nonce=payload.device_session_nonce,
        token_version=int(account.get("token_version") or 0),
    )


def bump_token_version(username: str = "", user_id: str = "") -> bool:
    """Invalidate all outstanding tokens for the given account."""
    from deeptutor.multi_user import identity

    if username:
        return bool(identity.bump_token_version(username))
    if user_id:
        found = identity.get_user_by_id(user_id)
        if found is None:
            return False
        username = found[0]
        return bool(identity.bump_token_version(username))
    return False


# Backwards/alternative spellings used by callers and tests.
revoke_tokens = bump_token_version
invalidate_tokens = bump_token_version
revoke_all_sessions = bump_token_version


def decode_token(token: str) -> TokenPayload | None:
    """Verify a token and resolve it to the account's *current* identity.

    The single authentication entry point for HTTP, WebSocket and handoff:
    signature/expiry (``_verify_token``) followed by current-account state
    (``revalidate_payload``). Returns ``None`` for any credential that must not
    be honoured -- bad signature, expired, deleted or disabled account; raises
    :class:`AuthBackendUnavailable` when the authoritative state cannot be
    determined. Tokens and account fields are never logged.
    """
    payload = _verify_token(token or "")
    if payload is None:
        return None
    return revalidate_payload(payload)


# ---------------------------------------------------------------------------
# PocketBase auth helpers
# ---------------------------------------------------------------------------


def authenticate_pb(username: str, password: str) -> tuple[TokenPayload, str] | None:
    """
    Authenticate against PocketBase and return (TokenPayload, raw_pb_token).

    Only called when POCKETBASE_ENABLED=True.
    Returns None on failure.
    The raw token is the PocketBase JWT string to be stored in the cookie.

    PocketBase requires an email address; plain usernames are mapped to
    <username>@deeptutor.local to match the email used at registration.
    """
    try:
        from deeptutor.services.pocketbase_client import get_pb_client

        pb = get_pb_client()
        result = pb.collection("users").auth_with_password(username, password)
        token: str = result.token
        record = result.record
        username = (
            getattr(record, "email", None)
            or getattr(record, "name", None)
            or getattr(record, "id", "unknown")
        )
        # PocketBase has no built-in "role" field by default; treat all as "user".
        # Admins authenticated via PocketBase admin panel use a separate endpoint.
        role = getattr(record, "role", "user") or "user"
        user_id = str(getattr(record, "id", "") or "")
        return TokenPayload(username=str(username), role=str(role), user_id=user_id), token
    except Exception as exc:
        logger.warning(f"PocketBase authentication failed: {exc}")
        return None


def register_pb(username: str, email: str, password: str) -> dict | None:
    """
    Create a new user in PocketBase.

    Returns the created user record dict or None on failure.
    """
    try:
        from deeptutor.services.pocketbase_client import get_pb_client

        pb = get_pb_client()
        record = pb.collection("users").create(
            {
                "username": username,
                "email": email,
                "password": password,
                "passwordConfirm": password,
            }
        )
        return {"id": record.id, "username": username, "email": email}
    except Exception as exc:
        logger.warning(f"PocketBase registration failed: {exc}")
        return None


# ---------------------------------------------------------------------------
# Main auth entry point
# ---------------------------------------------------------------------------


def authenticate(username: str, password: str) -> TokenPayload | None:
    """
    Validate credentials. Returns a TokenPayload on success, None on failure.

    When auth is disabled, always returns a dummy admin payload so that
    callers don't need to special-case the disabled state.
    """
    if not AUTH_ENABLED:
        return TokenPayload(username=username or "local", role="admin", user_id="local-admin")

    users = _load_users()
    if not users:
        logger.warning(
            "No users configured — login will always fail. "
            "Navigate to /register to create your first account."
        )
        return None

    record = users.get(username)
    if not record:
        return None

    hashed = record.get("hash", "") if isinstance(record, dict) else record
    if not verify_password(password, hashed):
        return None
    if isinstance(record, dict) and bool(record.get("disabled", False)):
        # Same response as a wrong password: do not reveal that the account exists.
        return None

    role = record.get("role", "user") if isinstance(record, dict) else "user"
    user_id = str(record.get("id") or "") if isinstance(record, dict) else ""
    token_version = int(record.get("token_version") or 0) if isinstance(record, dict) else 0
    return TokenPayload(username=username, role=role, user_id=user_id, token_version=token_version)


def authenticate_device(pairing_code: str, pin: str) -> TokenPayload | None:
    """Exchange a learner device credential for the account's normal JWT identity."""

    if not AUTH_ENABLED or POCKETBASE_ENABLED:
        return None
    from deeptutor.multi_user.device_credentials import begin_device_session

    session = begin_device_session(pairing_code, pin)
    if session is None:
        return None
    _view, username, role, user_id, session_nonce = session
    record = _load_users().get(username) or {}
    token_version = int(record.get("token_version") or 0)
    return TokenPayload(
        username=username,
        role=role,
        user_id=user_id,
        device_credential_id=str(_view["id"]),
        device_session_nonce=session_nonce,
        token_version=token_version,
    )
