"""Explicit guardian-to-learner authorization records.

A relationship is either ``pending`` (one account asked, the learner has not
confirmed) or ``active`` (the learner confirmed, or an administrator linked the
accounts). Only an ``active`` record authorizes anything — see
:func:`guardian_can_access`. ``revoked`` is not a status of its own: a record
with ``revoked_at`` set is history and authorizes nothing regardless of status.

A pending record carries a single-use code. Only the SHA-256 of that code is
stored, so reading the file cannot recreate an invitation; the learner accepts
by submitting the code from their own authenticated session. Possession of the
code proves the two accounts exchanged it, not that anyone is a legal guardian:
the learner's acceptance is the authorization act.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
import threading
from typing import Any
from uuid import uuid4

from deeptutor.services.file_io import atomic_write_text

from .identity import get_user_by_id
from .paths import SYSTEM_ROOT

GUARDIANS_FILE = SYSTEM_ROOT / "guardians.json"
GUARDIAN_PERMISSIONS = frozenset(
    {"assign_materials", "manage_restrictions", "view_reports", "reset_credentials"}
)

#: Scopes a guardian may ask for through the self-service link flow. Credential
#: reset stays administrator-only: it can lock the learner out of their own
#: account, which is not a grant two ordinary accounts should exchange.
SELF_SERVICE_PERMISSIONS = frozenset({"assign_materials", "manage_restrictions", "view_reports"})

LINK_STATUS_PENDING = "pending"
LINK_STATUS_ACTIVE = "active"

#: How long an unconfirmed invitation code stays usable.
LINK_CODE_TTL_HOURS = 72
#: Wrong-code attempts before the invitation is destroyed.
MAX_LINK_CODE_ATTEMPTS = 5
#: Open (unconfirmed) invitations one account may have outstanding.
MAX_OPEN_REQUESTS_PER_ACCOUNT = 5

_GUARDIANS_WRITE_LOCK = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _parse_time(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _invite_expired(record: dict[str, Any]) -> bool:
    """A pending record whose code has lapsed can never be accepted."""
    if record.get("status") != LINK_STATUS_PENDING:
        return False
    expires_at = _parse_time(record.get("invite_expires_at"))
    return expires_at is None or expires_at <= datetime.now(timezone.utc)


def _canonical_record(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    relationship_id = str(value.get("id") or f"ga_{uuid4().hex}")
    guardian_user_id = str(value.get("guardian_user_id") or "")
    learner_user_id = str(value.get("learner_user_id") or "")
    if not guardian_user_id or not learner_user_id:
        return None
    raw_permissions = value.get("permissions") if isinstance(value.get("permissions"), list) else []
    permissions = sorted(
        {
            str(item)
            for item in raw_permissions
            if isinstance(raw_permissions, list) and str(item) in GUARDIAN_PERMISSIONS
        }
    )
    revoked_at = value.get("revoked_at")
    # Records written before invitations existed are already-authorized links.
    status = str(value.get("status") or "").strip()
    if status not in {LINK_STATUS_PENDING, LINK_STATUS_ACTIVE}:
        status = LINK_STATUS_ACTIVE
    invite_hash = str(value.get("invite_hash") or "")
    if status == LINK_STATUS_PENDING and not invite_hash:
        # A pending record with no verifier can never be accepted; keeping it
        # would show the learner an invitation that cannot be confirmed.
        return None
    if status == LINK_STATUS_ACTIVE:
        invite_hash = ""
    granted_at = str(
        value.get("granted_at") or ("" if status == LINK_STATUS_PENDING else _utc_now())
    )
    return {
        "id": relationship_id,
        "guardian_user_id": guardian_user_id,
        "learner_user_id": learner_user_id,
        "permissions": permissions,
        "status": status,
        "initiated_by": str(
            value.get("initiated_by") or ("admin" if status == LINK_STATUS_ACTIVE else "")
        ),
        "granted_at": granted_at,
        "activated_at": (
            str(value.get("activated_at") or granted_at) if status == LINK_STATUS_ACTIVE else ""
        ),
        "invite_hash": invite_hash,
        "invite_expires_at": (
            str(value.get("invite_expires_at") or "") if status == LINK_STATUS_PENDING else ""
        ),
        "invite_attempts": (
            int(value.get("invite_attempts") or 0) if status == LINK_STATUS_PENDING else 0
        ),
        "revoked_at": str(revoked_at) if revoked_at else None,
        "revoked_by": str(value.get("revoked_by") or "") if revoked_at else "",
        "revocation_reason": (str(value.get("revocation_reason") or "") if revoked_at else ""),
    }


def _load_records() -> list[dict[str, Any]]:
    try:
        loaded = json.loads(GUARDIANS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(loaded, list):
        return []
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in loaded:
        record = _canonical_record(value)
        if record is None or record["id"] in seen:
            continue
        seen.add(record["id"])
        records.append(record)
    return records


def _write_records(records: list[dict[str, Any]]) -> None:
    GUARDIANS_FILE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(GUARDIANS_FILE, json.dumps(records, indent=2, ensure_ascii=False))


class GuardianUnavailable(PermissionError):
    """Guardian authority cannot exist in this deployment's product audience.

    Distinct from :class:`ValueError` on purpose: a value error means the request
    was malformed, while this means the *feature* is out of scope. Callers must be
    able to tell a person which of the two happened.
    """


def _require_guardian_audience() -> None:
    """The authority check, at the store rather than at a route.

    Gating here means a new endpoint, an internal call, or a script that creates a
    guardian link all meet the same rule. The API layer adds an explicit 403 with a
    readable reason on top; neither layer alone is the boundary.
    """

    from .audience import resolve

    if resolve().adults_only:
        raise GuardianUnavailable(
            "Guardian and child supervision features are not available because "
            "this deployment serves adults only."
        )


def _require_ordinary_user(user_id: str, label: str) -> None:
    user_record = get_user_by_id(user_id)
    if user_record is None:
        raise ValueError(f"Unknown {label} user id: {user_id}")
    _username, record = user_record
    if str(record.get("role") or "user") == "admin":
        raise ValueError(f"Admin users cannot be {label}s.")
    preset = str(record.get("preset") or "standard")
    if label == "learner" and preset != "learner":
        raise ValueError("Guardian authorization requires a learner account.")
    if label == "guardian" and preset == "learner":
        raise ValueError("Learner accounts cannot be guardians.")


def authorize_guardian(
    guardian_user_id: str,
    learner_user_id: str,
    permissions: set[str] | frozenset[str] | list[str],
) -> dict[str, Any]:
    _require_guardian_audience()
    _require_ordinary_user(guardian_user_id, "guardian")
    _require_ordinary_user(learner_user_id, "learner")
    if guardian_user_id == learner_user_id:
        raise ValueError("A user cannot guard their own account.")
    allowed = sorted({item for item in permissions if item in GUARDIAN_PERMISSIONS})
    if not allowed:
        raise ValueError("At least one guardian permission is required.")

    with _GUARDIANS_WRITE_LOCK:
        records = _load_records()
        if any(
            record["guardian_user_id"] == guardian_user_id
            and record["learner_user_id"] == learner_user_id
            and record["revoked_at"] is None
            for record in records
        ):
            raise ValueError("This guardian is already authorized for the learner.")
        if any(
            record["guardian_user_id"] == learner_user_id
            and record["learner_user_id"] == guardian_user_id
            and record["revoked_at"] is None
            for record in records
        ):
            raise ValueError("A learner cannot guard their active guardian.")
        # An administrator linking the accounts settles any open invitation for
        # the same pair; leaving it pending would show a stale code afterwards.
        records = [
            record
            for record in records
            if not (
                record["status"] == LINK_STATUS_PENDING
                and record["guardian_user_id"] == guardian_user_id
                and record["learner_user_id"] == learner_user_id
            )
        ]
        now = _utc_now()
        record = {
            "id": f"ga_{uuid4().hex}",
            "guardian_user_id": guardian_user_id,
            "learner_user_id": learner_user_id,
            "permissions": allowed,
            "status": LINK_STATUS_ACTIVE,
            "initiated_by": "admin",
            "granted_at": now,
            "activated_at": now,
            "invite_hash": "",
            "invite_expires_at": "",
            "invite_attempts": 0,
            "revoked_at": None,
            "revoked_by": "",
            "revocation_reason": "",
        }
        records.append(record)
        _write_records(records)
    return deepcopy(record)


def public_relationship(record: dict[str, Any]) -> dict[str, Any]:
    """A relationship as a client may see it: never the invitation verifier."""
    view = {key: value for key, value in record.items() if key != "invite_hash"}
    view["has_invite"] = bool(record.get("invite_hash"))
    return view


def _open_pending(records: list[dict[str, Any]], *, account_id: str) -> list[dict[str, Any]]:
    return [
        record
        for record in records
        if record["status"] == LINK_STATUS_PENDING
        and record["revoked_at"] is None
        and account_id in (record["guardian_user_id"], record["learner_user_id"])
        and not _invite_expired(record)
    ]


def request_guardian_link(
    guardian_user_id: str,
    learner_user_id: str,
    permissions: set[str] | frozenset[str] | list[str] | None = None,
) -> tuple[dict[str, Any], str]:
    """Ask a learner to confirm a guardian link. Returns ``(record, code)``.

    The returned code is shown once, to the requesting account only; the store
    keeps just its hash. Nothing is authorized until the learner accepts.
    """
    _require_guardian_audience()
    _require_ordinary_user(guardian_user_id, "guardian")
    _require_ordinary_user(learner_user_id, "learner")
    if guardian_user_id == learner_user_id:
        raise ValueError("A user cannot guard their own account.")
    requested = sorted(
        {
            item
            for item in (permissions if permissions is not None else ["view_reports"])
            if item in GUARDIAN_PERMISSIONS
        }
    )
    if not requested:
        raise ValueError("At least one guardian permission is required.")
    unsupported = sorted(set(requested) - SELF_SERVICE_PERMISSIONS)
    if unsupported:
        raise ValueError(
            "Those permissions can only be granted by an administrator: " + ", ".join(unsupported)
        )

    code = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=LINK_CODE_TTL_HOURS)

    with _GUARDIANS_WRITE_LOCK:
        records = _load_records()
        if any(
            record["guardian_user_id"] == guardian_user_id
            and record["learner_user_id"] == learner_user_id
            and record["status"] == LINK_STATUS_ACTIVE
            and record["revoked_at"] is None
            for record in records
        ):
            raise ValueError("This guardian is already authorized for the learner.")
        if any(
            record["guardian_user_id"] == learner_user_id
            and record["learner_user_id"] == guardian_user_id
            and record["status"] == LINK_STATUS_ACTIVE
            and record["revoked_at"] is None
            for record in records
        ):
            raise ValueError("A learner cannot guard their active guardian.")
        # Re-requesting the same learner rotates the code instead of piling up
        # invitations the learner has to disambiguate.
        records = [
            record
            for record in records
            if not (
                record["status"] == LINK_STATUS_PENDING
                and record["guardian_user_id"] == guardian_user_id
                and record["learner_user_id"] == learner_user_id
            )
        ]
        if (
            len(_open_pending(records, account_id=guardian_user_id))
            >= MAX_OPEN_REQUESTS_PER_ACCOUNT
        ):
            raise ValueError(
                "Too many open guardian requests. Cancel one before asking another learner."
            )
        now = _utc_now()
        record = {
            "id": f"ga_{uuid4().hex}",
            "guardian_user_id": guardian_user_id,
            "learner_user_id": learner_user_id,
            "permissions": requested,
            "status": LINK_STATUS_PENDING,
            "initiated_by": guardian_user_id,
            "granted_at": "",
            "activated_at": "",
            "invite_hash": _hash_code(code),
            "invite_expires_at": expires_at.isoformat(),
            "invite_attempts": 0,
            "revoked_at": None,
            "revoked_by": "",
            "revocation_reason": "",
        }
        records.append(record)
        _write_records(records)
    return deepcopy(record), code


def accept_guardian_link(
    learner_user_id: str,
    relationship_id: str,
    code: str,
) -> dict[str, Any]:
    """Activate a pending link after the learner submits the invitation code."""
    _require_guardian_audience()
    submitted = str(code or "").strip()
    if not submitted:
        raise ValueError("An invitation code is required.")
    with _GUARDIANS_WRITE_LOCK:
        records = _load_records()
        target = next(
            (
                record
                for record in records
                if record["id"] == relationship_id
                and record["learner_user_id"] == learner_user_id
                and record["status"] == LINK_STATUS_PENDING
                and record["revoked_at"] is None
            ),
            None,
        )
        if target is None:
            raise ValueError("No pending guardian request matches this account.")
        if _invite_expired(target):
            records = [record for record in records if record["id"] != relationship_id]
            _write_records(records)
            raise ValueError("This invitation has expired. Ask for a new one.")
        if not hmac.compare_digest(target["invite_hash"], _hash_code(submitted)):
            target["invite_attempts"] = int(target["invite_attempts"]) + 1
            if target["invite_attempts"] >= MAX_LINK_CODE_ATTEMPTS:
                records = [record for record in records if record["id"] != relationship_id]
            _write_records(records)
            raise ValueError("Incorrect invitation code.")
        # Presets are re-checked here because acceptance is the point where the
        # relationship starts authorizing data access.
        _require_ordinary_user(target["guardian_user_id"], "guardian")
        _require_ordinary_user(learner_user_id, "learner")
        now = _utc_now()
        target["status"] = LINK_STATUS_ACTIVE
        target["granted_at"] = now
        target["activated_at"] = now
        target["invite_hash"] = ""
        target["invite_expires_at"] = ""
        target["invite_attempts"] = 0
        _write_records(records)
        return deepcopy(target)


def decline_guardian_link(
    learner_user_id: str,
    relationship_id: str,
    *,
    reason: str = "learner_declined",
) -> dict[str, Any] | None:
    """The learner refuses a pending request (or withdraws an active link)."""
    with _GUARDIANS_WRITE_LOCK:
        records = _load_records()
        for record in records:
            if record["id"] != relationship_id or record["learner_user_id"] != learner_user_id:
                continue
            if record["revoked_at"] is None:
                record["revoked_at"] = _utc_now()
                record["revoked_by"] = learner_user_id
                record["revocation_reason"] = reason
                record["invite_hash"] = ""
                record["invite_expires_at"] = ""
                _write_records(records)
            return deepcopy(record)
    return None


def cancel_guardian_request(
    guardian_user_id: str,
    relationship_id: str,
) -> dict[str, Any] | None:
    """The requesting account withdraws its own unanswered invitation."""
    with _GUARDIANS_WRITE_LOCK:
        records = _load_records()
        for record in records:
            if record["id"] != relationship_id:
                continue
            if record["guardian_user_id"] != guardian_user_id:
                return None
            if record["status"] != LINK_STATUS_PENDING or record["revoked_at"] is not None:
                return None
            record["revoked_at"] = _utc_now()
            record["revoked_by"] = guardian_user_id
            record["revocation_reason"] = "request_withdrawn"
            record["invite_hash"] = ""
            record["invite_expires_at"] = ""
            _write_records(records)
            return deepcopy(record)
    return None


def pending_requests_for_learner(learner_user_id: str) -> list[dict[str, Any]]:
    """Unanswered, unexpired requests addressed to this learner."""
    return [
        deepcopy(record)
        for record in _load_records()
        if record["learner_user_id"] == learner_user_id
        and record["status"] == LINK_STATUS_PENDING
        and record["revoked_at"] is None
        and not _invite_expired(record)
    ]


def pending_requests_for_guardian(guardian_user_id: str) -> list[dict[str, Any]]:
    return [
        deepcopy(record)
        for record in _load_records()
        if record["guardian_user_id"] == guardian_user_id
        and record["status"] == LINK_STATUS_PENDING
        and record["revoked_at"] is None
        and not _invite_expired(record)
    ]


def active_guardians_for_learner(learner_user_id: str) -> list[dict[str, Any]]:
    """Who currently has access to this learner, for the learner's own view."""
    return [
        deepcopy(record)
        for record in _load_records()
        if record["learner_user_id"] == learner_user_id
        and record["status"] == LINK_STATUS_ACTIVE
        and record["revoked_at"] is None
    ]


def list_relationships(
    *,
    guardian_user_id: str | None = None,
    learner_user_id: str | None = None,
    include_revoked: bool = False,
) -> list[dict[str, Any]]:
    return [
        deepcopy(record)
        for record in _load_records()
        if (include_revoked or record["revoked_at"] is None)
        and (guardian_user_id is None or record["guardian_user_id"] == guardian_user_id)
        and (learner_user_id is None or record["learner_user_id"] == learner_user_id)
    ]


def relationship_by_id(relationship_id: str) -> dict[str, Any] | None:
    for record in _load_records():
        if record["id"] == relationship_id:
            return deepcopy(record)
    return None


def revoke_guardian(
    relationship_id: str,
    *,
    revoked_by: str,
    reason: str = "",
) -> dict[str, Any] | None:
    with _GUARDIANS_WRITE_LOCK:
        records = _load_records()
        for record in records:
            if record["id"] != relationship_id:
                continue
            if record["revoked_at"] is None:
                record["revoked_at"] = _utc_now()
                record["revoked_by"] = revoked_by
                record["revocation_reason"] = reason
                record["invite_hash"] = ""
                record["invite_expires_at"] = ""
                _write_records(records)
            return deepcopy(record)
    return None


def revoke_relationships_for_user(user_id: str, *, reason: str) -> int:
    with _GUARDIANS_WRITE_LOCK:
        records = _load_records()
        changed = 0
        now = _utc_now()
        for record in records:
            if user_id not in (
                record["guardian_user_id"],
                record["learner_user_id"],
            ):
                continue
            if record["revoked_at"] is not None:
                continue
            record["revoked_at"] = now
            record["revoked_by"] = "system"
            record["revocation_reason"] = reason
            changed += 1
        if changed:
            _write_records(records)
    return changed


def guardian_can_access(
    guardian_user_id: str,
    learner_user_id: str,
    permission: str,
) -> bool:
    try:
        # The audience is re-checked on every authorization question, so switching
        # the deployment to adult-only makes existing relationships dormant without
        # touching a single record.
        _require_guardian_audience()
        # Account presets may change after authorization. Re-check the current
        # identities so an old relationship never turns a former learner (or a
        # learner promoted into the guardian role) into an authorization path.
        _require_ordinary_user(guardian_user_id, "guardian")
        _require_ordinary_user(learner_user_id, "learner")
    except (ValueError, GuardianUnavailable):
        return False
    return any(
        record["guardian_user_id"] == guardian_user_id
        and record["learner_user_id"] == learner_user_id
        and record["status"] == LINK_STATUS_ACTIVE
        and record["revoked_at"] is None
        and permission in record["permissions"]
        for record in _load_records()
    )


__all__ = [
    "GUARDIANS_FILE",
    "GuardianUnavailable",
    "GUARDIAN_PERMISSIONS",
    "SELF_SERVICE_PERMISSIONS",
    "LINK_STATUS_ACTIVE",
    "LINK_STATUS_PENDING",
    "LINK_CODE_TTL_HOURS",
    "MAX_LINK_CODE_ATTEMPTS",
    "MAX_OPEN_REQUESTS_PER_ACCOUNT",
    "accept_guardian_link",
    "active_guardians_for_learner",
    "authorize_guardian",
    "cancel_guardian_request",
    "decline_guardian_link",
    "guardian_can_access",
    "list_relationships",
    "pending_requests_for_guardian",
    "pending_requests_for_learner",
    "public_relationship",
    "relationship_by_id",
    "request_guardian_link",
    "revoke_guardian",
    "revoke_relationships_for_user",
]
