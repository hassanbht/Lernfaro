"""Modality-aware usage policy: a versioned contract and an audit evaluator.

A token limit does not bound image, video or speech spending. An image request
reserves zero tokens, a video job reserves zero tokens, and a narration request
reserves zero tokens — yet each one can cost real money. This module exists so
that the *unit* a policy talks about is stated explicitly, and so an operator can
see how their configured thresholds would behave **before** anything is refused.

It is deliberately two things, kept apart:

``UsagePolicy``
    The stored contract: a version, a mode, and one entry per dimension. Strict
    validation, because a policy file that silently misreads a unit is worse than
    no policy at all.

``evaluate``
    A read-only calculation over the canonical ledgers for a window. It never
    writes, never refuses a dispatch, and never claims to be a spending ceiling.

**This phase is audit-only.** ``mode`` must be ``audit_only``; enforcement is a
separate decision that requires its own approval, and the evaluator reports
``enforcement_eligible`` per dimension so that decision has something factual to
rest on.

Windows are *fixed UTC* periods, not rolling ones:

* ``hourly`` — ``[floor(now / 3600) * 3600, +3600)``: the current UTC clock hour.
* ``daily`` — the current UTC calendar day, ``[00:00Z, 24:00Z)``.

Both are computed from a single ``now`` value, so a given timestamp always
produces the same boundaries — including in a test that pins the clock. A
calendar-day policy is never quietly evaluated as a rolling 24 hours.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

logger = logging.getLogger(__name__)

#: The contract version written to and read from disk.
POLICY_VERSION = 1

#: Modes this phase accepts. ``enforced`` is intentionally absent: switching the
#: installation to enforcement is not part of C8 and a file that asks for it must
#: be rejected loudly rather than half-honoured.
MODE_AUDIT_ONLY = "audit_only"
ALLOWED_MODES = (MODE_AUDIT_ONLY,)

WINDOW_HOURLY = "hourly"
WINDOW_DAILY = "daily"
ALLOWED_WINDOWS = (WINDOW_HOURLY, WINDOW_DAILY)

SCOPE_USER = "user"
SCOPE_INSTALLATION = "installation"
ALLOWED_SCOPES = (SCOPE_USER, SCOPE_INSTALLATION)

#: How solid the number behind a dimension is.
EVIDENCE_MEASURED = "measured"
EVIDENCE_DERIVED = "derived"
EVIDENCE_UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class DimensionSpec:
    """One dimension the product can actually count.

    ``evidence`` decides enforcement eligibility: a *measured* dimension counts
    something we observed directly (characters we sent, images we received, jobs
    we submitted, tokens the provider reported). A *derived* dimension is a
    conversion through a published rate, and converting it back into a limit
    would compound two estimates, so it can be audited but not enforced.
    """

    name: str
    unit: str
    evidence: str
    source: str  # "tokens" | "media"
    capability: str = ""
    unit_key: str = ""
    note: str = ""


#: The verified dimensions. Anything absent here cannot be configured: the
#: product has no evidence for it, and a policy that names it would be fiction.
DIMENSIONS: dict[str, DimensionSpec] = {
    spec.name: spec
    for spec in (
        DimensionSpec(
            name="llm_input_tokens",
            unit="tokens",
            evidence=EVIDENCE_MEASURED,
            source="tokens",
            capability="__llm__",
            note="provider-reported input tokens for non-embedding capabilities",
        ),
        DimensionSpec(
            name="llm_output_tokens",
            unit="tokens",
            evidence=EVIDENCE_MEASURED,
            source="tokens",
            capability="__llm__",
        ),
        DimensionSpec(
            name="embedding_input_tokens",
            unit="tokens",
            evidence=EVIDENCE_MEASURED,
            source="tokens",
            capability="embedding",
        ),
        DimensionSpec(
            name="images_requested",
            unit="images",
            evidence=EVIDENCE_MEASURED,
            source="media",
            capability="imagegen",
            unit_key="images",
        ),
        DimensionSpec(
            name="video_jobs_submitted",
            unit="video_jobs",
            evidence=EVIDENCE_MEASURED,
            source="media",
            capability="videogen",
            unit_key="video_jobs",
        ),
        DimensionSpec(
            name="tts_input_characters",
            unit="characters",
            evidence=EVIDENCE_MEASURED,
            source="media",
            capability="narration",
            unit_key="tts_characters",
        ),
        DimensionSpec(
            name="tts_audio_seconds",
            unit="seconds",
            evidence=EVIDENCE_MEASURED,
            source="media",
            capability="narration",
            unit_key="tts_audio_seconds",
            note="measured from the audio bytes received, not a billing statement",
        ),
        DimensionSpec(
            name="tts_audio_tokens",
            unit="tokens",
            evidence=EVIDENCE_DERIVED,
            source="media",
            capability="narration",
            unit_key="tts_audio_tokens",
            note="derived from measured seconds at the provider's published rate",
        ),
        DimensionSpec(
            name="tts_input_tokens",
            unit="tokens",
            evidence=EVIDENCE_DERIVED,
            source="media",
            capability="narration",
            unit_key="tts_input_tokens",
            note="no provider reports text input tokens for speech",
        ),
    )
}

#: Capabilities whose token usage belongs to ``llm_*`` rather than embeddings.
_EMBEDDING_CAPABILITY = "embedding"


@dataclass(frozen=True)
class DimensionLimit:
    """One configured threshold."""

    dimension: str
    limit: float
    window: str = WINDOW_DAILY
    scope: str = SCOPE_USER

    @property
    def spec(self) -> DimensionSpec:
        return DIMENSIONS[self.dimension]


@dataclass(frozen=True)
class UsagePolicy:
    """The organization's usage policy, as stored."""

    version: int = POLICY_VERSION
    mode: str = MODE_AUDIT_ONLY
    limits: tuple[DimensionLimit, ...] = ()

    @property
    def configured(self) -> bool:
        return bool(self.limits)

    def for_dimension(self, name: str) -> DimensionLimit | None:
        for item in self.limits:
            if item.dimension == name:
                return item
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "mode": self.mode,
            "limits": [
                {
                    "dimension": item.dimension,
                    "limit": item.limit,
                    "window": item.window,
                    "scope": item.scope,
                    "unit": item.spec.unit,
                    "evidence": item.spec.evidence,
                }
                for item in self.limits
            ],
        }

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "UsagePolicy":
        """Validate strictly. A malformed policy is an error, not a default."""

        if not isinstance(value, Mapping):
            raise ValueError("usage policy must be an object")
        version = value.get("version", POLICY_VERSION)
        if version != POLICY_VERSION:
            raise ValueError(f"unsupported usage policy version: {version!r}")
        mode = str(value.get("mode") or MODE_AUDIT_ONLY)
        if mode not in ALLOWED_MODES:
            raise ValueError(
                f"usage policy mode {mode!r} is not supported in this phase; "
                "only audit_only may be configured"
            )
        raw = value.get("limits", [])
        if isinstance(raw, Mapping):
            # Also accept {"dimension": {"limit": n, ...}} for hand editing.
            raw = [{"dimension": key, **dict(item)} for key, item in raw.items()]
        if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes)):
            raise ValueError("usage policy limits must be a list")

        limits: list[DimensionLimit] = []
        seen: set[str] = set()
        for entry in raw:
            if not isinstance(entry, Mapping):
                raise ValueError("each usage policy limit must be an object")
            name = str(entry.get("dimension") or "").strip()
            if name not in DIMENSIONS:
                raise ValueError(
                    f"unknown usage dimension {name!r}; the product has no "
                    "verified way to count it"
                )
            if name in seen:
                raise ValueError(f"duplicate usage dimension {name!r}")
            seen.add(name)
            try:
                limit = float(entry.get("limit"))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"limit for {name!r} must be a number") from exc
            if not math.isfinite(limit) or limit <= 0:
                raise ValueError(f"limit for {name!r} must be a positive finite number")
            window = str(entry.get("window") or WINDOW_DAILY)
            if window not in ALLOWED_WINDOWS:
                raise ValueError(f"window for {name!r} must be one of {ALLOWED_WINDOWS}")
            scope = str(entry.get("scope") or SCOPE_USER)
            if scope not in ALLOWED_SCOPES:
                raise ValueError(f"scope for {name!r} must be one of {ALLOWED_SCOPES}")
            limits.append(
                DimensionLimit(dimension=name, limit=limit, window=window, scope=scope)
            )
        return cls(version=POLICY_VERSION, mode=mode, limits=tuple(limits))


# --------------------------------------------------------------------------- #
# storage


def _policy_path():
    """The installation's policy file, beside the admission policy.

    Deliberately the same directory the admission policy already uses: an
    operator configures one organization, and a second settings store would let
    the two disagree about which installation they describe.
    """

    from deeptutor.multi_user.paths import get_admin_path_service

    return get_admin_path_service().get_settings_dir() / "organization_usage_policy.json"


def load_policy():
    """Read the stored policy. A missing or invalid file means "not configured".

    Returning an empty policy (rather than raising) keeps every existing
    endpoint working on an installation that never configured one; an invalid
    file is logged once with its reason so the mistake is visible.
    """

    path = _policy_path()
    if not path.exists():
        return UsagePolicy()
    try:
        from deeptutor.services.file_io import read_text

        value = json.loads(read_text(path))
    except Exception:
        logger.exception("Unable to read the organization usage policy; ignoring it")
        return UsagePolicy()
    try:
        return UsagePolicy.from_mapping(value if isinstance(value, Mapping) else {})
    except ValueError:
        logger.exception("Invalid organization usage policy; ignoring it")
        return UsagePolicy()


def save_policy(policy: UsagePolicy) -> None:
    from deeptutor.services.file_io import atomic_write_json

    atomic_write_json(_policy_path(), policy.as_dict())


# --------------------------------------------------------------------------- #
# windows


def window_bounds(window: str, now: float) -> tuple[float, float]:
    """Half-open UTC bounds for a fixed (not rolling) window."""

    moment = float(now)
    if window == WINDOW_HOURLY:
        start = math.floor(moment / 3600.0) * 3600.0
        return start, start + 3600.0
    day = datetime.fromtimestamp(moment, tz=timezone.utc)
    start_dt = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    start = start_dt.timestamp()
    return start, start + 86400.0


def _iso(value: float) -> str:
    return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# evaluation


@dataclass
class _Bucket:
    confirmed: float = 0.0
    estimated: float = 0.0
    reserved: float = 0.0
    held: float = 0.0
    requests: int = 0
    unknown_charge: int = 0

    @property
    def upper_bound(self) -> float:
        """Everything that might have been consumed, including claims."""

        return round(self.confirmed + self.estimated + self.reserved + self.held, 6)


@dataclass
class _Observation:
    """What the ledgers say for one dimension in one window."""

    bucket: _Bucket = field(default_factory=_Bucket)
    supported: bool = True


def _token_rows(conn, start: float, end: float) -> list[tuple]:
    return conn.execute(
        "SELECT capability, reservation_state, status, settled_tokens,"
        " reported_input_tokens, reported_output_tokens, usage_confidence, estimated,"
        " reserved_input_tokens, reserved_output_tokens"
        " FROM ai_reservations WHERE created_at >= ? AND created_at < ?",
        (start, end),
    ).fetchall()


def _media_rows(conn, start: float, end: float) -> list[tuple]:
    found = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='ai_media_invocations'"
    ).fetchone()
    if not found:
        return []
    return conn.execute(
        "SELECT capability, status, unit_name, units_requested, units_observed,"
        " units_unknown, units_json FROM ai_media_invocations"
        " WHERE created_at >= ? AND created_at < ?",
        (start, end),
    ).fetchall()


def _add(bucket: _Bucket, *, amount: float, category: str, unknown: bool = False) -> None:
    if category == "confirmed":
        bucket.confirmed += amount
    elif category == "estimated":
        bucket.estimated += amount
    elif category == "held":
        bucket.held += amount
    else:
        bucket.reserved += amount
    if unknown:
        bucket.unknown_charge += 1


def _token_category(state: str, confidence: str) -> str:
    if state == "reserved":
        return "reserved"
    if state in ("held_conservative",):
        return "held"
    if state in ("released",):
        return "released"
    if confidence == "reported":
        return "confirmed"
    return "estimated"


def _media_category(status: str) -> str:
    if status == "reserved":
        return "reserved"
    if status == "completed":
        # Units are evidence; the charge is not confirmed without a provider
        # document, so a completed media row is *estimated*, never "confirmed".
        return "estimated"
    return "held"


def _media_units(row: tuple) -> dict[str, float]:
    _capability, _status, unit_name, requested, observed, _unknown, units_json = row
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
        # A C7 row has only the primary unit column.
        value = observed if observed is not None else requested
        units[str(unit_name)] = float(value or 0.0)
    return units


def evaluate(
    *,
    now: float,
    policy: UsagePolicy | None = None,
    ledgers: Iterable[Any] = (),
    owner_id: str = "",
    scope: str = SCOPE_USER,
) -> dict[str, Any]:
    """Audit configured thresholds against the canonical ledgers.

    ``ledgers`` are ``LedgerFile``-like objects with a ``path``. The
    calculation is read-only, so it can run inside a reporting request without
    settling, releasing or creating anything.
    """

    from contextlib import closing

    import sqlite3

    selected = policy if policy is not None else load_policy()
    moment = float(now)
    report: dict[str, Any] = {
        "version": selected.version,
        "mode": selected.mode,
        "audit_only": selected.mode == MODE_AUDIT_ONLY,
        "configured": selected.configured,
        "evaluated_at": _iso(moment),
        "scope": scope,
        "dimensions": {},
        "statement": (
            "Audit only. These figures compare recorded usage with configured "
            "thresholds; nothing is refused, and a threshold is not a guaranteed "
            "spending ceiling."
        ),
    }
    if not selected.configured:
        return report

    # Two windows can be in play (hourly and daily, for different dimensions), so
    # each is aggregated once and reused.
    bounds_by_window: dict[str, tuple[float, float]] = {}
    buckets: dict[tuple[str, str], _Bucket] = {}
    for item in selected.limits:
        for window in (item.window,):
            if (item.dimension, window) in buckets:
                continue
            start, end = bounds_by_window.setdefault(window, window_bounds(window, moment))
            bucket = _Bucket()
            for ledger in ledgers:
                conn = _open_read_only(ledger.path)
                if conn is None:
                    continue
                try:
                    for row in _token_rows(conn, start, end):
                        capability = str(row[0] or "")
                        state = str(row[1] or "")
                        confidence = str(row[6] or "")
                        if capability in _MEDIA_LIKE:
                            continue
                        category = _token_category(state, confidence)
                        if category == "released":
                            continue
                        settled = float(row[3] or 0)
                        reported_in = float(row[4] or 0)
                        reported_out = float(row[5] or 0)
                        spec = DIMENSIONS[item.dimension]
                        if spec.source != "tokens":
                            break
                        if spec.name == "embedding_input_tokens":
                            if capability != _EMBEDDING_CAPABILITY:
                                continue
                            amount = reported_in or settled
                        elif spec.name == "llm_input_tokens":
                            if capability == _EMBEDDING_CAPABILITY:
                                continue
                            amount = reported_in
                        else:  # llm_output_tokens
                            if capability == _EMBEDDING_CAPABILITY:
                                continue
                            amount = reported_out
                        if category == "reserved":
                            # A pending dispatch holds capacity, not tokens: count
                            # the claim so concurrent requests are visible.
                            reserved_in = float(row[8] or 0)
                            reserved_out = float(row[9] or 0)
                            if spec.name == "llm_output_tokens":
                                amount = reserved_out
                            elif spec.name == "llm_input_tokens":
                                amount = reserved_in
                            else:
                                amount = (reserved_in + reserved_out) or float(row[3] or 0)
                        _add(bucket, amount=amount, category=category)
                    for row in _media_rows(conn, start, end):
                        spec = DIMENSIONS[item.dimension]
                        if spec.source != "media":
                            break
                        if str(row[0] or "") != spec.capability:
                            continue
                        units = _media_units(row)
                        amount = float(units.get(spec.unit_key) or 0.0)
                        if item.dimension == "images_requested" and amount == 0.0:
                            amount = float(row[3] or 0.0)  # units_requested
                        if item.dimension == "video_jobs_submitted" and amount == 0.0:
                            amount = float(row[3] or 0.0)
                        if item.dimension == "tts_input_characters" and amount == 0.0:
                            amount = float(row[3] or 0.0)
                        _add(
                            bucket,
                            amount=amount,
                            category=_media_category(str(row[1] or "")),
                            unknown=bool(row[5]),
                        )
                except sqlite3.Error:
                    logger.debug("Unable to read a ledger for policy evaluation")
                finally:
                    conn.close()
            buckets[(item.dimension, window)] = bucket

    for item in selected.limits:
        bucket = buckets[(item.dimension, item.window)]
        spec = item.spec
        start, end = bounds_by_window[item.window]
        upper = bucket.upper_bound
        remaining_confirmed = max(0.0, round(item.limit - bucket.confirmed, 6))
        remaining_upper = max(0.0, round(item.limit - upper, 6))
        if bucket.confirmed > item.limit:
            status = "exceeded_by_confirmed"
        elif upper > item.limit:
            status = "exceeded_by_upper_bound"
        else:
            status = "within_limit"
        report["dimensions"][item.dimension] = {
            "dimension": item.dimension,
            "unit": spec.unit,
            "evidence": spec.evidence,
            "window": item.window,
            "window_kind": "fixed_utc",
            "window_start": _iso(start),
            "window_end": _iso(end),
            "scope": item.scope,
            "threshold": item.limit,
            "confirmed": round(bucket.confirmed, 6),
            "estimated": round(bucket.estimated, 6),
            "reserved": round(bucket.reserved, 6),
            "held_conservative": round(bucket.held, 6),
            "upper_bound": upper,
            "remaining_from_confirmed": remaining_confirmed,
            "remaining_from_upper_bound": remaining_upper,
            "remaining_is_estimate": bucket.estimated > 0
            or bucket.reserved > 0
            or bucket.held > 0,
            "charge_unknown_invocations": bucket.unknown_charge,
            "status": status,
            # Derived units can be audited but never enforced: converting a
            # measured duration into a limit would stack two estimates.
            "enforcement_eligible": spec.evidence == EVIDENCE_MEASURED,
            "enforced": False,
        }
    return report


#: Capabilities stored in the media table, which must never be read as tokens.
_MEDIA_LIKE = ("imagegen", "videogen", "narration")


def _open_read_only(path):
    import sqlite3

    try:
        from pathlib import Path

        target = Path(path)
        if not target.exists():
            return None
        conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        conn.row_factory = None
        return conn
    except sqlite3.Error:
        return None


__all__ = [
    "ALLOWED_MODES",
    "ALLOWED_SCOPES",
    "ALLOWED_WINDOWS",
    "DIMENSIONS",
    "DimensionLimit",
    "DimensionSpec",
    "EVIDENCE_DERIVED",
    "EVIDENCE_MEASURED",
    "MODE_AUDIT_ONLY",
    "POLICY_VERSION",
    "SCOPE_INSTALLATION",
    "SCOPE_USER",
    "UsagePolicy",
    "evaluate",
    "load_policy",
    "save_policy",
    "window_bounds",
]
