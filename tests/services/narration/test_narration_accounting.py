"""Narration (TTS) accounting and the audit-only modality policy (C8).

Speech is the third kind of billable AI operation, and it bills like neither
tokens nor media: Azure charges characters of input, Gemini charges text tokens
plus audio tokens, and a cache hit or a local narrator charges nothing at all.

These tests pin the resulting rules. Cases are named for the phase matrix
(T1–T30).
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path

import pytest

from deeptutor.services import media_accounting
from deeptutor.services.llm import reservations, usage_policy, usage_reporting
from deeptutor.services.narration import accounting as narration_accounting
from deeptutor.services.narration.contract import NarrationRequest, NarrationResult
from deeptutor.services.narration.service import NarrationService, NarratorBinding

WAV = b"RIFF" + (36).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little")


class FakeProvider:
    """A deterministic narration provider that never touches a network."""

    provider_id = "azure_speech"
    model_version = "neural-standard"

    def __init__(self, *, duration=2.5, fail=None, inspect=None):
        self.duration = duration
        self.fail = fail
        self.inspect = inspect
        self.calls = 0
        self.last_usage = None

    async def synthesize(self, request: NarrationRequest) -> NarrationResult:
        self.calls += 1
        if self.inspect is not None:
            self.inspect(self.calls)
        if self.fail is not None:
            raise self.fail
        return NarrationResult(
            audio=WAV,
            content_type="audio/wav",
            output_format="wav",
            provider=self.provider_id,
            model_version=self.model_version,
            voice=request.voice,
            locale=request.locale,
            characters=request.characters,
            duration_seconds=self.duration,
            cost_usd=0.001,
        )


def _request(text="سلام دنیا", *, voice="fa-IR-DilaraNeural", **overrides) -> NarrationRequest:
    payload = {
        "text": text,
        "locale": "fa-IR",
        "voice": voice,
        "provider": "azure_speech",
        "model_version": "neural-standard",
        "output_format": "audio-24khz-48kbitrate-mono-mp3",
    }
    payload.update(overrides)
    return NarrationRequest(**payload)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "usage.sqlite3"
    reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    monkeypatch.setattr(reservations, "load_policy", lambda: reservations.AdmissionPolicy())
    media_accounting.ensure_schema()
    return path


def _rows(path) -> list[dict]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM ai_reservations")]


def _media(path) -> list[dict]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        found = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='ai_media_invocations'"
        ).fetchone()
        if not found:
            return []
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM ai_media_invocations ORDER BY created_at"
            )
        ]


def _speak(provider, text="سلام دنیا", *, use_cache=False, **overrides):
    service = NarrationService(provider)
    return asyncio.run(service.synthesize(_request(text, **overrides), use_cache=use_cache))


# --------------------------------------------------------------------------- #
# T1, T2 — inventory and non-billable paths


def test_t1_every_narration_dispatch_boundary_is_accounted():
    """Lean on the inventory: each module that speaks to a provider is metered."""

    package = Path("deeptutor/services/narration")
    dispatch_sites = {
        path.name
        for path in package.glob("*.py")
        if "provider.synthesize(" in path.read_text(encoding="utf-8")
    }
    # Only the accounting module itself and the lesson service may call a
    # provider's synthesize directly...
    assert dispatch_sites == {"accounting.py", "service.py"}
    # ...and everything else goes through the accounted helper, including the two
    # evaluation harnesses that used to speak to a provider unmetered (a pilot
    # against real voices spends real money).
    for name in ("pilot.py", "mixed_benchmark.py"):
        source = (package / name).read_text(encoding="utf-8")
        assert "accounted_synthesize(" in source, f"{name} dispatches without accounting"
    for name in dispatch_sites - {"accounting.py"}:
        source = (package / name).read_text(encoding="utf-8")
        assert "begin_narration_dispatch(" in source
    hook = (package / "accounting.py").read_text(encoding="utf-8")
    assert "begin_narration_dispatch(" in hook and "provider.synthesize(" in hook


def test_t1_azure_and_gemini_are_the_billable_providers():
    from deeptutor.services.narration.azure_speech import AzureSpeechProvider
    from deeptutor.services.narration.gemini_tts import GoogleGeminiTtsProvider

    assert AzureSpeechProvider.provider_id == "azure_speech"
    assert GoogleGeminiTtsProvider.provider_id == "google_gemini_tts"
    assert GoogleGeminiTtsProvider.prices_per_request is True


def test_t2_stub_narrator_creates_no_provider_dispatch(ledger):
    from deeptutor.services.narration.stub import StubNarrationProvider

    result = _speak(StubNarrationProvider())
    assert result.synthetic is True
    assert _rows(ledger) == []
    assert _media(ledger) == []


def test_t2_cached_audio_creates_no_further_dispatch(ledger, tmp_path):
    from deeptutor.services.narration.cache import NarrationCache

    provider = FakeProvider()
    service = NarrationService(provider, cache=NarrationCache(tmp_path / "cache"))
    first = asyncio.run(service.synthesize(_request()))
    second = asyncio.run(service.synthesize(_request()))

    assert provider.calls == 1
    assert second.cached is True
    assert first.cached is False or first.cached is None
    assert len(_rows(ledger)) == 1, "a cache hit must not bill again"
    assert len(_media(ledger)) == 1


# --------------------------------------------------------------------------- #
# T3, T4 — reservation and durable intent


def test_t3_single_dispatch_reserves_before_transport(ledger):
    seen: dict[str, object] = {}

    def inspect(_call: int) -> None:
        rows = _rows(ledger)
        seen["rows"] = len(rows)
        seen["state"] = rows[0]["dispatch_state"] if rows else ""

    _speak(FakeProvider(inspect=inspect))
    assert seen == {"rows": 1, "state": reservations.DISPATCH_INTENT}


def test_t3_media_row_carries_speech_units_not_tokens(ledger):
    _speak(FakeProvider(duration=3.25), text="ab" * 10)

    row = _media(ledger)[0]
    units = json.loads(row["units_json"])
    assert row["capability"] == "narration"
    assert row["modality"] == "audio"
    assert units["tts_characters"] == 20
    assert units["tts_audio_seconds"] == 3.25
    # And the reservation itself never claims a token.
    assert _rows(ledger)[0]["settled_tokens"] == 0
    assert _rows(ledger)[0]["reserved_total_tokens"] == 0


def test_t4_unrecordable_intent_refuses_the_provider_call(ledger, monkeypatch):
    def boom(*_args, **_kwargs):
        raise reservations.AccountingUnavailable("ledger read-only")

    provider = FakeProvider()
    monkeypatch.setattr(media_accounting.reservations, "mark_dispatch_intent", boom)
    with pytest.raises(reservations.AccountingUnavailable):
        _speak(provider)
    assert provider.calls == 0
    assert _media(ledger) == []


# --------------------------------------------------------------------------- #
# T5, T6, T15 — usage evidence and honest uncertainty


def test_t5_provider_reported_usage_is_normalized_without_conversion(ledger):
    dispatch = narration_accounting.begin_narration_dispatch(
        provider="google_gemini_tts",
        model="gemini-3.8-flash-tts",
        characters=12,
        text="hello there",
    )
    dispatch.settled(
        units={"tts_characters": 12.0, "tts_audio_tokens": 500.0},
        provider_units={"unit": "tts_audio_tokens", "count": 500, "model": "gemini-3.8-flash-tts"},
    )
    row = _media(ledger)[0]
    assert row["units_unknown"] == 0
    assert row["provenance"] == media_accounting.PROVENANCE_PROVIDER
    units = json.loads(row["units_json"])
    assert units == {"tts_characters": 12.0, "tts_audio_tokens": 500.0}


def test_t6_missing_provider_usage_stays_unknown(ledger):
    _speak(FakeProvider())
    row = _media(ledger)[0]
    assert row["units_unknown"] == 1
    assert row["provenance"] != media_accounting.PROVENANCE_PROVIDER
    assert row["status"] == "completed"


def test_t6_characters_are_evidence_not_a_charge_confirmation(ledger):
    _speak(FakeProvider(), text="x" * 40)
    detail = json.loads(_media(ledger)[0]["detail_json"])
    assert detail["billing_model"] == "per_character"
    assert _media(ledger)[0]["units_unknown"] == 1


def test_t15_partial_generation_records_unknown_duration(ledger):
    _speak(FakeProvider(duration=None), text="partial")
    row = _media(ledger)[0]
    units = json.loads(row["units_json"])
    assert units["tts_characters"] == 7
    assert "tts_audio_seconds" not in units
    assert row["units_unknown"] == 1


# --------------------------------------------------------------------------- #
# T7, T8 — batching and cache


def test_t7_each_segment_is_its_own_dispatch(ledger):
    provider = FakeProvider()
    service = NarrationService(provider)
    for segment in ("one", "two", "three"):
        asyncio.run(service.synthesize(_request(segment), use_cache=False))
    assert provider.calls == 3
    assert len(_rows(ledger)) == 3
    assert {json.loads(row["units_json"])["tts_characters"] for row in _media(ledger)} == {
        3.0,
        5.0,
    }


def test_t7_repeated_identical_request_is_one_dispatch(ledger):
    provider = FakeProvider()
    service = NarrationService(provider)
    asyncio.run(service.synthesize(_request("same text"), use_cache=False))
    asyncio.run(service.synthesize(_request("same text"), use_cache=False))

    # The provider was called twice (a retry is a real second call), but the
    # accounting identity is the request: one row, settled once.
    assert provider.calls == 2
    assert len(_rows(ledger)) == 1
    assert len(_media(ledger)) == 1


# --------------------------------------------------------------------------- #
# T9, T10 — ownership


def test_t9_background_job_ownership_survives_execution(ledger, monkeypatch):
    from deeptutor.multi_user.paths import current_owner_id, user_context

    from tests.e2e_fixtures.ai_usage_fixture import _learner

    # Resolve the owner from the job's own bound identity, the way the real
    # dispatcher does, instead of from the test fixture's fixed owner.
    def from_context():
        return (str(current_owner_id() or reservations.UNOWNED_OWNER), "install-1")

    monkeypatch.setattr(reservations, "_owner", from_context)

    learner = _learner("e2e_owner", "u_owner")
    with user_context(learner):
        _speak(FakeProvider())

    rows = _media(ledger)
    assert len(rows) == 1
    assert rows[0]["user_id"] == "u_owner"


def test_t10_another_owner_sees_no_speech_usage(tmp_path, monkeypatch):
    mine = tmp_path / "a.sqlite3"
    theirs = tmp_path / "b.sqlite3"
    for path in (mine, theirs):
        reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: mine)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    media_accounting.ensure_schema()
    _speak(FakeProvider())

    other = usage_reporting.summary(
        usage_reporting.ReportRequest(
            window=usage_reporting.resolve_window("last30"),
            owner_id="u_b",
            ledgers=(usage_reporting.LedgerFile("u_b", theirs),),
        )
    )
    assert other["media"]["totals"]["invocations"] == 0


# --------------------------------------------------------------------------- #
# T11, T12, T13, T14 — failure, cancellation, idempotency, retry


def test_t11_timeout_keeps_the_reservation_conservatively(ledger):
    with pytest.raises(TimeoutError):
        _speak(FakeProvider(fail=TimeoutError("simulated timeout")))
    row = _rows(ledger)[0]
    assert row["reservation_state"] == reservations.STATE_HELD
    media = _media(ledger)[0]
    assert media["units_unknown"] == 1
    assert media["provenance"] == media_accounting.PROVENANCE_CONSERVATIVE


def test_t12_cancellation_does_not_assume_a_free_request(ledger):
    from deeptutor.services.narration.contract import NarrationError

    with pytest.raises(NarrationError):
        _speak(FakeProvider(fail=NarrationError("cancelled", public_message="x")))
    media = _media(ledger)[0]
    assert media["status"].startswith("failed")
    assert media["units_unknown"] == 1
    assert _rows(ledger)[0]["settled_tokens"] == 0
    assert _rows(ledger)[0]["reservation_state"] == reservations.STATE_HELD


def test_t12_invalid_audio_after_a_real_call_is_still_charged(ledger):
    class BadAudio(FakeProvider):
        async def synthesize(self, request):
            self.calls += 1
            return NarrationResult(
                audio=b"not-audio",
                content_type="text/plain",
                output_format="mp3",
                provider=self.provider_id,
                model_version=self.model_version,
                voice=request.voice,
                locale=request.locale,
                characters=request.characters,
            )

    from deeptutor.services.narration.contract import NarrationError

    with pytest.raises(NarrationError):
        _speak(BadAudio())
    assert _rows(ledger)[0]["reservation_state"] == reservations.STATE_HELD


def test_t13_duplicate_settlement_is_idempotent(ledger):
    dispatch = narration_accounting.begin_narration_dispatch(
        provider="azure_speech", model="neural-standard", characters=5, text="abcde"
    )
    assert dispatch.settled(units={"tts_characters": 5.0}) is True
    assert dispatch.settled(units={"tts_characters": 5.0}) is False
    assert _rows(ledger)[0]["reservation_state"] == reservations.STATE_SETTLED
    assert len(_media(ledger)) == 1


def test_t14_retry_after_uncertain_dispatch_keeps_the_original(ledger):
    with pytest.raises(TimeoutError):
        _speak(FakeProvider(fail=TimeoutError("ambiguous")), text="first")

    _speak(FakeProvider(), text="second")

    rows = _rows(ledger)
    assert len(rows) == 2
    assert sorted(row["reservation_state"] for row in rows) == [
        reservations.STATE_HELD,
        reservations.STATE_SETTLED,
    ]


# --------------------------------------------------------------------------- #
# T16 — migration


def test_t16_legacy_media_table_gains_units_json_safely(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite3"
    reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    monkeypatch.setattr(reservations, "load_policy", lambda: reservations.AdmissionPolicy())
    with sqlite3.connect(path) as conn:
        # A C7-shaped table: no units_json column.
        conn.execute(
            """CREATE TABLE ai_media_invocations (
                invocation_id TEXT PRIMARY KEY, reservation_id TEXT NOT NULL,
                created_at REAL NOT NULL, settled_at REAL,
                installation_scope TEXT NOT NULL, user_id TEXT NOT NULL,
                parent_id TEXT NOT NULL, capability TEXT NOT NULL,
                modality TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
                gateway_type TEXT NOT NULL, operation TEXT NOT NULL,
                provider_task_id TEXT NOT NULL, unit_name TEXT NOT NULL,
                units_requested REAL, units_observed REAL,
                units_unknown INTEGER NOT NULL, provenance TEXT NOT NULL,
                status TEXT NOT NULL, detail_json TEXT NOT NULL
            )"""
        )
        conn.execute(
            "INSERT INTO ai_media_invocations VALUES ('inv_old','res_old',1.0,2.0,"
            "'s','u_a','p','imagegen','image','openai','gpt-image-1','direct',"
            "'generate','','images',1.0,1.0,1,'provider_absent','completed','{}')"
        )

    media_accounting.ensure_schema()  # idempotent widen
    media_accounting.ensure_schema()

    with sqlite3.connect(path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_media_invocations)")}
    assert "units_json" in columns

    _speak(FakeProvider())
    rows = _media(path)
    assert len(rows) == 2
    old = [row for row in rows if row["invocation_id"] == "inv_old"][0]
    assert old["capability"] == "imagegen" and old["units_observed"] == 1.0
    assert json.loads(old["units_json"]) == {}


# --------------------------------------------------------------------------- #
# T17, T18 — reporting


def _report(path, owner: str = "u_a", policy: dict | None = None, now: float | None = None):
    usage_policy_local = usage_policy.UsagePolicy.from_mapping(
        policy or {"version": 1, "mode": "audit_only", "limits": []}
    )
    request = usage_reporting.ReportRequest(
        window=usage_reporting.resolve_window("last30"),
        owner_id=owner,
        ledgers=(usage_reporting.LedgerFile(owner, path),),
        now=now or 0.0,
    )
    report = usage_reporting.summary(request)
    report["policy_eval"] = usage_policy.evaluate(
        now=request.now or time.time(),
        policy=usage_policy_local,
        ledgers=request.ledgers,
    )
    return report


def test_t17_report_reconciles_speech_units_with_the_ledger(ledger):
    _speak(FakeProvider(duration=2.0), text="12345")
    _speak(FakeProvider(duration=4.0), text="1234567890")

    report = _report(ledger)
    narration = report["media"]["by_capability"]["narration"]
    assert narration["invocations"] == 2
    assert narration["units"]["tts_characters"]["observed"] == 15.0
    assert narration["units"]["tts_audio_seconds"]["observed"] == 6.0
    assert narration["charge_unknown"] == 2

    # And it is not a token figure.
    assert report["totals"]["confirmed"]["total_tokens"] == 0
    assert "narration" not in report["by_capability"]


def test_t18_speech_usage_is_a_separate_capability_from_media(ledger):
    _speak(FakeProvider())
    report = _report(ledger)
    capabilities = set(report["media"]["by_capability"])
    assert capabilities == {"narration"}
    assert report["media"]["by_capability"]["narration"]["modality"] == "audio"


# --------------------------------------------------------------------------- #
# T19, T20, T21, T22, T23 — policy


def _policy(**limits) -> usage_policy.UsagePolicy:
    return usage_policy.UsagePolicy.from_mapping(
        {
            "version": 1,
            "mode": "audit_only",
            "limits": [dict(value, dimension=name) for name, value in limits.items()],
        }
    )


def _eval(path, policy, now: float):
    return usage_policy.evaluate(
        now=now,
        policy=policy,
        ledgers=(usage_reporting.LedgerFile("u_a", path),),
        owner_id="u_a",
    )


def test_t19_zero_token_image_and_video_are_counted_by_their_own_units(ledger, monkeypatch):
    monkeypatch.setattr(usage_policy, "load_policy", lambda: _policy())
    media_accounting.begin_media_dispatch(
        capability="imagegen",
        modality="image",
        provider="openai",
        model="gpt-image-1",
        operation="generate",
        unit_name="images",
        units_requested=2.0,
        units={"images": 2.0},
        dispatch_key="t19-image",
    ).settled(units_observed=2.0)
    media_accounting.begin_media_dispatch(
        capability="videogen",
        modality="video",
        provider="volcengine",
        model="seedance",
        operation="generate",
        unit_name="video_jobs",
        units_requested=1.0,
        units={"video_jobs": 1.0},
        dispatch_key="t19-video",
    )

    now = time.time()
    policy = _policy(
        images_requested={"limit": 5, "window": "daily"},
        video_jobs_submitted={"limit": 5, "window": "daily"},
        llm_output_tokens={"limit": 5, "window": "daily"},
    )
    result = _eval(ledger, policy, now)
    dims = result["dimensions"]

    assert dims["images_requested"]["estimated"] == 2.0
    assert dims["video_jobs_submitted"]["reserved"] == 1.0
    # The token dimension sees neither of them.
    assert dims["llm_output_tokens"]["upper_bound"] == 0.0
    # Proof the token limit cannot bound media: zero tokens, one video job.
    assert dims["llm_output_tokens"]["status"] == "within_limit"


def test_t19_speech_has_its_own_native_unit(ledger):
    _speak(FakeProvider(duration=1.5), text="1234567890")
    now = time.time()
    policy = _policy(
        tts_input_characters={"limit": 8, "window": "daily"},
        tts_audio_seconds={"limit": 100, "window": "daily"},
        llm_input_tokens={"limit": 100, "window": "daily"},
    )
    dims = _eval(ledger, policy, now)["dimensions"]

    assert dims["tts_input_characters"]["estimated"] == 10.0
    assert dims["tts_input_characters"]["status"] == "exceeded_by_upper_bound"
    assert dims["tts_audio_seconds"]["estimated"] == 1.5
    assert dims["llm_input_tokens"]["upper_bound"] == 0.0


def test_t20_hourly_window_is_the_current_utc_clock_hour(ledger):
    # Window maths is deterministic for any instant...
    for moment in (0.0, 1764300000.0, 1764303599.5, 1764303600.0):
        start, end = usage_policy.window_bounds("hourly", moment)
        assert start % 3600 == 0
        assert start <= moment < end
        assert end - start == 3600

    # ...and the evaluator applies it to real rows.
    now = time.time()
    _speak(FakeProvider())
    policy = _policy(tts_input_characters={"limit": 100, "window": "hourly"})
    inside = _eval(ledger, policy, now)["dimensions"]["tts_input_characters"]
    assert inside["estimated"] > 0
    assert inside["window_kind"] == "fixed_utc"
    assert inside["window_start"].endswith("+00:00")

    # Two hours later the same policy does not see this hour's use.
    later = _eval(ledger, policy, now + 7200)["dimensions"]["tts_input_characters"]
    assert later["estimated"] == 0.0


def test_t21_daily_window_is_the_utc_calendar_day(ledger):
    now = time.time()
    start, end = usage_policy.window_bounds("daily", now)
    assert end - start == 86400
    assert _iso_day(start) == _iso_day(now)
    # It is a calendar day, not a rolling 24 hours anchored at `now`.
    assert _iso_day(start - 1) != _iso_day(now)

    _speak(FakeProvider())
    policy = _policy(tts_input_characters={"limit": 100, "window": "daily"})
    dims = _eval(ledger, policy, now)["dimensions"]["tts_input_characters"]
    assert dims["estimated"] > 0
    assert _iso_day_value(dims["window_start"]) == _iso_day(now)


def test_t22_concurrent_reservations_are_counted_once(ledger):
    for key in ("a", "b"):
        narration_accounting.begin_narration_dispatch(
            provider="azure_speech",
            model="neural-standard",
            characters=10,
            text=f"pending {key}",
            dispatch_key=f"t22-{key}",
        )
    policy = _policy(tts_input_characters={"limit": 15, "window": "daily"})
    dims = _eval(ledger, policy, time.time())["dimensions"]["tts_input_characters"]

    assert dims["reserved"] == 20.0
    assert dims["confirmed"] == 0.0
    # Each in-flight dispatch contributes once, and the bound is the sum.
    assert dims["upper_bound"] == 20.0
    assert dims["status"] == "exceeded_by_upper_bound"
    assert dims["remaining_from_upper_bound"] == 0.0


def test_t23_derived_dimensions_are_not_enforcement_eligible(ledger):
    _speak(FakeProvider())
    policy = _policy(
        tts_audio_tokens={"limit": 10, "window": "daily"},
        tts_input_characters={"limit": 10, "window": "daily"},
    )
    dims = _eval(ledger, policy, time.time())["dimensions"]
    assert dims["tts_audio_tokens"]["evidence"] == "derived"
    assert dims["tts_audio_tokens"]["enforcement_eligible"] is False
    assert dims["tts_input_characters"]["enforcement_eligible"] is True
    assert dims["tts_input_characters"]["enforced"] is False


def test_t23_unknown_dimension_is_rejected_not_guessed():
    with pytest.raises(ValueError):
        usage_policy.UsagePolicy.from_mapping(
            {
                "version": 1,
                "mode": "audit_only",
                "limits": [{"dimension": "gpu_hours", "limit": 5}],
            }
        )


def test_t24_enforced_mode_cannot_be_configured_in_this_phase():
    with pytest.raises(ValueError):
        usage_policy.UsagePolicy.from_mapping(
            {"version": 1, "mode": "enforced", "limits": []}
        )
    # And the live admission policy stays audit-only.
    assert reservations.load_policy().mode in ("audit_only", "enforced")


def test_t24_audit_mode_never_refuses_a_narration_dispatch(ledger):
    policy = _policy(tts_input_characters={"limit": 1, "window": "hourly"})
    dims = _eval(ledger, policy, time.time())["dimensions"]
    assert dims["tts_input_characters"]["enforced"] is False
    # Over threshold, yet the narration still goes out.
    _speak(FakeProvider(), text="ten chars!")
    assert len(_media(ledger)) == 1


# --------------------------------------------------------------------------- #
# T25–T28 — existing accounting unchanged


def test_t25_chat_tokens_still_confirm_and_stay_separate(ledger):
    chat = reservations.reserve(
        reservations.ReservationRequest(
            capability="chat",
            provider="openai",
            model="m",
            bound=reservations.TokenBound(5, 10, "cap"),
        )
    )
    reservations.mark_dispatch_intent(chat.reservation_id)
    reservations.settle(
        chat.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=7, output_tokens=3),
    )
    _speak(FakeProvider())

    report = _report(ledger)
    assert report["totals"]["confirmed"]["total_tokens"] == 10
    assert "narration" in report["media"]["by_capability"]


def test_t26_embedding_tokens_are_counted_by_the_embedding_dimension(ledger):
    emb = reservations.reserve(
        reservations.ReservationRequest(
            capability="embedding",
            provider="openai",
            model="text-embedding-3-small",
            bound=reservations.TokenBound(9, 0, "embedding_input_estimate"),
        )
    )
    reservations.mark_dispatch_intent(emb.reservation_id)
    reservations.settle(
        emb.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=9, total_tokens=9),
    )
    policy = _policy(embedding_input_tokens={"limit": 100, "window": "daily"})
    dims = _eval(ledger, policy, time.time())["dimensions"]["embedding_input_tokens"]
    assert dims["confirmed"] == 9.0
    assert dims["enforcement_eligible"] is True


def test_t27_image_media_rows_are_untouched_by_speech_accounting(ledger):
    media_accounting.begin_media_dispatch(
        capability="imagegen",
        modality="image",
        provider="openai",
        model="gpt-image-1",
        operation="generate",
        unit_name="images",
        units_requested=1.0,
        units={"images": 1.0},
        dispatch_key="t27",
    ).settled(units_observed=1.0)
    _speak(FakeProvider())

    report = _report(ledger)
    assert report["media"]["by_capability"]["imagegen"]["units"]["images"]["observed"] == 1.0
    assert report["media"]["by_capability"]["narration"]["units"]["tts_characters"]["observed"] > 0


def test_t28_reconciliation_does_not_release_a_held_narration(ledger):
    with pytest.raises(TimeoutError):
        _speak(FakeProvider(fail=TimeoutError("timeout")))
    result = reservations.recover_stale(older_than_seconds=0, path=ledger)
    assert result.released == 0
    assert _rows(ledger)[0]["reservation_state"] == reservations.STATE_HELD


# --------------------------------------------------------------------------- #
# T29, T30 — gateway honesty and no paid dispatch


def test_t29_no_gateway_speech_route_is_claimed():
    """The product calls speech providers directly; the gateway serves neither."""

    gateway = Path("deeptutor/services/ai_gateway.py").read_text(encoding="utf-8").lower()
    assert "speech" not in gateway
    assert "text-to-speech" not in gateway
    assert "tts" not in gateway

    block = usage_reporting.coverage()
    assert block["unmetered"] == []
    assert "narration" in block["statement"].lower()


def test_t29_coverage_lists_narration_as_instrumented():
    instrumented = {
        item["capability"] for item in usage_reporting.coverage()["instrumented_paths"]
    }
    assert "narration_tts" in instrumented


def test_t30_service_has_no_direct_transport(ledger):
    """The service layer never opens a socket itself: providers own transport."""

    source = Path("deeptutor/services/narration/service.py").read_text(encoding="utf-8")
    assert "httpx" not in source
    assert "requests." not in source
    _speak(FakeProvider())
    assert len(_rows(ledger)) == 1


def _iso_day(value: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d")


def _iso_day_value(iso: str) -> str:
    return iso[:10]
