"""Enforcement readiness: the C10 acceptance matrix (R1–R30).

C9 answered *what would a gate have decided*. C10 has to answer the harder
question — *could the Product actually enforce that answer* — and the answer is
not uniform. It is different for a reservation that lives in one owner's file,
for an installation-wide limit that spans several, for a native media unit that
has no provider-confirmed count, and for Narration, which already has a separate
per-lesson USD ceiling.

So this module is organised as evidence, not as coverage:

* R1–R4 pin the shadow boundary: it must never refuse, never duplicate, never be
  the reason a request fails, and never invent a verdict for a request that was
  never reserved.
* R5 establishes what the per-owner ledger can guarantee on its own.
* R6–R14 exercise the installation-scoped authority against real competing
  processes and real crashes, on temporary databases under ``D:\\AI``.
* R15–R19 keep the unit distinctions the whole phase exists to protect: a
  derived number is not a measurement, an image is not a thousand tokens, and an
  estimate is not a ceiling.
* R20–R23 keep Narration's existing ceiling and its eligibility copy intact.
* R24–R30 check that nothing here leaked across accounts, claimed a guarantee it
  cannot prove, or contacted a provider.

No paid provider is reached: every test either uses a local SQLite file, a
synthetic clock, or a fake provider that only counts calls.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from deeptutor.services.llm import (
    admission_authority,
    reservations,
    shadow_policy,
    usage_policy,
)

#: A fixed instant for the authority tests: their windows are arithmetic, so an
#: injected clock keeps them deterministic.
NOW = 1_800_000_000.0 + 1800.0
#: The reservation path reads the wall clock itself, so rows it must see have to
#: sit in the *real* current window. Kept separate from NOW on purpose: mixing
#: the two would silently move a seeded row into a neighbouring day.
LIVE = datetime.now(timezone.utc).timestamp()
HOUR = 3600.0
DAY = 86_400.0
REPO_ROOT = Path(__file__).resolve().parents[3]


def _iso(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# fixtures


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    """One owner's canonical ledger, in a temporary directory."""

    path = tmp_path / "usage.sqlite3"
    reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    monkeypatch.setattr(reservations, "load_policy", lambda: reservations.AdmissionPolicy())
    return path


@pytest.fixture
def install_policy(monkeypatch):
    def install(policy):
        monkeypatch.setattr(usage_policy, "load_policy", lambda: policy)
        return policy

    return install


@pytest.fixture
def authority(tmp_path):
    return admission_authority.InstallationAdmissionAuthority(tmp_path / "admission.sqlite3")


def _policy(*limits: usage_policy.DimensionLimit) -> usage_policy.UsagePolicy:
    return usage_policy.UsagePolicy(limits=tuple(limits))


def _limit(dimension: str, limit: float, window: str = "daily", scope: str = "user"):
    return usage_policy.DimensionLimit(
        dimension=dimension, limit=limit, window=window, scope=scope
    )


def _seed(
    path,
    *,
    capability: str = "chat",
    state: str = "settled",
    status: str = "completed",
    confidence: str = "reported",
    created_at: float = LIVE - 60,
    reported_in: int | None = 100,
    reported_out: int | None = 50,
    settled: int | None = 150,
    reserved_in: int = 0,
    reserved_out: int = 0,
    user_id: str = "u_a",
) -> str:
    reservation_id = f"res_{uuid.uuid4().hex}"
    reserved_total = reserved_in + reserved_out
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO ai_reservations (reservation_id, created_at, settled_at,"
            " installation_scope, user_id, parent_id, capability, gateway_type,"
            " provider, requested_model, actual_model, status, reservation_state,"
            " reserved_input_tokens, reserved_output_tokens, reserved_total_tokens,"
            " reported_input_tokens, reported_output_tokens, reported_total_tokens,"
            " cached_input_tokens, reasoning_tokens, settled_tokens, estimated,"
            " usage_source, usage_confidence, bound_kind, dispatch_proven,"
            " dispatch_state, idempotency_key, external_id, attempt_index, detail_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                reservation_id,
                created_at,
                created_at + 1,
                "install-1",
                user_id,
                "turn-1",
                capability,
                "direct",
                "openai",
                "gpt-4o-mini",
                "gpt-4o-mini",
                status,
                state,
                reserved_in,
                reserved_out,
                reserved_total,
                reported_in,
                reported_out,
                (reported_in or 0) + (reported_out or 0) if confidence == "reported" else None,
                None,
                None,
                settled,
                0 if confidence == "reported" else 1,
                "provider_reported" if confidence == "reported" else "estimated",
                confidence,
                "requested_output_cap",
                1,
                "intent",
                uuid.uuid4().hex,
                "",
                0,
                "{}",
            ),
        )
        conn.commit()
    return reservation_id


def _reserve(
    *,
    capability: str = "chat",
    input_tokens: int = 100,
    output_tokens: int | None = 200,
    model: str = "gpt-4o-mini",
    key: str = "",
    units: dict[str, float] | None = None,
    policy: reservations.AdmissionPolicy | None = None,
):
    request = reservations.ReservationRequest(
        capability=capability,
        provider="openai",
        model=model,
        bound=reservations.TokenBound(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            kind="requested_output_cap" if output_tokens is not None else "unbounded",
        ),
        idempotency_key=key or uuid.uuid4().hex,
        units=dict(units or {}),
    )
    return reservations.reserve(request, policy=policy)


def _decisions(path, limit: int = 500) -> list[dict]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        found = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='ai_shadow_decisions'"
        ).fetchone()
        if not found:
            return []
        rows = conn.execute(
            "SELECT * FROM ai_shadow_decisions ORDER BY created_at LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]


def _evaluate(path, policy, *, capability="chat", now=LIVE, **kwargs):
    items = shadow_policy.decide(
        capability=capability,
        now=now,
        owner_ledgers=[path],
        policy=policy,
        **kwargs,
    )
    return {item["dimension"]: item for item in items}


# --------------------------------------------------------------------------- #
# R1–R4 — the shadow boundary


def test_r01_shadow_evaluation_never_refuses_a_dispatch(ledger, install_policy):
    """A verdict of would_deny is recorded, and the request still proceeds."""

    _seed(ledger, reported_in=5000, reported_out=5000, settled=10_000)
    install_policy(
        _policy(
            _limit("llm_input_tokens", 100),
            _limit("llm_output_tokens", 100),
        )
    )

    admission = _reserve(input_tokens=100, output_tokens=200)

    assert admission.admitted is True
    verdicts = {row["dimension"]: row["verdict"] for row in _decisions(ledger)}
    assert verdicts["llm_input_tokens"] == shadow_policy.VERDICT_WOULD_DENY
    assert verdicts["llm_output_tokens"] == shadow_policy.VERDICT_WOULD_DENY


def test_r02_a_hard_admission_policy_still_blocks_before_reserve(ledger, install_policy):
    """Shadow evaluation must not have softened the existing admission boundary."""

    _seed(ledger, reported_in=5000, reported_out=5000, settled=10_000)
    install_policy(_policy(_limit("llm_input_tokens", 100)))

    admission = _reserve(
        input_tokens=100,
        output_tokens=200,
        policy=reservations.AdmissionPolicy(
            mode="enforced", daily_token_limit=1000
        ),
    )

    assert admission.admitted is False
    assert admission.reason == "capacity_exceeded"
    # The refusal happened at the reservation boundary, before any dispatch, so
    # no request existed for the shadow evaluator to describe.
    assert _decisions(ledger) == []


def test_r03_a_failing_shadow_write_does_not_become_a_denial(ledger, install_policy, monkeypatch):
    """Diagnostics failing must never refuse work that accounting admitted."""

    install_policy(_policy(_limit("llm_input_tokens", 100)))

    def explode(**kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(shadow_policy, "record", explode)

    admission = _reserve(input_tokens=10, output_tokens=10)

    assert admission.admitted is True
    assert _decisions(ledger) == []


def test_r04_duplicate_reservation_creates_no_duplicate_decision(ledger, install_policy):
    """A redelivered job resolves to the same reservation and the same verdicts."""

    install_policy(
        _policy(
            _limit("llm_input_tokens", 10_000),
            _limit("llm_output_tokens", 10_000),
        )
    )
    key = "dup-key"

    first = _reserve(input_tokens=10, output_tokens=10, key=key)
    second = _reserve(input_tokens=10, output_tokens=10, key=key)

    assert second.deduplicated is True
    assert second.reservation_id == first.reservation_id
    rows = [row for row in _decisions(ledger) if row["reservation_id"] == first.reservation_id]
    assert len(rows) == 2  # one per dimension, never two per dimension


# --------------------------------------------------------------------------- #
# R5 — what one owner's ledger can guarantee


def test_r05_concurrent_same_user_reservations_do_not_lose_capacity(ledger, install_policy):
    """Eight simultaneous reservations all land: no lost counter update."""

    install_policy(_policy(_limit("llm_input_tokens", 10_000)))
    results: list[bool] = []
    lock = threading.Lock()

    def worker():
        admission = _reserve(input_tokens=10, output_tokens=10)
        with lock:
            results.append(admission.admitted)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    with sqlite3.connect(ledger) as conn:
        rows = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(reserved_total_tokens), 0) FROM ai_reservations"
        ).fetchone()
    assert len(results) == 8 and all(results)
    assert rows[0] == 8
    # 8 × (10 in + 10 out): nothing was dropped by a racing writer.
    assert rows[1] == 8 * 20


# --------------------------------------------------------------------------- #
# R6–R9 — the installation-scoped authority


def test_r06_exactly_one_of_two_competitors_gets_the_last_unit(authority):
    first = authority.admit(
        claim_key="a", dimension="tts_input_characters", amount=400, limit=500, now=NOW
    )
    second = authority.admit(
        claim_key="b", dimension="tts_input_characters", amount=400, limit=500, now=NOW
    )

    assert first.admitted is True
    assert second.admitted is False
    assert second.reason == admission_authority.REASON_EXCEEDED
    assert authority.capacity(dimension="tts_input_characters", now=NOW)["committed"] == 400


def test_r07_multi_process_race_admits_one_claim(tmp_path):
    """Real workers, real processes, one winner. A thread test would not prove this."""

    db = tmp_path / "admission.sqlite3"
    worker = Path(__file__).with_name("_admission_race_worker.py")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")

    processes = [
        subprocess.Popen(
            [
                sys.executable,
                str(worker),
                str(db),
                "llm_input_tokens",
                "100",
                f"race-{index}",
                "60",
                str(NOW),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        for index in range(6)
    ]
    outcomes = []
    for process in processes:
        out, err = process.communicate(timeout=120)
        assert process.returncode == 0, err
        outcomes.append(json.loads(out.strip().splitlines()[-1]))

    winners = [item for item in outcomes if item["admitted"]]
    assert len(winners) == 1, outcomes
    committed = admission_authority.InstallationAdmissionAuthority(db).capacity(
        dimension="llm_input_tokens", now=NOW
    )["committed"]
    assert committed == 60


def test_r08_a_duplicate_claim_never_charges_twice(authority):
    first = authority.admit(
        claim_key="same", dimension="images_requested", amount=1, limit=5, now=NOW
    )
    again = authority.admit(
        claim_key="same", dimension="images_requested", amount=1, limit=5, now=NOW
    )

    assert again.duplicate is True
    assert again.reason == admission_authority.REASON_DUPLICATE
    assert first.committed_after == again.committed_after == 1


def test_r09_a_crashed_claim_is_held_not_released(authority):
    """The crash path must not hand the same capacity to a second request."""

    authority.admit(
        claim_key="crashed", dimension="tts_input_characters", amount=300, limit=500, now=NOW
    )
    held = authority.recover(older_than_seconds=0, now=NOW + 10)
    assert held == 1

    after = authority.capacity(dimension="tts_input_characters", now=NOW + 10)
    assert after["committed"] == 300
    assert after["by_state"]["held"]["claims"] == 1

    # 300 is still occupied, so a second 300 does not fit under 500.
    refused = authority.admit(
        claim_key="next", dimension="tts_input_characters", amount=300, limit=500, now=NOW + 11
    )
    assert refused.admitted is False


# --------------------------------------------------------------------------- #
# R10–R14 — synchronization, idempotency, windows, held capacity


def test_r10_partial_synchronization_is_detected(authority):
    authority.admit(
        claim_key="claimed", dimension="llm_input_tokens", amount=100, limit=1000, now=NOW
    )

    report = admission_authority.reconcile(
        authority=authority,
        dimension="llm_input_tokens",
        ledger_total=40,
        now=NOW,
    )

    assert report["consistent"] is False
    assert report["difference"] == 60
    assert "different files" in report["note"]

    settled = admission_authority.reconcile(
        authority=authority,
        dimension="llm_input_tokens",
        ledger_total=100,
        now=NOW,
    )
    assert settled["consistent"] is True


def test_r11_settlement_and_release_are_idempotent(authority):
    authority.admit(
        claim_key="once", dimension="llm_input_tokens", amount=100, limit=1000, now=NOW
    )

    assert authority.settle("once", amount=80, now=NOW) is True
    assert authority.settle("once", amount=80, now=NOW) is False
    assert authority.release("once") is False  # settled consumption is not reversible
    assert authority.capacity(dimension="llm_input_tokens", now=NOW)["committed"] == 80


def test_r12_utc_hourly_boundary_starts_a_new_window(authority):
    end_of_hour = date_start = 1_800_000_000.0
    start_of_hour = date_start + HOUR

    authority.admit(
        claim_key="h1", dimension="llm_input_tokens", amount=100, limit=100, window="hourly", now=end_of_hour
    )
    next_hour = authority.admit(
        claim_key="h2", dimension="llm_input_tokens", amount=100, limit=100, window="hourly", now=start_of_hour
    )

    assert next_hour.admitted is True
    assert next_hour.window_start != authority.capacity(
        dimension="llm_input_tokens", window="hourly", now=end_of_hour
    )["window_start"]


def test_r13_utc_daily_boundary_starts_a_new_window(authority):
    day_start = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp()
    late = day_start + DAY - 1
    next_day = day_start + DAY

    authority.admit(
        claim_key="d1", dimension="llm_input_tokens", amount=100, limit=100, now=late
    )
    fresh = authority.admit(
        claim_key="d2", dimension="llm_input_tokens", amount=100, limit=100, now=next_day
    )

    assert fresh.admitted is True
    assert fresh.window_start == day_start + DAY


def test_r14_held_capacity_keeps_counting_as_pressure(authority):
    authority.admit(
        claim_key="held", dimension="images_requested", amount=2, limit=3, now=NOW
    )
    authority.recover(older_than_seconds=0, now=NOW + 5)

    capacity = authority.capacity(dimension="images_requested", now=NOW + 6)
    assert capacity["by_state"]["held"]["amount"] == 2

    fits = authority.admit(
        claim_key="one-more", dimension="images_requested", amount=1, limit=3, now=NOW + 7
    )
    assert fits.admitted is True


# --------------------------------------------------------------------------- #
# R15–R19 — units, evidence and ceilings


def test_r15_unknown_usage_is_not_a_measured_zero(ledger, install_policy):
    """A row that never reported usage leaves the window unresolved."""

    # A settled row whose process never received a usage document: it spent real
    # money and the ledger knows how much was charged, not how it split.
    _seed(
        ledger,
        confidence="unknown",
        reported_in=None,
        reported_out=None,
        settled=100,
        status="unknown",
    )
    install_policy(_policy(_limit("llm_input_tokens", 10_000)))

    decisions = _evaluate(
        ledger, usage_policy.UsagePolicy(limits=(_limit("llm_input_tokens", 10_000),))
    )

    assert decisions["llm_input_tokens"]["unsplit"] == 100
    assert decisions["llm_input_tokens"]["verdict"] == shadow_policy.VERDICT_INDETERMINATE
    assert (
        decisions["llm_input_tokens"]["reason_code"]
        == shadow_policy.REASON_UNATTRIBUTABLE_USAGE
    )
    # Nothing is reported as a measured zero: the window is unresolved, not empty.
    assert decisions["llm_input_tokens"]["confirmed"] == 0


def test_r16_estimated_and_confirmed_stay_separate(ledger, install_policy):
    """Provider-reported tokens and a charge with no usage document never merge."""

    _seed(ledger, confidence="reported", reported_in=100, reported_out=50, settled=150)
    _seed(ledger, confidence="estimated", reported_in=None, reported_out=None, settled=40)

    decisions = _evaluate(
        ledger, usage_policy.UsagePolicy(limits=(_limit("llm_input_tokens", 10_000),))
    )

    row = decisions["llm_input_tokens"]
    assert row["confirmed"] == 100
    # A language-model charge with no split is carried as unsplit, not divided
    # between input and output by guesswork — and not folded into confirmed.
    assert row["unsplit"] == 40
    assert row["verdict"] == shadow_policy.VERDICT_INDETERMINATE


def test_r17_images_are_counted_in_image_units(ledger, install_policy):
    install_policy(_policy(_limit("images_requested", 5, scope="user")))

    _reserve(capability="imagegen", input_tokens=0, output_tokens=0, units={"images": 2})

    rows = _decisions(ledger)
    assert {row["dimension"] for row in rows} == {"images_requested"}
    assert rows[0]["unit"] == "images"
    # The native key is the media accounting unit name (``images``), never a
    # synthesised token count.
    assert rows[0]["proposed"] == 2
    # No token dimension was invented for a media dispatch.
    assert all("tokens" not in row["dimension"] for row in rows)


def test_r18_video_jobs_use_job_units(ledger, install_policy):
    install_policy(_policy(_limit("video_jobs_submitted", 1, scope="user")))

    _reserve(capability="videogen", input_tokens=0, output_tokens=0, units={"video_jobs": 1})

    rows = _decisions(ledger)
    assert {row["dimension"] for row in rows} == {"video_jobs_submitted"}
    assert rows[0]["unit"] == "video_jobs"
    assert rows[0]["proposed"] == 1


def test_r19_derived_tts_units_are_not_enforceable(ledger, install_policy):
    install_policy(
        _policy(
            _limit("tts_audio_tokens", 1000, scope="user"),
            _limit("tts_audio_seconds", 60, scope="user"),
        )
    )

    _reserve(capability="narration", input_tokens=0, output_tokens=0, units={"tts_input_characters": 120})

    rows = {row["dimension"]: row for row in _decisions(ledger)}
    # Tokens are *derived* from the measured duration, so they are reported and
    # never enforced.
    assert rows["tts_audio_tokens"]["verdict"] == shadow_policy.VERDICT_NOT_ENFORCEABLE
    assert rows["tts_audio_tokens"]["enforcement_eligible"] == 0
    assert rows["tts_audio_tokens"]["projected"] is None
    # Duration is measured from the bytes that came back — a real number, but
    # still unknowable before the provider runs, so there is no projection.
    assert rows["tts_audio_seconds"]["verdict"] == shadow_policy.VERDICT_INDETERMINATE
    assert rows["tts_audio_seconds"]["reason_code"] == shadow_policy.REASON_NO_REQUESTED_BOUND
    assert rows["tts_audio_seconds"]["projected"] is None


# --------------------------------------------------------------------------- #
# R20–R23 — Narration's existing ceiling and copy


def test_r20_narration_usd_budget_still_blocks_before_sending():
    import asyncio

    from deeptutor.services.narration.contract import NarrationError
    from deeptutor.services.narration.service import NarrationBudget, NarrationService
    from tests.services.test_narration_service import CountingProvider, _request

    unapproved = CountingProvider()
    with pytest.raises(NarrationError) as caught:
        asyncio.run(NarrationService(unapproved, budget=NarrationBudget(max_usd=None)).synthesize(_request()))
    assert caught.value.code == "budget_unconfigured"
    assert unapproved.calls == 0

    tiny = CountingProvider()
    with pytest.raises(NarrationError) as caught:
        asyncio.run(
            NarrationService(tiny, budget=NarrationBudget(max_usd=0.0000001)).synthesize(_request())
        )
    assert caught.value.code == "budget_exceeded"
    assert tiny.calls == 0


def test_r21_a_narration_request_is_charged_exactly_once(tmp_path):
    import asyncio

    from deeptutor.services.narration.cache import NarrationCache
    from deeptutor.services.narration.service import NarrationBudget, NarrationService
    from tests.services.test_narration_service import CountingProvider, _request

    provider = CountingProvider()
    budget = NarrationBudget(max_usd=1.0)
    service = NarrationService(provider, cache=NarrationCache(tmp_path), budget=budget)

    asyncio.run(service.synthesize(_request()))
    asyncio.run(service.synthesize(_request()))  # served from cache

    assert provider.calls == 1
    assert budget.requests == 1
    assert budget.characters == len("سلام دنیا")


def test_r22_narration_eligibility_gate_is_unchanged():
    """A provider with recorded restrictions and no determination stays blocked."""

    from deeptutor.services.narration import eligibility

    gemini = eligibility.determination_for("google_gemini_tts", {})
    assert gemini.eligible is False
    assert gemini.reason_key in {
        "providerEligibilityUnresolved",
        "providerEligibilityProhibited",
    }

    # Azure has no outstanding audience determination, which is a different
    # statement from "its terms are unconstrained".
    azure = eligibility.determination_for("azure_speech", {})
    assert azure.reason_key == ""


def test_r23_every_rendered_eligibility_reason_resolves_in_supported_locales():
    """The six strings C9 reported missing must exist wherever this section renders."""

    import re

    web = REPO_ROOT / "web"
    source = (web / "features/settings/sections/NarrationProvidersSettingsSection.tsx").read_text(
        encoding="utf-8"
    )
    block = source.split("const REASON_COPY")[1].split("};")[0]
    pairs = re.findall(r'(\w+):\s*"([^"]+)"', block)
    assert len(pairs) == 8

    for locale in ("en", "de", "de-AT", "fa-IR", "zh", "uk", "pl", "fr"):
        bundle = json.loads((web / "locales" / locale / "app.json").read_text(encoding="utf-8"))
        missing = [name for name, text in pairs if text not in bundle]
        assert missing == [], f"{locale} renders raw keys for {missing}"

    # German and Persian must be translations, not the English source repeated.
    german = json.loads((web / "locales/de/app.json").read_text(encoding="utf-8"))
    persian = json.loads((web / "locales/fa-IR/app.json").read_text(encoding="utf-8"))
    assert german["The provider is switched off on this server."] != (
        "The provider is switched off on this server."
    )
    assert persian["This route is turned off."] != "This route is turned off."

    # The C10 diagnostic strings have the same requirement: a key that renders
    # nowhere is a key an administrator reads as `Non-atomic across owners`.
    card = (
        "This user",
        "Installation",
        "Reservations",
        "Non-atomic across owners",
        "An installation-wide verdict is a report across independent per-owner "
        "databases, not an atomic installation-wide admission.",
    )
    for locale in ("en", "de", "de-AT", "fa-IR", "zh", "uk", "pl", "fr"):
        bundle = json.loads((web / "locales" / locale / "app.json").read_text(encoding="utf-8"))
        assert [key for key in card if key not in bundle] == [], locale


# --------------------------------------------------------------------------- #
# R24–R30 — scope, guarantees and transport


def test_r24_one_owner_cannot_read_another_owners_decisions(tmp_path, install_policy):
    install_policy(_policy(_limit("llm_input_tokens", 1000)))

    first = tmp_path / "a" / "usage.sqlite3"
    second = tmp_path / "b" / "usage.sqlite3"
    for path in (first, second):
        path.parent.mkdir(parents=True, exist_ok=True)
        reservations.ensure_schema(path)
        shadow_policy.record(
            path=path,
            reservation_id=f"res_{uuid.uuid4().hex}",
            decisions=[
                {
                    "dimension": "llm_input_tokens",
                    "unit": "tokens",
                    "verdict": shadow_policy.VERDICT_WOULD_ADMIT,
                    "reason_code": shadow_policy.REASON_WITHIN_THRESHOLD,
                    "window": "daily",
                    "window_start_epoch": NOW - 60,
                    "window_end_epoch": NOW,
                    "scope": "user",
                    "threshold": 1000,
                    "proposed": 10,
                    "confirmed": 0,
                    "estimated": 0,
                    "reserved": 0,
                    "held_conservative": 0,
                    "unsplit": 0,
                    "projected": 10,
                    "enforcement_eligible": True,
                    "atomic_across_owners": True,
                    "capability": "chat",
                }
            ],
            now=NOW,
        )

    alone = shadow_policy.summary(ledgers=[first], since=LIVE - DAY)
    assert alone["evaluations"] == 1
    assert {row["capability"] for row in alone["recent"]} == {"chat"}


def test_r25_administrator_diagnostics_expose_the_atomicity_limit(tmp_path, install_policy):
    shared = tmp_path / "a" / "usage.sqlite3"
    other = tmp_path / "b" / "usage.sqlite3"
    for path in (shared, other):
        path.parent.mkdir(parents=True, exist_ok=True)
        reservations.ensure_schema(path)
    _seed(shared, reported_in=100, reported_out=50, settled=150)
    _seed(other, reported_in=100, reported_out=50, settled=150, user_id="u_b")

    policy = usage_policy.UsagePolicy(limits=(_limit("llm_input_tokens", 1000, scope="installation"),))
    decisions = shadow_policy.decide(
        capability="chat",
        now=LIVE,
        owner_ledgers=[shared],
        installation_ledgers=lambda: [shared, other],
        policy=policy,
        bound_input=10,
        bound_output=10,
        owner_id="u_a",
    )
    assert decisions[0]["atomic_across_owners"] is False
    assert decisions[0]["contributing"]["count"] == 2

    shadow_policy.record(
        path=shared,
        reservation_id="res_install",
        decisions=decisions,
        installation_scope="install-1",
        user_id="u_a",
        now=LIVE,
    )
    report = shadow_policy.summary(ledgers=[shared], since=LIVE - DAY)
    assert report["atomic_across_owners"] is False
    assert report["non_atomic_evaluations"] == 1
    assert report["recent"][0]["atomic_across_owners"] is False
    assert report["recent"][0]["contributing"]["count"] == 2


def test_r25b_a_user_limit_stays_user_when_another_limit_is_installation_wide(
    ledger, install_policy
):
    """One installation-wide dimension must not relabel the user-scoped ones.

    The scope of a verdict says which ledger its numbers came from. Inheriting
    "installation" from a sibling limit would tell an administrator that a
    per-user threshold was computed across every account.
    """

    install_policy(
        _policy(
            _limit("llm_input_tokens", 1_000_000, scope="installation"),
            _limit("llm_output_tokens", 1000, scope="user"),
        )
    )

    _reserve(input_tokens=10, output_tokens=10)

    rows = {row["dimension"]: row for row in _decisions(ledger)}
    assert rows["llm_input_tokens"]["scope"] == "installation"
    assert rows["llm_input_tokens"]["atomic_across_owners"] == 0
    assert rows["llm_output_tokens"]["scope"] == "user"
    assert rows["llm_output_tokens"]["atomic_across_owners"] == 1


def test_r26_an_unknown_unit_never_produces_a_spending_guarantee(ledger, install_policy):
    install_policy(_policy(_limit("tts_audio_tokens", 1000, scope="user")))

    _reserve(capability="narration", input_tokens=0, output_tokens=0, units={"tts_input_characters": 50})

    row = _decisions(ledger)[0]
    assert row["projected"] is None
    assert row["enforcement_eligible"] == 0
    assert shadow_policy.DIMENSIONS["tts_audio_tokens"].evidence == "derived"


def test_r27_an_enforced_policy_is_still_rejected():
    with pytest.raises(ValueError) as caught:
        usage_policy.UsagePolicy.from_mapping({"version": 1, "mode": "enforced", "limits": []})
    assert "only audit_only may be configured" in str(caught.value)

    assert usage_policy.ALLOWED_MODES == ("audit_only",)


def test_r28_a_late_settlement_still_moves_no_tokens_between_windows(ledger, install_policy):
    """The existing reconciliation safeguard: consumption follows dispatch time."""

    from deeptutor.services.llm import usage_reporting

    install_policy(_policy(_limit("llm_input_tokens", 10_000)))
    old = _seed(
        ledger,
        created_at=LIVE - 2 * DAY,
        reported_in=100,
        reported_out=50,
        settled=150,
    )
    with sqlite3.connect(ledger) as conn:
        conn.execute(
            "UPDATE ai_reservations SET settled_at = ? WHERE reservation_id = ?",
            (LIVE - 60, old),
        )
        conn.commit()

    report = usage_reporting.summary(
        usage_reporting.ReportRequest(
            window=usage_reporting.UsageWindow("today", LIVE - DAY, LIVE + DAY),
            ledgers=(usage_reporting.LedgerFile("u_a", ledger),),
        )
    )

    # The dispatch is two days old, so it contributes nothing to today.
    assert report["sampled_requests"] == 0
    # ... and its settlement is still visible as a diagnostic, which is the whole
    # point of counting settlements separately.
    assert report["settlement"]["requests_settled_in_window"] == 1


def test_r29_media_and_embedding_accounting_keep_their_units(ledger, install_policy):
    from deeptutor.services import media_accounting
    from deeptutor.services.embedding import accounting as embedding_accounting

    media_accounting.ensure_schema()
    install_policy(
        _policy(
            _limit("images_requested", 5, scope="user"),
            _limit("embedding_input_tokens", 10_000, scope="user"),
        )
    )

    dispatch = media_accounting.begin_media_dispatch(
        capability="imagegen",
        modality="image",
        provider="openai",
        model="gpt-image-1",
        operation="generate",
        unit_name="images",
        units_requested=1,
    )
    assert dispatch is not None

    with sqlite3.connect(ledger) as conn:
        tokens = conn.execute(
            "SELECT reserved_total_tokens FROM ai_reservations WHERE reservation_id = ?",
            (dispatch.reservation_id,),
        ).fetchone()[0]
    assert tokens == 0  # a media dispatch reserves no tokens at all

    embedding = _reserve(capability="embedding", input_tokens=40, output_tokens=0)
    assert embedding.admitted is True
    dimensions = {row["dimension"] for row in _decisions(ledger)}
    assert "embedding_input_tokens" in dimensions
    assert "images_requested" in dimensions


def test_r30_nothing_in_this_phase_can_reach_a_provider(ledger, install_policy, monkeypatch):
    """No socket is opened by any accounting or policy path."""

    import socket

    install_policy(
        _policy(
            _limit("llm_input_tokens", 10_000),
            _limit("llm_output_tokens", 10_000),
        )
    )

    def refuse(*args, **kwargs):
        raise AssertionError("a policy or accounting path tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)

    admission = _reserve(input_tokens=10, output_tokens=10)
    assert admission.admitted is True
    assert len(_decisions(ledger)) == 2

    authority = admission_authority.InstallationAdmissionAuthority(ledger.with_name("adm.sqlite3"))
    assert authority.admit(
        claim_key="no-network", dimension="images_requested", amount=1, limit=2, now=NOW
    ).admitted
