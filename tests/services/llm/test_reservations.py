"""Reservation ledger, reporting and reconciliation.

These tests pin the properties Phase 1J.3-C4 depends on, independent of any
provider: admission is atomic, settlement is idempotent, unknown usage is never
free, reporting never writes, and reconciliation only releases what the ledger
itself proves was never dispatched.
"""

from __future__ import annotations

import sqlite3

import pytest

from deeptutor.services.llm import reconciliation, reservations, usage_reporting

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
def ledger(tmp_path):
    """An isolated ledger file, returned as the path reservations should use."""
    path = tmp_path / "usage.sqlite3"
    reservations.ensure_schema(path)
    return path


# --------------------------------------------------------------------------- #
# schema and atomicity


def test_schema_is_created_in_the_usage_ledger_file(ledger) -> None:
    with sqlite3.connect(ledger) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"ai_reservations", "ai_reconciliation_audit"} <= tables


def test_reserve_records_an_active_reservation_before_dispatch(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request(bound=_bound(100, prompt=20)))
    assert admission.admitted
    assert admission.reserved_tokens == 120

    rows = reservations.reservation_rows(path=ledger)
    assert len(rows) == 1
    assert rows[0]["reservation_state"] == reservations.STATE_RESERVED
    assert rows[0]["dispatch_proven"] == 0
    assert rows[0]["bound_kind"] == "cap"


def test_a_reservation_alone_is_not_a_dispatch(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    reservations.reserve(_request())
    assert reservations.reservation_rows(path=ledger)[0]["dispatch_proven"] == 0

    reservations.mark_dispatched(
        reservations.reservation_rows(path=ledger)[0]["reservation_id"], path=ledger
    )
    assert reservations.reservation_rows(path=ledger)[0]["dispatch_proven"] == 1


def test_duplicate_idempotency_key_reuses_the_original_reservation(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    first = reservations.reserve(_request(idempotency_key="k-1"))
    second = reservations.reserve(_request(idempotency_key="k-1"))
    assert second.deduplicated
    assert second.reservation_id == first.reservation_id
    assert len(reservations.reservation_rows(path=ledger)) == 1


# --------------------------------------------------------------------------- #
# settlement


def test_reported_usage_settles_as_confirmed(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request())
    assert reservations.settle(
        admission.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=10, output_tokens=20, total_tokens=30),
        path=ledger,
    )
    row = reservations.reservation_rows(path=ledger)[0]
    assert row["reservation_state"] == reservations.STATE_SETTLED
    assert row["settled_tokens"] == 30
    assert row["usage_confidence"] == "reported"


def test_completed_without_usage_is_flagged_estimated(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request(bound=_bound(50, prompt=10)))
    assert reservations.settle(admission.reservation_id, status="completed", path=ledger)
    row = reservations.reservation_rows(path=ledger)[0]
    assert row["estimated"] == 1
    assert row["settled_tokens"] == 60


def test_settlement_is_idempotent(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request())
    assert reservations.settle(admission.reservation_id, status="completed", path=ledger)
    # A late duplicate terminal event must not re-settle or change the charge.
    assert not reservations.settle(
        admission.reservation_id, status="cancelled", path=ledger
    )
    row = reservations.reservation_rows(path=ledger)[0]
    assert row["status"] == "completed"


def test_failed_before_dispatch_is_released(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request())
    reservations.settle(admission.reservation_id, status="failed_before_dispatch", path=ledger)
    row = reservations.reservation_rows(path=ledger)[0]
    assert row["reservation_state"] == reservations.STATE_RELEASED
    assert row["settled_tokens"] == 0


@pytest.mark.parametrize("status", ["cancelled", "timed_out", "ambiguous", "failed_after_dispatch"])
def test_unknown_outcome_keeps_the_full_reservation(ledger, monkeypatch, status) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request(bound=_bound(40, prompt=10)))
    reservations.settle(admission.reservation_id, status=status, path=ledger)
    row = reservations.reservation_rows(path=ledger)[0]
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["settled_tokens"] == 50
    assert row["usage_source"] == "reserved_conservative"
    # No fabricated output usage for a request that never completed.
    assert row["estimated"] == 1


# --------------------------------------------------------------------------- #
# recovery


def test_recovery_holds_dispatched_and_releases_undispatched(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    dispatched = reservations.reserve(_request(idempotency_key="a"))
    reservations.mark_dispatched(dispatched.reservation_id, path=ledger)
    reservations.reserve(_request(idempotency_key="b"))

    result = reservations.recover_stale(older_than_seconds=-1, path=ledger)
    assert result.examined == 2
    assert result.held == 1
    assert result.released == 1

    states = {
        row["reservation_id"]: row["reservation_state"]
        for row in reservations.reservation_rows(path=ledger)
    }
    assert states[dispatched.reservation_id] == reservations.STATE_HELD
    remaining = {k: v for k, v in states.items() if k != dispatched.reservation_id}
    assert set(remaining.values()) == {reservations.STATE_RELEASED}


def test_recovery_does_not_double_charge(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request())
    reservations.mark_dispatched(admission.reservation_id, path=ledger)
    reservations.recover_stale(older_than_seconds=-1, path=ledger)
    first = reservations.reservation_rows(path=ledger)[0]["settled_tokens"]

    again = reservations.recover_stale(older_than_seconds=-1, path=ledger)
    assert again.examined == 0
    assert reservations.reservation_rows(path=ledger)[0]["settled_tokens"] == first


def test_two_recovery_workers_produce_one_transition(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    reservations.reserve(_request())
    first = reservations.recover_stale(older_than_seconds=-1, path=ledger)
    second = reservations.recover_stale(older_than_seconds=-1, path=ledger)
    assert (first.examined, second.examined) == (1, 0)


# --------------------------------------------------------------------------- #
# enforced admission


def test_audit_only_never_refuses_but_records_the_verdict(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    policy = reservations.AdmissionPolicy(mode="audit_only", hourly_token_limit=1)
    admission = reservations.reserve(_request(bound=_bound(1000)), policy=policy)
    assert admission.admitted
    assert admission.reason == "would_exceed_capacity"


def test_enforced_mode_denies_and_inserts_nothing(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    policy = reservations.AdmissionPolicy(mode="enforced", hourly_token_limit=10)
    admission = reservations.reserve(_request(bound=_bound(1000)), policy=policy)
    assert not admission.admitted
    assert admission.reason == "capacity_exceeded"
    assert admission.reservation_id == ""
    assert reservations.reservation_rows(path=ledger) == []


def test_enforced_mode_refuses_an_unbounded_request(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    policy = reservations.AdmissionPolicy(mode="enforced")
    admission = reservations.reserve(
        _request(bound=reservations.TokenBound(10, None, "unbounded")), policy=policy
    )
    assert not admission.admitted
    assert admission.reason == "unbounded_output_cap"


def test_settled_capacity_is_what_the_window_counts(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    policy = reservations.AdmissionPolicy(mode="enforced", organization_token_limit=100)
    # A 60-token bound (16 estimated input + 44 output cap) fits an empty ledger.
    first = reservations.reserve(
        _request(idempotency_key="1", bound=_bound(44, prompt=16)), policy=policy
    )
    assert first.admitted
    assert first.reserved_tokens == 60
    reservations.settle(
        first.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(total_tokens=90),
        path=ledger,
    )
    # 90 tokens are now consumed, so another 60-token claim must not be admitted.
    second = reservations.reserve(
        _request(idempotency_key="2", bound=_bound(44, prompt=16)), policy=policy
    )
    assert not second.admitted
    assert second.reason == "capacity_exceeded"
    assert second.used_tokens == 90


# --------------------------------------------------------------------------- #
# reporting


def _report(path, *, owner_id: str = "") -> usage_reporting.ReportRequest:
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    window = usage_reporting.UsageWindow(
        "range", (now - timedelta(days=1)).timestamp(), (now + timedelta(days=1)).timestamp()
    )
    return usage_reporting.ReportRequest(
        window=window, owner_id=owner_id, ledgers=(usage_reporting.LedgerFile(owner_id or "admin", path),)
    )


def test_reporting_separates_categories_and_never_sums_them(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    confirmed = reservations.reserve(_request(idempotency_key="c", bound=_bound(100)))
    reservations.settle(
        confirmed.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(total_tokens=40),
        path=ledger,
    )
    held = reservations.reserve(_request(idempotency_key="h", bound=_bound(100)))
    reservations.mark_dispatched(held.reservation_id, path=ledger)
    reservations.settle(held.reservation_id, status="cancelled", path=ledger)
    reservations.reserve(_request(idempotency_key="r", bound=_bound(100)))

    totals = usage_reporting.summary(_report(ledger))["totals"]
    assert totals["confirmed"]["total_tokens"] == 40
    assert totals["held_conservative"]["total_tokens"] == 116
    assert totals["outstanding_reserved"]["total_tokens"] == 116
    assert "total_spent" not in totals


def test_reporting_is_read_only_and_creates_no_file(tmp_path) -> None:
    missing = tmp_path / "absent.sqlite3"
    report = usage_reporting.summary(_report(missing))
    assert report["totals"]["confirmed"]["requests"] == 0
    assert not missing.exists()


def test_reporting_never_returns_prompt_or_account_identifiers_to_a_learner(
    ledger, monkeypatch
) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    reservations.reserve(_request())
    report = usage_reporting.summary(_report(ledger, owner_id="u1"))
    assert "by_user" not in report
    page = usage_reporting.history(_report(ledger, owner_id="u1"))
    assert page["scope"]["kind"] == "user"
    assert all("user_id" not in row for row in page["requests"])


def test_owner_filter_excludes_another_accounts_rows(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_owner", lambda: ("u1", "inst"))
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    reservations.reserve(_request(idempotency_key="mine"))

    report = usage_reporting.summary(_report(ledger, owner_id="u2"))
    assert report["totals"]["confirmed"]["requests"] == 0
    assert report["totals"]["outstanding_reserved"]["requests"] == 0


# --------------------------------------------------------------------------- #
# reconciliation


def test_release_requires_proof_of_non_dispatch(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    dispatched = reservations.reserve(_request(idempotency_key="d"))
    reservations.mark_dispatched(dispatched.reservation_id, path=ledger)

    with sqlite3.connect(ledger) as conn:
        row = dict(
            zip(
                [d[0] for d in conn.execute("SELECT * FROM ai_reservations").description],
                conn.execute("SELECT * FROM ai_reservations").fetchone(),
            )
        )
    allowed = reconciliation.allowed_actions(row)
    assert reconciliation.ACTION_RELEASE not in allowed
    assert reconciliation.ACTION_REVIEW in allowed


def test_reconcile_releases_undispatched_row_and_audits_it(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request())
    monkeypatch.setattr(
        reconciliation,
        "installation_ledgers",
        lambda: [usage_reporting.LedgerFile("admin", ledger)],
    )

    result = reconciliation.reconcile(
        owner_id="admin",
        reservation_id=admission.reservation_id,
        action=reconciliation.ACTION_RELEASE,
        actor_id="root",
        actor_username="root",
        reason_code="undispatched_verified",
        idempotency_key="dec-1",
        justification="worker died before the transport call",
    )
    assert result["applied"]
    assert result["reservation"]["reservation_state"] == reservations.STATE_RELEASED
    assert result["audit"]["actor_id"] == "root"

    replay = reconciliation.reconcile(
        owner_id="admin",
        reservation_id=admission.reservation_id,
        action=reconciliation.ACTION_RELEASE,
        actor_id="root",
        actor_username="root",
        reason_code="undispatched_verified",
        idempotency_key="dec-1",
    )
    assert replay["duplicate"]
    assert not replay["applied"]


def test_review_keeps_the_charge(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request(bound=_bound(10, prompt=5)))
    reservations.mark_dispatched(admission.reservation_id, path=ledger)
    reservations.settle(admission.reservation_id, status="timed_out", path=ledger)
    monkeypatch.setattr(
        reconciliation,
        "installation_ledgers",
        lambda: [usage_reporting.LedgerFile("admin", ledger)],
    )

    result = reconciliation.reconcile(
        owner_id="admin",
        reservation_id=admission.reservation_id,
        action=reconciliation.ACTION_REVIEW,
        actor_id="root",
        actor_username="root",
        reason_code="ambiguous_usage",
        idempotency_key="dec-2",
    )
    assert not result["applied"]
    assert result["reservation"]["reservation_state"] == reservations.STATE_HELD
    assert result["reservation"]["charged_tokens"] == 15


def test_audit_rows_reject_update_and_delete(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request())
    monkeypatch.setattr(
        reconciliation,
        "installation_ledgers",
        lambda: [usage_reporting.LedgerFile("admin", ledger)],
    )
    reconciliation.reconcile(
        owner_id="admin",
        reservation_id=admission.reservation_id,
        action=reconciliation.ACTION_RELEASE,
        actor_id="root",
        actor_username="root",
        reason_code="undispatched_verified",
        idempotency_key="dec-3",
    )
    with sqlite3.connect(ledger) as conn:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("UPDATE ai_reconciliation_audit SET reason_code = 'edited'")
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM ai_reconciliation_audit")


def test_reconciliation_rejects_an_unknown_action(ledger, monkeypatch) -> None:
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(_request())
    monkeypatch.setattr(
        reconciliation,
        "installation_ledgers",
        lambda: [usage_reporting.LedgerFile("admin", ledger)],
    )
    with pytest.raises(reconciliation.ReconciliationRejected):
        reconciliation.reconcile(
            owner_id="admin",
            reservation_id=admission.reservation_id,
            action="set_usage",
            actor_id="root",
            actor_username="root",
            reason_code="operator_policy",
            idempotency_key="dec-4",
        )
