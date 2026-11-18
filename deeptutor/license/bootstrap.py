"""One-time bootstrap capability for first administrator creation.

A fresh Lernfaro installation has no administrator account yet, so the
``require_admin`` gate on :func:`deeptutor.api.routers.settings.create_first_admin`
cannot be satisfied by anyone. This module solves the chicken-and-egg problem
with a short-lived, one-time, server-stored bootstrap capability:

1. The operator generates a bootstrap token through the CLI
   (``deeptutor bootstrap-token``). The token is printed once to stdout and
   stored server-side as a bcrypt hash with a short TTL.
2. The operator pastes the token into the Setup Wizard's first-admin form.
3. The ``POST /api/settings/provisioning/admin`` endpoint accepts either a
   valid admin session *or* a valid, unused bootstrap token.
4. On successful first-admin creation the token is consumed (deleted) and can
   never be used again.
5. Bootstrap is refused once provisioning is complete.

The token is never written to persistent application logs, never embedded in
frontend configuration, and never committed to source control. It is
single-use and short-lived by design.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import bcrypt

from deeptutor.license.paths import license_dir, ensure_dirs

#: Default time-to-live for a bootstrap token (30 minutes).
DEFAULT_TTL_SECONDS = 30 * 60

#: Token prefix makes the value recognizable in CLI output but is not part of
#: the stored secret.
TOKEN_PREFIX = "st-bootstrap-"


@dataclass(frozen=True)
class BootstrapTokenRecord:
    token_hash: str
    expires_at: str  # ISO-8601 UTC
    created_at: str  # ISO-8601 UTC
    consumed: bool = False


def _token_path() -> Path:
    return license_dir() / "bootstrap_token.json"


def _read_token() -> dict[str, Any] | None:
    path = _token_path()
    if not path.exists():
        return None
    try:
        import json

        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _write_token(record: dict[str, Any]) -> None:
    import json

    ensure_dirs()
    path = _token_path()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _clear_token() -> None:
    path = _token_path()
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def generate_bootstrap_token(
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> tuple[str, BootstrapTokenRecord]:
    """Generate a new one-time bootstrap token.

    Returns the plaintext token (shown to the operator exactly once) and the
    stored record. Any existing unconsumed token is replaced.
    """
    raw = secrets.token_urlsafe(32)
    token = TOKEN_PREFIX + raw
    token_hash = bcrypt.hashpw(token.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    now = datetime.now(tz=timezone.utc)
    expires = now + timedelta(seconds=ttl_seconds)
    record: dict[str, Any] = {
        "token_hash": token_hash,
        "expires_at": expires.isoformat(),
        "created_at": now.isoformat(),
        "consumed": False,
    }
    _write_token(record)
    return token, BootstrapTokenRecord(
        token_hash=token_hash,
        expires_at=expires.isoformat(),
        created_at=now.isoformat(),
    )


def verify_and_consume_bootstrap_token(token: str) -> bool:
    """Verify *token* and consume it (delete the stored record).

    Returns ``True`` when the token was valid and has been consumed.
    Returns ``False`` when the token is missing, malformed, expired, already
    consumed, or does not match.
    """
    if not token or not token.startswith(TOKEN_PREFIX):
        return False

    document = _read_token()
    if document is None:
        return False
    if document.get("consumed"):
        return False

    stored_hash = document.get("token_hash")
    if not isinstance(stored_hash, str) or not stored_hash:
        return False

    try:
        expires_at = document.get("expires_at")
        if expires_at:
            expires_dt = datetime.fromisoformat(str(expires_at))
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=timezone.utc)
            if datetime.now(tz=timezone.utc) > expires_dt:
                _clear_token()
                return False
    except (ValueError, TypeError):
        _clear_token()
        return False

    try:
        valid = bcrypt.checkpw(token.encode("utf-8"), stored_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False

    if not valid:
        return False

    # Consume: delete so it can never be used again.
    _clear_token()
    return True


def has_valid_bootstrap_token() -> bool:
    """Whether an unconsumed, unexpired bootstrap token currently exists."""
    document = _read_token()
    if document is None or document.get("consumed"):
        return False
    try:
        expires_at = document.get("expires_at")
        if not expires_at:
            return False
        expires_dt = datetime.fromisoformat(str(expires_at))
        if expires_dt.tzinfo is None:
            expires_dt = expires_dt.replace(tzinfo=timezone.utc)
        return datetime.now(tz=timezone.utc) <= expires_dt
    except (ValueError, TypeError):
        return False


def clear_bootstrap_token() -> None:
    """Remove any stored bootstrap token (test/helper use)."""
    _clear_token()


__all__ = [
    "DEFAULT_TTL_SECONDS",
    "TOKEN_PREFIX",
    "BootstrapTokenRecord",
    "generate_bootstrap_token",
    "verify_and_consume_bootstrap_token",
    "has_valid_bootstrap_token",
    "clear_bootstrap_token",
]
