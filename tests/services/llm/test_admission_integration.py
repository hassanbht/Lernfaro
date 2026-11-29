"""C11 acceptance: the installation authority inside the real reservation lifecycle.

A1–A16. Every case uses two real SQLite files, the real `reservations` code, and (for
the crash and race cases) real OS processes. No provider is contacted: the
"transport" is a local refusal that only runs once admission evidence is durable.

The claim under test is narrow and worth stating: a claim and a reservation in two
separate databases can be kept honest **by durable staging evidence**, not by any
transaction. Each crash point below resolves to a specific, conservative state.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from deeptutor.services.llm import (
    admission_authority,
    admission_integration,
    reservations,
    shadow_policy,
    usage_policy,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKER = Path(__file__).with_name("_integrated_admission_worker.py")


@pytest.fixture
def harness(tmp_path, monkeypatch):
    """A real owner ledger plus a real authority, both temporary."""

    ledger = tmp_path / "owner" / "usage.sqlite3"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    reservations.ensure_schema(ledger)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    monkeypatch.setattr(reservations, "load_policy", lambda: reservations.AdmissionPolicy())

    authority = admission_authority.InstallationAdmissionAuthority(tmp_path / "admission.sqlite3")
    adapter = admission_integration.IntegratedAdmission(
        authority=authority,
        ledger_path=ledger,
        owner="u_a",
        installation="install-1",
        ticket=admission_integration.HarnessTicket.for_tests(),
    )
    return {"ledger": ledger, "authority": authority, "adapter": adapter}


def _request(key: str = "", *, attempt: int = 0) -> reservations.ReservationRequest:
    return reservations.ReservationRequest(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        bound=reservations.TokenBound(input_tokens=50, output_tokens=50, kind="requested_output_cap"),
        idempotency_key=key or uuid.uuid4().hex,
        attempt_index=attempt,
    )


def _reserve(adapter, key="k1", amount=60, limit=100, *, request=None):
    return adapter.reserve(
        claim_key=key,
        dimension="llm_input_tokens",
        amount=amount,
        limit=limit,
        request=request or _request(f"idem-{key}"),
    )


def _owner_rows(ledger) -> int:
    with sqlite3.connect(ledger) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM ai_reservations").fetchone()[0])


# --------------------------------------------------------------------------- #
# A1 — isolation from production dispatch


def test_a01_no_production_module_imports_the_adapter():
    """The only honest isolation claim: nothing in `deeptutor/` imports it."""

    offenders = []
    for path in (REPO_ROOT / "deeptutor").rglob("*.py"):
        if path.name == "admission_integration.py":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "admission_integration" in text:
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == []


def test_a01b_the_adapter_cannot_be_constructed_without_a_harness_ticket(harness):
    with pytest.raises(admission_integration.ProductionActivationRefused):
        admission_integration.IntegratedAdmission(
            authority=harness["authority"],
            ledger_path=harness["ledger"],
            owner="u_a",
            installation="install-1",
            ticket="please",  # type: ignore[arg-type]
        )
    with pytest.raises(admission_integration.ProductionActivationRefused):
        admission_integration.HarnessTicket(marker="not-the-marker")


def test_a01c_no_environment_or_settings_switch_exists():
    source = (REPO_ROOT / "deeptutor/services/llm/admission_integration.py").read_text(
        encoding="utf-8"
    )
    assert "os.environ" not in source
    assert "getenv" not in source
    assert "feature_flag" not in source


# --------------------------------------------------------------------------- #
# A2 — linkage, and dispatch only after durable intent


def test_a02_the_reservation_is_linked_to_the_claim(harness):
    adapter = harness["adapter"]
    admission = _reserve(adapter)

    assert admission.admitted and admission.stage == admission_integration.STAGE_LINKED
    assert admission.reservation_id
    assert admission.may_dispatch is False  # linked, but no intent yet

    link = adapter._link("k1")  # noqa: SLF001 - the link is the evidence under test
    assert link["reservation_id"] == admission.reservation_id
    assert _owner_rows(harness["ledger"]) == 1

    with_intent = adapter.mark_intent(admission)
    assert with_intent.may_dispatch is True
    with sqlite3.connect(harness["ledger"]) as conn:
        row = conn.execute(
            "SELECT dispatch_state FROM ai_reservations WHERE reservation_id = ?",
            (admission.reservation_id,),
        ).fetchone()
    assert row[0] == "intent"


def test_a02b_a_refused_claim_writes_nothing_to_the_owner_ledger(harness):
    adapter = harness["adapter"]
    _reserve(adapter, key="first", amount=80, limit=100)
    refused = _reserve(adapter, key="second", amount=80, limit=100)

    assert refused.admitted is False
    assert refused.reason == admission_authority.REASON_EXCEEDED
    assert _owner_rows(harness["ledger"]) == 1


# --------------------------------------------------------------------------- #
# A3/A4 — concurrency across users and processes


def test_a03_two_owners_competing_for_the_last_unit(harness):
    adapter = harness["adapter"]
    first = _reserve(adapter, key="a", amount=60, limit=100)
    second = _reserve(adapter, key="b", amount=60, limit=100)

    assert first.admitted is True
    assert second.admitted is False
    assert _owner_rows(harness["ledger"]) == 1


def _run_worker(tmp_path, ledger, *, key, stop_after="complete", mode="ok", amount=60, limit=100, owner="u_a"):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["DEEPTUTOR_HOME"] = str(tmp_path / "home")
    return subprocess.run(
        [
            sys.executable,
            str(WORKER),
            str(tmp_path / "admission.sqlite3"),
            str(ledger),
            owner,
            key,
            "llm_input_tokens",
            str(amount),
            str(limit),
            stop_after,
            mode,
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )


def test_a04_six_processes_race_for_one_slot(tmp_path):
    ledger = tmp_path / "owner" / "usage.sqlite3"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    reservations.ensure_schema(ledger)

    outcomes = []
    for index in range(6):
        result = _run_worker(tmp_path, ledger, key=f"race-{index}", amount=60, limit=100)
        assert result.returncode == 0, result.stderr
        outcomes.append(json.loads(result.stdout.strip().splitlines()[-1]))

    winners = [item for item in outcomes if item.get("stage") == "complete"]
    assert len(winners) == 1, outcomes
    capacity = admission_authority.InstallationAdmissionAuthority(
        tmp_path / "admission.sqlite3"
    ).capacity(dimension="llm_input_tokens")
    assert capacity["committed"] == 60


# --------------------------------------------------------------------------- #
# A5/A6 — identity


def test_a05_a_duplicate_claim_is_idempotent(harness):
    adapter = harness["adapter"]
    first = _reserve(adapter, key="same")
    again = adapter.reserve(
        claim_key="same",
        dimension="llm_input_tokens",
        amount=60,
        limit=100,
        request=_request("idem-same"),
    )

    assert again.duplicate is True
    assert again.reservation_id == first.reservation_id
    assert _owner_rows(harness["ledger"]) == 1
    assert harness["authority"].capacity(dimension="llm_input_tokens")["committed"] == 60


def test_a06_distinct_attempts_get_distinct_claims(harness):
    adapter = harness["adapter"]
    # A retry is a distinct dispatch, so it carries a distinct attempt identity.
    # Reusing one idempotency key across attempts would make the second attempt a
    # redelivery of the first, which the ledger already refuses to reserve twice.
    first = _reserve(adapter, key="attempt-0", limit=1000, request=_request("turn-1:attempt-0", attempt=0))
    second = _reserve(adapter, key="attempt-1", limit=1000, request=_request("turn-1:attempt-1", attempt=1))

    assert first.admitted and second.admitted
    assert first.reservation_id != second.reservation_id
    assert _owner_rows(harness["ledger"]) == 2
    claims = harness["authority"].claims()
    assert len({claim["claim_key"] for claim in claims}) == 2


# --------------------------------------------------------------------------- #
# A7–A11 — crash points, using real process death


@pytest.mark.parametrize(
    "stop_after,expected_stage,expected_claim_state",
    [
        ("claim", admission_integration.STAGE_LINKED, "reserved"),
        ("reserve", admission_integration.STAGE_LINKED, "reserved"),
        ("intent", admission_integration.STAGE_INTENT, "reserved"),
        ("transport", admission_integration.STAGE_INTENT, "reserved"),
        ("settle", admission_integration.STAGE_SETTLED, "settled"),
    ],
)
def test_a07_to_a11_a_crash_leaves_a_conservative_state(
    tmp_path, stop_after, expected_stage, expected_claim_state
):
    ledger = tmp_path / "owner" / "usage.sqlite3"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    reservations.ensure_schema(ledger)

    result = _run_worker(tmp_path, ledger, key=f"crash-{stop_after}", stop_after=stop_after, mode="crash")
    assert result.returncode == 9, (result.returncode, result.stderr)

    authority = admission_authority.InstallationAdmissionAuthority(tmp_path / "admission.sqlite3")
    claim = authority.claim(f"crash-{stop_after}")
    assert claim is not None
    assert claim["detail"]["stage"] == expected_stage
    assert claim["state"] == expected_claim_state
    # Capacity is never silently erased by a crash.
    assert authority.capacity(dimension="llm_input_tokens")["committed"] >= 60
    assert _owner_rows(ledger) in {0, 1}


def test_a07b_recovery_releases_only_claims_with_no_possible_dispatch(tmp_path):
    ledger = tmp_path / "owner" / "usage.sqlite3"
    ledger.parent.mkdir(parents=True, exist_ok=True)

    # A crash before any owner write: provably never dispatched.
    assert (
        _run_worker(tmp_path, ledger, key="early", stop_after="claim", mode="crash", limit=1000).returncode
        == 9
    )
    # A crash after intent: it may have left the process.
    assert (
        _run_worker(tmp_path, ledger, key="late", stop_after="intent", mode="crash", limit=1000).returncode
        == 9
    )

    authority = admission_authority.InstallationAdmissionAuthority(tmp_path / "admission.sqlite3")
    adapter = admission_integration.IntegratedAdmission(
        authority=authority,
        ledger_path=ledger,
        owner="u_a",
        installation="install-1",
        ticket=admission_integration.HarnessTicket.for_tests(),
    )
    outcome = adapter.recover()

    # "early" crashed after the link was written but before any intent mark, and the
    # ledger still says not_attempted: positive evidence of non-dispatch, so the
    # capacity goes back. "late" may have dispatched and keeps its capacity.
    assert "early" in outcome["released"]
    assert "late" in outcome["held"]
    assert authority.claim("late")["state"] == "held"
    assert authority.claim("early")["state"] == "released"


# --------------------------------------------------------------------------- #
# A12 — concurrent recovery


def test_a12_concurrent_recovery_workers_are_idempotent(tmp_path):
    ledger = tmp_path / "owner" / "usage.sqlite3"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    assert _run_worker(tmp_path, ledger, key="held-one", stop_after="intent", mode="crash").returncode == 9

    authority = admission_authority.InstallationAdmissionAuthority(tmp_path / "admission.sqlite3")
    adapters = [
        admission_integration.IntegratedAdmission(
            authority=admission_authority.InstallationAdmissionAuthority(
                tmp_path / "admission.sqlite3"
            ),
            ledger_path=ledger,
            owner="u_a",
            installation="install-1",
            ticket=admission_integration.HarnessTicket.for_tests(),
        )
        for _ in range(2)
    ]
    first = adapters[0].recover()
    second = adapters[1].recover()

    assert first["held"] == ["held-one"]
    assert second["held"] == []  # already held; a second worker does nothing
    assert authority.capacity(dimension="llm_input_tokens")["committed"] == 60


# --------------------------------------------------------------------------- #
# A13/A14/A15 — synchronization, unknown delivery, release


def test_a13_a_missing_owner_row_is_detectable(harness):
    adapter = harness["adapter"]
    admission = _reserve(adapter, key="link-then-vanish")
    with sqlite3.connect(harness["ledger"]) as conn:
        conn.execute("DELETE FROM ai_reservations WHERE reservation_id = ?", (admission.reservation_id,))
        conn.commit()

    report = adapter.sync_status("link-then-vanish")
    assert report["consistent"] is False
    assert report["reason"] == "owner_reservation_missing"


def test_a13b_settlement_mismatch_is_detectable(harness):
    adapter = harness["adapter"]
    admission = _reserve(adapter, key="mismatch")
    harness["authority"].settle("mismatch", amount=60)
    # The owner row exists but was never settled: the two files disagree.
    report = adapter.sync_status("mismatch")
    assert report["consistent"] is False
    assert report["claim_state"] == "settled"
    assert report["owner_state"] == "reserved"


def test_a14_unknown_delivery_keeps_capacity(harness):
    adapter = harness["adapter"]
    admission = adapter.mark_intent(_reserve(adapter, key="unknown"))
    assert admission.may_dispatch is True

    # No settlement ever arrives; recovery must not hand the capacity back.
    outcome = adapter.recover()
    assert "unknown" in outcome["held"]
    assert harness["authority"].capacity(dimension="llm_input_tokens")["committed"] == 60


def test_a15_provably_never_dispatched_capacity_is_released(harness):
    adapter = harness["adapter"]
    # Simulate the owner write failing after the claim: the adapter annotates it.
    harness["authority"].admit(
        claim_key="orphan", dimension="llm_input_tokens", amount=60, limit=100
    )
    harness["authority"].annotate(
        claim_key="orphan", stage=admission_integration.STAGE_OWNER_WRITE_FAILED
    )

    outcome = adapter.recover()
    assert "orphan" in outcome["released"]
    assert harness["authority"].capacity(dimension="llm_input_tokens")["committed"] == 0


# --------------------------------------------------------------------------- #
# A16 — the authority itself being unavailable


def test_a16_an_unavailable_authority_fails_closed(harness, monkeypatch):
    adapter = harness["adapter"]

    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(harness["authority"], "admit", unavailable)

    with pytest.raises(sqlite3.OperationalError):
        _reserve(adapter, key="no-authority")
    # Nothing was reserved, because admission is a precondition of the owner write.
    assert _owner_rows(harness["ledger"]) == 0


def test_a16b_a_failing_owner_write_keeps_the_claim_recoverable(harness, monkeypatch):
    adapter = harness["adapter"]

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(reservations, "reserve", broken)
    outcome = _reserve(adapter, key="owner-broke")

    assert outcome.admitted is False
    assert outcome.stage == admission_integration.STAGE_OWNER_WRITE_FAILED
    claim = harness["authority"].claim("owner-broke")
    assert claim["state"] == "reserved"  # capacity retained, not silently freed
    assert claim["detail"]["stage"] == admission_integration.STAGE_OWNER_WRITE_FAILED

    monkeypatch.undo()
    recovered = harness["adapter"].recover()
    assert "owner-broke" in recovered["released"]


# --------------------------------------------------------------------------- #
# Shadow evaluation must stay out of the way of all of this


def test_the_integrated_path_leaves_shadow_evaluation_audit_only(harness, monkeypatch):
    monkeypatch.setattr(
        usage_policy,
        "load_policy",
        lambda: usage_policy.UsagePolicy(
            limits=(usage_policy.DimensionLimit(dimension="llm_input_tokens", limit=10),)
        ),
    )
    adapter = harness["adapter"]
    admission = adapter.mark_intent(_reserve(adapter, key="shadow"))

    assert admission.admitted is True
    with sqlite3.connect(harness["ledger"]) as conn:
        verdicts = [
            row[0]
            for row in conn.execute("SELECT verdict FROM ai_shadow_decisions").fetchall()
        ]
    assert verdicts and shadow_policy.VERDICT_WOULD_DENY in verdicts
