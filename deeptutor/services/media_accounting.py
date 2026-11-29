"""Image and video generation accounting.

Chat and embeddings are measured in tokens. Media generation is not: a provider
charges per image, per second of video, per resolution tier or per job, and the
adapters in this repository receive no authoritative usage document at all — they
read ``data[].b64_json`` / ``data[].url`` and a task status payload.

So this module does two things and refuses to do a third:

* it reuses the canonical ledger (``ai_reservations``) for the *lifecycle* —
  reserve, durable dispatch intent, settle once — because that is what makes a
  billable operation attributable and refusal-safe;
* it stores the **native unit** of the operation (images, seconds, frames) in a
  sibling table keyed by the same reservation id, with explicit provenance.

It refuses to turn images into tokens. A row here never contributes to a token
total, and a token total never absorbs a media count.

Unknown stays unknown: when the provider reports no usage (which is the case for
every adapter in this repository today), the invocation is marked
``units_unknown = 1`` with provenance ``provider_absent``. The number of images
*returned* is evidence that media was produced, not evidence of what was charged.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Mapping

from deeptutor.services.llm import reservations

logger = logging.getLogger(__name__)

#: Capability labels that are media, not text. Reporting uses this to keep media
#: rows out of token totals.
CAPABILITY_IMAGEGEN = "imagegen"
CAPABILITY_VIDEOGEN = "videogen"
CAPABILITY_NARRATION = "narration"
#: Every capability whose usage is *not* text tokens. Rows with these labels are
#: kept out of token totals and reported in their own units.
MEDIA_CAPABILITIES = (CAPABILITY_IMAGEGEN, CAPABILITY_VIDEOGEN, CAPABILITY_NARRATION)

Modality = Literal["image", "video", "audio"]

#: How the stored numbers came to exist.
PROVENANCE_PROVIDER = "provider_reported"
PROVENANCE_REQUEST = "request_parameters"
PROVENANCE_ABSENT = "provider_absent"
PROVENANCE_CONSERVATIVE = "conservative_reservation"
#: Measured from the artifact we received (audio duration from the bytes) or
#: counted from what we sent, at a provider-published rate. It is evidence, but
#: not the provider's own statement of what it charged.
PROVENANCE_DERIVED = "derived_from_evidence"

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS ai_media_invocations (
        invocation_id TEXT PRIMARY KEY,
        reservation_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        settled_at REAL,
        installation_scope TEXT NOT NULL,
        user_id TEXT NOT NULL,
        parent_id TEXT NOT NULL,
        capability TEXT NOT NULL,
        modality TEXT NOT NULL,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        gateway_type TEXT NOT NULL,
        operation TEXT NOT NULL,
        provider_task_id TEXT NOT NULL,
        unit_name TEXT NOT NULL,
        units_requested REAL,
        units_observed REAL,
        units_unknown INTEGER NOT NULL,
        provenance TEXT NOT NULL,
        status TEXT NOT NULL,
        detail_json TEXT NOT NULL,
        units_json TEXT NOT NULL DEFAULT '{}'
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_media_reservation "
    "ON ai_media_invocations(reservation_id)",
    "CREATE INDEX IF NOT EXISTS idx_ai_media_created ON ai_media_invocations(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_ai_media_task ON ai_media_invocations(provider_task_id)",
)


def _connect():
    """A writable connection to the current owner's ledger, with media schema."""
    conn = reservations.connect()
    for statement in _SCHEMA:
        conn.execute(statement)
    _ensure_columns(conn)
    return conn


def _ensure_columns(conn) -> None:
    """Add columns a pre-C8 ledger does not have. Idempotent by inspection.

    ``CREATE TABLE IF NOT EXISTS`` cannot widen an existing table, so a ledger
    written by C7 keeps its shape until this runs. A media row from C7 reads as
    ``units_json = '{}'``, which the reporting path already handles, so no row is
    rewritten and no existing value changes.
    """
    try:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(ai_media_invocations)")}
    except Exception:  # table creation itself failed; the caller will surface it
        return
    if "units_json" not in existing:
        conn.execute(
            "ALTER TABLE ai_media_invocations ADD COLUMN units_json TEXT NOT NULL DEFAULT '{}'"
        )


def ensure_schema() -> None:
    from contextlib import closing

    with closing(_connect()):
        pass


def _now() -> float:
    return datetime.now(timezone.utc).timestamp()


@dataclass
class MediaDispatch:
    """The accounting identity of one media provider dispatch."""

    reservation_id: str = ""
    invocation_id: str = ""
    capability: str = ""
    modality: str = ""
    unit_name: str = ""
    units_requested: float | None = None
    provider_task_id: str = ""
    tracked: bool = False
    reason: str = ""
    detail: dict[str, Any] = field(default_factory=dict)
    #: Native units this dispatch is known to involve, keyed by unit name.
    #: Speech reports several at once (characters in, seconds out), so one
    #: ``unit_name`` column cannot carry them without losing one.
    units: dict[str, float] = field(default_factory=dict)

    def settled(
        self,
        *,
        units_observed: float | None = None,
        units: Mapping[str, float] | None = None,
        provider_units: Mapping[str, Any] | None = None,
        provider_task_id: str = "",
        extra: Mapping[str, Any] | None = None,
    ) -> bool:
        """Settle once, recording what the provider actually evidenced."""
        if not self.tracked:
            return False
        operations = dict(self.detail)
        operations.update(extra or {})
        actual_model = ""
        unit_name = self.unit_name
        authoritative = False
        if provider_units:
            operations["provider_units"] = dict(provider_units)
            actual_model = str(provider_units.get("model") or "")
            reported_unit = str(provider_units.get("unit") or "").strip()
            reported_count = provider_units.get("count")
            if reported_unit and reported_count is not None:
                # A provider that hands back its own unit wins over our parameters.
                unit_name = reported_unit
                units_observed = float(reported_count)
                authoritative = True
        provenance = PROVENANCE_PROVIDER if authoritative else PROVENANCE_ABSENT
        unknown = 0 if authoritative else 1
        task_id = provider_task_id or self.provider_task_id
        final_units = dict(units) if units else dict(self.units)
        if units_observed is None and final_units.get(unit_name) is not None:
            # The primary unit column mirrors the unit map, so a caller that only
            # supplies a map (speech, which reports several units at once) still
            # fills the column reporting reads.
            units_observed = float(final_units[unit_name])
        ok = reservations.settle(
            self.reservation_id,
            status="completed",
            usage=reservations.UsageEvidence(actual_model=actual_model),
        )
        _write_settlement(
            self,
            status="completed",
            unit_name=unit_name,
            units_observed=units_observed,
            units_unknown=unknown,
            provenance=provenance,
            provider_task_id=task_id,
            detail=operations,
            units=final_units,
        )
        return ok

    def failed(self, *, status: str = "failed_after_dispatch", detail: str = "") -> bool:
        """A dispatch that may have reached the provider keeps its reservation."""
        if not self.tracked:
            return False
        ok = reservations.settle(self.reservation_id, status=status)  # type: ignore[arg-type]
        operations = dict(self.detail)
        if detail:
            operations["error"] = detail[:500]
        _write_settlement(
            self,
            status=status,
            unit_name=self.unit_name,
            units_observed=None,
            units_unknown=1,
            provenance=PROVENANCE_CONSERVATIVE,
            provider_task_id=self.provider_task_id,
            detail=operations,
            units=dict(self.units),
        )
        return ok

    def cancelled(self) -> bool:
        return self.failed(status="cancelled")

    def timed_out(self) -> bool:
        return self.failed(status="timed_out")

    def submitted(self, provider_task_id: str) -> None:
        """Record the provider's own job id as soon as submission returns."""
        if not self.tracked or not provider_task_id:
            return
        self.provider_task_id = provider_task_id
        with _connect() as conn:
            conn.execute(
                "UPDATE ai_media_invocations SET provider_task_id = ?"
                " WHERE invocation_id = ?",
                (provider_task_id, self.invocation_id),
            )


def _write_settlement(
    dispatch: MediaDispatch,
    *,
    status: str,
    unit_name: str,
    units_observed: float | None,
    units_unknown: int,
    provenance: str,
    provider_task_id: str,
    detail: Mapping[str, Any],
    units: Mapping[str, float] | None = None,
) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE ai_media_invocations SET settled_at = ?, status = ?, unit_name = ?,"
            " units_observed = ?, units_unknown = ?, provenance = ?,"
            " provider_task_id = COALESCE(NULLIF(?, ''), provider_task_id),"
            " detail_json = ?, units_json = ? WHERE invocation_id = ?",
            (
                _now(),
                status,
                unit_name,
                units_observed,
                units_unknown,
                provenance,
                provider_task_id,
                json.dumps(dict(detail))[:4000],
                json.dumps({str(k): float(v) for k, v in (units or {}).items()})[:2000],
                dispatch.invocation_id,
            ),
        )


def begin_media_dispatch(
    *,
    capability: str,
    modality: Modality,
    provider: str,
    model: str,
    operation: str,
    unit_name: str,
    units_requested: float | None = None,
    units: Mapping[str, float] | None = None,
    gateway_type: str = "direct",
    dispatch_key: str = "",
    detail: Mapping[str, Any] | None = None,
) -> MediaDispatch:
    """Reserve, then durably mark intent — before any provider transport.

    The reservation carries **zero tokens**: media is not token-metered, and
    inventing a token count here is exactly the confusion this phase forbids.
    The reservation exists for the lifecycle (admission, dispatch intent,
    idempotent settlement), while the media row carries the native unit.
    """
    # The native unit this dispatch is known to involve, carried to the shadow
    # policy evaluator on the reservation request. It never becomes a token
    # count: an image is not 1000 tokens, and a job is not zero.
    native = dict(units or {})
    if not native and unit_name and units_requested:
        native = {str(unit_name): float(units_requested)}

    request = reservations.ReservationRequest(
        capability=capability,
        provider=provider,
        model=model,
        gateway_type=gateway_type,
        parent_id=f"media-{operation}",
        bound=reservations.TokenBound(
            input_tokens=0,
            # No generation tokens exist; the zero is a fact, not an unknown,
            # which keeps the bound provable for admission.
            output_tokens=0,
            kind="media_units",
        ),
        idempotency_key=dispatch_key or f"media:{uuid.uuid4().hex}",
        units=native,
    )
    try:
        admission = reservations.reserve(request)
    except Exception as exc:
        try:
            mode = reservations.load_policy().mode
        except Exception:
            mode = "audit_only"
        if mode == "enforced":
            raise reservations.AdmissionDenied("reservation_store_unavailable") from exc
        logger.exception("Unable to reserve media capacity; continuing in audit mode")
        return MediaDispatch(
            capability=capability,
            modality=modality,
            unit_name=unit_name,
            units_requested=units_requested,
            reason="store_unavailable_audit_only",
            detail=dict(detail or {}),
        )

    if not admission.admitted:
        raise reservations.AdmissionDenied(admission.reason or "capacity_exceeded")
    if not admission.tracked:
        return MediaDispatch(
            capability=capability,
            modality=modality,
            unit_name=unit_name,
            units_requested=units_requested,
            reason=admission.reason or "untracked",
            detail=dict(detail or {}),
        )

    # C5 ordering: the possible-dispatch marker is durable before transport, and
    # a failure to write it must stop the request.
    reservations.mark_dispatch_intent(admission.reservation_id)

    owner, scope = _reservation_owner(admission.reservation_id)

    # A redelivered job resolves to the reservation that already exists. It must
    # also resolve to the media row that already exists: inserting a second row
    # for the same reservation would either violate the unique index or, worse,
    # record a second billable attempt that never happened.
    existing = _existing_invocation(admission.reservation_id)
    if existing is not None:
        return MediaDispatch(
            reservation_id=admission.reservation_id,
            invocation_id=str(existing["invocation_id"]),
            capability=str(existing["capability"]),
            modality=str(existing["modality"]),
            unit_name=str(existing["unit_name"]),
            units_requested=existing["units_requested"],
            provider_task_id=str(existing["provider_task_id"] or ""),
            tracked=True,
            reason="duplicate_idempotency_key",
            detail=dict(detail or {}),
            units=dict(units or {}),
        )

    invocation_id = f"media_{uuid.uuid4().hex}"
    with _connect() as conn:
        conn.execute(
            "INSERT INTO ai_media_invocations (invocation_id, reservation_id,"
            " created_at, settled_at, installation_scope, user_id, parent_id,"
            " capability, modality, provider, model, gateway_type, operation,"
                            " provider_task_id, unit_name, units_requested, units_observed,"
                " units_unknown, provenance, status, detail_json, units_json)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                invocation_id,
                admission.reservation_id,
                _now(),
                None,
                scope,
                owner,
                f"media-{operation}",
                capability,
                modality,
                provider,
                model,
                gateway_type,
                operation,
                "",
                unit_name,
                units_requested,
                None,
                1,
                PROVENANCE_REQUEST,
                "reserved",
                json.dumps(dict(detail or {}))[:4000],
                json.dumps({str(k): float(v) for k, v in (units or {}).items()})[:2000],
            ),
        )

    return MediaDispatch(
        reservation_id=admission.reservation_id,
        invocation_id=invocation_id,
        capability=capability,
        modality=modality,
        unit_name=unit_name,
        units_requested=units_requested,
        tracked=True,
        reason=admission.reason,
        detail=dict(detail or {}),
        units=dict(units or {}),
    )


def _existing_invocation(reservation_id: str) -> dict[str, Any] | None:
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT invocation_id, capability, modality, unit_name, units_requested,"
            " provider_task_id FROM ai_media_invocations WHERE reservation_id = ?",
            (reservation_id,),
        ).fetchone()
    return dict(row) if row else None


def _reservation_owner(reservation_id: str) -> tuple[str, str]:
    """Owner and scope, read from the row the reserve call just wrote.

    Read from the ledger rather than recomputed, so the media row and the
    reservation can never disagree about who owns the dispatch.
    """
    with _connect() as conn:
        row = conn.execute(
            "SELECT user_id, installation_scope FROM ai_reservations"
            " WHERE reservation_id = ?",
            (reservation_id,),
        ).fetchone()
    if not row:
        return reservations.UNOWNED_OWNER, reservations.UNREGISTERED_SCOPE
    return str(row[0] or reservations.UNOWNED_OWNER), str(
        row[1] or reservations.UNREGISTERED_SCOPE
    )


def media_rows(*, since: float | None = None, limit: int = 1000) -> list[dict[str, Any]]:
    """Every media invocation in the current owner's ledger, newest first."""
    from contextlib import closing

    with closing(_connect()) as conn:
        conn.row_factory = None
        statement = (
            "SELECT invocation_id, reservation_id, created_at, settled_at, user_id,"
            " capability, modality, provider, model, operation, provider_task_id,"
            " unit_name, units_requested, units_observed, units_unknown, provenance,"
            " status, detail_json FROM ai_media_invocations"
        )
        params: list[Any] = []
        if since is not None:
            statement += " WHERE created_at >= ?"
            params.append(since)
        statement += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, int(limit)))
        cursor = conn.execute(statement, params)
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]


__all__ = [
    "CAPABILITY_IMAGEGEN",
    "CAPABILITY_VIDEOGEN",
    "MEDIA_CAPABILITIES",
    "MediaDispatch",
    "begin_media_dispatch",
    "ensure_schema",
    "media_rows",
]
