"""Read-only AI usage reporting over the canonical reservation ledger.

Phase 1J.3-C4 records one row per provider *dispatch* in ``ai_reservations``
(inside each owner's ``usage.sqlite3``) and settles it exactly once. This module
answers "what did that consumption turn out to be?" without ever writing to
that database: every connection is opened ``mode=ro``, so a reporting request
cannot release a reservation, re-settle a row or create a file.

Why the categories are separate
-------------------------------
A single "tokens spent" number would be a lie, because the ledger holds three
different kinds of claim and only one of them is a provider statement:

``confirmed``
    The provider or gateway reported usage and the row settled against it
    (``usage_confidence = 'reported'``). This is the only figure that may be
    described as measured consumption.

``estimated``
    The request completed, no usage arrived, and the row was settled at the
    reservation the application had already computed. It is an approximation
    with a documented origin, not a provider statement.

``held``
    The request was dispatched and its outcome is ambiguous (timeout,
    cancellation, transport failure, or a crash resolved by recovery). The row
    keeps its full reserved amount, ``usage_source = 'reserved_conservative'``.
    Charging zero here would make an unknown charge look free.

``reserved``
    Capacity currently held by a dispatch that has not settled yet. It is a
    *claim*, never consumption, and it disappears or becomes one of the above.

``released``
    Proven non-dispatch (nothing was sent), so nothing is consumed.

The report never sums across categories, and each category carries its own
request count so a small token figure with a large unknown count cannot be
mistaken for a cheap period.

Time windows
------------
Consumption is bucketed by ``created_at`` — the moment capacity was reserved,
which is the moment the request was handed to a provider — in UTC. That choice
is stated rather than implicit for three reasons:

* ``created_at`` exists on every row, including one that never settles;
* a single dispatch then belongs to exactly one window forever, so a late
  settlement cannot silently move consumption out of a past report;
* two processes settling concurrently still produce rows with distinct,
  already-assigned windows.

``settled_at`` is reported separately (``settlement`` block) for diagnostics. It
never contributes to the consumption totals, and a row settling after its
window closed stays counted in the window it was dispatched in.

What is never returned
----------------------
Only identifiers, timestamps, model names and numbers are selected. Prompts,
attachments, provider credentials and endpoint URLs are not in this database at
all (see ``usage_ledger.py``), and this module does not join anything that
could add them.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
import json
import logging
from datetime import date, datetime, time, timedelta, timezone
import sqlite3
from typing import Any, Iterable, Literal

logger = logging.getLogger(__name__)

Period = Literal["today", "yesterday", "last7", "last30", "range"]

#: Hard ceiling on rows read for one report, so an accidentally huge range
#: degrades into an explicit ``truncated`` flag instead of an unbounded scan.
MAX_ROWS = 200_000

#: Reservation states written by ``reservations.py``.
_STATE_RESERVED = "reserved"
_STATE_SETTLED = "settled"
_STATE_HELD = "held_conservative"
_STATE_RELEASED = "released"

PERIODS: tuple[str, ...] = ("today", "yesterday", "last7", "last30", "range")

MAX_RANGE_DAYS = 366


# --------------------------------------------------------------------------- #
# windows


@dataclass(frozen=True, slots=True)
class UsageWindow:
    """A half-open UTC window ``[start, end)`` and the label it came from."""

    label: str
    start: float
    end: float

    @property
    def start_iso(self) -> str:
        return _iso(self.start)

    @property
    def end_iso(self) -> str:
        return _iso(self.end)

    def public(self) -> dict[str, Any]:
        return {
            "period": self.label,
            "timezone": "UTC",
            "start": self.start_iso,
            "end": self.end_iso,
            # Stated in every response: the bucket key is the dispatch time.
            "bucket": "reservation_created_at",
        }


def _iso(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat()


def _utc_day(value: date) -> tuple[float, float]:
    start = datetime.combine(value, time.min, tzinfo=timezone.utc)
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


def resolve_window(
    period: str,
    *,
    start: date | None = None,
    end: date | None = None,
    now: datetime | None = None,
) -> UsageWindow:
    """Resolve a period label to a UTC window, or raise ``ValueError``.

    ``range`` is inclusive of both dates and bounded to :data:`MAX_RANGE_DAYS`
    so a client cannot ask for an unbounded history scan. The remaining labels
    are relative to *now* in UTC: ``last7`` and ``last30`` include today.
    """
    label = str(period or "").strip().lower()
    if label not in PERIODS:
        raise ValueError(f"period must be one of {', '.join(PERIODS)}")
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    today = current.date()

    if label == "range":
        if start is None or end is None:
            raise ValueError("period=range requires both start and end dates")
        if end < start:
            raise ValueError("end date must not precede start date")
        if (end - start).days + 1 > MAX_RANGE_DAYS:
            raise ValueError(f"range must not exceed {MAX_RANGE_DAYS} days")
        lo, _ = _utc_day(start)
        _, hi = _utc_day(end)
        return UsageWindow("range", lo, hi)

    if label == "today":
        return UsageWindow("today", *_utc_day(today))
    if label == "yesterday":
        return UsageWindow("yesterday", *_utc_day(today - timedelta(days=1)))
    days = 7 if label == "last7" else 30
    lo, _ = _utc_day(today - timedelta(days=days - 1))
    _, hi = _utc_day(today)
    return UsageWindow(label, lo, hi)


# --------------------------------------------------------------------------- #
# ledger discovery


@dataclass(frozen=True, slots=True)
class LedgerFile:
    """One owner's ledger, with the owner id its rows must agree with."""

    owner_id: str
    path: Any


def _ledger_filename() -> str:
    """The ledger file name, from the module that owns it."""
    from .usage_ledger import ledger_filename

    return ledger_filename()


def owner_ledger(owner_id: str) -> LedgerFile:
    """The ledger belonging to *owner_id*, resolved from server-side state only."""
    from deeptutor.multi_user import paths as multi_user_paths

    name = _ledger_filename()
    admin_root = multi_user_paths.ADMIN_WORKSPACE_ROOT
    if owner_id and owner_id != multi_user_paths.LOCAL_ADMIN_ID:
        # scope_for_user() gives the workspace root; the ledger lives in the
        # account's own ``user`` directory beneath it.
        root = multi_user_paths.scope_for_user(owner_id, is_admin=False).root
        return LedgerFile(owner_id, root / "user" / name)
    return LedgerFile(
        owner_id or multi_user_paths.LOCAL_ADMIN_ID, admin_root / "user" / name
    )


def installation_ledgers() -> list[LedgerFile]:
    """Every owner ledger the installation has written.

    Partner workspaces are deliberately absent: a partner is a synthetic user
    whose turns are accounted to the human owner (``_resolve_owner`` in
    ``multi_user.paths``), so their consumption already appears in the admin
    ledger and reading partner trees would double count it.
    """
    from deeptutor.multi_user import paths as multi_user_paths

    name = _ledger_filename()
    found = [owner_ledger(multi_user_paths.LOCAL_ADMIN_ID)]
    users_root = multi_user_paths.USERS_ROOT
    if users_root.is_dir():
        for child in sorted(users_root.iterdir()):
            if child.is_dir():
                found.append(LedgerFile(child.name, child / "user" / name))
    return found


# --------------------------------------------------------------------------- #
# rows


@dataclass(slots=True)
class UsageCounts:
    """One category's numbers. Never merged with another category."""

    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0

    def add(self, row: dict[str, Any], tokens: int) -> None:
        self.requests += 1
        self.total_tokens += max(0, int(tokens or 0))
        self.input_tokens += max(0, int(row.get("reported_input_tokens") or 0))
        self.output_tokens += max(0, int(row.get("reported_output_tokens") or 0))
        self.cached_input_tokens += max(0, int(row.get("cached_input_tokens") or 0))
        self.reasoning_tokens += max(0, int(row.get("reasoning_tokens") or 0))

    def public(self) -> dict[str, int]:
        return {
            "requests": self.requests,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "reasoning_tokens": self.reasoning_tokens,
        }


@dataclass(slots=True)
class _Bucket:
    """Accumulator for one (whole report | capability | model | user) row."""

    confirmed: UsageCounts = field(default_factory=UsageCounts)
    estimated: UsageCounts = field(default_factory=UsageCounts)
    held: UsageCounts = field(default_factory=UsageCounts)
    reserved: UsageCounts = field(default_factory=UsageCounts)
    released: UsageCounts = field(default_factory=UsageCounts)
    status: dict[str, int] = field(default_factory=dict)
    unknown_usage: int = 0
    stale_reserved: int = 0
    stale_reserved_tokens: int = 0
    over_reservation: int = 0

    def public(self) -> dict[str, Any]:
        return {
            # Confirmed is the only measured figure; the others are labelled.
            "confirmed": self.confirmed.public(),
            "estimated": self.estimated.public(),
            "held_conservative": self.held.public(),
            "outstanding_reserved": self.reserved.public(),
            "released": self.released.public(),
            "request_status": dict(sorted(self.status.items())),
            "unknown_usage_requests": self.unknown_usage,
            "stale_reservations": {
                "requests": self.stale_reserved,
                "held_tokens": self.stale_reserved_tokens,
            },
            "over_reservation_requests": self.over_reservation,
        }


_SELECT = (
    "SELECT reservation_id, created_at, settled_at, installation_scope, user_id,"
    " parent_id, capability, provider, requested_model, actual_model, status,"
    " reservation_state, reserved_total_tokens, reported_input_tokens,"
    " reported_output_tokens, reported_total_tokens, cached_input_tokens,"
    " reasoning_tokens, settled_tokens, estimated, usage_source, usage_confidence,"
    " dispatch_proven, attempt_index"
    " FROM ai_reservations WHERE created_at >= ? AND created_at < ?"
)

_HISTORY_SELECT = (
    "SELECT reservation_id, created_at, settled_at, user_id, parent_id, capability,"
    " provider, requested_model, actual_model, status, reservation_state,"
    " reserved_total_tokens, reported_total_tokens, settled_tokens, estimated,"
    " usage_source, usage_confidence, dispatch_proven, attempt_index"
    " FROM ai_reservations WHERE created_at >= ? AND created_at < ?"
)


def _connect_read_only(path: Any) -> sqlite3.Connection | None:
    """Open a ledger read-only, or ``None`` when it does not exist yet.

    ``mode=ro`` is the guarantee, not a convention: a report that ran through a
    writable connection could create the schema, take a write lock during a
    concurrent admission, or — with one careless statement — release capacity.
    """
    from pathlib import Path

    resolved = Path(path)
    if not resolved.exists():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        present = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ai_reservations'"
        ).fetchone()
    except sqlite3.DatabaseError:
        conn.close()
        return None
    if not present:
        conn.close()
        return None
    return conn


def _ledgers_for(request: "ReportRequest") -> tuple[LedgerFile, ...]:
    """The ledgers a report may read: explicit, one owner's, or all of them."""
    if request.ledgers:
        return request.ledgers
    if request.owner_id:
        return (owner_ledger(request.owner_id),)
    return tuple(installation_ledgers())


def _rows(
    ledgers: Iterable[LedgerFile],
    window: UsageWindow,
    *,
    owner_id: str = "",
    limit: int = MAX_ROWS,
) -> tuple[list[dict[str, Any]], bool]:
    """Rows in the window, tagged with the file that held them.

    The cap exists so a pathological ledger cannot turn one report into an
    unbounded read; when it bites, the caller says so instead of under-reporting
    silently.
    """
    rows: list[dict[str, Any]] = []
    for ledger in ledgers:
        conn = _connect_read_only(ledger.path)
        if conn is None:
            continue
        with closing(conn):
            params: list[Any] = [window.start, window.end]
            statement = _SELECT
            if owner_id:
                statement += " AND user_id = ?"
                params.append(owner_id)
            statement += " ORDER BY created_at, reservation_id"
            for raw in conn.execute(statement, params):
                row = dict(raw)
                row["_ledger_owner"] = ledger.owner_id
                rows.append(row)
                if len(rows) > limit:
                    return rows[:limit], True
    return rows, False


def _category(row: dict[str, Any]) -> str:
    state = str(row.get("reservation_state") or "")
    if state == _STATE_SETTLED:
        # A settled row is confirmed only when provider evidence produced it.
        if str(row.get("usage_confidence") or "") == "reported":
            return "confirmed"
        return "estimated"
    if state == _STATE_HELD:
        return "held"
    if state == _STATE_RELEASED:
        return "released"
    if state == _STATE_RESERVED:
        return "reserved"
    return "unknown"


def _charge(row: dict[str, Any]) -> int:
    """Tokens this row contributes, by category. Never cross-category."""
    category = _category(row)
    if category == "confirmed":
        reported = row.get("reported_total_tokens")
        if reported is None:
            return int(row.get("reported_input_tokens") or 0) + int(
                row.get("reported_output_tokens") or 0
            )
        return int(reported)
    if category == "estimated":
        # A completed-but-unmeasured call, charged at its own reservation.
        return int(row.get("settled_tokens") or row.get("reserved_total_tokens") or 0)
    if category == "held":
        return int(row.get("settled_tokens") or row.get("reserved_total_tokens") or 0)
    if category == "reserved":
        return int(row.get("reserved_total_tokens") or 0)
    return 0


def _accumulate(
    bucket: _Bucket, row: dict[str, Any], window: UsageWindow, *, now: float, stale_seconds: float
) -> None:
    category = _category(row)
    tokens = _charge(row)
    status = str(row.get("status") or "unknown")
    bucket.status[status] = bucket.status.get(status, 0) + 1

    if category == "confirmed":
        bucket.confirmed.add(row, tokens)
    elif category == "estimated":
        bucket.estimated.add(row, tokens)
    elif category == "held":
        bucket.held.add(row, tokens)
        bucket.unknown_usage += 1
    elif category == "reserved":
        bucket.reserved.add(row, tokens)
        created = float(row.get("created_at") or 0.0)
        if created and now - created > stale_seconds:
            bucket.stale_reserved += 1
            bucket.stale_reserved_tokens += tokens
    elif category == "released":
        bucket.released.add(row, tokens)

    if category in {"confirmed", "estimated"}:
        reported = sum(
            int(row.get(field) or 0)
            for field in ("reported_input_tokens", "reported_output_tokens")
        )
        reserved = int(row.get("reserved_total_tokens") or 0)
        if reported and reserved and reported > reserved:
            # Informational, not corruption: the input side is estimated.
            bucket.over_reservation += 1


def _settlement(ledgers: Iterable[LedgerFile], window: UsageWindow, *, owner_id: str = "") -> dict[str, Any]:
    """Rows that *settled* inside the window, counted by ``settled_at``.

    Deliberately a separate query: a dispatch whose ``created_at`` lies outside
    the window cannot appear in the consumption rows at all, so counting
    settlements from them would always report zero. This block is diagnostic and
    is never added to the consumption totals.
    """
    requests = tokens = 0
    for ledger in ledgers:
        conn = _connect_read_only(ledger.path)
        if conn is None:
            continue
        with closing(conn):
            params: list[Any] = [window.start, window.end]
            statement = (
                "SELECT COUNT(*), COALESCE(SUM(COALESCE(settled_tokens, 0)), 0)"
                " FROM ai_reservations WHERE settled_at >= ? AND settled_at < ?"
            )
            if owner_id:
                statement += " AND user_id = ?"
                params.append(owner_id)
            row = conn.execute(statement, params).fetchone()
            if row:
                requests += int(row[0] or 0)
                tokens += int(row[1] or 0)
    return {
        "requests_settled_in_window": requests,
        "tokens_settled_in_window": tokens,
        "bucketed_by": "settled_at",
        "note": (
            "Diagnostic only. Consumption above follows the dispatch time, so a "
            "late settlement never moves tokens between windows."
        ),
    }


def _breakdown(
    rows: list[dict[str, Any]],
    window: UsageWindow,
    key: str,
    *,
    now: float,
    stale_seconds: float,
) -> dict[str, Any]:
    buckets: dict[str, _Bucket] = {}
    for row in rows:
        label = str(row.get(key) or "") or "unknown"
        bucket = buckets.setdefault(label, _Bucket())
        _accumulate(bucket, row, window, now=now, stale_seconds=stale_seconds)
    return {label: bucket.public() for label, bucket in sorted(buckets.items())}


# --------------------------------------------------------------------------- #
# public reporting API


@dataclass(frozen=True, slots=True)
class ReportRequest:
    """Who is asking, for which window, over which ledgers.

    ``owner_id`` is an authorization decision, not a parameter: a learner report
    is built with the owner resolved from the authenticated request, and the
    rows are additionally filtered by that same id.
    """

    window: UsageWindow
    owner_id: str = ""
    ledgers: tuple[LedgerFile, ...] = ()
    stale_seconds: float = 900.0
    now: float = 0.0


def _now_from(request: ReportRequest) -> float:
    return request.now or datetime.now(timezone.utc).timestamp()


def summary(request: ReportRequest) -> dict[str, Any]:
    """Aggregate one window. Read-only and side-effect free."""
    now = _now_from(request)
    ledgers = _ledgers_for(request)
    rows, truncated = _rows(ledgers, request.window, owner_id=request.owner_id)
    # Media rows share the ledger but not the unit. They carry a reservation and
    # zero tokens, so leaving them in would put "imagegen: 0 tokens" beside a
    # real chat total. They are reported separately, in their own units.
    rows = [row for row in rows if not _is_media(row)]
    total = _Bucket()
    for row in rows:
        _accumulate(
            total, row, request.window, now=now, stale_seconds=request.stale_seconds
        )
    report = {
        "window": request.window.public(),
        "scope": {
            "kind": "user" if request.owner_id else "installation",
            "owner_id": request.owner_id,
            "ledgers_read": len(ledgers),
        },
        "totals": total.public(),
        "by_capability": _breakdown(
            rows, request.window, "capability", now=now, stale_seconds=request.stale_seconds
        ),
        "by_model": _breakdown(
            rows,
            request.window,
            "actual_model",
            now=now,
            stale_seconds=request.stale_seconds,
        ),
        "by_provider": _breakdown(
            rows, request.window, "provider", now=now, stale_seconds=request.stale_seconds
        ),
        "settlement": _settlement(ledgers, request.window, owner_id=request.owner_id),
        "truncated": truncated,
        "sampled_requests": len(rows),
    }
    if not request.owner_id:
        # Installation scope only: a per-user breakdown is exactly the
        # information a learner endpoint must never return.
        report["by_user"] = _breakdown(
            rows, request.window, "user_id", now=now, stale_seconds=request.stale_seconds
        )
    report["media"] = _media_section(ledgers, request.window)
    report["policy"] = _policy_section(ledgers, request, now)
    report["shadow"] = _shadow_section(ledgers, request)
    report["coverage"] = coverage()
    return report


def _shadow_section(ledgers: Iterable[LedgerFile], request: "ReportRequest") -> dict[str, Any]:
    """Shadow policy verdicts recorded for this window.

    Read from the same ledgers the report already opened, so a learner sees only
    their own decisions (their ledger is the only one read) and an administrator
    sees the installation's. Nothing here can refuse a request; the counts exist
    so an operator can see how a future gate would have behaved.
    """

    try:
        from . import shadow_policy

        return shadow_policy.summary(
            ledgers=ledgers,
            since=float(request.window.start),
            limit=20,
        )
    except Exception:
        logger.exception("Unable to read shadow policy decisions")
        return {
            "evaluations": 0,
            "verdicts": {},
            "recent": [],
            "non_atomic_evaluations": 0,
            "atomic_across_owners": True,
            "enforced": False,
        }


def _policy_section(ledgers: Iterable[LedgerFile], request: "ReportRequest", now: float) -> dict[str, Any]:
    """Audit-only threshold evaluation, included so a dashboard cannot imply
    enforcement. Reporting must never fail because a policy file is unusable.
    """

    try:
        from . import usage_policy

        return usage_policy.evaluate(
            now=now,
            ledgers=ledgers,
            owner_id=request.owner_id,
            scope=(
                usage_policy.SCOPE_USER
                if request.owner_id
                else usage_policy.SCOPE_INSTALLATION
            ),
        )
    except Exception:
        logger.exception("Unable to evaluate the organization usage policy")
        return {"configured": False, "mode": "audit_only", "dimensions": {}}


#: Capability labels stored by the media accounting module. Imported lazily by
#: name so this module stays readable without the media dependency at import time.
_MEDIA_CAPABILITIES = ("imagegen", "videogen", "narration")


def _is_media(row: dict[str, Any]) -> bool:
    return str(row.get("capability") or "") in _MEDIA_CAPABILITIES


def _media_section(ledgers: Iterable[LedgerFile], window: "UsageWindow") -> dict[str, Any]:
    """Media invocations in their own native units (never added to tokens)."""
    start = float(getattr(window, "start", 0.0) or 0.0)
    buckets: dict[str, dict[str, Any]] = {}
    total_invocations = 0
    total_unknown = 0
    outstanding = 0
    for ledger in ledgers:
        conn = _connect_read_only(ledger.path)
        if conn is None:
            continue
        try:
            found = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
                " AND name='ai_media_invocations'"
            ).fetchone()
            if not found:
                continue
            columns = {
                row[1]
                for row in conn.execute("PRAGMA table_info(ai_media_invocations)").fetchall()
            }
            units_column = "units_json" if "units_json" in columns else "'{}'"
            rows = conn.execute(
                "SELECT capability, modality, unit_name, units_requested,"
                f" units_observed, units_unknown, provenance, status, {units_column}"
                " FROM ai_media_invocations WHERE created_at >= ?",
                (start,),
            ).fetchall()
        except Exception:
            continue
        finally:
            conn.close()
        for (
            capability,
            modality,
            unit_name,
            requested,
            observed,
            unknown,
            provenance,
            status,
            units_json,
        ) in rows:
            bucket = buckets.setdefault(
                str(capability or "unknown"),
                {
                    "capability": str(capability or "unknown"),
                    "modality": str(modality or ""),
                    "invocations": 0,
                    "outstanding": 0,
                    "charge_unknown": 0,
                    "units": {},
                    "provenance": {},
                },
            )
            bucket["invocations"] += 1
            total_invocations += 1
            if int(unknown or 0):
                bucket["charge_unknown"] += 1
                total_unknown += 1
            if str(status) == "reserved":
                bucket["outstanding"] += 1
                outstanding += 1
            unit = str(unit_name or "unknown")
            units = bucket["units"].setdefault(unit, {"requested": 0.0, "observed": 0.0})
            units["requested"] += float(requested or 0)
            units["observed"] += float(observed or 0)
            # Speech reports several native units at once (characters in,
            # measured seconds out, derived audio tokens). They are separate
            # counters and are never summed into one number.
            try:
                extra_units = json.loads(units_json or "{}")
            except (TypeError, ValueError):
                extra_units = {}
            if isinstance(extra_units, dict):
                for extra_name, extra_value in extra_units.items():
                    name = str(extra_name)
                    try:
                        amount = float(extra_value)
                    except (TypeError, ValueError):
                        continue
                    if name == unit:
                        continue
                    target = bucket["units"].setdefault(
                        name, {"requested": 0.0, "observed": 0.0}
                    )
                    target["observed"] += amount
                    target["requested"] += amount
            source = str(provenance or "")
            bucket["provenance"][source] = bucket["provenance"].get(source, 0) + 1
    return {
        "totals": {
            "invocations": total_invocations,
            "charge_unknown": total_unknown,
            "outstanding": outstanding,
        },
        "by_capability": buckets,
        "statement": (
            "Media usage is reported in provider units (images, jobs, seconds). "
            "It is never added to token totals, and an invocation without "
            "provider usage is counted as charge unknown rather than free."
        ),
    }


#: Billable provider surfaces this ledger **does** measure, and how. A surface
    #: moves here only after its dispatch path was instrumented and tested; the
    #: embedding entry was verified in phase C6.
INSTRUMENTED_PATHS = (
    {
        "capability": "chat",
        "path": "deeptutor/services/llm/client.py",
        "accounting_coverage": "instrumented",
        "detail": "chat and agent-loop dispatches reserve before transport and settle once.",
    },
    {
        "capability": "embedding",
        "path": "deeptutor/services/embedding/client.py",
        "accounting_coverage": "instrumented",
        "detail": (
            "every embedding provider dispatch reserves before transport and "
            "settles at the provider's reported input tokens; local providers "
            "write no row because they incur no provider charge."
        ),
    },
    {
        "capability": "image_generation",
        "path": "deeptutor/services/imagegen/__init__.py",
        "accounting_coverage": "instrumented_units_recorded_charge_unconfirmed",
        "detail": (
            "one reservation per image dispatch, written before transport. The "
            "native unit (images) is recorded; no adapter returns a provider "
            "usage document, so the charge stays marked unknown rather than "
            "estimated into tokens."
        ),
    },
    {
        "capability": "video_generation",
        "path": "deeptutor/services/videogen/__init__.py",
        "accounting_coverage": "instrumented_units_recorded_charge_unconfirmed",
        "detail": (
            "submission and the settings connection probe each get their own "
            "reservation; polling inside the adapter is part of the same "
            "dispatch and never creates a second charge."
        ),
    },
    {
        "capability": "narration_tts",
        "path": "deeptutor/services/narration/service.py",
        "accounting_coverage": "instrumented_units_recorded_charge_unconfirmed",
        "detail": (
            "every narration provider dispatch reserves before transport and "
            "records characters sent plus measured audio seconds; a cache hit "
            "and a local/stub narrator dispatch nothing and write no row. No "
            "provider returns a usage document, so the charge stays unknown."
        ),
    },
)

#: Billable provider surfaces this ledger does **not** measure. Kept as data, not
#: prose, so every report carries the same caveat and a dashboard cannot quietly
#: present these figures as total provider spend.
UNMETERED_PATHS: tuple[dict[str, Any], ...] = ()


def coverage() -> dict[str, Any]:
    """What the reported numbers do and do not cover."""
    return {
        "instrumented": (
            "llm_chat_agent_loop_embedding_media_generation_and_narration_paths"
        ),
        "instrumented_paths": [dict(item) for item in INSTRUMENTED_PATHS],
        "unmetered": [dict(item) for item in UNMETERED_PATHS],
        "statement": (
            "Reported usage covers instrumented LLM chat, agent loop, embedding, "
            "media generation and narration invocation paths only. Media and speech "
            "are recorded in provider units without a confirmed charge. It is not "
            "total AI-provider spending."
        ),
        "hard_quota_ready": False,
    }


def history(
    request: ReportRequest,
    *,
    limit: int = 50,
    offset: int = 0,
    category: str | None = None,
    user_id: str = "",
    capability: str = "",
    model: str = "",
    status: str = "",
) -> dict[str, Any]:
    """Bounded request history, newest first, with no prompt or source text.

    ``category`` narrows the page to one usage category — the only safe way to
    look at "what is still held", because those rows are otherwise mixed in
    with completed work whose numbers are not comparable.

    The remaining filters are SQL predicates, so an administrator narrowing to
    one account, capability, model or status still reads one page of rows
    rather than the whole ledger. A learner's ``request.owner_id`` always wins:
    an account filter cannot widen a caller's own scope.
    """
    now = _now_from(request)
    ledgers = _ledgers_for(request)
    wanted = str(category or "").strip().lower()
    if wanted in {"held_conservative", "conservative"}:
        wanted = "held"
    elif wanted in {"outstanding_reserved", "outstanding"}:
        wanted = "reserved"
    rows: list[dict[str, Any]] = []
    for ledger in ledgers:
        conn = _connect_read_only(ledger.path)
        if conn is None:
            continue
        with closing(conn):
            params: list[Any] = [request.window.start, request.window.end]
            statement = _HISTORY_SELECT
            if request.owner_id:
                statement += " AND user_id = ?"
                params.append(request.owner_id)
            elif user_id:
                statement += " AND user_id = ?"
                params.append(user_id)
            if capability:
                statement += " AND capability = ?"
                params.append(capability)
            if model:
                statement += " AND (actual_model = ? OR requested_model = ?)"
                params.extend([model, model])
            if status:
                statement += " AND status = ?"
                params.append(status)
            statement += " ORDER BY created_at DESC, reservation_id DESC"
            for raw in conn.execute(statement, params):
                rows.append(dict(raw))
    rows.sort(
        key=lambda row: (row.get("created_at") or 0.0, str(row.get("reservation_id"))),
        reverse=True,
    )
    if wanted:
        rows = [row for row in rows if _category(row) == wanted]
    bounded_limit = max(1, min(200, int(limit)))
    start = max(0, int(offset))
    page = rows[start : start + bounded_limit]
    include_owner = not request.owner_id
    return {
        "window": request.window.public(),
        "scope": {
            "kind": "user" if request.owner_id else "installation",
            "owner_id": request.owner_id,
        },
        "category_filter": wanted or None,
        "filters": {
            "user_id": "" if request.owner_id else user_id,
            "capability": capability,
            "model": model,
            "status": status,
        },
        "pagination": {
            "limit": bounded_limit,
            "offset": start,
            "total": len(rows),
            "has_more": start + bounded_limit < len(rows),
        },
        "requests": [_history_row(row, now, include_owner=include_owner) for row in page],
    }


def _history_row(
    row: dict[str, Any], now: float, *, include_owner: bool = False
) -> dict[str, Any]:
    category = _category(row)
    created = row.get("created_at")
    payload = {
        "reservation_id": str(row.get("reservation_id") or ""),
        "created_at": _iso(float(created)) if created else None,
        "settled_at": _iso(float(row["settled_at"])) if row.get("settled_at") else None,
        "capability": str(row.get("capability") or ""),
        "provider": str(row.get("provider") or ""),
        "model": str(row.get("actual_model") or row.get("requested_model") or ""),
        "status": str(row.get("status") or ""),
        "reservation_state": str(row.get("reservation_state") or ""),
        "usage_category": category,
        "usage_source": str(row.get("usage_source") or ""),
        "usage_confidence": str(row.get("usage_confidence") or ""),
        "dispatch_proven": bool(row.get("dispatch_proven")),
        "attempt_index": int(row.get("attempt_index") or 0),
        "tokens": _charge(row),
        "reserved_tokens": int(row.get("reserved_total_tokens") or 0),
        "reported_tokens": (
            int(row["reported_total_tokens"]) if row.get("reported_total_tokens") is not None else None
        ),
        "age_seconds": max(0.0, now - float(created)) if created else None,
    }
    if include_owner:
        # Installation scope only. A learner response carries no account ids at
        # all, so no cross-account information can leak through this field.
        payload["user_id"] = str(row.get("user_id") or "")
    return payload


# --------------------------------------------------------------------------- #
# integrity diagnostics


@dataclass(frozen=True, slots=True)
class IntegrityFinding:
    """One class of inconsistency, counted. Findings never trigger a write."""

    kind: str
    severity: Literal["info", "warning", "error"]
    count: int
    description: str
    sample: tuple[str, ...] = ()

    def public(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "severity": self.severity,
            "count": self.count,
            "description": self.description,
            "sample_reservation_ids": list(self.sample),
        }


def integrity(
    request: ReportRequest,
) -> dict[str, Any]:
    """Read-only reconciliation diagnostics over the canonical ledger.

    Every check below is a *detection*. Nothing is repaired here on purpose:
    releasing an ambiguous reservation or rewriting a historical row needs an
    auditable, authorized operator action, which ``reconciliation.py`` owns.
    """
    now = _now_from(request)
    ledgers = _ledgers_for(request)
    rows, truncated = _rows(ledgers, request.window, owner_id=request.owner_id)
    window = request.window

    findings: dict[str, list[str]] = {}
    counts: dict[str, int] = {}

    def flag(kind: str, reservation_id: str) -> None:
        counts[kind] = counts.get(kind, 0) + 1
        samples = findings.setdefault(kind, [])
        if len(samples) < 5 and reservation_id:
            samples.append(reservation_id)

    for row in rows:
        rid = str(row.get("reservation_id") or "")
        state = str(row.get("reservation_state") or "")
        status = str(row.get("status") or "")
        settled_at = row.get("settled_at")
        created = float(row.get("created_at") or 0.0)

        numeric = [
            row.get("reserved_total_tokens"),
            row.get("reported_input_tokens"),
            row.get("reported_output_tokens"),
            row.get("reported_total_tokens"),
            row.get("settled_tokens"),
            row.get("cached_input_tokens"),
            row.get("reasoning_tokens"),
        ]
        if any(value is not None and int(value) < 0 for value in numeric):
            flag("negative_usage", rid)

        if state == _STATE_RESERVED and settled_at is not None:
            flag("impossible_transition", rid)
        if state in {_STATE_SETTLED, _STATE_HELD, _STATE_RELEASED} and settled_at is None:
            flag("missing_terminal_timestamp", rid)
        if state == _STATE_RESERVED and created and now - created > request.stale_seconds:
            flag("stale_active_reservation", rid)
        if state not in {_STATE_RESERVED, _STATE_SETTLED, _STATE_HELD, _STATE_RELEASED}:
            flag("unknown_reservation_state", rid)

        reported_in = row.get("reported_input_tokens")
        reported_out = row.get("reported_output_tokens")
        reported_total = row.get("reported_total_tokens")
        if None not in (reported_in, reported_out, reported_total) and int(
            reported_total
        ) != int(reported_in) + int(reported_out):
            flag("inconsistent_usage_sum", rid)

        if str(row.get("usage_confidence") or "") == "reported" and state != _STATE_SETTLED:
            flag("reported_usage_not_settled", rid)
        if state == _STATE_HELD and status != "ambiguous" and str(
            row.get("usage_source") or ""
        ) not in {"reserved_conservative", "recovered_undispatched"}:
            flag("unexplained_conservative_hold", rid)
        if status == "ambiguous":
            flag("unreconciled_after_recovery", rid)
        if state == _STATE_RESERVED and bool(row.get("dispatch_proven")):
            flag("dispatched_without_settlement", rid)
        if row.get("_ledger_owner") and str(row.get("user_id") or "") != str(row["_ledger_owner"]):
            # A row in user A's file that claims user B.
            flag("owner_identity_mismatch", rid)

    described = {
        "negative_usage": ("error", "A usage column holds a negative number."),
        "impossible_transition": (
            "error",
            "A still-reserved row carries a settlement timestamp.",
        ),
        "missing_terminal_timestamp": (
            "error",
            "A terminal row has no settlement timestamp.",
        ),
        "stale_active_reservation": (
            "warning",
            "An active reservation is older than the expected lifecycle.",
        ),
        "unknown_reservation_state": ("error", "A reservation state is not recognised."),
        "inconsistent_usage_sum": (
            "warning",
            "reported_total_tokens does not equal input + output.",
        ),
        "reported_usage_not_settled": (
            "error",
            "Provider evidence exists but the row is not settled.",
        ),
        "unexplained_conservative_hold": (
            "warning",
            "A conservative hold has no conservative reason.",
        ),
        "unreconciled_after_recovery": (
            "info",
            "A crash-recovered row stays charged until an operator reconciles it.",
        ),
        "dispatched_without_settlement": (
            "warning",
            "A dispatched reservation has not settled; recovery will hold it.",
        ),
        "owner_identity_mismatch": (
            "error",
            "A ledger file holds a row owned by a different account.",
        ),
    }
    results = [
        IntegrityFinding(
            kind=kind,
            severity=described[kind][0],  # type: ignore[arg-type]
            count=counts[kind],
            description=described[kind][1],
            sample=tuple(findings.get(kind, ())),
        ).public()
        for kind in sorted(counts)
    ]

    # Explicitly reported as checked-and-clean, so absence is not ambiguous.
    clean = {
        "duplicate_reservation_id": "ai_reservations.reservation_id is a PRIMARY KEY",
        "duplicate_call_id": "llm_calls.call_id is a PRIMARY KEY with INSERT OR IGNORE",
        "duplicate_idempotency_key": "ai_reservations has a unique idempotency index",
        "duplicate_settlement": "settle() updates only WHERE reservation_state='reserved'",
    }
    return {
        "window": window.public(),
        "scope": {
            "kind": "user" if request.owner_id else "installation",
            "owner_id": request.owner_id,
        },
        "checked_requests": len(rows),
        "checked_ledgers": len(ledgers),
        "truncated": truncated,
        "findings": results,
        "structural_guarantees": clean,
        "read_only": True,
        "note": (
            "Detection only. This endpoint never releases, rewrites or re-settles "
            "a reservation; ambiguous rows stay charged until an authorized "
            "operator reconciliation runs."
        ),
    }


__all__ = [
    "MAX_RANGE_DAYS",
    "MAX_ROWS",
    "PERIODS",
    "IntegrityFinding",
    "LedgerFile",
    "ReportRequest",
    "UsageWindow",
    "history",
    "installation_ledgers",
    "integrity",
    "owner_ledger",
    "resolve_window",
    "summary",
]
