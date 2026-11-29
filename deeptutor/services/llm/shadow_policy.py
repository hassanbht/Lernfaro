"""Shadow evaluation of the configured usage policy at real dispatch boundaries.

C8 shipped a policy contract and an audit calculator that answered *"where are we
in this window?"*. That is not the question a future admission gate asks. A gate
asks, immediately before a request leaves the process:

    given what the ledger already records, this request's own claim, and the
    configured threshold — would this request be admitted?

So this module answers exactly that, and **only** answers it. Every verdict is
recorded, nothing is refused: ``enforced`` is ``False`` on every decision, and no
caller may turn a decision into a rejection until a separate phase says so.

Why the evaluation lives at ``reservations.reserve``
---------------------------------------------------
Every billable family in this product converges on one function: chat and agent
turns through ``admit_dispatch``, embeddings through ``begin_embedding_dispatch``,
and image, video and narration through ``begin_media_dispatch`` — which all call
``reservations.reserve``. Evaluating there means one policy snapshot, one
reservation envelope and one set of numbers, instead of six counters that can
disagree with each other and with the ledger.

Reserve runs *before* the row is inserted, so the aggregation the decision reads
cannot already contain the request it is deciding. The decision is recorded after
the reservation id exists, keyed by it, which is what makes a redelivered job
produce one decision rather than two.

Window assignment
-----------------
Capacity is assigned to the window its **reservation** was created in
(``ai_reservations.created_at`` / ``ai_media_invocations.created_at``), which is
the moment the dispatch was handed to a provider. That is the same convention
``usage_reporting`` uses, and it is the only one of the three candidate windows
(reservation, dispatch, settlement) that exists on every row — including a row
that never settles. A request that reserves at 23:59:50Z and settles at 00:00:20Z
therefore belongs to the *earlier* day, permanently, and a late settlement cannot
move consumption between reports.

Confirmed, estimated, reserved, held
------------------------------------
The categories are the ledger's own, never invented here:

``confirmed``  provider-reported usage (``usage_confidence = 'reported'``);
``estimated``  settled at the application's own bound because nothing was reported;
``reserved``   an in-flight claim that has not settled yet;
``held``       a dispatched request whose outcome is unknown, charged in full.

``unsplit`` is separate on purpose. A settled-but-unreported language-model row
records one total and no input/output split, so attributing that number to either
token dimension would be a guess, and attributing it to both would double count.
It is carried as an unattributable quantity and it forces ``indeterminate``
instead of quietly producing a comfortable PASS.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from .usage_policy import (
    DIMENSIONS,
    EVIDENCE_DERIVED,
    SCOPE_INSTALLATION,
    SCOPE_USER,
    UsagePolicy,
    _iso,
    _open_read_only,
    load_policy,
    window_bounds,
)

logger = logging.getLogger(__name__)

#: A shadow verdict. None of these is an enforcement decision.
VERDICT_WOULD_ADMIT = "would_admit"
VERDICT_WOULD_DENY = "would_deny"
VERDICT_INDETERMINATE = "indeterminate"
#: The dimension exists but its number is a conversion, so a limit on it would
#: stack two estimates. Audited, never enforced.
VERDICT_NOT_ENFORCEABLE = "not_enforceable"

ALL_VERDICTS = (
    VERDICT_WOULD_ADMIT,
    VERDICT_WOULD_DENY,
    VERDICT_INDETERMINATE,
    VERDICT_NOT_ENFORCEABLE,
)

#: Why a verdict came out the way it did. Stable strings, safe to group by.
REASON_WITHIN_THRESHOLD = "within_threshold"
REASON_PROJECTED_OVER = "projected_over_threshold"
REASON_CONFIRMED_OVER = "confirmed_over_threshold"
REASON_UNBOUNDED_REQUEST = "unbounded_request"
REASON_NO_REQUESTED_BOUND = "no_requested_bound"
REASON_UNATTRIBUTABLE_USAGE = "usage_attribution_unknown"
REASON_UNKNOWN_UNITS = "unknown_units_in_window"
REASON_DERIVED = "derived_dimension"

#: `ai_media_invocations.capability` labels. Imported lazily by value so this
#: module does not require the media service to import.
_MEDIA_CAPABILITIES = ("imagegen", "videogen", "narration")

#: A capability whose usage is text tokens and therefore belongs to ``llm_*``.
_EMBEDDING = "embedding"

#: How long a decision is kept. Shadow decisions are diagnostics, not billing
#: records, so they expire; the ledger rows they explain do not.
RETENTION_SECONDS = 30 * 24 * 3600.0

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS ai_shadow_decisions (
        decision_id TEXT PRIMARY KEY,
        reservation_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        installation_scope TEXT NOT NULL,
        user_id TEXT NOT NULL,
        capability TEXT NOT NULL,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        dimension TEXT NOT NULL,
        unit TEXT NOT NULL,
        policy_version INTEGER NOT NULL,
        window_kind TEXT NOT NULL,
        window_start REAL NOT NULL,
        window_end REAL NOT NULL,
        scope TEXT NOT NULL,
        threshold REAL,
        proposed REAL,
        confirmed REAL NOT NULL,
        estimated REAL NOT NULL,
        reserved REAL NOT NULL,
        held REAL NOT NULL,
        unsplit REAL NOT NULL,
        -- Nullable on purpose: a dimension with no defensible bound has no
        -- projection, and storing 0 there would turn "unknown" into "nothing".
        projected REAL,
        verdict TEXT NOT NULL,
        reason_code TEXT NOT NULL,
        enforcement_eligible INTEGER NOT NULL,
        enforced INTEGER NOT NULL DEFAULT 0,
        -- Whether the numbers behind this verdict came from files a single
        -- transaction could have protected. An installation-scoped limit reads
        -- every owner's separate ledger, so it is 0 there.
        atomic_across_owners INTEGER NOT NULL DEFAULT 1,
        detail_json TEXT NOT NULL
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_shadow_decision "
    "ON ai_shadow_decisions(reservation_id, dimension)",
    "CREATE INDEX IF NOT EXISTS idx_ai_shadow_created ON ai_shadow_decisions(created_at)",
)


def _now() -> float:
    return datetime.now(timezone.utc).timestamp()


# --------------------------------------------------------------------------- #
# capability → dimension


def dimensions_for(capability: str) -> tuple[str, ...]:
    """The dimensions a dispatch of *capability* consumes.

    This is the only place the mapping is stated. A capability that is absent
    from it has no verified native unit, and the evaluator reports that instead
    of guessing one.
    """

    name = str(capability or "").strip()
    if name == _EMBEDDING:
        return ("embedding_input_tokens",)
    if name == "imagegen":
        return ("images_requested",)
    if name == "videogen":
        return ("video_jobs_submitted",)
    if name == "narration":
        return (
            "tts_input_characters",
            "tts_audio_seconds",
            "tts_audio_tokens",
            "tts_input_tokens",
        )
    # Everything else is a language-model capability, **including one with no
    # label**: a chat dispatch whose collector source is empty still spends
    # input and output tokens, and calling that "unsupported" would hide real
    # consumption behind an ineligible verdict.
    return ("llm_input_tokens", "llm_output_tokens")


# --------------------------------------------------------------------------- #
# window aggregation


@dataclass
class _Bucket:
    """What the ledgers say about one dimension in one window."""

    confirmed: float = 0.0
    estimated: float = 0.0
    reserved: float = 0.0
    held: float = 0.0
    #: Recorded usage that cannot be attributed to this dimension's unit.
    unsplit: float = 0.0
    #: Rows that may have consumed units nobody recorded (a timed-out speech
    #: request, a media call with no count). Not zero — unresolved.
    unknown_units: int = 0
    #: Which reservations produced the numbers above. Bounded on purpose: an
    #: administrator needs to trace a verdict back to real rows, not to page
    #: through every reservation a month holds.
    contributors: list[str] = field(default_factory=list)
    contributor_count: int = 0

    #: How many identifiers a decision carries back to its source rows.
    SAMPLE = 5

    def note(self, reservation_id: str) -> None:
        """Record that one reservation contributed to this window."""

        found = str(reservation_id or "")
        if not found:
            return
        if found in self.contributors:
            return
        self.contributor_count += 1
        if len(self.contributors) < self.SAMPLE:
            self.contributors.append(found)

    @property
    def accounted(self) -> float:
        return round(self.confirmed + self.estimated + self.reserved + self.held, 6)


_TOKEN_COLUMNS = (
    "reservation_id, capability, reservation_state, status, settled_tokens,"
    " reported_input_tokens, reported_output_tokens, usage_confidence, estimated,"
    " reserved_input_tokens, reserved_output_tokens, reserved_total_tokens"
)


def _token_rows(conn, start: float, end: float) -> list[tuple]:
    return conn.execute(
        f"SELECT {_TOKEN_COLUMNS} FROM ai_reservations"
        " WHERE created_at >= ? AND created_at < ?",
        (start, end),
    ).fetchall()


def _media_rows(conn, start: float, end: float) -> list[tuple]:
    present = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='ai_media_invocations'"
    ).fetchone()
    if not present:
        return []
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(ai_media_invocations)").fetchall()
    }
    units_column = "units_json" if "units_json" in columns else "'{}'"
    return conn.execute(
        "SELECT reservation_id, capability, status, unit_name, units_requested,"
        f" units_observed, units_unknown, {units_column}"
        " FROM ai_media_invocations WHERE created_at >= ? AND created_at < ?",
        (start, end),
    ).fetchall()


def _media_units(row: tuple) -> dict[str, float]:
    unit_name, requested, observed, _unknown, units_json = (
        row[3],
        row[4],
        row[5],
        row[6],
        row[7],
    )
    units: dict[str, float] = {}
    try:
        decoded = json.loads(units_json or "{}")
    except (TypeError, ValueError):
        decoded = {}
    if isinstance(decoded, dict):
        for key, value in decoded.items():
            try:
                units[str(key)] = float(value)
            except (TypeError, ValueError):
                continue
    if not units and unit_name:
        units[str(unit_name)] = float(observed if observed is not None else requested or 0.0)
    return units


def _add_token_row(bucket: _Bucket, row: tuple, dimension: str) -> None:
    """Fold one reservation row into the bucket for *dimension*."""

    (
        _reservation_id,
        capability,
        state,
        _status,
        settled,
        reported_in,
        reported_out,
        confidence,
        _estimated,
        reserved_in,
        reserved_out,
        reserved_total,
    ) = row
    name = str(capability or "")
    is_embedding = name == _EMBEDDING
    if dimension == "embedding_input_tokens" and not is_embedding:
        return
    if dimension.startswith("llm_") and is_embedding:
        return

    split = dimension == "llm_output_tokens"
    if state == "released":
        return
    if state == "reserved":
        if is_embedding:
            # Embeddings have no output side, so the whole claim is input.
            bucket.reserved += float(reserved_in or 0) + float(reserved_out or 0)
            if not (reserved_in or reserved_out):
                bucket.reserved += float(reserved_total or 0)
        elif split:
            bucket.reserved += float(reserved_out or 0)
        else:
            bucket.reserved += float(reserved_in or 0)
        return
    if state == "settled" and str(confidence or "") == "reported":
        if is_embedding:
            bucket.confirmed += float(reported_in if reported_in is not None else settled or 0)
        elif split:
            bucket.confirmed += float(reported_out or 0)
        else:
            bucket.confirmed += float(reported_in or 0)
        return
    # Everything else is recorded but not provider-confirmed: a settled row with
    # no usage document, or a held row charged at its own bound. An embedding
    # row has only an input side, so it can be attributed; a language-model row
    # cannot, and the number is carried as unsplit rather than divided by guess.
    amount = float(settled or reserved_total or 0)
    if is_embedding:
        if state == "held_conservative":
            bucket.held += amount
        else:
            bucket.estimated += amount
    else:
        bucket.unsplit += amount


def _bucket_media(rows: Iterable[tuple], spec: Any) -> _Bucket:
    bucket = _Bucket()
    for row in rows:
        if str(row[1] or "") != spec.capability:
            continue
        amount = _media_units(row).get(spec.unit_key)
        if amount is None:
            amount = 0.0
        status = str(row[2] or "")
        unknown = bool(row[6])
        if amount > 0:
            if status == "reserved":
                bucket.reserved += amount
            elif status == "completed":
                # Units observed are evidence media was produced; the charge is
                # still unconfirmed, so this is estimated, never confirmed.
                bucket.estimated += amount
            else:
                bucket.held += amount
        elif unknown or status == "reserved":
            # A row that may have consumed units without recording any.
            bucket.unknown_units += 1
    return bucket


def aggregate(
    *,
    ledgers: Iterable[Any],
    dimensions: Iterable[str],
    window: str,
    now: float,
    exclude: Iterable[str] = (),
) -> tuple[dict[str, _Bucket], tuple[float, float]]:
    """Per-dimension buckets for one fixed UTC window, read-only."""

    wanted = [name for name in dimensions if name in DIMENSIONS]
    start, end = window_bounds(window, now)
    excluded = {str(item) for item in exclude if item}
    buckets = {name: _Bucket() for name in wanted}
    if not wanted:
        return buckets, (start, end)

    token_names = [name for name in wanted if DIMENSIONS[name].source == "tokens"]
    media_specs = [DIMENSIONS[name] for name in wanted if DIMENSIONS[name].source == "media"]

    for ledger in ledgers:
        path = getattr(ledger, "path", ledger)
        conn = _open_read_only(path)
        if conn is None:
            continue
        try:
            if token_names or media_specs:
                try:
                    rows = _token_rows(conn, start, end)
                except sqlite3.Error:
                    rows = []
                for row in rows:
                    if str(row[1] or "") in _MEDIA_CAPABILITIES:
                        continue
                    if str(row[0] or "") in excluded:
                        continue
                    for name in token_names:
                        _add_token_row(buckets[name], row, name)
                        buckets[name].note(str(row[0] or ""))
            if media_specs:
                try:
                    media = _media_rows(conn, start, end)
                except sqlite3.Error:
                    media = []
                for spec in media_specs:
                    subset = [row for row in media if str(row[0] or "") not in excluded]
                    merged = _bucket_media(subset, spec)
                    target = buckets[spec.name]
                    target.confirmed += merged.confirmed
                    target.estimated += merged.estimated
                    target.reserved += merged.reserved
                    target.held += merged.held
                    target.unknown_units += merged.unknown_units
                    for row in subset:
                        target.note(str(row[0] or ""))
        except sqlite3.Error:
            logger.debug("Unable to read a ledger for shadow evaluation")
        finally:
            conn.close()
    return buckets, (start, end)


# --------------------------------------------------------------------------- #
# decisions


def _proposed(
    dimension: str,
    spec: Any,
    *,
    bound_input: float | None,
    bound_output: float | None,
    units: Mapping[str, float],
) -> tuple[float | None, str]:
    """This request's own claim on *dimension*, or ``None`` when unbounded."""

    if spec.source == "tokens":
        if dimension == "llm_output_tokens":
            if bound_output is None:
                return None, REASON_UNBOUNDED_REQUEST
            return float(bound_output), ""
        return float(bound_input or 0.0), ""
    value = units.get(spec.unit_key)
    if value is None:
        # Before the provider runs there is no defensible number for this unit
        # (audio seconds, audio tokens). Unbounded is not zero.
        return None, REASON_NO_REQUESTED_BOUND
    return float(value), ""


def decide(
    *,
    capability: str,
    now: float,
    owner_ledgers: Iterable[Any],
    installation_ledgers: Any = None,
    policy: UsagePolicy | None = None,
    provider: str = "",
    model: str = "",
    bound_input: float | None = None,
    bound_output: float | None = None,
    units: Mapping[str, float] | None = None,
    owner_id: str = "",
    scope: str = SCOPE_USER,
    exclude: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """How a future gate would treat this dispatch. Never refuses anything.

    ``installation_ledgers`` is a zero-argument callable, not a list: it walks
    every owner's ledger, and that must not happen for an installation that only
    configures per-user thresholds. ``owner_ledgers`` is the ledger this dispatch
    is accounted in, and is always read.
    """

    chosen = policy if policy is not None else load_policy()
    if not chosen.configured:
        return []

    native = dict(units or {})
    applicable = dimensions_for(capability)
    decided_at = float(now)
    decisions: list[dict[str, Any]] = []

    if not applicable:
        # Unreachable through ``dimensions_for`` today (every non-media
        # capability is token-metered, including one with no label). Evaluate
        # nothing rather than inventing a verdict about an unknown unit.
        return []

    owner_scope = list(owner_ledgers)
    for name in applicable:
        limit = chosen.for_dimension(name)
        if limit is None:
            continue
        spec = DIMENSIONS[name]
        # An installation-wide threshold must read every owner's ledger. That
        # aggregation spans independent SQLite files, so it is a read snapshot,
        # never an atomic admission guarantee -- the decision says so below.
        if limit.scope == SCOPE_INSTALLATION and installation_ledgers is not None:
            ledgers = list(installation_ledgers())
        else:
            ledgers = owner_scope
        bucket, (start, end) = aggregate(
            ledgers=ledgers,
            dimensions=[name],
            window=limit.window,
            now=decided_at,
            exclude=exclude,
        )
        found = bucket[name]
        proposed, reason = _proposed(
            name,
            spec,
            bound_input=bound_input,
            bound_output=bound_output,
            units=native,
        )
        verdict, reason_code = _verdict(
            spec=spec,
            limit=limit.limit,
            bucket=found,
            proposed=proposed,
            reason=reason,
        )
        decisions.append(
            _decision(
                chosen,
                dimension=name,
                unit=spec.unit,
                spec=spec,
                capability=capability,
                provider=provider,
                model=model,
                verdict=verdict,
                reason=reason_code,
                proposed=proposed,
                bucket=found,
                window=limit.window,
                bounds=(start, end),
                # The decision states how wide the numbers behind it reach: an
                # installation threshold is compared against every owner's
                # ledger, a user threshold against this owner's alone.
                scope=(
                    SCOPE_INSTALLATION
                    if limit.scope == SCOPE_INSTALLATION
                    else scope
                ),
                enforced=False,
                atomic_across_owners=limit.scope != SCOPE_INSTALLATION,
            )
        )
    return with_thresholds(decisions, chosen)


def _verdict(
    *,
    spec: Any,
    limit: float,
    bucket: _Bucket,
    proposed: float | None,
    reason: str,
) -> tuple[str, str]:
    """The shadow verdict for one dimension.

    Order matters, and it is deliberate: an unenforceable dimension is reported
    as such before any number is compared, and an unresolved quantity is reported
    as indeterminate before a threshold that it might cross.
    """

    if spec.evidence == EVIDENCE_DERIVED:
        return VERDICT_NOT_ENFORCEABLE, REASON_DERIVED
    if proposed is None:
        return VERDICT_INDETERMINATE, reason or REASON_NO_REQUESTED_BOUND
    if bucket.unsplit > 0:
        return VERDICT_INDETERMINATE, REASON_UNATTRIBUTABLE_USAGE
    if bucket.unknown_units > 0:
        return VERDICT_INDETERMINATE, REASON_UNKNOWN_UNITS
    if bucket.confirmed > limit:
        return VERDICT_WOULD_DENY, REASON_CONFIRMED_OVER
    projected = round(bucket.accounted + float(proposed), 6)
    if projected > limit:
        return VERDICT_WOULD_DENY, REASON_PROJECTED_OVER
    return VERDICT_WOULD_ADMIT, REASON_WITHIN_THRESHOLD


def _decision(
    policy: UsagePolicy,
    *,
    dimension: str,
    unit: str,
    spec: Any,
    capability: str,
    provider: str,
    model: str,
    verdict: str,
    reason: str,
    proposed: float | None,
    bucket: _Bucket,
    window: str,
    bounds: tuple[float, float],
    scope: str,
    enforced: bool,
    atomic_across_owners: bool = True,
) -> dict[str, Any]:
    start, end = bounds
    projected = None if proposed is None else round(bucket.accounted + float(proposed), 6)
    return {
        "dimension": dimension,
        "unit": unit,
        "capability": capability,
        "provider": provider,
        "model": model,
        "policy_version": policy.version,
        "mode": policy.mode,
        "evaluated_at": _iso(_now()),
        "window": window,
        "window_kind": "fixed_utc",
        "window_start": _iso(start),
        "window_end": _iso(end),
        "window_start_epoch": start,
        "window_end_epoch": end,
        "scope": scope,
        # Filled from the policy by ``with_thresholds``: a capability-level
        # verdict has no dimension to look a number up from.
        "threshold": None,
        "proposed": proposed,
        "confirmed": round(bucket.confirmed, 6),
        "estimated": round(bucket.estimated, 6),
        "reserved": round(bucket.reserved, 6),
        "held_conservative": round(bucket.held, 6),
        "unsplit": round(bucket.unsplit, 6),
        "unknown_unit_invocations": bucket.unknown_units,
        # The rows this verdict was computed from, so an administrator can follow
        # it back instead of trusting a number with no provenance.
        "contributing": {
            "count": int(bucket.contributor_count),
            "sample": list(bucket.contributors),
        },
        "projected": projected,
        "verdict": verdict,
        "reason_code": reason,
        "enforcement_eligible": bool(
            spec is not None and spec.evidence != EVIDENCE_DERIVED
        ),
        # Kept on the decision so nobody can read an installation-wide verdict as
        # an atomic admission guarantee: each owner has an independent SQLite
        # ledger, so the aggregate is a read snapshot across files.
        "atomic_across_owners": bool(atomic_across_owners),
        "enforced": bool(enforced),
    }


def with_thresholds(
    decisions: Iterable[dict[str, Any]], policy: UsagePolicy
) -> list[dict[str, Any]]:
    """Fill each decision's ``threshold`` from the policy it was decided under.

    ``_decision`` deliberately does not guess a threshold, so the configured
    number is attached here, from the same policy snapshot that produced the
    verdict.
    """

    filled: list[dict[str, Any]] = []
    for item in decisions:
        row = dict(item)
        limit = policy.for_dimension(str(row.get("dimension") or ""))
        row["threshold"] = float(limit.limit) if limit else None
        filled.append(row)
    return filled


# --------------------------------------------------------------------------- #
# persistence


def _connect(path: Any):
    from pathlib import Path

    from deeptutor.utils.secret_files import ensure_private_directory, ensure_private_file

    target = Path(path)
    ensure_private_directory(target.parent)
    conn = sqlite3.connect(target, timeout=15, isolation_level=None)
    ensure_private_file(target)
    conn.execute("PRAGMA busy_timeout=15000")
    for statement in _SCHEMA:
        conn.execute(statement)
    _ensure_columns(conn)
    return conn


def _ensure_columns(conn) -> None:
    """Add columns that a ledger created by C9 does not have yet.

    A database already holding C9 decisions must keep them: the phase after a
    schema addition cannot require an operator to delete the diagnostics that
    justify the next one.
    """

    try:
        present = {
            str(row[1]) for row in conn.execute("PRAGMA table_info(ai_shadow_decisions)")
        }
        if "atomic_across_owners" not in present:
            conn.execute(
                "ALTER TABLE ai_shadow_decisions"
                " ADD COLUMN atomic_across_owners INTEGER NOT NULL DEFAULT 1"
            )
    except sqlite3.Error:
        logger.debug("Unable to add the C10 shadow decision column", exc_info=True)


def record(
    *,
    path: Any,
    reservation_id: str,
    decisions: Iterable[dict[str, Any]],
    installation_scope: str = "",
    user_id: str = "",
    capability: str = "",
    provider: str = "",
    model: str = "",
    now: float | None = None,
) -> int:
    """Persist one decision per dimension, idempotently. Never raises.

    Idempotency is the unique index on ``(reservation_id, dimension)``: a
    redelivered job resolves to the same reservation and the same rows, and a
    second insert is ignored rather than doubling the would-deny count an
    administrator reads.
    """

    if not reservation_id:
        return 0
    moment = float(now if now is not None else _now())
    written = 0
    try:
        with closing(_connect(path)) as conn:
            for item in decisions:
                cursor = conn.execute(
                    "INSERT INTO ai_shadow_decisions (decision_id, reservation_id,"
                    " created_at, installation_scope, user_id, capability, provider,"
                    " model, dimension, unit, policy_version, window_kind,"
                    " window_start, window_end, scope, threshold, proposed,"
                    " confirmed, estimated, reserved, held, unsplit, projected,"
                    " verdict, reason_code, enforcement_eligible, enforced,"
                    " atomic_across_owners, detail_json)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(reservation_id, dimension) DO NOTHING",
                    (
                        f"shadow_{uuid.uuid4().hex}",
                        reservation_id,
                        moment,
                        installation_scope,
                        user_id,
                        capability or str(item.get("capability") or ""),
                        provider or str(item.get("provider") or ""),
                        model or str(item.get("model") or ""),
                        str(item.get("dimension") or ""),
                        str(item.get("unit") or ""),
                        int(item.get("policy_version") or 1),
                        str(item.get("window") or "daily"),
                        float(item.get("window_start_epoch") or 0.0),
                        float(item.get("window_end_epoch") or 0.0),
                        str(item.get("scope") or SCOPE_USER),
                        item.get("threshold"),
                        item.get("proposed"),
                        float(item.get("confirmed") or 0.0),
                        float(item.get("estimated") or 0.0),
                        float(item.get("reserved") or 0.0),
                        float(item.get("held_conservative") or 0.0),
                        float(item.get("unsplit") or 0.0),
                        # NULL when the dimension has no defensible bound. Writing
                        # 0 here would turn "unknown" into "nothing".
                        item.get("projected"),
                        str(item.get("verdict") or ""),
                        str(item.get("reason_code") or ""),
                        1 if item.get("enforcement_eligible") else 0,
                        0,
                        1 if item.get("atomic_across_owners", True) else 0,
                        json.dumps(
                            {
                                "mode": item.get("mode"),
                                "evaluated_at": item.get("evaluated_at"),
                                "unknown_unit_invocations": item.get(
                                    "unknown_unit_invocations", 0
                                ),
                                "contributing": item.get("contributing")
                                or {"count": 0, "sample": []},
                            }
                        ),
                    ),
                )
                written += cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
            conn.execute(
                "DELETE FROM ai_shadow_decisions WHERE created_at < ?",
                (moment - RETENTION_SECONDS,),
            )
    except Exception:
        # Diagnostics must never be the reason a dispatch fails.
        logger.debug("Unable to record a shadow policy decision", exc_info=True)
        return 0
    return written


# --------------------------------------------------------------------------- #
# reading decisions back


@dataclass
class _Tally:
    total: int = 0
    by_verdict: dict[str, int] = field(default_factory=dict)
    by_dimension: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Verdicts computed across independent per-owner files, so no single
    #: transaction could have made the admission decision they describe.
    non_atomic: int = 0


def summary(
    *,
    ledgers: Iterable[Any],
    since: float,
    limit: int = 20,
) -> dict[str, Any]:
    """Counts and a bounded recent sample of shadow decisions. Read-only."""

    tally = _Tally()
    recent: list[dict[str, Any]] = []
    for ledger in ledgers:
        path = getattr(ledger, "path", ledger)
        conn = _open_read_only(path)
        if conn is None:
            continue
        try:
            present = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
                " AND name='ai_shadow_decisions'"
            ).fetchone()
            if not present:
                continue
            # A ledger written by C9 has no atomicity column yet. Reading a
            # literal default keeps its decisions visible instead of failing the
            # whole query and reporting zero.
            columns = {
                str(row[1])
                for row in conn.execute("PRAGMA table_info(ai_shadow_decisions)").fetchall()
            }
            atomic = (
                "atomic_across_owners"
                if "atomic_across_owners" in columns
                else "1 AS atomic_across_owners"
            )
            rows = conn.execute(
                "SELECT created_at, dimension, unit, capability, provider, model,"
                " verdict, reason_code, threshold, projected, confirmed, estimated,"
                " reserved, held, unsplit, enforcement_eligible, policy_version,"
                f" window_start, window_end, {atomic}, detail_json"
                " FROM ai_shadow_decisions WHERE created_at >= ?"
                " ORDER BY created_at DESC LIMIT ?",
                (since, max(1, int(limit))),
            ).fetchall()
            counts = conn.execute(
                "SELECT verdict, COUNT(*) FROM ai_shadow_decisions"
                " WHERE created_at >= ? GROUP BY verdict",
                (since,),
            ).fetchall()
            per_dimension = conn.execute(
                "SELECT dimension, verdict, COUNT(*) FROM ai_shadow_decisions"
                " WHERE created_at >= ? GROUP BY dimension, verdict",
                (since,),
            ).fetchall()
        except sqlite3.Error:
            logger.debug("Unable to read shadow decisions")
            continue
        finally:
            conn.close()
        for verdict, count in counts:
            tally.total += int(count)
            tally.by_verdict[str(verdict)] = tally.by_verdict.get(str(verdict), 0) + int(count)
        for dimension, verdict, count in per_dimension:
            entry = tally.by_dimension.setdefault(
                str(dimension), {"total": 0, "verdicts": {}}
            )
            entry["total"] += int(count)
            entry["verdicts"][str(verdict)] = entry["verdicts"].get(str(verdict), 0) + int(
                count
            )
        for row in rows:
            try:
                detail = json.loads(row[20] or "{}")
            except (TypeError, ValueError):
                detail = {}
            non_atomic = not bool(row[19]) if row[19] is not None else False
            if non_atomic:
                tally.non_atomic += 1
            recent.append(
                {
                    "created_at": _iso(float(row[0])),
                    "dimension": row[1],
                    "unit": row[2],
                    "capability": row[3],
                    "provider": row[4],
                    "model": row[5],
                    "verdict": row[6],
                    "reason_code": row[7],
                    "threshold": row[8],
                    "projected": row[9],
                    "confirmed": row[10],
                    "estimated": row[11],
                    "reserved": row[12],
                    "held_conservative": row[13],
                    "unsplit": row[14],
                    "enforcement_eligible": bool(row[15]),
                    "policy_version": row[16],
                    "window_start": _iso(float(row[17] or 0.0)),
                    "window_end": _iso(float(row[18] or 0.0)),
                    # What the verdict rests on: which rows fed it and whether
                    # one transaction could have covered them.
                    "atomic_across_owners": bool(row[19]) if row[19] is not None else True,
                    "contributing": detail.get("contributing")
                    or {"count": 0, "sample": []},
                }
            )
    recent.sort(key=lambda item: item["created_at"], reverse=True)
    return {
        "evaluations": tally.total,
        "verdicts": dict(sorted(tally.by_verdict.items())),
        "would_deny": tally.by_verdict.get(VERDICT_WOULD_DENY, 0),
        "indeterminate": tally.by_verdict.get(VERDICT_INDETERMINATE, 0),
        "not_enforceable": tally.by_verdict.get(VERDICT_NOT_ENFORCEABLE, 0),
        "would_admit": tally.by_verdict.get(VERDICT_WOULD_ADMIT, 0),
        "by_dimension": dict(sorted(tally.by_dimension.items())),
        "recent": recent[: max(1, int(limit))],
        # §9: an administrator must be able to see that an installation-wide
        # verdict is a report across files, not an atomic admission mechanism.
        "non_atomic_evaluations": tally.non_atomic,
        "atomic_across_owners": tally.non_atomic == 0,
        "enforced": False,
        "statement": (
            "Shadow only. Each verdict shows what an admission gate would have "
            "decided at that dispatch; no request was refused, and a threshold is "
            "not a guaranteed spending ceiling."
        ),
    }


__all__ = [
    "ALL_VERDICTS",
    "REASON_CONFIRMED_OVER",
    "REASON_DERIVED",
    "REASON_NO_REQUESTED_BOUND",
    "REASON_PROJECTED_OVER",
    "REASON_UNATTRIBUTABLE_USAGE",
    "REASON_UNBOUNDED_REQUEST",
    "REASON_UNKNOWN_UNITS",
    "REASON_WITHIN_THRESHOLD",
    "RETENTION_SECONDS",
    "VERDICT_INDETERMINATE",
    "VERDICT_NOT_ENFORCEABLE",
    "VERDICT_WOULD_ADMIT",
    "VERDICT_WOULD_DENY",
    "aggregate",
    "decide",
    "dimensions_for",
    "record",
    "summary",
    "with_thresholds",
]
