"""Shadow quota evaluation at real dispatch boundaries (C9).

The question this subsystem answers is narrow and important: *given the ledger as
it stands and this request's own claim, would an admission gate let it through?*
Every verdict here is recorded and none of them refuses anything — a shadow
result that could reject a request would be enforcement wearing a different name.

Cases are named for the phase matrix (S1–S30). Every number comes from a
deterministic fixture with an injected clock; no provider is contacted and no
real usage is claimed.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
import uuid

import pytest

from deeptutor.services import media_accounting
from deeptutor.services.llm import reservations, shadow_policy, usage_policy, usage_reporting
from deeptutor.services.narration import accounting as narration_accounting

#: A clock that is deliberately mid-hour and mid-day: an exact boundary would
#: move seeded rows into a neighbouring window and prove nothing.
NOW = 1_800_000_000.0 + 1800.0
DAY = 86_400.0
HOUR = 3600.0


def _iso(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat()


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "usage.sqlite3"
    reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    monkeypatch.setattr(reservations, "load_policy", lambda: reservations.AdmissionPolicy())
    # ``media_accounting`` opens the owner's ledger through ``reservations``, so
    # patching the ledger path is enough for it to land in this tmp file.
    media_accounting.ensure_schema()
    return path


@pytest.fixture
def install_policy(monkeypatch):
    """Install the *usage* policy the shadow evaluator reads."""

    def install(policy):
        monkeypatch.setattr(usage_policy, "load_policy", lambda: policy)
        return policy

    return install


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
    created_at: float = NOW - 60,
    reported_in: int | None = 100,
    reported_out: int | None = 50,
    settled: int | None = 150,
    reserved_in: int = 0,
    reserved_out: int = 0,
    user_id: str = "u_a",
) -> str:
    """Insert one reservation row with exact, controlled accounting fields."""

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


def _reserve_chat(
    *,
    capability: str = "chat",
    input_tokens: int = 100,
    output_tokens: int | None = 200,
    model: str = "gpt-4o-mini",
    key: str = "",
    units: dict[str, float] | None = None,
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
    return reservations.reserve(request)


def _decisions(path, limit: int = 500) -> list[dict]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        found = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='ai_shadow_decisions'"
        ).fetchone()
        if not found:
            return []
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM ai_shadow_decisions ORDER BY created_at LIMIT ?", (limit,)
            )
        ]


def _by_dimension(items: list[dict]) -> dict[str, dict]:
    return {item["dimension"]: item for item in items}


def _evaluate(path, policy, *, capability="chat", now=NOW, **kwargs):
    return _by_dimension(
        shadow_policy.decide(
            capability=capability,
            now=now,
            owner_ledgers=[path],
            policy=policy,
            **kwargs,
        )
    )


# --------------------------------------------------------------------------- #
# S1, S2 — recorded at dispatch, and never blocking


def test_s1_policy_snapshot_is_captured_for_a_billable_dispatch(ledger, install_policy):
    install_policy(_policy(_limit("llm_output_tokens", 10_000.0)))
    admission = _reserve_chat()
    assert admission.admitted is True

    rows = _decisions(ledger)
    assert rows, "a billable dispatch must record how a gate would have judged it"
    output = next(row for row in rows if row["dimension"] == "llm_output_tokens")
    assert output["policy_version"] == usage_policy.POLICY_VERSION
    assert output["verdict"] == shadow_policy.VERDICT_WOULD_ADMIT
    assert output["enforced"] == 0
    assert output["threshold"] == 10_000.0
    assert output["proposed"] == 200.0
    assert output["reservation_id"] == admission.reservation_id


def test_s2_shadow_evaluation_never_rejects_an_otherwise_permitted_request(
    ledger, install_policy
):
    """The whole point: a crossed threshold is recorded, not enforced."""

    install_policy(_policy(_limit("llm_output_tokens", 1.0)))
    admission = _reserve_chat(output_tokens=5000)

    assert admission.admitted is True
    assert reservation_rows(ledger) == 1
    output = _by_dimension(_decisions(ledger))["llm_output_tokens"]
    assert output["verdict"] == shadow_policy.VERDICT_WOULD_DENY
    assert output["reason_code"] == shadow_policy.REASON_PROJECTED_OVER
    assert output["enforced"] == 0


def reservation_rows(path) -> int:
    with sqlite3.connect(path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM ai_reservations").fetchone()[0])


# --------------------------------------------------------------------------- #
# S3, S4 — fixed UTC windows


def test_s3_per_user_hourly_window_counts_only_the_current_hour(ledger):
    _seed(ledger, created_at=NOW - 60, reported_out=50)
    _seed(ledger, created_at=NOW - HOUR - 60, reported_out=999)

    buckets, (start, end) = shadow_policy.aggregate(
        ledgers=[ledger], dimensions=["llm_output_tokens"], window="hourly", now=NOW
    )
    assert buckets["llm_output_tokens"].confirmed == 50.0
    assert end - start == HOUR
    assert start == (NOW // HOUR) * HOUR


def test_s4_per_user_daily_window_is_the_utc_calendar_day(ledger):
    midnight = usage_policy.window_bounds("daily", NOW)[0]
    _seed(ledger, created_at=midnight + 5, reported_out=40)
    _seed(ledger, created_at=midnight - 5, reported_out=500)

    buckets, (start, end) = shadow_policy.aggregate(
        ledgers=[ledger], dimensions=["llm_output_tokens"], window="daily", now=NOW
    )
    assert start == midnight
    assert end - start == DAY
    assert buckets["llm_output_tokens"].confirmed == 40.0
    assert _iso(start).endswith("+00:00")


# --------------------------------------------------------------------------- #
# S5, S6 — installation scope versus one owner


def test_s5_installation_scope_aggregates_every_owner_ledger(ledger, tmp_path, monkeypatch):
    second = tmp_path / "usage_b.sqlite3"
    reservations.ensure_schema(second)
    _seed(ledger, reported_out=70, user_id="u_a")
    _seed(second, reported_out=30, user_id="u_b")

    decision = shadow_policy.decide(
        capability="chat",
        now=NOW,
        owner_ledgers=[ledger],
        installation_ledgers=lambda: [ledger, second],
        policy=_policy(_limit("llm_output_tokens", 1000.0, scope="installation")),
        bound_input=10,
        bound_output=20,
    )[0]
    assert decision["confirmed"] == 100.0
    assert decision["scope"] == "installation"
    # Not atomic: independent SQLite files cannot give one atomic admission.
    assert decision["atomic_across_owners"] is False


def test_s6_two_concurrent_users_are_represented_separately(ledger, tmp_path):
    second = tmp_path / "usage_b.sqlite3"
    reservations.ensure_schema(second)
    _seed(ledger, reported_out=70, user_id="u_a")
    _seed(second, reported_out=30, user_id="u_b")

    own = shadow_policy.decide(
        capability="chat",
        now=NOW,
        owner_ledgers=[ledger],
        policy=_policy(_limit("llm_output_tokens", 1000.0)),
        bound_output=20,
    )[0]
    every = shadow_policy.decide(
        capability="chat",
        now=NOW,
        owner_ledgers=[ledger],
        installation_ledgers=lambda: [ledger, second],
        policy=_policy(_limit("llm_output_tokens", 1000.0, scope="installation")),
        bound_output=20,
    )[0]
    assert own["confirmed"] == 70.0
    assert every["confirmed"] == 100.0
    assert own["scope"] == "user"


# --------------------------------------------------------------------------- #
# S7 — concurrent writers


def test_s7_concurrent_recording_does_not_corrupt_the_ledger(ledger):
    decisions = [
        {
            "dimension": "llm_output_tokens",
            "unit": "tokens",
            "capability": "chat",
            "policy_version": 1,
            "window": "hourly",
            "window_start_epoch": NOW,
            "window_end_epoch": NOW + HOUR,
            "scope": "user",
            "threshold": 10.0,
            "proposed": 1.0,
            "verdict": shadow_policy.VERDICT_WOULD_ADMIT,
            "reason_code": shadow_policy.REASON_WITHIN_THRESHOLD,
            "enforcement_eligible": True,
            "projected": 1.0,
        }
    ]
    errors: list[BaseException] = []

    def write(index: int) -> None:
        try:
            shadow_policy.record(
                path=ledger,
                reservation_id=f"res_thread_{index}",
                decisions=decisions,
                capability="chat",
            )
        except BaseException as exc:  # pragma: no cover - failure path
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    rows = _decisions(ledger)
    assert len(rows) == 8
    assert len({row["reservation_id"] for row in rows}) == 8


# --------------------------------------------------------------------------- #
# S8, S9, S10 — the projection formula


def test_s8_confirmed_and_outstanding_usage_is_not_double_counted(ledger):
    _seed(ledger, reported_out=10, confidence="reported")
    _seed(ledger, state="reserved", status="reserved", confidence="reserved",
          reported_in=None, reported_out=None, settled=None, reserved_in=5, reserved_out=95)

    decision = _evaluate(
        ledger, _policy(_limit("llm_output_tokens", 1000.0, window="hourly")),
        bound_input=20, bound_output=100,
    )["llm_output_tokens"]
    assert decision["confirmed"] == 10.0
    assert decision["reserved"] == 95.0
    assert decision["projected"] == 10.0 + 95.0 + 100.0


def test_s8_own_reservation_is_excluded_from_its_own_projection(ledger):
    own = _seed(ledger, state="reserved", status="reserved", confidence="reserved",
                reported_in=None, reported_out=None, settled=None,
                reserved_in=100, reserved_out=400)

    decision = _by_dimension(
        shadow_policy.decide(
            capability="chat",
            now=NOW,
            owner_ledgers=[ledger],
            policy=_policy(_limit("llm_output_tokens", 1000.0, window="hourly")),
            bound_output=400,
            exclude=[own],
        )
    )["llm_output_tokens"]
    assert decision["reserved"] == 0.0
    assert decision["projected"] == 400.0


def test_s9_conservative_holds_stay_visible_and_force_indeterminate(ledger):
    _seed(ledger, state="held_conservative", status="timed_out", confidence="unknown",
          reported_in=None, reported_out=None, settled=250)

    decision = _evaluate(
        ledger, _policy(_limit("llm_output_tokens", 1000.0, window="hourly")),
        bound_output=10,
    )["llm_output_tokens"]
    # A held row records one total and no split, so it cannot be attributed to
    # the input or the output dimension without inventing a division.
    assert decision["unsplit"] == 250.0
    assert decision["verdict"] == shadow_policy.VERDICT_INDETERMINATE
    assert decision["reason_code"] == shadow_policy.REASON_UNATTRIBUTABLE_USAGE


def test_s10_released_capacity_is_not_treated_as_spent(ledger):
    _seed(ledger, state="released", status="failed_before_dispatch", confidence="absent",
          reported_in=None, reported_out=None, settled=0)

    decision = _evaluate(
        ledger, _policy(_limit("llm_output_tokens", 100.0, window="hourly")),
        bound_output=10,
    )["llm_output_tokens"]
    assert decision["confirmed"] == 0.0
    assert decision["estimated"] == 0.0
    assert decision["held_conservative"] == 0.0
    assert decision["projected"] == 10.0
    assert decision["verdict"] == shadow_policy.VERDICT_WOULD_ADMIT


# --------------------------------------------------------------------------- #
# S11 — window assignment is the reservation window


def test_s11_cross_midnight_settlement_uses_the_reservation_window(ledger):
    midnight = usage_policy.window_bounds("daily", NOW)[0]
    # Reserved at 23:59:50Z, settled at 00:00:20Z the next day.
    reserved_at = midnight - 10
    _seed(ledger, created_at=reserved_at, reported_out=80)

    previous, (start, _end) = shadow_policy.aggregate(
        ledgers=[ledger],
        dimensions=["llm_output_tokens"],
        window="daily",
        now=midnight - 5,
    )
    following, (next_start, _next_end) = shadow_policy.aggregate(
        ledgers=[ledger],
        dimensions=["llm_output_tokens"],
        window="daily",
        now=midnight + 20,
    )
    assert previous["llm_output_tokens"].confirmed == 80.0
    assert start == midnight - DAY
    assert following["llm_output_tokens"].confirmed == 0.0
    assert next_start == midnight


# --------------------------------------------------------------------------- #
# S12, S13 — no verified unit, no defensible number


def test_s12_an_unlabelled_capability_is_still_token_metered(ledger):
    """A chat dispatch with no capability label still spends tokens.

    Calling it "unsupported" would hide real consumption behind an ineligible
    verdict, so the mapping defaults to the language-model dimensions.
    """

    decisions = shadow_policy.decide(
        capability="",
        now=NOW,
        owner_ledgers=[ledger],
        policy=_policy(_limit("llm_output_tokens", 10.0)),
        provider="openai",
        model="gpt-4o-mini",
        bound_input=10,
        bound_output=5,
    )
    assert [item["dimension"] for item in decisions] == ["llm_output_tokens"]
    assert decisions[0]["verdict"] == shadow_policy.VERDICT_WOULD_ADMIT
    assert decisions[0]["enforced"] is False


def test_s12_an_image_dispatch_is_never_judged_against_a_token_threshold(ledger):
    """A configured token limit says nothing about an image, so it decides nothing."""

    decisions = shadow_policy.decide(
        capability="imagegen",
        now=NOW,
        owner_ledgers=[ledger],
        policy=_policy(
            _limit("llm_output_tokens", 10.0), _limit("images_requested", 5.0)
        ),
        units={"images": 1.0},
    )
    assert [item["dimension"] for item in decisions] == ["images_requested"]


def test_s13_unknown_usage_is_indeterminate_not_zero(ledger):
    # A completed call that reported nothing, plus a request with no output cap.
    _seed(ledger, confidence="estimated", reported_in=None, reported_out=None, settled=300)
    decision = _evaluate(
        ledger, _policy(_limit("llm_output_tokens", 10_000.0, window="hourly")),
        bound_output=10,
    )["llm_output_tokens"]
    assert decision["verdict"] == shadow_policy.VERDICT_INDETERMINATE

    unbounded = _evaluate(
        ledger, _policy(_limit("llm_output_tokens", 10_000.0, window="daily")),
        bound_output=None,
    )["llm_output_tokens"]
    assert unbounded["verdict"] == shadow_policy.VERDICT_INDETERMINATE
    assert unbounded["reason_code"] == shadow_policy.REASON_UNBOUNDED_REQUEST
    assert unbounded["projected"] is None


# --------------------------------------------------------------------------- #
# S14, S15, S16, S17 — native units per capability


def test_s14_zero_token_image_request_uses_image_units(ledger, install_policy):
    install_policy(_policy(_limit("images_requested", 3.0)))
    dispatch = media_accounting.begin_media_dispatch(
        capability="imagegen",
        modality="image",
        provider="openai",
        model="dall-e-3",
        operation="generate",
        unit_name="images",
        units_requested=2.0,
    )
    assert dispatch.tracked

    rows = _by_dimension(_decisions(ledger))
    assert set(rows) == {"images_requested"}
    assert rows["images_requested"]["proposed"] == 2.0
    assert rows["images_requested"]["unit"] == "images"
    with sqlite3.connect(ledger) as conn:
        reserved = conn.execute(
            "SELECT reserved_total_tokens FROM ai_reservations WHERE reservation_id = ?",
            (dispatch.reservation_id,),
        ).fetchone()[0]
    assert reserved == 0, "an image is not a token and must not be reserved as one"


def test_s15_zero_token_video_request_uses_job_units(ledger, install_policy):
    install_policy(_policy(_limit("video_jobs_submitted", 1.0)))
    dispatch = media_accounting.begin_media_dispatch(
        capability="videogen",
        modality="video",
        provider="openai",
        model="sora",
        operation="submit",
        unit_name="video_jobs",
        units_requested=1.0,
    )
    assert dispatch.tracked
    row = _by_dimension(_decisions(ledger))["video_jobs_submitted"]
    assert row["proposed"] == 1.0
    assert row["verdict"] == shadow_policy.VERDICT_WOULD_ADMIT


def test_s16_narration_uses_native_speech_dimensions(ledger, install_policy):
    install_policy(
        _policy(
            _limit("tts_input_characters", 5000.0),
            _limit("tts_audio_seconds", 60.0),
            _limit("tts_audio_tokens", 1500.0),
            _limit("tts_input_tokens", 1000.0),
        )
    )
    dispatch = narration_accounting.begin_narration_dispatch(
        provider="azure_speech",
        model="neural-standard",
        voice="fa-IR-DilaraNeural",
        characters=240,
        text="سلام دنیا",
        locale="fa-IR",
    )
    assert dispatch.tracked

    rows = _by_dimension(_decisions(ledger))
    assert rows["tts_input_characters"]["proposed"] == 240.0
    assert rows["tts_input_characters"]["unit"] == "characters"
    assert rows["tts_input_characters"]["verdict"] == shadow_policy.VERDICT_WOULD_ADMIT
    # Audio seconds cannot be bounded before the audio exists.
    assert rows["tts_audio_seconds"]["verdict"] == shadow_policy.VERDICT_INDETERMINATE
    assert rows["tts_audio_seconds"]["reason_code"] == shadow_policy.REASON_NO_REQUESTED_BOUND
    with sqlite3.connect(ledger) as conn:
        reserved = conn.execute(
            "SELECT reserved_total_tokens FROM ai_reservations WHERE reservation_id = ?",
            (dispatch.reservation_id,),
        ).fetchone()[0]
    assert reserved == 0


def test_s17_derived_speech_units_remain_non_enforceable(ledger, install_policy):
    install_policy(_policy(_limit("tts_audio_tokens", 1000.0), _limit("tts_input_tokens", 900.0)))
    narration_accounting.begin_narration_dispatch(
        provider="gemini_tts",
        model="gemini-2.5-flash-preview-tts",
        voice="Kore",
        characters=100,
        text="hello",
        locale="en-US",
    )
    rows = _by_dimension(_decisions(ledger))
    for dimension in ("tts_audio_tokens", "tts_input_tokens"):
        assert rows[dimension]["verdict"] == shadow_policy.VERDICT_NOT_ENFORCEABLE
        assert rows[dimension]["reason_code"] == shadow_policy.REASON_DERIVED
        assert rows[dimension]["enforcement_eligible"] == 0


# --------------------------------------------------------------------------- #
# S18 — operations with no identity


def test_s18_unowned_operation_is_classified_installation_scope(
    ledger, monkeypatch, install_policy
):
    """A startup or maintenance job has no account; it is not credited to one."""

    install_policy(_policy(_limit("llm_output_tokens", 1000.0)))
    monkeypatch.setattr(
        reservations, "_owner", lambda: (reservations.UNOWNED_OWNER, "install-1")
    )
    admission = _reserve_chat(output_tokens=10)
    assert admission.admitted is True

    with sqlite3.connect(ledger) as conn:
        owner, scope = conn.execute(
            "SELECT user_id, scope FROM ai_shadow_decisions WHERE reservation_id = ?",
            (admission.reservation_id,),
        ).fetchone()
    assert owner == reservations.UNOWNED_OWNER
    assert scope == "installation"


# --------------------------------------------------------------------------- #
# S19, S20 — one decision per dispatch; the next dispatch sees a new policy


def test_s19_duplicate_invocation_does_not_create_duplicate_decisions(ledger, install_policy):
    install_policy(_policy(_limit("llm_output_tokens", 10_000.0)))
    key = "same-logical-request"
    first = _reserve_chat(key=key)
    second = _reserve_chat(key=key)

    assert second.deduplicated is True
    assert second.reservation_id == first.reservation_id
    rows = [row for row in _decisions(ledger) if row["dimension"] == "llm_output_tokens"]
    assert len(rows) == 1


def test_s20_a_policy_change_applies_to_the_next_invocation(ledger, install_policy):
    install_policy(_policy(_limit("llm_output_tokens", 5000.0)))
    _reserve_chat(key="first")
    install_policy(_policy(_limit("llm_output_tokens", 50.0)))
    _reserve_chat(key="second")

    rows = [
        row for row in _decisions(ledger) if row["dimension"] == "llm_output_tokens"
    ]
    assert [row["threshold"] for row in rows] == [5000.0, 50.0]
    assert rows[1]["verdict"] == shadow_policy.VERDICT_WOULD_DENY
    assert rows[0]["verdict"] == shadow_policy.VERDICT_WOULD_ADMIT


# --------------------------------------------------------------------------- #
# S21 — a malformed policy does not degrade into a wrong answer


def test_s21_malformed_policy_fails_validation_without_unsafe_fallback(ledger):
    with pytest.raises(ValueError):
        usage_policy.UsagePolicy.from_mapping({"version": 1, "mode": "enforced"})
    with pytest.raises(ValueError):
        usage_policy.UsagePolicy.from_mapping(
            {"version": 1, "limits": [{"dimension": "unicorns", "limit": 5}]}
        )
    with pytest.raises(ValueError):
        usage_policy.UsagePolicy.from_mapping(
            {"version": 1, "limits": [{"dimension": "llm_input_tokens", "limit": -1}]}
        )
    # An unconfigured policy produces no decisions at all: nothing is compared,
    # so nothing can be read as compliance.
    assert (
        shadow_policy.decide(
            capability="chat", now=NOW, owner_ledgers=[ledger], policy=usage_policy.UsagePolicy()
        )
        == []
    )


# --------------------------------------------------------------------------- #
# S22, S23 — existing reservation behaviour is untouched


def test_s22_retry_and_cancellation_paths_are_unchanged(ledger, install_policy):
    install_policy(_policy(_limit("llm_output_tokens", 1.0)))
    first = _reserve_chat(key="retry-me")
    again = _reserve_chat(key="retry-me")
    assert again.deduplicated is True
    assert again.admitted is True
    assert again.reason == "duplicate_idempotency_key"
    # A shadow denial never appears in the admission reason.
    assert "shadow" not in (first.reason or "")


def test_s23_settlement_and_recovery_still_work_with_shadow_recording(ledger, install_policy):
    install_policy(_policy(_limit("llm_output_tokens", 10_000.0)))
    admission = _reserve_chat(output_tokens=50)
    assert reservations.settle(
        admission.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=10, output_tokens=20, total_tokens=30),
    )
    with sqlite3.connect(ledger) as conn:
        state, settled = conn.execute(
            "SELECT reservation_state, settled_tokens FROM ai_reservations"
            " WHERE reservation_id = ?",
            (admission.reservation_id,),
        ).fetchone()
    assert state == "settled"
    assert settled == 30
    # A second settlement is still a no-op.
    assert (
        reservations.settle(admission.reservation_id, status="completed") is False
    )


# --------------------------------------------------------------------------- #
# S24, S25 — who may read which decisions


def test_s24_learner_scope_reads_only_their_own_decisions(ledger, tmp_path):
    other = tmp_path / "usage_b.sqlite3"
    reservations.ensure_schema(other)
    decision = {
        "dimension": "llm_output_tokens",
        "unit": "tokens",
        "capability": "chat",
        "policy_version": 1,
        "window": "hourly",
        "window_start_epoch": NOW,
        "window_end_epoch": NOW + HOUR,
        "scope": "user",
        "threshold": 10.0,
        "proposed": 1.0,
        "verdict": shadow_policy.VERDICT_WOULD_DENY,
        "reason_code": shadow_policy.REASON_PROJECTED_OVER,
        "enforcement_eligible": True,
        "projected": 11.0,
    }
    shadow_policy.record(
        path=other, reservation_id="res_other", decisions=[decision], now=NOW
    )

    own = shadow_policy.summary(ledgers=[ledger], since=NOW - DAY)
    every = shadow_policy.summary(ledgers=[ledger, other], since=NOW - DAY)
    assert own["evaluations"] == 0
    assert every["would_deny"] == 1
    assert every["enforced"] is False


def test_s25_administrator_sees_installation_wide_counts(ledger, tmp_path):
    other = tmp_path / "usage_b.sqlite3"
    reservations.ensure_schema(other)
    for path, verdict, reason in (
        (ledger, shadow_policy.VERDICT_WOULD_DENY, shadow_policy.REASON_PROJECTED_OVER),
        (other, shadow_policy.VERDICT_INDETERMINATE, shadow_policy.REASON_UNBOUNDED_REQUEST),
    ):
        shadow_policy.record(
            path=path,
            reservation_id=f"res_{uuid.uuid4().hex}",
            decisions=[
                {
                    "dimension": "llm_output_tokens",
                    "unit": "tokens",
                    "capability": "chat",
                    "policy_version": 1,
                    "window": "hourly",
                    "window_start_epoch": NOW,
                    "window_end_epoch": NOW + HOUR,
                    "scope": "installation",
                    "threshold": 10.0,
                    "proposed": 1.0,
                    "verdict": verdict,
                    "reason_code": reason,
                    "enforcement_eligible": True,
                    "projected": 11.0,
                }
            ],
            now=NOW,
        )

    report = shadow_policy.summary(ledgers=[ledger, other], since=NOW - DAY)
    assert report["evaluations"] == 2
    assert report["would_deny"] == 1
    assert report["indeterminate"] == 1
    assert report["by_dimension"]["llm_output_tokens"]["total"] == 2
    assert len(report["recent"]) == 2

    # The dashboard reads this through the ordinary reporting endpoint, so the
    # block has to survive the real summary path, not only the direct call.
    window = usage_reporting.UsageWindow("today", NOW - DAY, NOW + DAY)
    tenant = usage_reporting.summary(
        usage_reporting.ReportRequest(
            window=window,
            ledgers=(
                usage_reporting.LedgerFile("u_a", ledger),
                usage_reporting.LedgerFile("u_b", other),
            ),
        )
    )
    assert tenant["shadow"]["evaluations"] == 2
    assert tenant["shadow"]["would_deny"] == 1
    assert tenant["shadow"]["enforced"] is False
    assert tenant["policy"]["audit_only"] is True


# --------------------------------------------------------------------------- #
# S26 — enforcement stays off


def test_s26_production_hard_quota_mode_remains_disabled(ledger, install_policy):
    assert usage_policy.ALLOWED_MODES == (usage_policy.MODE_AUDIT_ONLY,)
    with pytest.raises(ValueError):
        usage_policy.UsagePolicy.from_mapping({"mode": "enforced"})

    install_policy(_policy(_limit("llm_output_tokens", 0.0001)))
    admission = _reserve_chat(output_tokens=10_000)
    assert admission.admitted is True
    row = _by_dimension(_decisions(ledger))["llm_output_tokens"]
    assert row["verdict"] == shadow_policy.VERDICT_WOULD_DENY
    assert row["enforced"] == 0
    assert json.loads(row["detail_json"])["mode"] == usage_policy.MODE_AUDIT_ONLY


# --------------------------------------------------------------------------- #
# S27, S28 — the narration hardening itself


def test_s27_every_async_narration_test_carries_the_repository_marker():
    """A bare ``async def`` test is silently unsupported, not merely failing.

    pytest-asyncio runs in strict mode here (372 other files mark their tests),
    and the two narration files were the only ones that did not. This pins the
    fix so a future edit cannot quietly un-collect them again.
    """

    tests = Path(__file__).resolve().parents[2]
    for name in (
        "services/test_narration_routing.py",
        "services/test_narration_eligibility.py",
    ):
        source = (tests / name).read_text(encoding="utf-8")
        assert "pytest.mark.asyncio" in source
        async_defs = source.count("\nasync def test_")
        marked = source.count("\n@pytest.mark.asyncio\nasync def test_")
        assert async_defs == marked, f"{name}: {async_defs - marked} async test(s) unmarked"


def test_s28_narration_eligibility_copy_exists_in_the_supported_locales():
    """The settings section renders these sentences as translation *keys*."""

    web = Path(__file__).resolve().parents[3] / "web" / "locales"
    assert web.is_dir(), "the repository layout moved; this guard must follow it"
    unresolved = (
        "No eligibility determination is recorded for this provider. Its terms must "
        "be confirmed to cover this product's audience — which includes users under "
        "18 — before this route may narrate."
    )
    prohibited = (
        "The provider's terms were determined not to cover this product's audience, "
        "so this route may not narrate."
    )
    for locale in ("en", "de", "fa-IR"):
        bundle = json.loads((web / locale / "app.json").read_text(encoding="utf-8"))
        assert unresolved in bundle, f"{locale} cannot translate the unresolved copy"
        assert prohibited in bundle, f"{locale} cannot translate the prohibited copy"
    german = json.loads((web / "de" / "app.json").read_text(encoding="utf-8"))
    assert german[prohibited] != prohibited, "de must not ship the English sentence"


# --------------------------------------------------------------------------- #
# S29 — speech provenance


def test_s29_speech_provenance_never_claims_a_provider_statement(ledger):
    assert narration_accounting.UNIT_AUDIO_TOKENS in ("tts_audio_tokens",)
    assert media_accounting.PROVENANCE_PROVIDER == "provider_reported"
    assert media_accounting.PROVENANCE_DERIVED == "derived_from_evidence"

    units = narration_accounting.measured_units(
        characters=100, duration_seconds=4.0, audio_tokens=100
    )
    assert units == {
        "tts_characters": 100.0,
        "tts_audio_seconds": 4.0,
        "tts_audio_tokens": 100.0,
    }
    # Duration absent stays absent: a zero would be a measurement we do not have.
    assert "tts_audio_seconds" not in narration_accounting.measured_units(
        characters=100, duration_seconds=None
    )


def test_s30_each_capability_still_records_its_own_native_unit(ledger, install_policy):
    install_policy(
        _policy(
            _limit("llm_input_tokens", 10_000.0),
            _limit("llm_output_tokens", 10_000.0),
            _limit("embedding_input_tokens", 10_000.0),
            _limit("images_requested", 10.0),
            _limit("video_jobs_submitted", 5.0),
            _limit("tts_input_characters", 10_000.0),
        )
    )
    _reserve_chat()
    _reserve_chat(capability="embedding", input_tokens=800, output_tokens=0)
    media_accounting.begin_media_dispatch(
        capability="imagegen",
        modality="image",
        provider="openai",
        model="dall-e-3",
        operation="generate",
        unit_name="images",
        units_requested=1.0,
    )
    media_accounting.begin_media_dispatch(
        capability="videogen",
        modality="video",
        provider="openai",
        model="sora",
        operation="submit",
        unit_name="video_jobs",
        units_requested=1.0,
    )
    narration_accounting.begin_narration_dispatch(
        provider="azure_speech",
        model="neural-standard",
        voice="fa-IR-DilaraNeural",
        characters=120,
        text="سلام",
        locale="fa-IR",
    )

    rows = _decisions(ledger)
    dimensions = {row["dimension"] for row in rows}
    assert {
        "llm_input_tokens",
        "llm_output_tokens",
        "embedding_input_tokens",
        "images_requested",
        "video_jobs_submitted",
        "tts_input_characters",
    } <= dimensions
    # Every native unit stays in its own dimension, and no row is enforced.
    assert all(row["enforced"] == 0 for row in rows)
    embedding = next(row for row in rows if row["dimension"] == "embedding_input_tokens")
    assert embedding["proposed"] == 800.0
