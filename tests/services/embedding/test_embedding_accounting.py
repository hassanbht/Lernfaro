"""Embedding usage accounting (Phase 1J.3-C6).

The hole these tests close: the embedding client built its own transport, so an
embedding never reserved capacity, never recorded a dispatch intent and never
settled. The row that says "this provider was asked" did not exist, which is why
hard quotas could not be considered regardless of how good chat accounting was.

The matrix below is the phase's own acceptance list (E1–E18). Every case uses the
canonical ledger — there is no embedding-specific table and no second database.
"""

from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace

import pytest

from deeptutor.services.embedding import accounting
from deeptutor.services.embedding.client import EmbeddingClient
from deeptutor.services.llm import reservations, usage_reporting


# --------------------------------------------------------------------------- #
# fixtures


@pytest.fixture
def ledgers(tmp_path, monkeypatch):
    """Two owners, two ledger files — the real isolation shape."""
    paths = {
        "u_a": tmp_path / "usage_a.sqlite3",
        "u_b": tmp_path / "usage_b.sqlite3",
    }
    for path in paths.values():
        reservations.ensure_schema(path)

    current = {"owner": "u_a"}

    monkeypatch.setattr(
        reservations, "_ledger_path", lambda: paths[current["owner"]]
    )
    monkeypatch.setattr(
        reservations, "_owner", lambda: (current["owner"], "install-1")
    )
    monkeypatch.setattr(
        reservations, "load_policy", lambda: reservations.AdmissionPolicy()
    )
    return SimpleNamespace(paths=paths, current=current)


def _rows(path) -> list[dict]:
    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM ai_reservations")]


def _only(path) -> dict:
    rows = _rows(path)
    assert len(rows) == 1, rows
    return rows[0]


def _dispatch(**overrides) -> accounting.EmbeddingDispatch:
    payload = {
        "binding": "openai",
        "provider": "openai",
        "model": "text-embedding-3-small",
        "texts": ["hello world"],
    }
    payload.update(overrides)
    return accounting.begin_embedding_dispatch(**payload)


class FakeAdapter:
    """A provider that reports usage, fails, or hangs — with a call counter."""

    SUPPORTS_INPUT_TYPE = False

    def __init__(self, *, usage=None, error=None, model="text-embedding-3-small"):
        self.usage = usage if usage is not None else {"prompt_tokens": 12, "total_tokens": 12}
        self.error = error
        self.model = model
        self.calls = 0

    async def embed(self, request):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            embeddings=[[0.1, 0.2] for _ in request.texts or request.contents or []],
            model=self.model,
            dimensions=2,
            usage=dict(self.usage),
        )

    def get_model_info(self):
        return {"model": self.model, "dimensions": 2, "multimodal": False}


def _client(monkeypatch, adapter, *, batch_size=10, binding="openai"):
    client = EmbeddingClient.__new__(EmbeddingClient)
    client.config = SimpleNamespace(
        binding=binding,
        provider_name=binding,
        model="text-embedding-3-small",
        batch_size=batch_size,
        batch_delay=0,
        dim=2,
    )
    import logging

    client.logger = logging.getLogger("test.embedding")
    client.adapter = adapter
    client.require_approved = lambda: None
    return client


# --------------------------------------------------------------------------- #
# E1, E2, E3 — one dispatch, one batch, many batches


def test_e1_single_invocation_records_confirmed_provider_usage(ledgers):
    call = _dispatch()
    assert call.tracked is True
    assert call.settled({"prompt_tokens": 12, "total_tokens": 12}) is True

    row = _only(ledgers.paths["u_a"])
    assert row["capability"] == "embedding"
    assert row["reservation_state"] == reservations.STATE_SETTLED
    assert row["reported_input_tokens"] == 12
    assert row["reported_total_tokens"] == 12
    # No completion exists for an embedding: missing, not a measured zero.
    assert row["reported_output_tokens"] is None
    assert row["usage_confidence"] == "reported"
    # The bound is honest about having no generation side.
    assert row["reserved_output_tokens"] == 0
    assert row["reserved_total_tokens"] > 0
    assert row["dispatch_state"] == reservations.DISPATCH_INTENT


def test_e2_batched_invocation_counts_the_batch_once(ledgers):
    call = _dispatch(texts=[f"chunk {i}" for i in range(5)])
    call.settled({"prompt_tokens": 40, "total_tokens": 40})

    row = _only(ledgers.paths["u_a"])
    assert row["reported_total_tokens"] == 40
    # One reservation admitted the whole batch; it is not 40 per item.
    assert row["settled_tokens"] == 40


def test_e3_multi_batch_job_gets_distinct_reservations(monkeypatch, ledgers):
    client = _client(monkeypatch, FakeAdapter(usage={"prompt_tokens": 7}), batch_size=2)
    vectors = asyncio.run(client.embed([f"t{i}" for i in range(5)]))

    assert len(vectors) == 5
    rows = _rows(ledgers.paths["u_a"])
    assert len(rows) == 3, "five items at batch_size 2 is three provider dispatches"
    assert len({row["reservation_id"] for row in rows}) == 3
    assert all(row["reservation_state"] == reservations.STATE_SETTLED for row in rows)
    assert sum(row["settled_tokens"] for row in rows) == 21


# --------------------------------------------------------------------------- #
# E4, E5 — concurrency and cross-user isolation


def test_e4_same_user_concurrent_requests_settle_independently(monkeypatch, ledgers):
    client = _client(monkeypatch, FakeAdapter(usage={"prompt_tokens": 3}))

    async def both():
        return await asyncio.gather(
            client.embed(["a"]),
            client.embed(["b"]),
        )

    asyncio.run(both())
    rows = _rows(ledgers.paths["u_a"])
    assert len(rows) == 2
    assert len({row["reservation_id"] for row in rows}) == 2
    assert all(row["reservation_state"] == reservations.STATE_SETTLED for row in rows)


def test_e5_usage_lands_in_the_initiating_users_ledger(ledgers):
    _dispatch(texts=["for a"]).settled({"prompt_tokens": 5})

    ledgers.current["owner"] = "u_b"
    _dispatch(texts=["for b"]).settled({"prompt_tokens": 9})

    assert [row["user_id"] for row in _rows(ledgers.paths["u_a"])] == ["u_a"]
    assert [row["user_id"] for row in _rows(ledgers.paths["u_b"])] == ["u_b"]
    assert _only(ledgers.paths["u_a"])["settled_tokens"] == 5
    assert _only(ledgers.paths["u_b"])["settled_tokens"] == 9


# --------------------------------------------------------------------------- #
# E6, E15 — what is not a provider charge


def test_e6_local_provider_writes_no_provider_row(monkeypatch, ledgers):
    call = _dispatch(binding="ollama", provider="ollama", model="nomic-embed-text")
    assert call.billable is False
    assert call.tracked is False
    assert call.reason == "local_provider"
    assert call.settled({"prompt_eval_count": 99}) is False
    assert _rows(ledgers.paths["u_a"]) == []


def test_e15_unknown_binding_is_treated_as_billable(ledgers):
    # An unrecognised backend is outside what this module can prove free.
    assert accounting.provider_is_billable("some-new-vendor") is True
    call = _dispatch(binding="some-new-vendor", provider="some-new-vendor")
    assert call.tracked is True
    call.settled({"total_tokens": 4})
    assert _only(ledgers.paths["u_a"])["settled_tokens"] == 4


# --------------------------------------------------------------------------- #
# E7, E8, E9 — unknown usage stays charged


def test_e7_timeout_holds_the_reservation_conservatively(ledgers):
    call = _dispatch(texts=["x" * 350])
    reserved = _only(ledgers.paths["u_a"])["reserved_total_tokens"]
    call.timed_out()

    row = _only(ledgers.paths["u_a"])
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["settled_tokens"] == reserved
    assert row["usage_source"] == "reserved_conservative"
    assert row["usage_confidence"] == "unknown"
    assert row["reported_total_tokens"] is None


def test_e8_cancellation_after_dispatch_is_not_free(ledgers):
    call = _dispatch()
    reserved = _only(ledgers.paths["u_a"])["reserved_total_tokens"]
    call.cancelled()
    row = _only(ledgers.paths["u_a"])
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["settled_tokens"] == reserved


def test_e9_crash_after_intent_recovers_as_ambiguous(monkeypatch, ledgers):
    _dispatch()  # intent written, process "dies" before settlement
    result = reservations.recover_stale(older_than_seconds=0, path=ledgers.paths["u_a"])
    assert result.held == 1
    assert result.released == 0
    row = _only(ledgers.paths["u_a"])
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["status"] == "ambiguous"


def test_e9_undispatched_reservation_is_released(ledgers):
    # A reservation that never reached mark_dispatch_intent is the only shape
    # release is allowed for.
    admission = reservations.reserve(
        reservations.ReservationRequest(
            capability="embedding",
            provider="openai",
            model="m",
            bound=reservations.TokenBound(10, 0, "embedding_input_estimate"),
        )
    )
    result = reservations.recover_stale(older_than_seconds=0, path=ledgers.paths["u_a"])
    assert result.released == 1
    row = _only(ledgers.paths["u_a"])
    assert row["reservation_id"] == admission.reservation_id
    assert row["reservation_state"] == reservations.STATE_RELEASED
    assert row["settled_tokens"] == 0


# --------------------------------------------------------------------------- #
# E10, E11, E12 — idempotency and partial failure


def test_e10_settlement_is_idempotent(ledgers):
    call = _dispatch()
    assert call.settled({"prompt_tokens": 8}) is True
    # A second terminal event (late duplicate, retry) must not re-charge.
    assert call.settled({"prompt_tokens": 8}) is False
    assert call.unavailable() is False
    row = _only(ledgers.paths["u_a"])
    assert row["settled_tokens"] == 8


def test_e11_redelivered_job_with_same_key_does_not_charge_twice(ledgers):
    first = _dispatch(dispatch_key="job-7:0")
    first.settled({"prompt_tokens": 11})
    second = _dispatch(dispatch_key="job-7:0")
    assert second.reservation_id == first.reservation_id
    assert second.reason == "duplicate_idempotency_key"
    assert len(_rows(ledgers.paths["u_a"])) == 1
    assert _only(ledgers.paths["u_a"])["settled_tokens"] == 11


def test_e12_partial_batch_failure_keeps_what_was_spent(monkeypatch, ledgers):
    class FlakyAdapter(FakeAdapter):
        async def embed(self, request):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("upstream 500")
            return SimpleNamespace(
                embeddings=[[0.1, 0.2] for _ in request.texts],
                model=self.model,
                dimensions=2,
                usage={"prompt_tokens": 6, "total_tokens": 6},
            )

    client = _client(monkeypatch, FlakyAdapter(), batch_size=1)
    with pytest.raises(RuntimeError):
        asyncio.run(client.embed(["a", "b", "c"]))

    rows = sorted(_rows(ledgers.paths["u_a"]), key=lambda row: row["created_at"])
    assert len(rows) == 2, "the third batch was never attempted"
    assert rows[0]["reservation_state"] == reservations.STATE_SETTLED
    assert rows[0]["settled_tokens"] == 6
    assert rows[1]["reservation_state"] == reservations.STATE_HELD
    assert rows[1]["reported_total_tokens"] is None


# --------------------------------------------------------------------------- #
# E13, E14, E17 — reporting


def _report(owner_id: str, path) -> dict:
    return usage_reporting.summary(
        usage_reporting.ReportRequest(
            window=usage_reporting.resolve_window("last30"),
            owner_id=owner_id,
            ledgers=(usage_reporting.LedgerFile(owner_id, path),),
        )
    )


def test_e13_installation_report_includes_embedding_capability(ledgers):
    _dispatch(texts=["a"]).settled({"prompt_tokens": 21})
    _dispatch(binding="jina", provider="jina", model="jina-embeddings-v3").settled(
        {"total_tokens": 9}
    )

    report = _report("", ledgers.paths["u_a"])
    capabilities = report["by_capability"]
    assert "embedding" in capabilities
    assert report["totals"]["confirmed"]["total_tokens"] == 30


def test_e14_learner_report_shows_only_their_embedding_usage(ledgers):
    _dispatch().settled({"prompt_tokens": 15})
    ledgers.current["owner"] = "u_b"

    mine = _report("u_a", ledgers.paths["u_a"])
    theirs = _report("u_b", ledgers.paths["u_b"])
    assert mine["totals"]["confirmed"]["total_tokens"] == 15
    assert theirs["totals"]["confirmed"]["total_tokens"] == 0


def test_e17_embedding_rows_do_not_merge_into_chat(ledgers):
    reservations.reserve(
        reservations.ReservationRequest(
            capability="chat",
            provider="openai",
            model="gpt-mini",
            bound=reservations.TokenBound(10, 64, "cap"),
        )
    )
    _dispatch().settled({"prompt_tokens": 5})

    report = _report("", ledgers.paths["u_a"])
    capabilities = report["by_capability"]
    assert set(capabilities) == {"chat", "embedding"}
    assert capabilities["embedding"]["confirmed"]["total_tokens"] == 5


def test_coverage_names_embeddings_as_instrumented_and_what_is_not(ledgers):
    block = usage_reporting.coverage()
    instrumented = {item["capability"] for item in block["instrumented_paths"]}
    unmetered = {item["capability"] for item in block["unmetered"]}
    assert "embedding" in instrumented
    # C7 instruments media generation, so it is no longer an unmetered claim. It
    # is instrumented *without* a confirmed charge, which the block must say.
    assert "image_generation" in instrumented
    assert {"image_generation", "video_generation"} & unmetered == set()
    # Narration joined the instrumented set in C8, so the unmetered list is empty
    # while the statement still disclaims total provider spend.
    assert "narration_tts" in instrumented
    assert unmetered == set()
    assert block["hard_quota_ready"] is False


# --------------------------------------------------------------------------- #
# E16 — enforced denial sends nothing


def test_e16_denied_admission_makes_zero_provider_calls(monkeypatch, ledgers):
    monkeypatch.setattr(
        reservations,
        "load_policy",
        lambda: reservations.AdmissionPolicy(
            mode="enforced", hourly_token_limit=1
        ),
    )
    adapter = FakeAdapter()
    client = _client(monkeypatch, adapter)

    with pytest.raises(reservations.AdmissionDenied):
        asyncio.run(client.embed(["a" * 500]))

    assert adapter.calls == 0
    assert _rows(ledgers.paths["u_a"]) == []


def test_e16_unrecordable_intent_refuses_the_dispatch(monkeypatch, ledgers):
    def boom(*_args, **_kwargs):
        raise reservations.AccountingUnavailable("ledger read-only")

    monkeypatch.setattr(accounting, "mark_dispatch_intent", boom)
    adapter = FakeAdapter()
    client = _client(monkeypatch, adapter)

    with pytest.raises(reservations.AccountingUnavailable):
        asyncio.run(client.embed(["a"]))

    assert adapter.calls == 0


def test_provider_errors_settle_conservatively(monkeypatch, ledgers):
    adapter = FakeAdapter(error=RuntimeError("connection reset"))
    client = _client(monkeypatch, adapter)

    with pytest.raises(RuntimeError):
        asyncio.run(client.embed(["a"]))

    row = _only(ledgers.paths["u_a"])
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["usage_confidence"] == "unknown"


# --------------------------------------------------------------------------- #
# E18 — legacy ledger still opens and still reports


def test_e18_pre_c6_ledger_migrates_and_keeps_its_chat_rows(tmp_path, monkeypatch):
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
            "INSERT INTO ai_reservations VALUES"
            " ('res_old', 1.0, NULL, 's', 'u_a', 'p', 'chat', 'gateway', 'openai',"
            " 'm', 'm', 'reserved', 'reserved', 10, 20, 30, NULL, NULL, NULL, NULL,"
            " NULL, NULL, 0, 'reserved', 'reserved', 'cap', 0, 'k1', '', 0, '{}')"
        )

    reservations._migrate_dispatch_state(reservations._connect(path))

    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        row = dict(conn.execute("SELECT * FROM ai_reservations").fetchone())
    assert row["dispatch_state"] == reservations.DISPATCH_UNKNOWN_LEGACY

    # An embedding dispatch on the same old file works and settles.
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "s"))
    monkeypatch.setattr(
        reservations, "load_policy", lambda: reservations.AdmissionPolicy()
    )
    call = _dispatch(dispatch_key="post-migration")
    call.settled({"prompt_tokens": 4})
    settled = [
        row for row in _rows(path) if row["reservation_id"] == call.reservation_id
    ][0]
    assert settled["reservation_state"] == reservations.STATE_SETTLED
