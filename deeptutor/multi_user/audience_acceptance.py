"""Where an account's acceptance of the age declaration is recorded.

The policy itself lives in :mod:`deeptutor.multi_user.audience`. This module owns
the other half: the record that a *specific account* accepted a *specific
version* of that declaration, and the arithmetic that turns the two into "may
this account use the application".

Why a separate store rather than a field in ``users.json``
-----------------------------------------------------------
An acceptance is a consent record, not a credential: it must survive a password
change, must not be writable through a profile endpoint, and must be attributable
when it is audited. Keeping it beside ``guardians.json`` and the grant files —
under ``data/system``, behind the same atomic write — also lets it cover the
``auth.json`` bootstrap admin, which is an in-memory overlay and has no row in the
account store.

What is stored is deliberately small: the account id, the version accepted, the
minimum age that version asserted, and when. **No date of birth is collected**,
because nothing in this product needs one and a birth date is a durable
identifier that would outlive the purpose it was gathered for.

A stale version does not count. If the declaration text changes, its version
changes with it, and every account is asked again rather than having an old
answer applied to new words.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any

from deeptutor.services.file_io import atomic_write_text

from .audience import (
    ADULT_MIN_AGE,
    MODE_ADULTS_ONLY,
    POLICY_VERSION,
    AudiencePolicy,
    resolve,
)

logger = logging.getLogger(__name__)

ACCEPTANCE_FILENAME = "audience_acceptance.json"

#: How the acceptance was obtained. The only method implemented is the account
#: holder stating their own age; the value is recorded so a future, stronger
#: method is distinguishable from this one rather than silently equivalent.
METHOD_SELF_ATTESTATION = "self_attestation"

#: The document key holding the single-user install's own acceptance.
#:
#: A local install runs without accounts (``AUTH_ENABLED=false``), so there is no
#: account id to key a record by. It gets its own section rather than a reserved
#: account id: an account record and a local record can then never be mistaken
#: for one another, and turning accounts on later cannot inherit an acknowledgement
#: made by whoever was using the local install.
LOCAL_SCOPE = "local_install"

_ACCEPTANCE_WRITE_LOCK = threading.Lock()


def _acceptance_file() -> Path:
    """Resolved per call so a test's patched ``SYSTEM_ROOT`` is honoured.

    ``guardians.py`` binds its file path at import time and tests patch it; the
    same effect is achieved here without adding another global to keep in sync.
    """

    from .paths import SYSTEM_ROOT

    return SYSTEM_ROOT / ACCEPTANCE_FILENAME


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _store_failure(exc: BaseException) -> tuple[str, str]:
    """Classify an unreadable store for the operator, without quoting contents.

    The ledger is consent data, so the diagnostic names the *category* of failure
    and the file the operator has to look at — never an account id, never a byte
    of the file. Each category has a different remedy, and the previous log line
    (an exception class and nothing else) left an operator unable to tell a
    truncated write from a permissions fault.
    """

    if isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError)):
        return (
            "invalid_json",
            "The file is present but is not valid UTF-8 JSON. Repair it, or restore "
            "it from backup; delete it only if every account can be asked to accept "
            "the declaration again.",
        )
    if isinstance(exc, PermissionError):
        return (
            "permission_denied",
            "The service account running DeepTutor cannot read the file. Check its "
            "owner and mode; do not loosen the parent directory to world-readable.",
        )
    if isinstance(exc, IsADirectoryError):
        return (
            "not_a_file",
            "The path is a directory. Move it aside and restore the record from backup.",
        )
    if isinstance(exc, OSError):
        return (
            "io_error",
            "The volume holding this file is unavailable or full. Check the mount and "
            "free space before restarting.",
        )
    return (
        "unexpected",
        "Unexpected failure while reading the file. The traceback below is sanitized "
        "of record contents; inspect it before changing the file.",
    )


def _document() -> dict[str, Any]:
    """The whole acceptance document, or an empty one when it does not exist.

    An unreadable file raises rather than returning empty: an empty document
    would read as "nobody has accepted anything", which blocks the right people
    but hides a corrupted store behind a normal-looking consent screen. Raising
    lets the caller say the record is unavailable.
    """

    path = _acceptance_file()
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception as exc:  # unreadable store must block, never approve
        category, remedy = _store_failure(exc)
        logger.error(
            "Audience acceptance store unavailable: %s (category=%s). File: %s. %s "
            "Access stays refused until an operator repairs it; DeepTutor will not "
            "overwrite the file.",
            type(exc).__name__,
            category,
            path,
            remedy,
            exc_info=exc,
        )
        raise AudienceStoreError("The age-declaration record could not be read.") from exc
    return loaded if isinstance(loaded, dict) else {}


def _load() -> dict[str, dict[str, Any]]:
    records = _document().get("accounts")
    if not isinstance(records, dict):
        return {}
    return {
        str(user_id): record
        for user_id, record in records.items()
        if isinstance(record, dict) and str(user_id).strip()
    }


def _load_local() -> dict[str, Any] | None:
    record = _document().get(LOCAL_SCOPE)
    return record if isinstance(record, dict) else None


def _write(accounts: dict[str, dict[str, Any]], local: dict[str, Any] | None) -> None:
    """Persist both sections together so neither write erases the other."""

    document: dict[str, Any] = {"accounts": accounts}
    if local is not None:
        document[LOCAL_SCOPE] = local
    path = _acceptance_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(document, indent=2, ensure_ascii=False))


class AudienceStoreError(RuntimeError):
    """The acceptance store could not be read or written."""


def acceptance_for(user_id: str) -> dict[str, Any] | None:
    """The raw acceptance record for an account, or ``None``."""

    key = str(user_id or "").strip()
    if not key:
        return None
    return _load().get(key)


def local_acceptance() -> dict[str, Any] | None:
    """The single-user install's own acceptance record, or ``None``."""

    return _load_local()


def record_acceptance(
    user_id: str,
    *,
    username: str = "",
    policy: AudiencePolicy | None = None,
) -> dict[str, Any]:
    """Record that an account accepted the current declaration.

    Refuses when the deployment has not declared an adult-only audience: accepting
    a declaration that is not in force would create a consent record for a
    statement the product is not making.
    """

    key = str(user_id or "").strip()
    if not key:
        raise ValueError("An acceptance must name the account it belongs to.")
    active = policy if policy is not None else resolve()
    if active.mode != MODE_ADULTS_ONLY:
        raise ValueError("No age declaration is in force for this deployment.")

    record = {
        "user_id": key,
        # Kept for an operator reading the file; the id is the identity.
        "username": str(username or ""),
        "policy_version": POLICY_VERSION,
        "min_age": ADULT_MIN_AGE,
        "method": METHOD_SELF_ATTESTATION,
        "accepted_at": _utc_now(),
    }
    with _ACCEPTANCE_WRITE_LOCK:
        accounts = _load()
        accounts[key] = record
        _write(accounts, _load_local())
    logger.info("Age declaration accepted by account %s (version %s)", key, POLICY_VERSION)
    return record


def record_local_acceptance(
    *,
    policy: AudiencePolicy | None = None,
) -> dict[str, Any]:
    """Record that the operator of a single-user install accepted the declaration.

    This is the same statement as an account acknowledgement, recorded against the
    install instead of an account, because an install running without accounts is
    the default local deployment and has nobody to attribute it to. It is never
    copied into an account record: enabling accounts later asks each new account
    itself.
    """

    active = policy if policy is not None else resolve()
    if active.mode != MODE_ADULTS_ONLY:
        raise ValueError("No age declaration is in force for this deployment.")

    record = {
        "scope": LOCAL_SCOPE,
        "policy_version": POLICY_VERSION,
        "min_age": ADULT_MIN_AGE,
        "method": METHOD_SELF_ATTESTATION,
        "accepted_at": _utc_now(),
    }
    with _ACCEPTANCE_WRITE_LOCK:
        _write(_load(), record)
    logger.info("Age declaration accepted by the local install (version %s)", POLICY_VERSION)
    return record


def local_eligibility(
    *,
    policy: AudiencePolicy | None = None,
) -> dict[str, Any]:
    """Whether this install may be used without an account, and why not.

    Same shape as :func:`eligibility` so the interface renders one consent screen
    for both, with ``scope`` distinguishing which one it is.
    """

    active = policy if policy is not None else resolve()
    required = active.mode == MODE_ADULTS_ONLY
    record: dict[str, Any] | None = None
    unreadable = ""
    try:
        record = local_acceptance()
    except AudienceStoreError as exc:
        unreadable = str(exc)

    accepted_version = str((record or {}).get("policy_version") or "")
    current = bool(record) and accepted_version == POLICY_VERSION
    satisfied = current if required else True

    reason_key = ""
    if unreadable:
        reason_key = "audienceRecordUnavailable"
    elif not required:
        reason_key = ""
    elif record is None:
        reason_key = "audienceAgeDeclarationRequired"
    elif not current:
        reason_key = "audienceAgeDeclarationStale"

    return {
        "audience_mode": active.mode,
        "scope": LOCAL_SCOPE,
        "required": required,
        "satisfied": satisfied,
        "accepted_at": str((record or {}).get("accepted_at") or ""),
        "accepted_version": accepted_version,
        "policy_version": POLICY_VERSION,
        "min_age": ADULT_MIN_AGE,
        "reason_key": reason_key,
        "detail": (
            unreadable
            or (
                ""
                if satisfied
                else (
                    "This install has not accepted the current age declaration. "
                    f"It must confirm it is {ADULT_MIN_AGE} or older to continue."
                )
            )
        ),
    }


def eligibility(
    user_id: str,
    *,
    policy: AudiencePolicy | None = None,
    username: str = "",
) -> dict[str, Any]:
    """Whether this account may use the application, and why not.

    Four facts stay separate, because each has a different fix: the deployment's
    declared audience, whether that declaration requires an acceptance at all,
    whether this account has accepted it, and whether what it accepted is the
    current version.
    """

    active = policy if policy is not None else resolve()
    required = active.mode == MODE_ADULTS_ONLY
    record: dict[str, Any] | None = None
    unreadable = ""
    try:
        record = acceptance_for(user_id)
    except AudienceStoreError as exc:
        unreadable = str(exc)

    accepted_version = str((record or {}).get("policy_version") or "")
    current = bool(record) and accepted_version == POLICY_VERSION
    satisfied = current if required else True

    reason_key = ""
    if unreadable:
        reason_key = "audienceRecordUnavailable"
    elif not required:
        reason_key = ""
    elif record is None:
        reason_key = "audienceAgeDeclarationRequired"
    elif not current:
        reason_key = "audienceAgeDeclarationStale"

    return {
        "audience_mode": active.mode,
        "scope": "account",
        "required": required,
        "satisfied": satisfied,
        "accepted_at": str((record or {}).get("accepted_at") or ""),
        "accepted_version": accepted_version,
        "policy_version": POLICY_VERSION,
        "min_age": ADULT_MIN_AGE,
        "reason_key": reason_key,
        "detail": (
            unreadable
            or (
                ""
                if satisfied
                else (
                    "This account has not accepted the current age declaration. "
                    f"It must confirm it is {ADULT_MIN_AGE} or older to continue."
                )
            )
        ),
    }


__all__ = [
    "ACCEPTANCE_FILENAME",
    "AudienceStoreError",
    "LOCAL_SCOPE",
    "METHOD_SELF_ATTESTATION",
    "acceptance_for",
    "eligibility",
    "local_acceptance",
    "local_eligibility",
    "record_acceptance",
    "record_local_acceptance",
]
