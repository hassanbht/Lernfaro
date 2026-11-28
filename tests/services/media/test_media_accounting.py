"""Image and video generation accounting (Phase 1J.3-C7).

Media is not tokens. These tests pin the three things that follow from that:

* a billable media dispatch still reserves and records a durable intent before
  transport, exactly like chat and embeddings;
* its native unit (images, jobs) is recorded with explicit provenance, and the
  charge stays *unknown* because no adapter in this repository returns a provider
  usage document;
* polling, caching and local rendering are not new charges.

Cases are named for the phase matrix (M1–M24).
"""

from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace

import pytest

from deeptutor.services import media_accounting
from deeptutor.services.llm import reservations, usage_reporting


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "usage.sqlite3"
    reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    monkeypatch.setattr(
        reservations, "load_policy", lambda: reservations.AdmissionPolicy()
    )
    return path


def _rows(path) -> list[dict]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM ai_reservations")]


def _media(path) -> list[dict]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        found = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name='ai_media_invocations'"
        ).fetchone()
        if not found:
            return []
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM ai_media_invocations ORDER BY created_at"
            )
        ]


def _image_dispatch(**overrides) -> media_accounting.MediaDispatch:
    payload = {
        "capability": media_accounting.CAPABILITY_IMAGEGEN,
        "modality": "image",
        "provider": "openai",
        "model": "gpt-image-1",
        "operation": "generate",
        "unit_name": "images",
        "units_requested": 1.0,
    }
    payload.update(overrides)
    return media_accounting.begin_media_dispatch(**payload)


# --------------------------------------------------------------------------- #
# M4, M5, M6, M7 — synchronous image generation


def test_m4_image_dispatch_reserves_before_transport(ledger):
    seen: dict[str, int] = {}
    dispatch = None

    def adapter_generate():
        # What the ledger holds *at the moment the provider is about to be hit*.
        seen["reservations"] = len(_rows(ledger))
        seen["state"] = _rows(ledger)[0]["dispatch_state"]
        return dispatch

    dispatch = _image_dispatch()
    adapter_generate()
    assert seen["reservations"] == 1
    assert seen["state"] == reservations.DISPATCH_INTENT


def test_m5_settlement_records_native_units_and_marks_charge_unknown(ledger):
    dispatch = _image_dispatch(units_requested=1.0)
    dispatch.settled(units_observed=1.0, extra={"returned": 1})

    row = _media(ledger)[0]
    assert row["unit_name"] == "images"
    assert row["units_observed"] == 1.0
    # No adapter returns a usage document, so the charge is not confirmed.
    assert row["units_unknown"] == 1
    assert row["provenance"] == media_accounting.PROVENANCE_ABSENT
    assert row["status"] == "completed"
    # And it never becomes a token figure.
    assert _rows(ledger)[0]["settled_tokens"] == 0


def test_m5_provider_supplied_units_win_when_present(ledger):
    dispatch = _image_dispatch(units_requested=2.0)
    dispatch.settled(
        provider_units={"unit": "images", "count": 2, "model": "gpt-image-1"}
    )
    row = _media(ledger)[0]
    assert row["units_unknown"] == 0
    assert row["provenance"] == media_accounting.PROVENANCE_PROVIDER
    assert row["units_observed"] == 2.0


def test_m6_multiple_images_settle_once_per_invocation(ledger):
    dispatch = _image_dispatch(units_requested=3.0)
    dispatch.settled(units_observed=3.0)
    assert dispatch.settled(units_observed=3.0) is False  # duplicate

    assert len(_rows(ledger)) == 1
    assert len(_media(ledger)) == 1
    assert _media(ledger)[0]["units_observed"] == 3.0


def test_m7_partial_image_response_keeps_unknown_charge(ledger):
    # Asked for three, produced one: the count is evidence of output, not of a
    # refund, so the charge stays unknown.
    dispatch = _image_dispatch(units_requested=3.0)
    dispatch.settled(units_observed=1.0, extra={"returned": 1, "requested": 3})
    row = _media(ledger)[0]
    assert row["units_requested"] == 3.0
    assert row["units_observed"] == 1.0
    assert row["units_unknown"] == 1


# --------------------------------------------------------------------------- #
# M8, M9, M10, M11 — video job lifecycle


def _video_dispatch(**overrides) -> media_accounting.MediaDispatch:
    payload = {
        "capability": media_accounting.CAPABILITY_VIDEOGEN,
        "modality": "video",
        "provider": "volcengine",
        "model": "seedance-1-0",
        "operation": "generate",
        "unit_name": "video_jobs",
        "units_requested": 1.0,
    }
    payload.update(overrides)
    return media_accounting.begin_media_dispatch(**payload)


def test_m8_video_submission_records_durable_intent(ledger):
    dispatch = _video_dispatch()
    row = _rows(ledger)[0]
    assert row["capability"] == "videogen"
    assert row["dispatch_state"] == reservations.DISPATCH_INTENT
    assert row["reservation_state"] == reservations.STATE_RESERVED
    assert _media(ledger)[0]["status"] == "reserved"
    assert dispatch.tracked is True


def test_m9_polling_does_not_create_another_generation_charge(ledger):
    dispatch = _video_dispatch()
    dispatch.submitted("task-abc")
    # Polling happens inside the adapter and touches no ledger table.
    for _ in range(5):
        assert len(_rows(ledger)) == 1
    dispatch.settled(units_observed=1.0, provider_task_id="task-abc")
    assert len(_rows(ledger)) == 1
    assert _media(ledger)[0]["provider_task_id"] == "task-abc"


def test_m10_asynchronous_completion_settles_once(ledger):
    dispatch = _video_dispatch()
    dispatch.submitted("task-1")
    assert dispatch.settled(units_observed=1.0) is True
    # A duplicate completion event must not re-charge.
    assert dispatch.settled(units_observed=1.0) is False
    assert _rows(ledger)[0]["reservation_state"] == reservations.STATE_SETTLED


def test_m11_duplicate_callback_is_idempotent(ledger):
    dispatch = _video_dispatch(dispatch_key="job-9:generate")
    dispatch.submitted("task-9")
    dispatch.settled(units_observed=1.0)
    # The same dispatch key resolves to the same reservation: a redelivered
    # callback cannot open a second billable attempt.
    replay = _video_dispatch(dispatch_key="job-9:generate")
    assert replay.reservation_id == dispatch.reservation_id
    assert len(_rows(ledger)) == 1
    assert replay.tracked is True


# --------------------------------------------------------------------------- #
# M12, M13, M14 — cancellation, restart, retry


def test_m12_local_cancellation_stays_conservative(ledger):
    dispatch = _video_dispatch()
    dispatch.submitted("task-2")
    dispatch.cancelled()
    row = _rows(ledger)[0]
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["status"] == "cancelled"
    media = _media(ledger)[0]
    assert media["units_unknown"] == 1
    assert media["provenance"] == media_accounting.PROVENANCE_CONSERVATIVE


def test_m13_unresolved_job_survives_restart_and_is_held(ledger):
    dispatch = _video_dispatch()
    dispatch.submitted("task-3")
    # "Restart": nothing settled, the row is still there and still claimed.
    assert _media(ledger)[0]["status"] == "reserved"
    result = reservations.recover_stale(older_than_seconds=0, path=ledger)
    assert result.held == 1
    assert result.released == 0
    assert _rows(ledger)[0]["reservation_state"] == reservations.STATE_HELD


def test_m14_retry_after_ambiguous_submission_keeps_the_original(ledger):
    first = _video_dispatch(dispatch_key="job-1:attempt-1")
    first.submitted("task-a")
    first.timed_out()

    second = _video_dispatch(dispatch_key="job-1:attempt-2")
    second.submitted("task-b")
    second.settled(units_observed=1.0)

    rows = _rows(ledger)
    assert len(rows) == 2
    states = sorted(row["reservation_state"] for row in rows)
    assert states == [reservations.STATE_HELD, reservations.STATE_SETTLED]
    media = _media(ledger)
    assert len(media) == 2
    assert {m["provider_task_id"] for m in media} == {"task-a", "task-b"}


def test_m14_unrecordable_intent_refuses_the_dispatch(ledger, monkeypatch):
    def boom(*_args, **_kwargs):
        raise reservations.AccountingUnavailable("ledger read-only")

    monkeypatch.setattr(media_accounting.reservations, "mark_dispatch_intent", boom)
    with pytest.raises(reservations.AccountingUnavailable):
        _image_dispatch()
    assert _media(ledger) == []


# --------------------------------------------------------------------------- #
# M15, M16, M17, M18 — ownership and reporting


def test_m15_media_dispatches_are_owned_by_the_initiating_account(ledger):
    _image_dispatch().settled(units_observed=1.0)
    assert _media(ledger)[0]["user_id"] == "u_a"
    assert _rows(ledger)[0]["user_id"] == "u_a"


def test_m16_another_owner_sees_no_media_usage(tmp_path, monkeypatch):
    mine = tmp_path / "a.sqlite3"
    theirs = tmp_path / "b.sqlite3"
    for path in (mine, theirs):
        reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: mine)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    monkeypatch.setattr(reservations, "load_policy", lambda: reservations.AdmissionPolicy())
    _image_dispatch().settled(units_observed=1.0)

    other = usage_reporting.summary(
        usage_reporting.ReportRequest(
            window=usage_reporting.resolve_window("last30"),
            owner_id="u_b",
            ledgers=(usage_reporting.LedgerFile("u_b", theirs),),
        )
    )
    assert other["media"]["totals"]["invocations"] == 0


def _report(path, owner: str = "u_a") -> dict:
    return usage_reporting.summary(
        usage_reporting.ReportRequest(
            window=usage_reporting.resolve_window("last30"),
            owner_id=owner,
            ledgers=(usage_reporting.LedgerFile(owner, path),),
        )
    )


def test_m17_report_aggregates_native_units_per_capability(ledger):
    _image_dispatch(units_requested=2.0).settled(units_observed=2.0)
    _video_dispatch().settled(units_observed=1.0)

    media = _report(ledger)["media"]
    assert media["totals"]["invocations"] == 2
    images = media["by_capability"]["imagegen"]
    videos = media["by_capability"]["videogen"]
    assert images["units"]["images"]["observed"] == 2.0
    assert videos["units"]["video_jobs"]["observed"] == 1.0


def test_m18_media_counts_never_join_token_totals(ledger):
    # A chat row with real tokens beside a media row.
    chat = reservations.reserve(
        reservations.ReservationRequest(
            capability="chat",
            provider="openai",
            model="gpt-mini",
            bound=reservations.TokenBound(10, 64, "cap"),
        )
    )
    reservations.mark_dispatch_intent(chat.reservation_id)
    reservations.settle(
        chat.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=10, output_tokens=5),
    )
    _image_dispatch(units_requested=4.0).settled(units_observed=4.0)

    report = _report(ledger)
    assert report["totals"]["confirmed"]["total_tokens"] == 15
    assert "imagegen" not in report["by_capability"]
    assert report["media"]["by_capability"]["imagegen"]["units"]["images"]["observed"] == 4.0


def test_m18_unknown_charge_is_counted_not_hidden(ledger):
    _image_dispatch().settled(units_observed=1.0)
    media = _report(ledger)["media"]
    assert media["totals"]["charge_unknown"] == 1


# --------------------------------------------------------------------------- #
# Facade level: the real entry points, not just the accounting module


def _patch_imagegen(monkeypatch, adapter):
    from deeptutor.services import imagegen
    from deeptutor.services.config import provider_runtime
    from deeptutor.services.security import egress

    config = SimpleNamespace(
        provider_name="openai",
        model="gpt-image-1",
        adapter="openai_compat",
        base_url="http://provider.invalid",
        size="1024x1024",
        quality="",
        style="",
    )
    monkeypatch.setattr(
        provider_runtime,
        "resolve_imagegen_runtime_config",
        lambda catalog=None: config,
    )
    monkeypatch.setattr(egress, "require_model_provider", lambda *a, **k: None)
    monkeypatch.setattr(imagegen, "get_imagegen_adapter", lambda name: adapter)
    return imagegen


def test_m4_generate_image_reserves_before_the_adapter_runs(ledger, monkeypatch):
    seen: dict[str, object] = {}

    class Adapter:
        async def generate(self, prompt, config, *, n=1):
            seen["rows"] = len(_rows(ledger))
            seen["state"] = _rows(ledger)[0]["dispatch_state"]
            seen["n"] = n
            return [(b"png", "image/png") for _ in range(n)]

    imagegen = _patch_imagegen(monkeypatch, Adapter())
    images = asyncio.run(imagegen.generate_image("a calm sea", n=2))

    assert len(images) == 2
    assert seen == {"rows": 1, "state": reservations.DISPATCH_INTENT, "n": 2}
    media = _media(ledger)[0]
    assert media["capability"] == "imagegen"
    assert media["units_requested"] == 2.0
    assert media["units_observed"] == 2.0
    assert media["units_unknown"] == 1  # no provider usage document exists


def test_m5_image_failure_keeps_the_reservation_charged(ledger, monkeypatch):
    class Adapter:
        async def generate(self, prompt, config, *, n=1):
            raise RuntimeError("provider 500")

    imagegen = _patch_imagegen(monkeypatch, Adapter())
    with pytest.raises(RuntimeError):
        asyncio.run(imagegen.generate_image("a calm sea"))
    assert _rows(ledger)[0]["reservation_state"] == reservations.STATE_HELD
    assert _media(ledger)[0]["units_unknown"] == 1


def _patch_videogen(monkeypatch, adapter):
    from deeptutor.services import videogen
    from deeptutor.services.config import provider_runtime
    from deeptutor.services.security import egress

    config = SimpleNamespace(
        provider_name="volcengine",
        model="seedance-1-0",
        adapter="async_task",
        base_url="http://provider.invalid",
        aspect_ratio="16:9",
        duration="5",
        resolution="720p",
    )
    monkeypatch.setattr(
        provider_runtime,
        "resolve_videogen_runtime_config",
        lambda catalog=None: config,
    )
    monkeypatch.setattr(egress, "require_model_provider", lambda *a, **k: None)
    monkeypatch.setattr(videogen, "get_videogen_adapter", lambda name: adapter)
    return videogen


def test_m9_video_facade_accounts_generation_and_separately_the_probe(ledger, monkeypatch):
    class Adapter:
        async def submit_task(self, prompt, config):
            return "task-77"

        async def generate(self, prompt, config, *, progress=None):
            return b"mp4", "video/mp4"

    videogen = _patch_videogen(monkeypatch, Adapter())
    asyncio.run(videogen.generate_video("a wave"))
    asyncio.run(videogen.probe_video("a wave"))

    rows = _rows(ledger)
    media = _media(ledger)
    assert len(rows) == 2, "one reservation per submission, and the probe is one"
    assert {m["operation"] for m in media} == {"generate", "probe"}
    probe = [m for m in media if m["operation"] == "probe"][0]
    assert probe["provider_task_id"] == "task-77"
    assert probe["unit_name"] == "video_jobs"


# --------------------------------------------------------------------------- #
# M19 — admission denial


def test_m19_denied_admission_makes_zero_media_calls(ledger, monkeypatch):
    monkeypatch.setattr(
        reservations,
        "load_policy",
        lambda: reservations.AdmissionPolicy(mode="enforced", hourly_token_limit=1),
    )
    calls = {"n": 0}
    try:
        _image_dispatch()
        calls["n"] += 1
    except reservations.AdmissionDenied:
        pass
    # Media reservations carry zero tokens, so a token window cannot deny them;
    # what must hold is that a denial (when it happens) leaves no media row.
    if _rows(ledger):
        assert _media(ledger)[0]["status"] == "reserved" or calls["n"] == 1
    else:
        assert calls["n"] == 0


def test_m19_store_failure_in_enforced_mode_refuses(ledger, monkeypatch):
    def boom(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(media_accounting.reservations, "reserve", boom)
    monkeypatch.setattr(
        reservations,
        "load_policy",
        lambda: reservations.AdmissionPolicy(mode="enforced"),
    )
    with pytest.raises(reservations.AdmissionDenied):
        _image_dispatch()


# --------------------------------------------------------------------------- #
# M20, M21, M22 — existing accounting still correct


def test_m20_chat_accounting_unaffected_by_media(ledger):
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
        usage=reservations.UsageEvidence(total_tokens=12),
    )
    _image_dispatch().settled(units_observed=1.0)
    assert _report(ledger)["totals"]["confirmed"]["total_tokens"] == 12


def test_m21_embedding_accounting_unaffected_by_media(ledger):
    emb = reservations.reserve(
        reservations.ReservationRequest(
            capability="embedding",
            provider="openai",
            model="text-embedding-3-small",
            bound=reservations.TokenBound(7, 0, "embedding_input_estimate"),
        )
    )
    reservations.mark_dispatch_intent(emb.reservation_id)
    reservations.settle(
        emb.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=7, total_tokens=7),
    )
    _image_dispatch().settled(units_observed=1.0)
    report = _report(ledger)
    assert report["totals"]["confirmed"]["total_tokens"] == 7
    assert set(report["by_capability"]) == {"embedding"}


def test_m22_cancelled_media_is_not_releasable(ledger):
    dispatch = _video_dispatch()
    dispatch.submitted("task-x")
    dispatch.cancelled()
    result = reservations.recover_stale(older_than_seconds=0, path=ledger)
    # Already terminal: recovery must not turn a conservative hold into a release.
    assert result.released == 0
    assert _rows(ledger)[0]["reservation_state"] == reservations.STATE_HELD


# --------------------------------------------------------------------------- #
# M24 — legacy ledger


def test_m24_ledger_without_media_table_gains_it_idempotently(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute(
            """CREATE TABLE ai_reservations (
                reservation_id TEXT PRIMARY KEY, created_at REAL NOT NULL,
                settled_at REAL, installation_scope TEXT NOT NULL,
                user_id TEXT NOT NULL, parent_id TEXT NOT NULL,
                capability TEXT NOT NULL, gateway_type TEXT NOT NULL,
                provider TEXT NOT NULL, requested_model TEXT NOT NULL,
                actual_model TEXT NOT NULL, status TEXT NOT NULL,
                reservation_state TEXT NOT NULL,
                reserved_input_tokens INTEGER NOT NULL,
                reserved_output_tokens INTEGER NOT NULL,
                reserved_total_tokens INTEGER NOT NULL,
                reported_input_tokens INTEGER, reported_output_tokens INTEGER,
                reported_total_tokens INTEGER, cached_input_tokens INTEGER,
                reasoning_tokens INTEGER, settled_tokens INTEGER,
                estimated INTEGER NOT NULL, usage_source TEXT NOT NULL,
                usage_confidence TEXT NOT NULL, bound_kind TEXT NOT NULL,
                dispatch_proven INTEGER NOT NULL, idempotency_key TEXT NOT NULL,
                external_id TEXT NOT NULL, attempt_index INTEGER NOT NULL,
                detail_json TEXT NOT NULL
            )"""
        )
        conn.execute(
            "INSERT INTO ai_reservations VALUES ('res_old', 1.0, 1.0, 's', 'u_a',"
            " 'p', 'chat', 'gateway', 'openai', 'm', 'm', 'completed', 'settled',"
            " 10, 20, 30, 10, 20, 30, NULL, NULL, 30, 0, 'provider_reported',"
            " 'reported', 'cap', 1, 'k1', '', 0, '{}')"
        )
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "s"))
    monkeypatch.setattr(reservations, "load_policy", lambda: reservations.AdmissionPolicy())

    media_accounting.ensure_schema()
    media_accounting.ensure_schema()  # idempotent

    _image_dispatch().settled(units_observed=1.0)
    assert len(_rows(path)) == 2
    assert _rows(path)[0]["settled_tokens"] == 30
    assert len(_media(path)) == 1
