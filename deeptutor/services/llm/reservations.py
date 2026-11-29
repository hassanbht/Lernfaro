"""Atomic AI capacity reservation and settlement.

The usage ledger (``usage_ledger.py``) records what a provider *said* it spent,
after the fact. It cannot answer the only question a quota needs before the
money is spent: "may this request start at all?" A ``call_id`` primary key
makes a row unique, not a capacity decision — two requests can both read an
empty ledger and both dispatch.

So this module adds one table to the *same* SQLite file. There is deliberately
no second billing database:

* ``ai_reservations`` — one row per provider *dispatch*, created before the
  request leaves the process and settled exactly once afterwards.
* ``llm_calls`` — the existing ledger, unchanged except for a nullable
  ``reservation_id`` that ties a measured call to the reservation that
  admitted it.

Atomicity comes from SQLite itself: every admission runs in ``BEGIN
IMMEDIATE``, which takes the database write lock before the balance is read,
so the read-decide-insert sequence is serialized across processes — not just
across asyncio tasks in one worker. ``BEGIN IMMEDIATE`` + WAL is the documented
guarantee here; a Python lock would only cover one process and is not used.

Owner resolution
----------------
A reservation is attributed to the account resolved by Product's own
request-scoped identity (``multi_user.paths.current_owner_id``), which derives
the owner from the authenticated request context — never from a client-supplied
id, and never from a process-global "last logged in user". The ledger file is
that owner's own ``usage.sqlite3`` (``usage_ledger.ledger_path``).

An operation that runs with *no* bound identity (a startup job, a maintenance
task) is classified explicitly as :data:`UNOWNED_OWNER` and accounted in the
deployment ledger. It is not silently credited to an account.

What a reservation is, and is not
---------------------------------
A reservation is a *capacity* claim: "this dispatch may consume at most N
tokens". It is not a measurement and it is not a spend ceiling. Two limits are
documented honestly in ``docs-for-dev/PHASE_1J3_C4_PRODUCT_AI_ACCOUNTING.md``:

* the reserved amount is an upper bound the *application* chooses, built from
  the request's own output cap plus an estimated input count;
* a provider that ignores ``max_tokens``, and a gateway that maps the request
  to a larger model, can both exceed it.

Admission therefore guarantees *never over-reserving the configured capacity*,
not *never overspending*. Unknown usage is charged at the full reservation —
never silently zero — so a timeout or cancellation cannot look free.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
from typing import Any, Literal, Mapping

AdmissionMode = Literal["audit_only", "enforced"]
TerminalStatus = Literal[
    "completed",
    "failed_before_dispatch",
    "failed_after_dispatch",
    "cancelled",
    "timed_out",
    "ambiguous",
    "reconciled",
]

#: Reservation states. ``reserved`` is the only non-terminal one.
STATE_RESERVED = "reserved"
STATE_SETTLED = "settled"
STATE_HELD = "held_conservative"
STATE_RELEASED = "released"

#: Dispatch certainty, recorded independently of ``reservation_state``.
#:
#: ``not_attempted`` is the only value that *positively* proves no transport
#: capable of upstream delivery ran, and the only one capacity may be released
#: from. C4 stored this as the absence of ``dispatch_proven``; that is not the
#: same statement, because a failed intent write left the flag at 0 while the
#: request still went out. The explicit value makes the proof a fact on the row.
DISPATCH_NOT_ATTEMPTED = "not_attempted"
#: A possible dispatch was committed before the transport was invoked. The
#: request may or may not have reached the provider; it is never releaseable.
DISPATCH_INTENT = "intent"
#: Written only by the C5 migration for rows that predate ``dispatch_state``.
#: They cannot prove non-dispatch, so they are held like an intent.
DISPATCH_UNKNOWN_LEGACY = "unknown_legacy"

#: Owner label for an operation that ran without an authenticated identity.
UNOWNED_OWNER = "unowned"

#: Scope label when the installation has never written an installation id.
UNREGISTERED_SCOPE = "unregistered"

#: Statuses whose capacity must be treated as spent even though usage is unknown.
_CONSERVATIVE = frozenset({"failed_after_dispatch", "cancelled", "timed_out", "ambiguous"})

logger = logging.getLogger(__name__)

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS ai_reservations (
        reservation_id TEXT PRIMARY KEY,
        created_at REAL NOT NULL,
        settled_at REAL,
        installation_scope TEXT NOT NULL,
        user_id TEXT NOT NULL,
        parent_id TEXT NOT NULL,
        capability TEXT NOT NULL,
        gateway_type TEXT NOT NULL,
        provider TEXT NOT NULL,
        requested_model TEXT NOT NULL,
        actual_model TEXT NOT NULL,
        status TEXT NOT NULL,
        reservation_state TEXT NOT NULL,
        reserved_input_tokens INTEGER NOT NULL,
        reserved_output_tokens INTEGER NOT NULL,
        reserved_total_tokens INTEGER NOT NULL,
        reported_input_tokens INTEGER,
        reported_output_tokens INTEGER,
        reported_total_tokens INTEGER,
        cached_input_tokens INTEGER,
        reasoning_tokens INTEGER,
        settled_tokens INTEGER,
        estimated INTEGER NOT NULL,
        usage_source TEXT NOT NULL,
        usage_confidence TEXT NOT NULL,
        bound_kind TEXT NOT NULL,
        dispatch_proven INTEGER NOT NULL,
        dispatch_state TEXT NOT NULL DEFAULT 'not_attempted',
        idempotency_key TEXT NOT NULL,
        external_id TEXT NOT NULL,
        attempt_index INTEGER NOT NULL DEFAULT 0,
        detail_json TEXT NOT NULL
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_reservations_idempotency "
    "ON ai_reservations(idempotency_key)",
    "CREATE INDEX IF NOT EXISTS idx_ai_reservations_created ON ai_reservations(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_ai_reservations_state ON ai_reservations(reservation_state)",
    # Operator reconciliation trail. Append-only by construction: the triggers
    # below abort any UPDATE or DELETE, so a decision cannot be edited after the
    # fact even by a future write path that forgets the rule.
    """CREATE TABLE IF NOT EXISTS ai_reconciliation_audit (
        audit_id TEXT PRIMARY KEY,
        audit_seq INTEGER NOT NULL,
        reservation_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        actor_id TEXT NOT NULL,
        actor_username TEXT NOT NULL,
        action TEXT NOT NULL,
        previous_state TEXT NOT NULL,
        new_state TEXT NOT NULL,
        previous_status TEXT NOT NULL,
        new_status TEXT NOT NULL,
        reason_code TEXT NOT NULL,
        justification TEXT NOT NULL,
        evidence_ref TEXT NOT NULL,
        idempotency_key TEXT NOT NULL
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_reconciliation_audit_idempotency "
    "ON ai_reconciliation_audit(idempotency_key)",
    "CREATE INDEX IF NOT EXISTS idx_ai_reconciliation_audit_reservation "
    "ON ai_reconciliation_audit(reservation_id)",
    "CREATE TRIGGER IF NOT EXISTS ai_reconciliation_audit_no_update "
    "BEFORE UPDATE ON ai_reconciliation_audit "
    "BEGIN SELECT RAISE(ABORT, 'reconciliation audit rows are immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS ai_reconciliation_audit_no_delete "
    "BEFORE DELETE ON ai_reconciliation_audit "
    "BEGIN SELECT RAISE(ABORT, 'reconciliation audit rows are immutable'); END",
)


_DENIAL_MESSAGES = {
    "capacity_exceeded": (
        "The organization's AI usage limit has been reached. Please try again later."
    ),
    "unbounded_output_cap": "This request cannot be metered safely and was not sent.",
    "reservation_store_unavailable": (
        "AI accounting is unavailable, so the request was not sent."
    ),
}


class AdmissionDenied(RuntimeError):
    """Enforced admission refused this dispatch. Nothing was sent upstream."""

    def __init__(self, reason: str, *, reserved_tokens: int = 0) -> None:
        super().__init__(_DENIAL_MESSAGES.get(reason, _DENIAL_MESSAGES["capacity_exceeded"]))
        self.reason = reason
        self.error_code = "ai_capacity_denied"
        self.reserved_tokens = reserved_tokens
        self.retryable = False


@dataclass(frozen=True, slots=True)
class AdmissionPolicy:
    """Consumption limits for the whole installation (one organization).

    ``None`` means "no limit configured". A limit is a *window* limit over
    tokens: reservations still inside the window count at their reserved
    amount, settled rows count at what they actually spent (or at their
    conservative charge).

    Multi-organization hosting is a future extension: every row already
    carries ``installation_scope``, so an organization id can be added as a
    column and a filter without moving the data.
    """

    mode: AdmissionMode = "audit_only"
    hourly_token_limit: int | None = None
    daily_token_limit: int | None = None
    organization_token_limit: int | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any] | None) -> "AdmissionPolicy":
        raw = value or {}
        mode = str(raw.get("mode", "audit_only")).strip().lower()
        if mode not in {"audit_only", "enforced"}:
            raise ValueError("admission mode must be audit_only or enforced")
        return cls(
            mode=mode,  # type: ignore[arg-type]
            hourly_token_limit=_optional_limit(raw.get("hourly_token_limit")),
            daily_token_limit=_optional_limit(raw.get("daily_token_limit")),
            organization_token_limit=_optional_limit(raw.get("organization_token_limit")),
        )

    def effective_limit(self) -> tuple[str, int] | None:
        """The tightest configured window, or ``None`` when unmetered."""
        windows = [
            ("hour", self.hourly_token_limit),
            ("day", self.daily_token_limit),
        ]
        candidates = [(name, int(limit)) for name, limit in windows if limit]
        if self.organization_token_limit:
            candidates.append(("organization", int(self.organization_token_limit)))
        if not candidates:
            return None
        return min(candidates, key=lambda item: item[1])

    def window_seconds(self) -> float | None:
        chosen = self.effective_limit()
        if chosen is None:
            return None
        return {"hour": 3600.0, "day": 86400.0}.get(chosen[0])


@dataclass(frozen=True, slots=True)
class TokenBound:
    """The application's own upper bound for one dispatch."""

    input_tokens: int
    output_tokens: int | None
    kind: str
    #: How the input figure was produced (see ``token_measurement``).
    provenance: str = ""
    #: ``exact_local`` / ``estimated`` / ``unknown`` — never "provider_reported".
    confidence: str = ""
    #: The measurement's own record, persisted on the reservation for audit.
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return max(0, self.input_tokens) + max(0, self.output_tokens or 0)

    @property
    def provable(self) -> bool:
        """Whether the output side is a real request parameter.

        Input is never provable here: since C12 it may be an exact local tokenizer
        count (``provenance``), but a pre-dispatch count is still not what the
        provider bills, so this remains a statement about the *output* cap only.
        """
        return self.output_tokens is not None


@dataclass(frozen=True, slots=True)
class ReservationRequest:
    """Everything admission needs, resolved from server-side state only."""

    capability: str = ""
    provider: str = ""
    model: str = ""
    gateway_type: str = "direct"
    parent_id: str = ""
    bound: TokenBound = TokenBound(0, None, "unbounded")
    idempotency_key: str = ""
    attempt_index: int = 0
    external_id: str = ""
    #: The request's own claim in **native** non-token units (images, video
    #: jobs, characters of text). A token bound cannot express these, and
    #: inventing a token count for them is exactly the confusion the media and
    #: speech accounting modules forbid. Used only by the shadow evaluator; never
    #: written to ``ai_reservations``.
    units: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Admission:
    admitted: bool
    reservation_id: str = ""
    mode: AdmissionMode = "audit_only"
    reason: str = ""
    reserved_tokens: int = 0
    deduplicated: bool = False
    used_tokens: int = 0
    limit_tokens: int | None = None

    @property
    def tracked(self) -> bool:
        return bool(self.reservation_id)


# --------------------------------------------------------------------------- #
# paths and policy


def _ledger_path() -> Path:
    """The ledger this dispatch is accounted in.

    Normally the authenticated owner's own ``usage.sqlite3``. When the caller
    has no identity at all — a startup or maintenance job, never a request
    serving an account — the deployment ledger is used and the row is labelled
    :data:`UNOWNED_OWNER`, so the consumption is still recorded exactly once
    and cannot be credited to an arbitrary account.
    """
    from .usage_ledger import ledger_path

    try:
        return ledger_path()
    except Exception as exc:
        from deeptutor.multi_user.context import MissingIdentityError

        if not isinstance(exc, MissingIdentityError):
            raise
        from deeptutor.services.path_service import PathService

        logger.debug("Accounting an unowned AI operation in the deployment ledger")
        return PathService.get_instance().get_user_root() / "usage.sqlite3"


def _settings_path() -> Path:
    """The **installation's** admission policy, not the caller's preferences.

    Admission is one decision for the whole deployment, so it must not be read
    from (or written to) whichever account happens to be serving the request: a
    per-user settings file would let one account's configuration decide another
    account's capacity, and would make ``save_policy`` and ``load_policy``
    disagree as soon as they ran in different scopes.
    """
    from deeptutor.multi_user.paths import get_admin_path_service

    return get_admin_path_service().get_settings_dir() / "organization_ai_admission.json"


def load_policy() -> AdmissionPolicy:
    """Read the admission policy, defaulting to audit-only.

    The default is the important part: with no settings file the application
    behaves exactly as it did before this module existed (reservations are
    recorded, nothing is refused), which is what lets the audit surface ship
    before enforcement is trusted.
    """
    path = _settings_path()
    if not path.exists():
        return AdmissionPolicy()
    try:
        from deeptutor.services.file_io import read_text

        value = json.loads(read_text(path))
    except Exception:
        logger.exception("Unable to read AI admission policy; using audit-only")
        return AdmissionPolicy()
    try:
        return AdmissionPolicy.from_mapping(value if isinstance(value, dict) else {})
    except ValueError:
        logger.exception("Invalid AI admission policy; using audit-only")
        return AdmissionPolicy()


def save_policy(policy: AdmissionPolicy) -> None:
    from deeptutor.services.file_io import atomic_write_json

    atomic_write_json(
        _settings_path(),
        {
            "mode": policy.mode,
            "hourly_token_limit": policy.hourly_token_limit,
            "daily_token_limit": policy.daily_token_limit,
            "organization_token_limit": policy.organization_token_limit,
        },
    )


def _optional_limit(value: Any) -> int | None:
    if value in (None, "", 0):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


# --------------------------------------------------------------------------- #
# identity


def _owner() -> tuple[str, str]:
    """Authenticated owner id and the installation scope, from server state.

    A caller cannot choose either: the owner comes from the request's
    authenticated user context, and the scope is the installation's own
    registered id when one exists.
    """
    owner = ""
    try:
        from deeptutor.multi_user.paths import current_owner_id

        owner = str(current_owner_id() or "")
    except Exception as exc:
        from deeptutor.multi_user.context import MissingIdentityError

        if isinstance(exc, MissingIdentityError):
            logger.debug("AI dispatch has no bound identity; recording it as unowned")
        else:
            logger.exception("Unable to resolve the AI owner; recording it as unowned")
        owner = ""
    return owner or UNOWNED_OWNER, _installation_scope()


def _installation_scope() -> str:
    """The installation's own id, read-only.

    Licensing identity is optional for accounting: an installation that has
    never registered still gets a stable, honest scope label. This must never
    *create* an installation id, so a read-only reporting path cannot have that
    side effect.
    """
    try:
        from deeptutor.license.paths import installation_path

        if not installation_path().exists():
            return UNREGISTERED_SCOPE
        from deeptutor.license.installation import get_installation_id

        return str(get_installation_id() or "") or UNREGISTERED_SCOPE
    except Exception:
        return UNREGISTERED_SCOPE


# --------------------------------------------------------------------------- #
# schema


def _connect(path: Path) -> sqlite3.Connection:
    from deeptutor.utils.secret_files import ensure_private_directory, ensure_private_file

    ensure_private_directory(path.parent)
    conn = sqlite3.connect(path, timeout=15, isolation_level=None)
    ensure_private_file(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=15000")
    for statement in _SCHEMA:
        conn.execute(statement)
    _migrate_dispatch_state(conn)
    return conn


def _migrate_dispatch_state(conn: sqlite3.Connection) -> None:
    """Add ``dispatch_state`` to a ledger written before C5, conservatively.

    A pre-C5 row with ``dispatch_proven = 0`` is *not* proof that nothing was
    sent: ``begin_dispatch`` used to swallow a failed write and dispatch anyway.
    Every row still ``reserved`` is therefore migrated to ``unknown_legacy`` so
    it is held, never released. Rows that did record a dispatch become
    ``intent``, and already-terminal rows keep the safe default.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_reservations)")}
    if "dispatch_state" in columns:
        return
    conn.execute(
        "ALTER TABLE ai_reservations ADD COLUMN dispatch_state TEXT NOT NULL"
        f" DEFAULT '{DISPATCH_NOT_ATTEMPTED}'"
    )
    conn.execute(
        "UPDATE ai_reservations SET dispatch_state = ? WHERE dispatch_proven = 1",
        (DISPATCH_INTENT,),
    )
    conn.execute(
        "UPDATE ai_reservations SET dispatch_state = ?"
        " WHERE dispatch_proven = 0 AND reservation_state = ?",
        (DISPATCH_UNKNOWN_LEGACY, STATE_RESERVED),
    )


def select_columns(conn: sqlite3.Connection, names: Any) -> str:
    """The subset of *names* this ledger actually has.

    A read must not assume the C5 column exists: an un-migrated ledger is still
    readable, and a reporting query that raised ``no such column`` would turn a
    stale file into an outage. Missing columns simply come back as ``None``,
    which every evidence check treats as "not proven safe to release".
    """
    present = {row[1] for row in conn.execute("PRAGMA table_info(ai_reservations)")}
    return ", ".join(name for name in names if name in present)


def ensure_schema(path: Path | None = None) -> None:
    with closing(_connect(path or _ledger_path())):
        pass


def connect(path: Path | None = None) -> sqlite3.Connection:
    """A writable connection with the full schema applied.

    Public so the reconciliation service can open *a named account's* ledger
    without reaching into a private helper; callers still own the transaction.
    """
    return _connect(path or _ledger_path())


# --------------------------------------------------------------------------- #
# admission


def reserve(request: ReservationRequest, *, policy: AdmissionPolicy | None = None) -> Admission:
    """Atomically admit and reserve capacity before dispatch.

    Returns an :class:`Admission`; ``admitted=False`` means *nothing* may be
    sent. In audit-only mode the result is always admitted, and a would-be
    denial is recorded in ``reason`` for later inspection.
    """
    policy = policy or load_policy()
    bound = request.bound
    reserved = bound.total if bound.provable else max(0, bound.input_tokens)
    limit = policy.effective_limit()

    path = _ledger_path()
    owner, scope = _owner()
    key = request.idempotency_key or f"{request.parent_id}:{request.capability}:{request.model}"

    with closing(_connect(path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing = conn.execute(
                "SELECT reservation_id, reservation_state, reserved_total_tokens "
                "FROM ai_reservations WHERE idempotency_key = ?",
                (key,),
            ).fetchone()
            if existing:
                conn.execute("COMMIT")
                return Admission(
                    admitted=True,
                    reservation_id=str(existing[0]),
                    mode=policy.mode,
                    reason="duplicate_idempotency_key",
                    reserved_tokens=int(existing[2]),
                    deduplicated=True,
                    limit_tokens=limit[1] if limit else None,
                )

            if not bound.provable:
                if policy.mode == "enforced":
                    conn.execute("COMMIT")
                    return Admission(
                        admitted=False,
                        mode="enforced",
                        reason="unbounded_output_cap",
                        reserved_tokens=reserved,
                        limit_tokens=limit[1] if limit else None,
                    )
                reason = "audit_unbounded"
            else:
                reason = "audit_only" if policy.mode == "audit_only" else "admitted"

            used = 0
            if limit is not None:
                used = _window_usage(conn, limit[0], policy)
                if used + reserved > limit[1]:
                    if policy.mode == "enforced":
                        conn.execute("COMMIT")
                        return Admission(
                            admitted=False,
                            mode="enforced",
                            reason="capacity_exceeded",
                            reserved_tokens=reserved,
                            used_tokens=used,
                            limit_tokens=limit[1],
                        )
                    reason = "would_exceed_capacity"

            reservation_id = _new_id()
            now = datetime.now(timezone.utc).timestamp()
            conn.execute(
                "INSERT INTO ai_reservations (reservation_id, created_at, settled_at,"
                " installation_scope, user_id, parent_id, capability, gateway_type,"
                " provider, requested_model, actual_model, status, reservation_state,"
                " reserved_input_tokens, reserved_output_tokens, reserved_total_tokens,"
                " reported_input_tokens, reported_output_tokens, reported_total_tokens,"
                " cached_input_tokens, reasoning_tokens, settled_tokens, estimated,"
                " usage_source, usage_confidence, bound_kind, dispatch_proven,"
                " idempotency_key, external_id, attempt_index, detail_json)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    reservation_id,
                    now,
                    None,
                    scope,
                    owner,
                    request.parent_id,
                    request.capability,
                    request.gateway_type,
                    request.provider,
                    request.model,
                    request.model,
                    "reserved",
                    STATE_RESERVED,
                    bound.input_tokens,
                    bound.output_tokens or 0,
                    reserved,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    0,
                    "reserved",
                    "reserved",
                    bound.kind,
                    0,
                    key,
                    request.external_id,
                    request.attempt_index,
                    json.dumps(
                        {"admission": reason, "estimate": bound.detail}
                        if bound.detail
                        else {"admission": reason}
                    ),
                ),
            )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    # Shadow policy evaluation: the answer a future admission gate would have
    # given for this exact dispatch, recorded and otherwise ignored. It runs after
    # the reservation is committed and excludes that reservation, so the numbers
    # it reads are the ledger *before* this request and never contain it twice.
    _record_shadow_decision(
        request=request,
        path=path,
        reservation_id=reservation_id,
        owner=owner,
        scope=scope,
    )

    return Admission(
        admitted=True,
        reservation_id=reservation_id,
        mode=policy.mode,
        reason=reason,
        reserved_tokens=reserved,
        used_tokens=used,
        limit_tokens=limit[1] if limit else None,
    )


def _record_shadow_decision(
    *,
    request: ReservationRequest,
    path: Path,
    reservation_id: str,
    owner: str,
    scope: str,
) -> None:
    """Evaluate the usage policy in shadow mode for this dispatch.

    Never raises and never refuses: shadow verdicts exist to show what an
    admission gate *would* decide. An unconfigured policy costs one file check.
    """
    try:
        from . import shadow_policy
        from .usage_policy import SCOPE_INSTALLATION, SCOPE_USER
        from .usage_policy import load_policy as load_usage_policy

        policy = load_usage_policy()
        if not policy.configured:
            return

        def installation_ledgers():
            from .usage_reporting import installation_ledgers as every_ledger

            return every_ledger()

        decisions = shadow_policy.decide(
            capability=request.capability,
            now=datetime.now(timezone.utc).timestamp(),
            owner_ledgers=[path],
            installation_ledgers=installation_ledgers,
            policy=policy,
            provider=request.provider,
            model=request.model,
            bound_input=float(request.bound.input_tokens or 0),
            bound_output=(
                None
                if request.bound.output_tokens is None
                else float(request.bound.output_tokens)
            ),
            units=dict(request.units or {}),
            owner_id=owner,
            # The scope states which ledger(s) the numbers behind a verdict were
            # read from. An unowned operation is accounted in the deployment
            # ledger, so it is installation-wide; every owner operation starts at
            # user scope, and ``decide`` widens an individual verdict to
            # installation when that *limit* is installation-scoped. Widening all
            # of them here would label a per-user threshold as installation-wide
            # merely because some other dimension is configured installation-wide.
            scope=(SCOPE_INSTALLATION if owner == UNOWNED_OWNER else SCOPE_USER),
            exclude=[reservation_id],
        )
        shadow_policy.record(
            path=path,
            reservation_id=reservation_id,
            decisions=decisions,
            installation_scope=scope,
            user_id=owner,
            capability=request.capability,
            provider=request.provider,
            model=request.model,
        )
    except Exception:  # noqa: BLE001 - diagnostics must never fail a dispatch
        logger.debug("Unable to record a shadow policy decision", exc_info=True)


class AccountingUnavailable(RuntimeError):
    """The durable dispatch intent could not be recorded.

    Raised *instead of* dispatching. A billable request that cannot be recorded
    as possibly-sent would later look provably-unsent and be released as free,
    so the transport must not run at all when this is raised.
    """


def mark_dispatch_intent(reservation_id: str, *, path: Path | None = None) -> None:
    """Commit the durable possible-dispatch marker, before any transport.

    The write is verified: if the reservation row cannot be updated, the call
    raises :class:`AccountingUnavailable` and the caller must not dispatch. This
    is the C5 correction — C4 logged the failure and dispatched anyway, which
    left a row that recovery would release as though nothing had been sent.

    Intent is *not* acknowledgement: it says a request may have left, which is
    exactly what makes the later outcome un-releasable.
    """
    if not reservation_id:
        raise AccountingUnavailable("no reservation to mark as dispatched")
    with closing(_connect(path or _ledger_path())) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            applied = conn.execute(
                "UPDATE ai_reservations SET dispatch_proven = 1, dispatch_state = ?"
                " WHERE reservation_id = ?",
                (DISPATCH_INTENT, reservation_id),
            ).rowcount
            if applied != 1:
                raise AccountingUnavailable(
                    f"dispatch intent for {reservation_id} matched no reservation"
                )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


#: Kept for the C4 callers and tests; the transition is now the strict one.
mark_dispatched = mark_dispatch_intent


def _window_usage(
    conn: sqlite3.Connection, window: str, policy: AdmissionPolicy
) -> int:
    seconds = policy.window_seconds() or 0.0
    cutoff = datetime.now(timezone.utc).timestamp() - seconds
    if window == "organization":
        cutoff = 0.0
    # A reservation counts at what it will cost: its settled charge when it has
    # one, otherwise its full reserved amount. Unsettled work is never free.
    row = conn.execute(
        "SELECT COALESCE(SUM(COALESCE(settled_tokens, reserved_total_tokens)), 0)"
        " FROM ai_reservations"
        " WHERE created_at >= ? AND reservation_state != ?",
        (cutoff, STATE_RELEASED),
    ).fetchone()
    return int(row[0] or 0)


# --------------------------------------------------------------------------- #
# settlement


@dataclass(frozen=True, slots=True)
class UsageEvidence:
    """What the provider reported, or explicitly nothing."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    actual_model: str = ""
    source: str = ""
    estimated: bool = False
    external_id: str = ""

    @property
    def reported_total(self) -> int | None:
        if self.total_tokens is not None:
            return max(0, int(self.total_tokens))
        if self.input_tokens is None and self.output_tokens is None:
            return None
        return max(0, int(self.input_tokens or 0)) + max(0, int(self.output_tokens or 0))


def settle(
    reservation_id: str,
    *,
    status: TerminalStatus,
    usage: UsageEvidence | None = None,
    path: Path | None = None,
) -> bool:
    """Settle a reservation once. Returns False when it was already settled.

    Charge rules (documented, and the whole point of the module):

    * ``completed`` with reported usage → that usage, ``source=provider_reported``;
    * ``completed`` without usage → the estimate, flagged ``estimated``;
    * ``failed_before_dispatch`` → released (nothing was sent);
    * cancelled / timed-out / post-dispatch failure / ambiguous → the full
      reservation, ``source=reserved_conservative``. Unknown is not zero.
    """
    if not reservation_id:
        return False
    with closing(_connect(path or _ledger_path())) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT reservation_state, reserved_total_tokens, reserved_output_tokens,"
                " reserved_input_tokens FROM ai_reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if row is None:
                conn.execute("COMMIT")
                return False
            state, reserved_total = str(row[0]), int(row[1])
            if state != STATE_RESERVED:
                # A late duplicate terminal event must never settle twice.
                conn.execute("COMMIT")
                return False

            usage = usage or UsageEvidence()
            reported = usage.reported_total
            estimated = 0
            if status == "completed" and reported is not None:
                settled_tokens = reported
                usage_source = usage.source or "provider_reported"
                confidence = "reported"
                reservation_state = STATE_SETTLED
            elif status == "completed":
                settled_tokens = reserved_total
                usage_source = usage.source or "estimated"
                confidence = "estimated"
                reservation_state = STATE_SETTLED
                estimated = 1
            elif status == "failed_before_dispatch":
                settled_tokens = 0
                usage_source = "not_dispatched"
                confidence = "absent"
                reservation_state = STATE_RELEASED
            elif status == "reconciled":
                settled_tokens = reported if reported is not None else reserved_total
                usage_source = usage.source or "reconciled"
                confidence = "reconciled"
                reservation_state = STATE_SETTLED if reported is not None else STATE_HELD
                estimated = 0 if reported is not None else 1
            else:
                # Conservative: the reservation stays charged in full. The
                # figure is the application's own upper bound, not a
                # measurement, so it is labelled estimated exactly as
                # ``recover_stale`` labels the rows it holds.
                settled_tokens = reserved_total
                usage_source = "reserved_conservative"
                confidence = "unknown"
                reservation_state = STATE_HELD
                estimated = 1

            now = datetime.now(timezone.utc).timestamp()
            cursor = conn.execute(
                "UPDATE ai_reservations SET status = ?, reservation_state = ?,"
                " settled_at = ?, reported_input_tokens = ?, reported_output_tokens = ?,"
                " reported_total_tokens = ?, cached_input_tokens = ?, reasoning_tokens = ?,"
                " settled_tokens = ?, estimated = ?, usage_source = ?,"
                " usage_confidence = ?, actual_model = COALESCE(NULLIF(?, ''), actual_model),"
                " external_id = COALESCE(NULLIF(?, ''), external_id)"
                " WHERE reservation_id = ? AND reservation_state = ?",
                (
                    status,
                    reservation_state,
                    now,
                    _non_negative(usage.input_tokens if reported is not None else None),
                    _non_negative(usage.output_tokens if reported is not None else None),
                    _non_negative(reported),
                    _non_negative(usage.cached_input_tokens),
                    _non_negative(usage.reasoning_tokens),
                    settled_tokens,
                    estimated,
                    usage_source,
                    confidence,
                    usage.actual_model,
                    usage.external_id,
                    reservation_id,
                    STATE_RESERVED,
                ),
            )
            applied = cursor.rowcount == 1
            conn.execute("COMMIT")
            return applied
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def _non_negative(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# recovery


@dataclass(frozen=True, slots=True)
class RecoveryResult:
    examined: int = 0
    held: int = 0
    released: int = 0


def recover_stale(
    *,
    older_than_seconds: float = 900.0,
    limit: int = 200,
    path: Path | None = None,
) -> RecoveryResult:
    """Resolve reservations whose process died before settlement.

    A stale row that had been dispatched becomes ``ambiguous`` and keeps its
    full charge; one that provably never dispatched is released. The update is
    guarded by ``reservation_state = 'reserved'``, so two recovery workers
    racing on the same row produce exactly one transition.
    """
    path = path or _ledger_path()
    cutoff = datetime.now(timezone.utc).timestamp() - max(0.0, older_than_seconds)
    examined = held = released = 0
    with closing(_connect(path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            rows = conn.execute(
                "SELECT reservation_id, dispatch_state, reserved_total_tokens"
                " FROM ai_reservations WHERE reservation_state = ? AND created_at < ?"
                " ORDER BY created_at LIMIT ?",
                (STATE_RESERVED, cutoff, max(1, int(limit))),
            ).fetchall()
            for reservation_id, dispatch_state, _reserved in rows:
                examined += 1
                # Only a positive `not_attempted` record allows release. An
                # intent, a legacy unknown row and any unexpected value are all
                # held, because none of them proves nothing was sent.
                if dispatch_state != DISPATCH_NOT_ATTEMPTED:
                    applied = conn.execute(
                        "UPDATE ai_reservations SET status = 'ambiguous',"
                        " reservation_state = ?, settled_at = ?, settled_tokens ="
                        " reserved_total_tokens, usage_source = 'reserved_conservative',"
                        " usage_confidence = 'unknown', estimated = 1"
                        " WHERE reservation_id = ? AND reservation_state = ?",
                        (
                            STATE_HELD,
                            datetime.now(timezone.utc).timestamp(),
                            str(reservation_id),
                            STATE_RESERVED,
                        ),
                    ).rowcount
                    held += 1 if applied else 0
                else:
                    applied = conn.execute(
                        "UPDATE ai_reservations SET status = 'failed_before_dispatch',"
                        " reservation_state = ?, settled_at = ?, settled_tokens = 0,"
                        " usage_source = 'recovered_undispatched',"
                        " usage_confidence = 'absent'"
                        " WHERE reservation_id = ? AND reservation_state = ?",
                        (
                            STATE_RELEASED,
                            datetime.now(timezone.utc).timestamp(),
                            str(reservation_id),
                            STATE_RESERVED,
                        ),
                    ).rowcount
                    released += 1 if applied else 0
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return RecoveryResult(examined=examined, held=held, released=released)


def reservation_rows(*, limit: int = 200, path: Path | None = None) -> list[dict[str, Any]]:
    """Administrator-facing view. Identifiers and counts only, never prompts."""
    path = path or _ledger_path()
    if not path.exists():
        return []
    with closing(_connect(path)) as conn:
        rows = conn.execute(
            "SELECT reservation_id, created_at, settled_at, user_id, parent_id,"
            " capability, provider, requested_model, actual_model, status,"
            " reservation_state, reserved_total_tokens, settled_tokens, estimated,"
            " usage_source, usage_confidence, bound_kind, dispatch_proven,"
            " dispatch_state, attempt_index"
            " FROM ai_reservations ORDER BY created_at DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
    keys = (
        "reservation_id",
        "created_at",
        "settled_at",
        "user_id",
        "parent_id",
        "capability",
        "provider",
        "requested_model",
        "actual_model",
        "status",
        "reservation_state",
        "reserved_total_tokens",
        "settled_tokens",
        "estimated",
        "usage_source",
        "usage_confidence",
        "bound_kind",
        "dispatch_proven",
        "dispatch_state",
        "attempt_index",
    )
    return [dict(zip(keys, row)) for row in rows]


def bound_for_request(
    messages: Any,
    *,
    max_output_tokens: int | None,
    kind: str = "requested_output_cap",
    model: str = "",
    provider: str = "",
    tools: Any = None,
    response_format: Any = None,
    resolved_model: str = "",
) -> TokenBound:
    """Conservative application-side bound for one request.

    Input is measured by :func:`token_measurement.measure_input`, which counts the
    request with the model's own tokenizer where one is documented and falls back to
    the historical character ratio where it is not. The reserved figure is the larger
    of the two, and every count carries its provenance — a tokenizer count is exact
    *locally*, which is still not a provider bill. A missing output cap makes the
    bound non-provable.
    """
    from .token_measurement import measure_input

    measurement = measure_input(
        messages,
        model=model,
        provider=provider,
        tools=tools,
        response_format=response_format,
        resolved_model=resolved_model,
    )
    estimated = measurement.reserved_input_tokens
    cap = None
    if max_output_tokens is not None:
        try:
            parsed = int(max_output_tokens)
        except (TypeError, ValueError):
            parsed = 0
        if parsed > 0:
            cap = parsed
    return TokenBound(
        input_tokens=max(0, estimated),
        output_tokens=cap,
        kind=kind if cap is not None else "unbounded",
        provenance=measurement.provenance,
        confidence=measurement.confidence,
        detail=measurement.as_dict(),
    )


def _new_id() -> str:
    import uuid

    return f"res_{uuid.uuid4().hex}"


def admit_dispatch(
    *,
    capability: str,
    provider: str,
    model: str,
    gateway_type: str,
    messages: Any,
    max_output_tokens: int | None,
    parent_id: str = "",
    attempt_index: int = 0,
    idempotency_key: str = "",
    policy: AdmissionPolicy | None = None,
    tools: Any = None,
    response_format: Any = None,
    resolved_model: str = "",
) -> Admission | None:
    """Reserve capacity for one dispatch, or raise when the store fails.

    Returns ``None`` when the accounting store itself is unavailable in
    audit-only mode — the historical behaviour (dispatch anyway) is preserved
    there, with a logged error. In enforced mode an unavailable store is a
    denial: a quota that cannot be recorded must not be bypassed.
    """
    import uuid

    request = ReservationRequest(
        capability=capability,
        provider=provider,
        model=model,
        gateway_type=gateway_type,
        parent_id=parent_id,
        bound=bound_for_request(
            messages,
            max_output_tokens=max_output_tokens,
            model=model,
            provider=provider,
            tools=tools,
            response_format=response_format,
            resolved_model=resolved_model,
        ),
        idempotency_key=idempotency_key or uuid.uuid4().hex,
        attempt_index=attempt_index,
    )
    try:
        return reserve(request, policy=policy)
    except Exception as exc:
        try:
            enforced = (policy or load_policy()).mode == "enforced"
        except Exception:
            enforced = True
        if enforced:
            raise AdmissionDenied("reservation_store_unavailable") from exc
        logger.exception("Unable to reserve AI capacity; continuing in audit mode")
        return None


def settle_dispatch(
    reservation_id: str,
    *,
    status: TerminalStatus,
    counts: dict[str, Any] | None = None,
    actual_model: str = "",
    path: Path | None = None,
) -> bool:
    """Settle without letting accounting failure mask the request's outcome."""
    if not reservation_id:
        return False
    evidence = usage_from_counts(
        counts,
        actual_model=actual_model,
        source="provider_reported" if counts else "estimated",
    )
    try:
        return settle(reservation_id, status=status, usage=evidence, path=path)
    except Exception:
        logger.exception("Unable to settle AI reservation %s", reservation_id)
        return False


def usage_from_counts(
    counts: dict[str, Any] | None,
    *,
    actual_model: str = "",
    source: str = "provider_reported",
    estimated: bool = False,
) -> UsageEvidence:
    data = counts or {}
    total = data.get("total_tokens")
    return UsageEvidence(
        input_tokens=data.get("prompt_tokens"),
        output_tokens=data.get("completion_tokens"),
        total_tokens=total,
        cached_input_tokens=data.get("cache_read_input_tokens"),
        reasoning_tokens=data.get("reasoning_tokens"),
        actual_model=actual_model,
        source=source,
        estimated=estimated,
    )


__all__ = [
    "Admission",
    "AdmissionDenied",
    "AdmissionPolicy",
    "RecoveryResult",
    "ReservationRequest",
    "STATE_HELD",
    "STATE_RELEASED",
    "STATE_RESERVED",
    "STATE_SETTLED",
    "TokenBound",
    "UNOWNED_OWNER",
    "UNREGISTERED_SCOPE",
    "UsageEvidence",
    "admit_dispatch",
    "bound_for_request",
    "connect",
    "ensure_schema",
    "load_policy",
    "AccountingUnavailable",
    "DISPATCH_INTENT",
    "DISPATCH_NOT_ATTEMPTED",
    "DISPATCH_UNKNOWN_LEGACY",
    "mark_dispatch_intent",
    "mark_dispatched",
    "recover_stale",
    "reservation_rows",
    "reserve",
    "save_policy",
    "settle",
    "settle_dispatch",
    "usage_from_counts",
]
