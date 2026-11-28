"""Administrator reconciliation of ambiguous AI reservations.

The accounting layer charges the full reservation when a dispatched request's
final usage is unknown, and reporting could only *detect* the resulting rows.
This module adds the smallest mutation that carries real evidence — releasing a
reservation the canonical ledger itself proves was never dispatched — plus an
append-only audit trail for every operator decision, including the ones that
change nothing.

Rules the code enforces, in order of importance:

* **No action edits consumed tokens.** There is no "set usage" operation, and no
  action turns a conservative hold into confirmed consumption.
* **A hold can be reviewed and stays charged.** ``mark_reviewed_hold_retained``
  records a decision without moving capacity, which is what an administrator
  usually needs: "we looked, we are keeping the conservative charge".
* **Only proven non-dispatches may be released.** ``release_proven_non_dispatched``
  requires ``dispatch_proven = 0`` on a row that is still ``reserved`` with no
  reported usage. Age is never evidence; a missing receipt is never zero.
* **Every decision is auditable and single-application.** The audit row and the
  reservation change are written in one ``BEGIN IMMEDIATE`` transaction, the
  audit table rejects UPDATE and DELETE at the SQLite level, and a replayed
  idempotency key returns the original decision instead of applying it twice.

Read-only queue and detail helpers open the ledger with ``mode=ro`` exactly like
the reporting layer, so an administrator merely looking at a row cannot change
it.
"""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from deeptutor.services.llm import reservations as ledger
from deeptutor.services.llm.usage_reporting import (
    LedgerFile,
    ReportRequest,
    _category,
    _charge,
    _connect_read_only,
    _iso,
    installation_ledgers,
)

#: The only actions an operator may take. Both are deliberately narrow.
ACTION_REVIEW = "mark_reviewed_hold_retained"
ACTION_RELEASE = "release_proven_non_dispatched"
ACTIONS = (ACTION_REVIEW, ACTION_RELEASE)

#: Why an operator acted. Free text is a separate, short, justified field.
REASON_CODES = frozenset(
    {
        "ambiguous_usage",
        "provider_evidence_missing",
        "undispatched_verified",
        "operator_policy",
    }
)

MAX_JUSTIFICATION = 500
MAX_EVIDENCE_REF = 200

_UNRESOLVED_STATES = (ledger.STATE_RESERVED, ledger.STATE_HELD)


class ReconciliationRejected(ValueError):
    """The action is not allowed for the row's current state."""

    def __init__(self, message: str, *, allowed: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.allowed = allowed


class ReservationNotFound(LookupError):
    """No such reservation in the named account's ledger."""


_ROW_COLUMNS = (
    "reservation_id",
    "created_at",
    "settled_at",
    "installation_scope",
    "user_id",
    "capability",
    "gateway_type",
    "provider",
    "requested_model",
    "actual_model",
    "status",
    "reservation_state",
    "reserved_input_tokens",
    "reserved_output_tokens",
    "reserved_total_tokens",
    "reported_input_tokens",
    "reported_output_tokens",
    "reported_total_tokens",
    "cached_input_tokens",
    "reasoning_tokens",
    "settled_tokens",
    "estimated",
    "usage_source",
    "usage_confidence",
    "bound_kind",
    "dispatch_proven",
    "dispatch_state",
    "idempotency_key",
    "external_id",
    "attempt_index",
)

_AUDIT_COLUMNS = (
    "audit_id",
    "audit_seq",
    "reservation_id",
    "created_at",
    "actor_id",
    "actor_username",
    "action",
    "previous_state",
    "new_state",
    "previous_status",
    "new_status",
    "reason_code",
    "justification",
    "evidence_ref",
    "idempotency_key",
)


# --------------------------------------------------------------------------- #
# evidence rules


def _release_evidence(row: dict[str, Any]) -> tuple[bool, str]:
    """Whether the ledger proves this reservation was never dispatched."""
    if str(row.get("reservation_state") or "") != ledger.STATE_RESERVED:
        return False, "only an active reservation can be released"
    # Release needs a *positive* record that no transport capable of upstream
    # delivery ran. Absence of a dispatch flag is not that record.
    dispatch_state = str(row.get("dispatch_state") or "")
    if dispatch_state == ledger.DISPATCH_UNKNOWN_LEGACY:
        return False, (
            "a pre-C5 row cannot prove it was never sent, so it stays charged"
        )
    if dispatch_state != ledger.DISPATCH_NOT_ATTEMPTED:
        return False, "a possible dispatch was recorded; unknown usage must stay charged"
    if bool(row.get("dispatch_proven")):
        return False, "dispatch is proven; unknown usage must stay charged"
    if row.get("settled_at") is not None:
        return False, "the reservation already settled"
    if row.get("reported_total_tokens") is not None:
        return False, "provider usage is recorded on this row"
    return True, "no dispatch is recorded and no usage was reported"


def proposals(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The actions this exact row supports, with the reason for each verdict."""
    state = str(row.get("reservation_state") or "")
    releasable, release_reason = _release_evidence(row)
    review_allowed = state in _UNRESOLVED_STATES
    return [
        {
            "action": ACTION_REVIEW,
            "allowed": review_allowed,
            "reason": (
                "record an operator decision while keeping the capacity charged"
                if review_allowed
                else "the row is already terminal"
            ),
            "changes_capacity": False,
        },
        {
            "action": ACTION_RELEASE,
            "allowed": releasable,
            "reason": release_reason,
            "changes_capacity": True,
        },
    ]


def allowed_actions(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(item["action"] for item in proposals(row) if item["allowed"])


# --------------------------------------------------------------------------- #
# read side


def _ledger_for(owner_id: str) -> LedgerFile:
    """Resolve an account id to its ledger using the discovered account set.

    The API never accepts a filesystem path: an id that does not correspond to a
    ledger this installation already knows about is simply not found, so no
    traversal or arbitrary-file read is reachable from a request.
    """
    wanted = str(owner_id or "").strip()
    if not wanted:
        raise ReservationNotFound("an account id is required")
    for candidate in installation_ledgers():
        if candidate.owner_id == wanted:
            return candidate
    raise ReservationNotFound("no ledger exists for that account")


def _connect_for_write(file: LedgerFile) -> sqlite3.Connection:
    conn = ledger.connect(file.path)
    conn.row_factory = sqlite3.Row
    return conn


def _audit_events(conn: sqlite3.Connection, reservation_id: str) -> list[dict[str, Any]]:
    """Audit trail for one reservation, from a read-only connection.

    The table arrives with the first operator decision. A ledger written before
    this phase therefore has no audit table yet, and a read-only connection
    cannot create one — that is an empty trail, not an error.
    """
    present = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table'"
        " AND name = 'ai_reconciliation_audit'"
    ).fetchone()
    if not present:
        return []
    rows = conn.execute(
        "SELECT * FROM ai_reconciliation_audit WHERE reservation_id = ? ORDER BY audit_seq",
        (reservation_id,),
    ).fetchall()
    return [_audit_public(dict(row)) for row in rows]


def _audit_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "audit_id": str(row.get("audit_id") or ""),
        "sequence": int(row.get("audit_seq") or 0),
        "reservation_id": str(row.get("reservation_id") or ""),
        "at": _iso(float(row["created_at"])) if row.get("created_at") else None,
        "actor_id": str(row.get("actor_id") or ""),
        "actor_username": str(row.get("actor_username") or ""),
        "action": str(row.get("action") or ""),
        "previous_state": str(row.get("previous_state") or ""),
        "new_state": str(row.get("new_state") or ""),
        "previous_status": str(row.get("previous_status") or ""),
        "new_status": str(row.get("new_status") or ""),
        "reason_code": str(row.get("reason_code") or ""),
        "justification": str(row.get("justification") or ""),
        "evidence_ref": str(row.get("evidence_ref") or ""),
    }


def _public_row(row: dict[str, Any], now: float) -> dict[str, Any]:
    """The canonical state plus the evidence an operator needs to judge it."""
    created = row.get("created_at")
    return {
        "reservation_id": str(row.get("reservation_id") or ""),
        "owner_id": str(row.get("user_id") or ""),
        "created_at": _iso(float(created)) if created else None,
        "settled_at": _iso(float(row["settled_at"])) if row.get("settled_at") else None,
        "age_seconds": max(0.0, now - float(created)) if created else None,
        "capability": str(row.get("capability") or ""),
        "provider": str(row.get("provider") or ""),
        "gateway_type": str(row.get("gateway_type") or ""),
        "requested_model": str(row.get("requested_model") or ""),
        "actual_model": str(row.get("actual_model") or ""),
        "status": str(row.get("status") or ""),
        "reservation_state": str(row.get("reservation_state") or ""),
        "usage_category": _category(row),
        "usage_source": str(row.get("usage_source") or ""),
        "usage_confidence": str(row.get("usage_confidence") or ""),
        "dispatch_proven": bool(row.get("dispatch_proven")),
        # Exposed so an operator can see whether release is even conceivable for
        # this row; empty for a ledger that predates the column.
        "dispatch_state": str(row.get("dispatch_state") or ""),
        "attempt_index": int(row.get("attempt_index") or 0),
        "bound_kind": str(row.get("bound_kind") or ""),
        "reserved_tokens": int(row.get("reserved_total_tokens") or 0),
        "reserved_input_tokens": int(row.get("reserved_input_tokens") or 0),
        "reserved_output_tokens": int(row.get("reserved_output_tokens") or 0),
        "reported_tokens": (
            int(row["reported_total_tokens"])
            if row.get("reported_total_tokens") is not None
            else None
        ),
        "settled_tokens": (
            int(row["settled_tokens"]) if row.get("settled_tokens") is not None else None
        ),
        "charged_tokens": _charge(row),
        "external_id": str(row.get("external_id") or ""),
        "proposals": proposals(row),
    }


def queue(
    request: ReportRequest,
    *,
    limit: int = 50,
    offset: int = 0,
    owner_id: str = "",
) -> dict[str, Any]:
    """Unresolved reservations (reserved or conservatively held), newest first.

    Read-only. The queue is the evidence surface: each row carries its own
    allowed actions so the UI cannot offer an action the server would refuse.
    """
    now = request.now or time.time()
    files = (
        (_ledger_for(owner_id),) if owner_id else tuple(installation_ledgers())
    )
    rows: list[dict[str, Any]] = []
    for file in files:
        conn = _connect_read_only(file.path)
        if conn is None:
            continue
        try:
            statement = (
                f"SELECT {', '.join(_ROW_COLUMNS)} FROM ai_reservations"
                " WHERE reservation_state IN (?, ?) AND created_at >= ? AND created_at < ?"
            )
            params: list[Any] = [
                *_UNRESOLVED_STATES,
                request.window.start,
                request.window.end,
            ]
            if request.owner_id:
                statement += " AND user_id = ?"
                params.append(request.owner_id)
            statement += " ORDER BY created_at DESC"
            for raw in conn.execute(statement, params):
                row = dict(raw)
                row["_ledger_owner"] = file.owner_id
                row["_audits"] = _audit_events(conn, row["reservation_id"])
                rows.append(row)
        finally:
            conn.close()

    rows.sort(key=lambda item: float(item.get("created_at") or 0.0), reverse=True)
    bounded = max(1, min(200, int(limit)))
    start = max(0, int(offset))
    page = rows[start : start + bounded]
    return {
        "window": request.window.public(),
        "scope": {"kind": "installation", "owner_id": request.owner_id},
        "pagination": {
            "limit": bounded,
            "offset": start,
            "total": len(rows),
            "has_more": start + bounded < len(rows),
        },
        "actions": [
            {
                "action": ACTION_REVIEW,
                "changes_capacity": False,
                "description": "Record an operator decision; the hold stays charged.",
            },
            {
                "action": ACTION_RELEASE,
                "changes_capacity": True,
                "description": (
                    "Release a reservation the ledger proves was never dispatched. "
                    "Never available for a dispatched request."
                ),
            },
        ],
        "reason_codes": sorted(REASON_CODES),
        "reservations": [
            {**_public_row(row, now), "audit_events": row.get("_audits", [])}
            for row in page
        ],
        "note": (
            "Read-only queue. No amount of elapsed time makes a dispatched request "
            "releasable; unknown usage stays charged until real evidence arrives."
        ),
    }


def detail(
    request: ReportRequest,
    reservation_id: str,
    *,
    owner_id: str = "",
) -> dict[str, Any]:
    """One reservation with its full audit trail, read-only."""
    now = request.now or time.time()
    files = (_ledger_for(owner_id),) if owner_id else tuple(installation_ledgers())
    for file in files:
        conn = _connect_read_only(file.path)
        if conn is None:
            continue
        try:
            # A ledger written before C5 has no `dispatch_state`. Read what is
            # there rather than failing the admin view with `no such column`;
            # the absent value reads as "not proven safe", so it stays held.
            raw = conn.execute(
                f"SELECT {ledger.select_columns(conn, _ROW_COLUMNS)} FROM ai_reservations"
                " WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if raw is None:
                continue
            row = dict(raw)
            return {
                "reservation": _public_row(row, now),
                "owner_id": str(row.get("user_id") or file.owner_id),
                "audit_events": _audit_events(conn, reservation_id),
                "allowed_actions": list(allowed_actions(row)),
                "read_only": True,
            }
        finally:
            conn.close()
    raise ReservationNotFound("no such reservation")


# --------------------------------------------------------------------------- #
# write side


def _validate(
    action: str,
    reason_code: str,
    justification: str,
    evidence_ref: str,
    idempotency_key: str,
) -> None:
    if action not in ACTIONS:
        raise ReconciliationRejected(
            f"action must be one of {', '.join(ACTIONS)}", allowed=ACTIONS
        )
    if reason_code not in REASON_CODES:
        raise ReconciliationRejected(
            f"reason_code must be one of {', '.join(sorted(REASON_CODES))}"
        )
    if len(justification or "") > MAX_JUSTIFICATION:
        raise ReconciliationRejected(f"justification exceeds {MAX_JUSTIFICATION} characters")
    if len(evidence_ref or "") > MAX_EVIDENCE_REF:
        raise ReconciliationRejected(f"evidence_ref exceeds {MAX_EVIDENCE_REF} characters")
    if not str(idempotency_key or "").strip():
        raise ReconciliationRejected("an idempotency key is required")


def reconcile(
    *,
    owner_id: str,
    reservation_id: str,
    action: str,
    actor_id: str,
    actor_username: str,
    reason_code: str,
    idempotency_key: str,
    justification: str = "",
    evidence_ref: str = "",
    now: float | None = None,
) -> dict[str, Any]:
    """Apply one reconciliation decision transactionally.

    Returns the reservation after the decision, the audit row that recorded it,
    and whether this call was a replay of an earlier decision.
    """
    _validate(action, reason_code, justification, evidence_ref, idempotency_key)
    file = _ledger_for(owner_id)
    stamp = float(now if now is not None else time.time())

    conn = _connect_for_write(file)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            previous_audit = conn.execute(
                "SELECT * FROM ai_reconciliation_audit WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if previous_audit is not None:
                # Replay: the decision already happened. Return it unchanged.
                current = conn.execute(
                    f"SELECT {', '.join(_ROW_COLUMNS)} FROM ai_reservations"
                    " WHERE reservation_id = ?",
                    (reservation_id,),
                ).fetchone()
                conn.execute("COMMIT")
                return {
                    "applied": False,
                    "duplicate": True,
                    "reservation": _public_row(dict(current), stamp) if current else None,
                    "audit": _audit_public(dict(previous_audit)),
                    "allowed_actions": (
                        list(allowed_actions(dict(current))) if current else []
                    ),
                }

            raw = conn.execute(
                f"SELECT {', '.join(_ROW_COLUMNS)} FROM ai_reservations"
                " WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if raw is None:
                raise ReservationNotFound("no such reservation")
            row = dict(raw)

            allowed = allowed_actions(row)
            if action not in allowed:
                raise ReconciliationRejected(
                    (
                        f"{action} is not allowed while the reservation is "
                        f"{row['reservation_state']} with status {row['status']}"
                    ),
                    allowed=allowed,
                )

            previous_state = str(row["reservation_state"])
            previous_status = str(row["status"])
            new_state = previous_state
            new_status = previous_status

            if action == ACTION_RELEASE:
                cursor = conn.execute(
                    "UPDATE ai_reservations SET status = ?, reservation_state = ?,"
                    " settled_at = ?, settled_tokens = 0, estimated = 1,"
                    " usage_source = ?, usage_confidence = 'none'"
                    " WHERE reservation_id = ? AND reservation_state = ?"
                    " AND dispatch_proven = 0 AND settled_at IS NULL"
                    " AND dispatch_state = ?",
                    (
                        "released_undispatched",
                        ledger.STATE_RELEASED,
                        stamp,
                        "released_no_dispatch_proven",
                        reservation_id,
                        ledger.STATE_RESERVED,
                        ledger.DISPATCH_NOT_ATTEMPTED,
                    ),
                )
                if cursor.rowcount != 1:
                    raise ReconciliationRejected(
                        "the reservation changed while this decision was being applied",
                        allowed=allowed,
                    )
                new_state = ledger.STATE_RELEASED
                new_status = "released_undispatched"

            audit_id = f"rec_{int(stamp * 1_000_000):x}_{reservation_id[-8:]}"
            seq_row = conn.execute(
                "SELECT COALESCE(MAX(audit_seq), 0) FROM ai_reconciliation_audit"
            ).fetchone()
            conn.execute(
                "INSERT INTO ai_reconciliation_audit ("
                + ", ".join(_AUDIT_COLUMNS)
                + ") VALUES ("
                + ", ".join("?" for _ in _AUDIT_COLUMNS)
                + ")",
                (
                    audit_id,
                    int(seq_row[0] or 0) + 1,
                    reservation_id,
                    stamp,
                    actor_id,
                    actor_username,
                    action,
                    previous_state,
                    new_state,
                    previous_status,
                    new_status,
                    reason_code,
                    justification or "",
                    evidence_ref or "",
                    idempotency_key,
                ),
            )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise

        updated = conn.execute(
            f"SELECT {', '.join(_ROW_COLUMNS)} FROM ai_reservations"
            " WHERE reservation_id = ?",
            (reservation_id,),
        ).fetchone()
        audit = conn.execute(
            "SELECT * FROM ai_reconciliation_audit WHERE audit_id = ?", (audit_id,)
        ).fetchone()
        return {
            "applied": action == ACTION_RELEASE,
            "duplicate": False,
            "reservation": _public_row(dict(updated), stamp) if updated else None,
            "audit": _audit_public(dict(audit)) if audit else None,
            "allowed_actions": list(allowed_actions(dict(updated))) if updated else [],
            "capacity_changed": action == ACTION_RELEASE,
        }
    finally:
        conn.close()


__all__ = [
    "ACTIONS",
    "ACTION_RELEASE",
    "ACTION_REVIEW",
    "REASON_CODES",
    "ReconciliationRejected",
    "ReservationNotFound",
    "allowed_actions",
    "detail",
    "proposals",
    "queue",
    "reconcile",
]
