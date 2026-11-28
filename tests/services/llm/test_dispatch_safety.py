"""Dispatch-certainty safety (Phase 1J.3-C5).

C4 recorded a dispatch as the *presence* of a flag that ``begin_dispatch`` set on
a best-effort basis: a failed write was logged and the request was sent anyway.
That made "never dispatched" the absence of evidence rather than a fact, and a
crashed row could be released as free even though the gateway had served it.

These tests pin the C5 correction: the intent is durable and verified *before*
any transport, and capacity may only be released from a positive
``not_attempted`` record.
"""

from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace
from typing import Any

import pytest

from deeptutor.services.llm import (
    metrics,
    reconciliation,
    reservations,
    usage_reporting,
)

pytestmark = pytest.mark.usefixtures("tmp_path")


def _bound(output: int | None = 64, *, prompt: int = 16) -> reservations.TokenBound:
    return reservations.TokenBound(input_tokens=prompt, output_tokens=output, kind="cap")


def _request(**overrides) -> reservations.ReservationRequest:
    payload = {
        "capability": "chat",
        "provider": "openai",
        "model": "m-1",
        "gateway_type": "gateway",
        "parent_id": "turn-1",
        "bound": _bound(),
    }
    payload.update(overrides)
    return reservations.ReservationRequest(**payload)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "usage.sqlite3"
    reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(
        reconciliation,
        "installation_ledgers",
        lambda: [usage_reporting.LedgerFile("admin", path)],
    )
    return path


def _row(path, reservation_id: str) -> dict:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        found = conn.execute(
            "SELECT * FROM ai_reservations WHERE reservation_id = ?", (reservation_id,)
        ).fetchone()
    assert found is not None
    return dict(found)


def _response(total: int = 15, prompt: int = 10, completion: int = 5):
    return SimpleNamespace(
        finish_reason="stop",
        content="ok",
        usage={
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": total,
        },
    )


def _report_request(ledger=None) -> usage_reporting.ReportRequest:
    """A report request pinned to the temp ledger, never the real installation."""
    return usage_reporting.ReportRequest(
        window=usage_reporting.UsageWindow(label="all", start=0.0, end=4_000_000_000.0),
        ledgers=(usage_reporting.LedgerFile("admin", ledger),) if ledger else (),
    )


def _evidence(total: int = 15, prompt: int = 10, completion: int = 5) -> Any:
    return reservations.UsageEvidence(
        input_tokens=prompt,
        output_tokens=completion,
        total_tokens=total,
        source="provider_reported",
    )


def _release(ledger, reservation_id: str, *, key: str = "dec-1", owner: str = "admin"):
    return reconciliation.reconcile(
        owner_id=owner,
        reservation_id=reservation_id,
        action=reconciliation.ACTION_RELEASE,
        actor_id="root",
        actor_username="root",
        reason_code="undispatched_verified",
        idempotency_key=key,
    )


# --------------------------------------------------------------------------- #
# S1 / S2 — the ledger tells the truth at the moment the transport runs


def test_reservation_and_intent_are_both_durable_before_the_transport(ledger, monkeypatch):
    """S1 + S2: at the instant the transport is invoked, the row exists and
    already says a dispatch is possible. Nothing about the send is inferred
    afterwards."""
    seen: dict[str, object] = {}

    original = reservations.admit_dispatch

    def spy(**kwargs):
        admission = original(**kwargs)
        seen["reservation_id"] = admission.reservation_id
        return admission

    monkeypatch.setattr(reservations, "admit_dispatch", spy)

    async def transport(**kwargs):
        row = _row(ledger, str(seen["reservation_id"]))
        seen["state_at_transport"] = row["dispatch_state"]
        seen["proven_at_transport"] = row["dispatch_proven"]
        seen["reservations_at_transport"] = len(reservations.reservation_rows(path=ledger))
        return _response()

    asyncio.run(
        metrics.measure_provider_call(
            transport,
            provider="openai",
            gateway_type="gateway",
            model="m-1",
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=64,
        )
    )

    assert seen["reservations_at_transport"] == 1
    assert seen["state_at_transport"] == reservations.DISPATCH_INTENT
    assert seen["proven_at_transport"] == 1


def test_a_failed_intent_write_refuses_to_dispatch(ledger, monkeypatch):
    """The C4 bug: the intent write failed, the log said so, and the request was
    sent anyway — leaving a row that recovery would release as free. Now the
    failure stops the transport."""
    sent: list[int] = []

    def boom(reservation_id, **kwargs):
        raise reservations.AccountingUnavailable("ledger is locked")

    monkeypatch.setattr(reservations, "mark_dispatch_intent", boom)

    async def transport(**kwargs):
        sent.append(1)
        return _response()

    with pytest.raises(reservations.AccountingUnavailable):
        asyncio.run(
            metrics.measure_provider_call(
                transport,
                provider="openai",
                gateway_type="gateway",
                model="m-1",
                messages=[{"role": "user", "content": "hi"}],
                max_output_tokens=64,
            )
        )

    assert sent == []
    row = reservations.reservation_rows(path=ledger)[0]
    assert row["dispatch_state"] == reservations.DISPATCH_NOT_ATTEMPTED


# --------------------------------------------------------------------------- #
# S3 / S4 / S5 — what a crash may and may not imply


def test_crash_before_intent_never_fabricates_confirmed_usage(ledger):
    """S3: a reservation that never reached the transport is released as an
    undispatched failure with zero charge and no reported usage."""
    admission = reservations.reserve(_request())

    result = reservations.recover_stale(older_than_seconds=0, path=ledger)

    assert (result.examined, result.released, result.held) == (1, 1, 0)
    row = _row(ledger, admission.reservation_id)
    assert row["reservation_state"] == reservations.STATE_RELEASED
    assert row["dispatch_proven"] == 0
    assert row["dispatch_state"] == reservations.DISPATCH_NOT_ATTEMPTED
    assert row["settled_tokens"] == 0
    assert row["reported_total_tokens"] is None
    assert row["status"] == "failed_before_dispatch"


def test_crash_after_intent_cannot_be_released(ledger):
    """S4: once the intent is durable the row is un-releasable, because nothing
    proves the gateway did not serve it."""
    admission = reservations.reserve(_request(bound=_bound(10, prompt=5)))
    reservations.mark_dispatch_intent(admission.reservation_id, path=ledger)

    # While the row is still active, the server explains that release is refused
    # because a possible dispatch is on record — not merely that no proof turned
    # up. The UI shows this reason, so it is part of the contract.
    detail = reconciliation.detail(
        _report_request(ledger), admission.reservation_id, owner_id="admin"
    )
    assert reconciliation.ACTION_RELEASE not in detail["allowed_actions"]
    release = next(
        item
        for item in reconciliation.proposals(_row(ledger, admission.reservation_id))
        if item["action"] == reconciliation.ACTION_RELEASE
    )
    assert release["allowed"] is False
    assert "possible dispatch" in release["reason"]

    with pytest.raises(reconciliation.ReconciliationRejected):
        _release(ledger, admission.reservation_id)

    result = reservations.recover_stale(older_than_seconds=0, path=ledger)

    assert (result.examined, result.released, result.held) == (1, 0, 1)
    with pytest.raises(reconciliation.ReconciliationRejected):
        _release(ledger, admission.reservation_id, key="dec-2")


def test_crash_during_transport_is_recovered_conservatively(ledger):
    """S5: an interrupted dispatch keeps its whole reservation and is reported as
    ambiguous rather than completed or free."""
    admission = reservations.reserve(_request(bound=_bound(40, prompt=10)))
    reservations.mark_dispatch_intent(admission.reservation_id, path=ledger)

    reservations.recover_stale(older_than_seconds=0, path=ledger)

    row = _row(ledger, admission.reservation_id)
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["status"] == "ambiguous"
    assert row["settled_tokens"] == row["reserved_total_tokens"] == 50
    assert row["reported_total_tokens"] is None
    assert row["usage_confidence"] == "unknown"


# --------------------------------------------------------------------------- #
# S6 / S7 — settlement and reconciliation stay exactly-once


def test_duplicate_settlement_does_not_double_count(ledger):
    """S6: settling twice is a no-op the second time."""
    admission = reservations.reserve(_request(bound=_bound(10, prompt=5)))
    reservations.mark_dispatch_intent(admission.reservation_id, path=ledger)

    first = reservations.settle(
        admission.reservation_id, status="completed", usage=_evidence(), path=ledger
    )
    second = reservations.settle(
        admission.reservation_id, status="completed", usage=_evidence(), path=ledger
    )

    assert first is True
    assert second is False
    row = _row(ledger, admission.reservation_id)
    assert row["settled_tokens"] == 15
    assert len(reservations.reservation_rows(path=ledger)) == 1


def test_concurrent_reconciliation_attempts_apply_exactly_one_decision(ledger):
    """S7: the transaction and the state guard make the second decision fail
    rather than silently overwrite the first."""
    admission = reservations.reserve(_request())
    applied = _release(ledger, admission.reservation_id, key="dec-a")
    assert applied["applied"]

    # A replay of the same decision is idempotent.
    replay = _release(ledger, admission.reservation_id, key="dec-a")
    assert replay["duplicate"] and not replay["applied"]

    # A *different* decision on the same row loses the race.
    with pytest.raises(reconciliation.ReconciliationRejected):
        _release(ledger, admission.reservation_id, key="dec-b")

    with sqlite3.connect(ledger) as conn:
        audits = conn.execute(
            "SELECT COUNT(*) FROM ai_reconciliation_audit WHERE reservation_id = ?",
            (admission.reservation_id,),
        ).fetchone()[0]
    assert audits == 1


# --------------------------------------------------------------------------- #
# S8 — legacy rows and the migration that produces them


def test_the_migration_treats_every_legacy_reserved_row_as_unknown(tmp_path):
    """S8: a row written before ``dispatch_state`` existed cannot prove it was
    never sent, so the migration marks it unknown instead of releasable."""
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as conn:
        # The C4 schema: no dispatch_state column at all.
        conn.execute(
            """CREATE TABLE ai_reservations (
                reservation_id TEXT PRIMARY KEY, created_at REAL NOT NULL,
                settled_at REAL, installation_scope TEXT NOT NULL, user_id TEXT NOT NULL,
                parent_id TEXT NOT NULL, capability TEXT NOT NULL, gateway_type TEXT NOT NULL,
                provider TEXT NOT NULL, requested_model TEXT NOT NULL, actual_model TEXT NOT NULL,
                status TEXT NOT NULL, reservation_state TEXT NOT NULL,
                reserved_input_tokens INTEGER NOT NULL, reserved_output_tokens INTEGER NOT NULL,
                reserved_total_tokens INTEGER NOT NULL, reported_input_tokens INTEGER,
                reported_output_tokens INTEGER, reported_total_tokens INTEGER,
                cached_input_tokens INTEGER, reasoning_tokens INTEGER, settled_tokens INTEGER,
                estimated INTEGER NOT NULL, usage_source TEXT NOT NULL,
                usage_confidence TEXT NOT NULL, bound_kind TEXT NOT NULL,
                dispatch_proven INTEGER NOT NULL, idempotency_key TEXT NOT NULL,
                external_id TEXT NOT NULL, attempt_index INTEGER NOT NULL DEFAULT 0,
                detail_json TEXT NOT NULL)"""
        )
        conn.execute(
            "INSERT INTO ai_reservations (reservation_id, created_at, installation_scope,"
            " user_id, parent_id, capability, gateway_type, provider, requested_model,"
            " actual_model, status, reservation_state, reserved_input_tokens,"
            " reserved_output_tokens, reserved_total_tokens, estimated, usage_source,"
            " usage_confidence, bound_kind, dispatch_proven, idempotency_key, external_id,"
            " detail_json) VALUES ('legacy-1', 0.0, 'scope', 'admin', 'turn-1', 'chat',"
            " 'gateway', 'openai', 'm-1', 'm-1', 'reserved', 'reserved', 10, 40, 50, 1,"
            " 'reserved_conservative', 'unknown', 'cap', 0, 'legacy-key', '', '{}')"
        )

    reservations.ensure_schema(path)

    row = _row(path, "legacy-1")
    assert row["dispatch_state"] == reservations.DISPATCH_UNKNOWN_LEGACY

    result = reservations.recover_stale(older_than_seconds=0, path=path)
    assert (result.released, result.held) == (0, 1), "a legacy row is held, never freed"


def test_a_legacy_row_is_refused_for_release(ledger):
    """S8, second half: even with the row settled as unresolved, release is
    refused with an explanation rather than a bare failure."""
    request = _report_request(ledger)
    admission = reservations.reserve(_request())
    with sqlite3.connect(ledger) as conn:
        conn.execute(
            "UPDATE ai_reservations SET dispatch_state = ? WHERE reservation_id = ?",
            (reservations.DISPATCH_UNKNOWN_LEGACY, admission.reservation_id),
        )

    detail = reconciliation.detail(request, admission.reservation_id, owner_id="admin")
    assert reconciliation.ACTION_RELEASE not in detail["allowed_actions"]
    release = next(
        item
        for item in reconciliation.proposals(_row(ledger, admission.reservation_id))
        if item["action"] == reconciliation.ACTION_RELEASE
    )
    assert release["allowed"] is False
    assert "pre-C5" in release["reason"]

    with pytest.raises(reconciliation.ReconciliationRejected):
        _release(ledger, admission.reservation_id)


# --------------------------------------------------------------------------- #
# S9 — an ambiguous dispatch is never silently retried or re-charged


def test_an_ambiguous_row_is_not_reopened_or_charged_twice(ledger):
    """S9: recovery resolves a stale dispatched row once. It never puts it back
    into ``reserved`` (which would invite a retry) and a late settle cannot add a
    second charge."""
    admission = reservations.reserve(_request(bound=_bound(40, prompt=10)))
    reservations.mark_dispatch_intent(admission.reservation_id, path=ledger)
    reservations.recover_stale(older_than_seconds=0, path=ledger)

    again = reservations.recover_stale(older_than_seconds=0, path=ledger)
    assert again.examined == 0, "a held row is not a candidate for recovery again"

    late = reservations.settle(
        admission.reservation_id, status="completed", usage=_evidence(), path=ledger
    )
    assert late is False
    row = _row(ledger, admission.reservation_id)
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["settled_tokens"] == 50


# --------------------------------------------------------------------------- #
# S10 — reporting keeps the categories apart


def test_reporting_keeps_every_capacity_category_separate(ledger, monkeypatch):
    """S10: confirmed, estimated, reserved and held are reported as distinct
    buckets and are never collapsed into one spending total."""
    confirmed = reservations.reserve(
        _request(bound=_bound(10, prompt=5), idempotency_key="k-confirmed")
    )
    reservations.mark_dispatch_intent(confirmed.reservation_id, path=ledger)
    reservations.settle(
        confirmed.reservation_id, status="completed", usage=_evidence(), path=ledger
    )
    held = reservations.reserve(
        _request(bound=_bound(40, prompt=10), idempotency_key="k-held")
    )
    reservations.mark_dispatch_intent(held.reservation_id, path=ledger)
    # Only after recovery settles the stale rows: recovery would otherwise
    # release the still-untouched reservation below, which is the point of S3.
    reservations.recover_stale(older_than_seconds=0, path=ledger)
    outstanding = reservations.reserve(
        _request(bound=_bound(20, prompt=5), idempotency_key="k-outstanding")
    )
    assert outstanding.reservation_id != confirmed.reservation_id

    report = usage_reporting.summary(_report_request(ledger))
    totals = report["totals"]

    assert totals["confirmed"]["total_tokens"] == 15
    assert totals["held_conservative"]["total_tokens"] == 50
    assert totals["outstanding_reserved"]["total_tokens"] == 25
    assert totals["estimated"]["total_tokens"] in (0, None)
    # No aggregate that would read as total spend.
    assert "total" not in totals
    assert "spent" not in totals
    assert report["coverage"]["hard_quota_ready"] is False
    # Embeddings (C6) and media generation (C7) are instrumented; the report must
    # still name every surface it does not measure, so a reader cannot mistake
    # these figures for total provider spend.
    # Chat, agent loop, embeddings, media generation and narration are all
    # instrumented as of C8, so nothing is left to name as unmetered. The block
    # must still say the figures are not total provider spend.
    unmetered = {item["capability"] for item in report["coverage"]["unmetered"]}
    assert unmetered == set()
    assert {
        "embedding",
        "image_generation",
        "video_generation",
        "narration_tts",
    } <= {item["capability"] for item in report["coverage"]["instrumented_paths"]}
    assert "not total AI-provider spending" in report["coverage"]["statement"]
