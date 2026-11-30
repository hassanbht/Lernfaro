"""An installation-scoped atomic admission authority — prototype, not a rollout.

C9 measured the problem precisely. Consumption lives in **one SQLite file per
owner**, because that is how this product isolates accounts. Reading every owner's
``usage.sqlite3`` and summing gives an honest *report*, but it cannot give an
atomic *admission decision*: two workers can each read a total of 900 against a
limit of 1000, each decide a 100-unit request fits, and each commit into its own
file. One file's transaction says nothing about the other's.

The fix is not to write to both files "atomically". It is to separate the two
questions:

``organization_admission.sqlite3`` (this module)
    *May this dispatch start?* One file, one row per (dimension, window), claimed
    under ``BEGIN IMMEDIATE``. Because the read-decide-write happens inside a
    single serialized SQLite transaction, exactly one of two racing workers wins
    the last unit of capacity — across threads *and* across processes.

the owner's ``usage.sqlite3`` (``reservations.py``, unchanged)
    *What was actually consumed?* Still the canonical consumption ledger, still
    per owner, still the source of truth for reporting and reconciliation.

What is therefore transactional, and what is not
------------------------------------------------
Transactional: the capacity claim, the counter update, the duplicate-claim check
and the release, all inside this one file.

**Not** transactional: the write from this authority into an owner's ledger. A
crash between them leaves a claim with no consumption row, which recovery
resolves conservatively (``held``, still counted) or, with proof that nothing was
sent, releases. A crash the other way — a ledger row with no claim — is
impossible by construction, because admission always precedes the write that it
authorises.

So this module can make *installation-wide admission* atomic. It cannot make
installation-wide *consumption recording* atomic, and nothing here claims it
does. :data:`Guarantee` states the boundary in code so a caller cannot mistake
one for the other.

Why claims are never auto-released
----------------------------------
A claim in ``reserved`` state may belong to a request that already reached a
provider. Releasing it on a timeout would hand the same capacity to a second
request while the first is still spending, which is exactly the over-admission a
quota exists to prevent. Recovery therefore moves a stale claim to ``held`` — it
keeps occupying capacity — and only an explicit, evidence-backed
``release_proven_undispatched`` frees it, mirroring ``reservations.recover_stale``.

Production activation
---------------------
There is none. ``mode`` is fixed to ``prototype`` and :meth:`admit` is not called
from any dispatch path. ``tests/services/llm/test_enforcement_readiness.py``
exercises it against temporary databases under ``D:\\AI``; nothing in
``deeptutor/services`` imports it except this module's own tests.
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
import json
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .usage_policy import SCOPE_INSTALLATION, window_bounds

logger = logging.getLogger(__name__)

#: This module is a prototype. The label travels on every result so an operator
#: cannot mistake a successful claim for an enabled quota.
MODE_PROTOTYPE = "prototype"

STATE_RESERVED = "reserved"
STATE_SETTLED = "settled"
STATE_HELD = "held"
STATE_RELEASED = "released"

#: A claim's admitted outcome, or why it was refused.
REASON_ADMITTED = "admitted"
REASON_DUPLICATE = "duplicate_claim"
REASON_EXCEEDED = "capacity_exceeded"
REASON_RELEASED = "released"
REASON_UNKNOWN_CLAIM = "unknown_claim"

#: What this design can and cannot promise. Kept in code, not only in prose.
GUARANTEE = {
    "mode": MODE_PROTOTYPE,
    "scope": SCOPE_INSTALLATION,
    "admission_atomicity": (
        "within this database: the capacity read, the decision, the counter "
        "update and the duplicate-claim check are one serialized transaction, "
        "across threads and across processes"
    ),
    "consumption_atomicity": (
        "none: the owner's usage.sqlite3 is written after the claim and is a "
        "separate SQLite file, so a crash between them leaves a claim without a "
        "consumption row"
    ),
    "reconciliation_required": True,
    "auto_release_on_timeout": False,
    "production_activation": False,
}

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS admission_capacity (
        dimension TEXT NOT NULL,
        window_kind TEXT NOT NULL,
        window_start REAL NOT NULL,
        committed REAL NOT NULL,
        limit_amount REAL,
        updated_at REAL NOT NULL,
        PRIMARY KEY (dimension, window_kind, window_start)
    )""",
    """CREATE TABLE IF NOT EXISTS admission_claims (
        claim_id TEXT PRIMARY KEY,
        claim_key TEXT NOT NULL UNIQUE,
        dimension TEXT NOT NULL,
        window_kind TEXT NOT NULL,
        window_start REAL NOT NULL,
        amount REAL NOT NULL,
        settled_amount REAL,
        state TEXT NOT NULL,
        created_at REAL NOT NULL,
        settled_at REAL,
        external_id TEXT NOT NULL,
        detail_json TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_admission_claims_window "
    "ON admission_claims(dimension, window_kind, window_start)",
    "CREATE INDEX IF NOT EXISTS idx_admission_claims_state "
    "ON admission_claims(state, created_at)",
)


def _now() -> float:
    return datetime.now(timezone.utc).timestamp()


def reconcile(
    *,
    authority: "InstallationAdmissionAuthority",
    dimension: str,
    ledger_total: float,
    window: str = "daily",
    now: float | None = None,
    tolerance: float = 0.0,
) -> dict[str, Any]:
    """Compare claimed capacity with what the owner ledger actually records.

    This is the seam the design cannot close transactionally: a claim is written
    here, consumption is written in the owner's file. The difference is therefore
    a real signal, not an error — a positive one means capacity was claimed and
    never settled (a crash, or a dispatch that failed after admission), and a
    negative one means the ledger holds more than anyone claimed, which happens
    for consumption recorded before this authority existed.
    """

    capacity = authority.capacity(dimension=dimension, window=window, now=now)
    difference = round(float(capacity["committed"]) - float(ledger_total), 6)
    return {
        "dimension": dimension,
        "window_kind": capacity["window_kind"],
        "window_start": capacity["window_start"],
        "committed": capacity["committed"],
        "ledger_total": round(float(ledger_total), 6),
        "difference": difference,
        "consistent": abs(difference) <= float(tolerance),
        "note": (
            "claims and consumption live in different files; a difference is "
            "partial synchronization, not a transactional failure"
        ),
    }


def installation_authority_path() -> Path:
    """The installation's authority file, beside the other organization settings.

    Derived from installation state only — never from a request, an owner id or a
    client-supplied name — for the same reason the admission policy file is:
    a path a client can influence is a path a client can aim at another account.
    """

    from deeptutor.multi_user.paths import get_admin_path_service

    return (
        get_admin_path_service().get_settings_dir()
        / "organization_admission.sqlite3"
    )


def _inside_owner_ledger_tree(parts: tuple[str, ...]) -> bool:
    """True for ``…/users/<owner>/user/…`` — the per-owner ledger tree.

    The check is structural, not a search for the word ``users`` anywhere in the
    path. Windows profile directories (``C:\\Users\\<name>\\AppData\\…``) contain
    a ``users`` component that has nothing to do with an owner ledger, and
    refusing those made every temporary database unusable on that platform.
    """

    lowered = tuple(part.lower() for part in parts)
    for index, part in enumerate(lowered[:-2]):
        if part == "users" and lowered[index + 2] == "user" and lowered[index + 1]:
            return True
    return False


def _validated_path(path: Path | str) -> Path:
    """Refuse a path that points into an owner's ledger tree.

    The prototype takes an explicit path so a test can isolate it. That freedom
    must not become a way to open (or create) a file inside
    ``data/users/<owner>/user``: those files are the consumption ledger, and an
    admission counter written there would be a second, contradicting record of
    the same thing.

    Both the path as given and its resolved form are checked, so a symlink or
    junction pointing back into a ledger tree cannot slip past the guard.
    """

    target = Path(path)
    if _inside_owner_ledger_tree(target.parts):
        raise ValueError(
            "the admission authority must not live inside an owner ledger tree"
        )
    try:
        resolved = target.resolve()
    except OSError:  # pragma: no cover - unreadable roots are handled by the OS
        resolved = target
    if _inside_owner_ledger_tree(resolved.parts):
        raise ValueError(
            "the admission authority must not live inside an owner ledger tree"
        )
    if target.suffix != ".sqlite3":
        raise ValueError("the admission authority must be a .sqlite3 database")
    return target


@dataclass(frozen=True)
class Claim:
    """The outcome of one admission attempt."""

    claim_key: str
    dimension: str
    window_kind: str
    window_start: float
    window_end: float
    amount: float
    admitted: bool
    reason: str
    committed_before: float
    committed_after: float
    limit: float | None
    state: str = STATE_RELEASED
    duplicate: bool = False

    @property
    def remaining(self) -> float | None:
        if self.limit is None:
            return None
        return max(0.0, round(self.limit - self.committed_after, 6))

    def as_dict(self) -> dict[str, Any]:
        return {
            "claim_key": self.claim_key,
            "dimension": self.dimension,
            "window_kind": self.window_kind,
            "window_start": self.window_start,
            "window_end": self.window_end,
            "amount": self.amount,
            "admitted": self.admitted,
            "reason": self.reason,
            "committed_before": self.committed_before,
            "committed_after": self.committed_after,
            "limit": self.limit,
            "remaining": self.remaining,
            "state": self.state,
            "duplicate": self.duplicate,
            "mode": MODE_PROTOTYPE,
        }


class InstallationAdmissionAuthority:
    """One authoritative transactional counter per dimension and window.

    Every mutation runs in ``BEGIN IMMEDIATE`` on one file, which is what makes
    the decision atomic. Concurrent callers block rather than interleave; the
    ``busy_timeout`` turns contention into waiting rather than a lost update.
    """

    def __init__(self, path: Path | str | None = None, *, busy_timeout_ms: int = 15000):
        self.path = _validated_path(path or installation_authority_path())
        self.busy_timeout_ms = int(busy_timeout_ms)

    # -- plumbing ---------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        from deeptutor.utils.secret_files import ensure_private_directory, ensure_private_file

        ensure_private_directory(self.path.parent)
        conn = sqlite3.connect(self.path, timeout=self.busy_timeout_ms / 1000, isolation_level=None)
        ensure_private_file(self.path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(f"PRAGMA busy_timeout={self.busy_timeout_ms}")
        for statement in _SCHEMA:
            conn.execute(statement)
        return conn

    def ensure_schema(self) -> None:
        with closing(self._connect()):
            pass

    # -- admission --------------------------------------------------------

    def admit(
        self,
        *,
        claim_key: str,
        dimension: str,
        amount: float,
        limit: float | None,
        window: str = "daily",
        now: float | None = None,
        external_id: str = "",
    ) -> Claim:
        """Claim capacity for one dispatch, or refuse it. Nothing is sent either way.

        The whole read-decide-write runs inside one ``BEGIN IMMEDIATE``
        transaction, so two workers racing for the last unit cannot both win.
        A duplicate ``claim_key`` returns the original outcome without charging
        the counter a second time — a redelivered job is not a new request.
        """

        moment = float(now if now is not None else _now())
        start, end = window_bounds(window, moment)
        claimed = max(0.0, float(amount))
        key = str(claim_key or "").strip()
        if not key:
            raise ValueError("an admission claim needs a claim key")

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT state, amount, settled_amount FROM admission_claims"
                    " WHERE claim_key = ?",
                    (key,),
                ).fetchone()
                committed = self._committed(conn, dimension, window, start)
                if existing is not None:
                    conn.execute("COMMIT")
                    return Claim(
                        claim_key=key,
                        dimension=dimension,
                        window_kind=window,
                        window_start=start,
                        window_end=end,
                        amount=float(existing[1]),
                        admitted=str(existing[0]) != STATE_RELEASED,
                        reason=REASON_DUPLICATE,
                        committed_before=committed,
                        committed_after=committed,
                        limit=limit,
                        state=str(existing[0]),
                        duplicate=True,
                    )

                if limit is not None and committed + claimed > float(limit):
                    # A refusal writes nothing: the request never happened, so it
                    # must not leave a claim that could later be "released".
                    conn.execute("COMMIT")
                    return Claim(
                        claim_key=key,
                        dimension=dimension,
                        window_kind=window,
                        window_start=start,
                        window_end=end,
                        amount=claimed,
                        admitted=False,
                        reason=REASON_EXCEEDED,
                        committed_before=committed,
                        committed_after=committed,
                        limit=limit,
                    )

                after = round(committed + claimed, 6)
                self._set_capacity(conn, dimension, window, start, after, limit, moment)
                conn.execute(
                    "INSERT INTO admission_claims (claim_id, claim_key, dimension,"
                    " window_kind, window_start, amount, settled_amount, state,"
                    " created_at, settled_at, external_id, detail_json)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        f"claim_{uuid.uuid4().hex}",
                        key,
                        dimension,
                        window,
                        start,
                        claimed,
                        None,
                        STATE_RESERVED,
                        moment,
                        None,
                        str(external_id or ""),
                        "{}",
                    ),
                )
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

        return Claim(
            claim_key=key,
            dimension=dimension,
            window_kind=window,
            window_start=start,
            window_end=end,
            amount=claimed,
            admitted=True,
            reason=REASON_ADMITTED,
            committed_before=committed,
            committed_after=after,
            limit=limit,
            state=STATE_RESERVED,
        )

    def settle(
        self,
        claim_key: str,
        *,
        amount: float | None = None,
        now: float | None = None,
    ) -> bool:
        """Convert a claim into measured consumption, once.

        ``amount`` may differ from what was claimed: a reservation is an upper
        bound, so settling at the measured figure adjusts the counter by the
        difference rather than leaving capacity permanently over-committed.
        """

        moment = float(now if now is not None else _now())
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT dimension, window_kind, window_start, amount, state"
                    " FROM admission_claims WHERE claim_key = ?",
                    (claim_key,),
                ).fetchone()
                if row is None or str(row[4]) != STATE_RESERVED:
                    conn.execute("COMMIT")
                    return False
                dimension, window, start, claimed, _state = (
                    str(row[0]),
                    str(row[1]),
                    float(row[2]),
                    float(row[3]),
                    str(row[4]),
                )
                measured = claimed if amount is None else max(0.0, float(amount))
                committed = self._committed(conn, dimension, window, start)
                adjusted = round(max(0.0, committed - claimed + measured), 6)
                self._set_capacity(conn, dimension, window, start, adjusted, None, moment)
                conn.execute(
                    "UPDATE admission_claims SET state = ?, settled_amount = ?,"
                    " settled_at = ? WHERE claim_key = ? AND state = ?",
                    (STATE_SETTLED, measured, moment, claim_key, STATE_RESERVED),
                )
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return True

    def release(self, claim_key: str) -> bool:
        """Free a reserved claim that provably never dispatched. Idempotent.

        A settled or held claim is never released: it describes consumption that
        happened, and releasing it would erase real usage from the counter.
        """

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT dimension, window_kind, window_start, amount, state"
                    " FROM admission_claims WHERE claim_key = ?",
                    (claim_key,),
                ).fetchone()
                if row is None or str(row[4]) != STATE_RESERVED:
                    conn.execute("COMMIT")
                    return False
                dimension, window, start, amount = (
                    str(row[0]),
                    str(row[1]),
                    float(row[2]),
                    float(row[3]),
                )
                committed = self._committed(conn, dimension, window, start)
                self._set_capacity(
                    conn, dimension, window, start, max(0.0, committed - amount), None, _now()
                )
                conn.execute(
                    "UPDATE admission_claims SET state = ?, settled_at = ?"
                    " WHERE claim_key = ? AND state = ?",
                    (STATE_RELEASED, _now(), claim_key, STATE_RESERVED),
                )
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return True

    def recover(self, *, older_than_seconds: float = 900.0, now: float | None = None) -> int:
        """Hold stale claims instead of releasing them.

        This is the crash path that decides whether a quota *over*-admits. A
        provisional claim whose owner never came back may have been dispatched, so
        it keeps occupying capacity. Only :meth:`release` — which a caller may
        invoke with proof that nothing was sent — frees it.
        """

        moment = float(now if now is not None else _now())
        cutoff = moment - max(0.0, float(older_than_seconds))
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    "UPDATE admission_claims SET state = ?, settled_at = ?"
                    " WHERE state = ? AND created_at < ?",
                    (STATE_HELD, moment, STATE_RESERVED, cutoff),
                )
                held = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return held

    def hold(self, claim_key: str, *, now: float | None = None) -> bool:
        """Mark one claim held without releasing its capacity.

        Used by recovery once an integration can show the dispatch may have left
        the process: the claim stops being *provisional* but keeps occupying the
        window, which is the conservative direction.
        """

        moment = float(now if now is not None else _now())
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    "UPDATE admission_claims SET state = ?, settled_at = ?"
                    " WHERE claim_key = ? AND state = ?",
                    (STATE_HELD, moment, claim_key, STATE_RESERVED),
                )
                changed = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return bool(changed)

    def annotate(self, claim_key: str, **fields: Any) -> bool:
        """Merge durable evidence about a claim into its own row.

        This is deliberately *not* a general key/value store. It exists so an
        integration can record how far a dispatch got (claimed, linked, intent)
        in the same transaction domain as the capacity it consumed, which is what
        makes recovery provable rather than a guess from timestamps.
        """

        if not fields:
            return False
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT detail_json FROM admission_claims WHERE claim_key = ?",
                    (claim_key,),
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return False
                try:
                    detail = json.loads(row[0] or "{}")
                except (TypeError, ValueError):
                    detail = {}
                if not isinstance(detail, dict):
                    detail = {}
                detail.update({str(key): value for key, value in fields.items()})
                detail["annotated_at"] = _now()
                encoded = json.dumps(detail)
                if len(encoded) > 4000:
                    # Trim whole fields rather than slicing the JSON: a truncated
                    # document would parse as nothing and lose the stage evidence.
                    detail = {
                        key: value
                        for key, value in detail.items()
                        if key in {"stage", "reservation_id", "annotated_at"}
                    }
                    detail["truncated"] = sorted(fields)
                    encoded = json.dumps(detail)
                conn.execute(
                    "UPDATE admission_claims SET detail_json = ? WHERE claim_key = ?",
                    (encoded, claim_key),
                )
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return True

    def claim(self, claim_key: str) -> dict[str, Any] | None:
        """One claim row, including the evidence an integration annotated."""

        with closing(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM admission_claims WHERE claim_key = ?", (claim_key,)
            ).fetchone()
        if row is None:
            return None
        found = dict(row)
        try:
            found["detail"] = json.loads(found.pop("detail_json") or "{}")
        except (TypeError, ValueError):
            found["detail"] = {}
        return found

    # -- reading ----------------------------------------------------------

    def capacity(
        self, *, dimension: str, window: str = "daily", now: float | None = None
    ) -> dict[str, Any]:
        """Committed capacity in the current window, and how it is made up."""

        moment = float(now if now is not None else _now())
        start, end = window_bounds(window, moment)
        with closing(self._connect()) as conn:
            committed = self._committed(conn, dimension, window, start)
            row = conn.execute(
                "SELECT limit_amount FROM admission_capacity"
                " WHERE dimension = ? AND window_kind = ? AND window_start = ?",
                (dimension, window, start),
            ).fetchone()
            states = conn.execute(
                "SELECT state, COUNT(*), COALESCE(SUM(amount), 0) FROM admission_claims"
                " WHERE dimension = ? AND window_kind = ? AND window_start = ?"
                " GROUP BY state",
                (dimension, window, start),
            ).fetchall()
        by_state = {
            str(state): {"claims": int(count), "amount": float(total)}
            for state, count, total in states
        }
        return {
            "dimension": dimension,
            "window_kind": window,
            "window_start": start,
            "window_end": end,
            "committed": round(committed, 6),
            "limit": None if row is None else float(row[0]),
            "by_state": by_state,
            "mode": MODE_PROTOTYPE,
        }

    def claims(self, *, limit: int = 200) -> list[dict[str, Any]]:
        """Administrator-facing claim list. Identifiers and numbers only."""

        with closing(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT claim_key, dimension, window_kind, window_start, amount,"
                " settled_amount, state, created_at, settled_at, external_id"
                " FROM admission_claims ORDER BY created_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    # -- internals --------------------------------------------------------

    @staticmethod
    def _committed(conn, dimension: str, window: str, start: float) -> float:
        row = conn.execute(
            "SELECT committed FROM admission_capacity"
            " WHERE dimension = ? AND window_kind = ? AND window_start = ?",
            (dimension, window, start),
        ).fetchone()
        return float(row[0]) if row else 0.0

    @staticmethod
    def _set_capacity(conn, dimension: str, window: str, start: float, value: float, limit, moment: float) -> None:
        if limit is None:
            conn.execute(
                "INSERT INTO admission_capacity (dimension, window_kind, window_start,"
                " committed, limit_amount, updated_at) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(dimension, window_kind, window_start) DO UPDATE SET"
                " committed = excluded.committed, updated_at = excluded.updated_at",
                (dimension, window, start, round(value, 6), None, moment),
            )
            return
        conn.execute(
            "INSERT INTO admission_capacity (dimension, window_kind, window_start,"
            " committed, limit_amount, updated_at) VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(dimension, window_kind, window_start) DO UPDATE SET"
            " committed = excluded.committed, limit_amount = excluded.limit_amount,"
            " updated_at = excluded.updated_at",
            (dimension, window, start, round(value, 6), float(limit), moment),
        )


__all__ = [
    "GUARANTEE",
    "MODE_PROTOTYPE",
    "REASON_ADMITTED",
    "REASON_DUPLICATE",
    "REASON_EXCEEDED",
    "STATE_HELD",
    "STATE_RELEASED",
    "STATE_RESERVED",
    "STATE_SETTLED",
    "Claim",
    "InstallationAdmissionAuthority",
    "installation_authority_path",
    "reconcile",
]
