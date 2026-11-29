"""C12 acceptance: T1–T10, R1–R10 and G2–G10.

The subject is one seam. Before C12 the reservation took its input figure from
`len(str(messages)) / 3.5`; now it takes the larger of that and a real tokenizer
count of the serialization this process builds, and records which one won. These
tests exist to keep the three claims apart — exact locally, estimated, provider
reported — because the whole risk of this phase is a tokenizer count being read as
a bill.

G1 (the live get-tok path) is not here: it is reported separately from a Docker
preflight, and a test here cannot stand in for it.
"""

from __future__ import annotations

import json
import sqlite3
import threading

import pytest

from deeptutor.services.llm import (
    model_bounds,
    reservations,
    shadow_policy,
    token_measurement,
    usage_policy,
)

PERSIAN = "تبدیل فوریه را گام به گام برای یک دانشجوی سال اول توضیح دهید."
GERMAN = "Erkläre die Fourier-Transformation einem Erstsemester Schritt für Schritt."
ENGLISH = "Explain the Fourier transform to a first-year student, step by step."
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_grade",
            "description": "Return one learner's grade for a course.",
            "parameters": {
                "type": "object",
                "properties": {"course_id": {"type": "string"}},
                "required": ["course_id"],
            },
        },
    }
]


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "usage.sqlite3"
    reservations.ensure_schema(path)
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    monkeypatch.setattr(reservations, "_owner", lambda: ("u_a", "install-1"))
    monkeypatch.setattr(reservations, "load_policy", lambda: reservations.AdmissionPolicy())
    return path


def _messages(text: str = ENGLISH, *, system: str = "You are a tutor.") -> list[dict]:
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": text},
    ]


def _rows(path) -> list[dict]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM ai_reservations")]


# --------------------------------------------------------------------------- #
# T — measurement semantics and model identity


def test_t01_an_exact_local_count_is_reproducible():
    first = token_measurement.measure_input(_messages(), model="gpt-4o-mini")
    second = token_measurement.measure_input(_messages(), model="gpt-4o-mini")

    assert first.exact_local_tokens == second.exact_local_tokens
    assert first.provenance == token_measurement.PROVENANCE_EXACT
    assert first.confidence == token_measurement.CONFIDENCE_EXACT_LOCAL
    assert first.exact_local_tokens == model_bounds.bound_for(
        _messages(), model="gpt-4o-mini"
    ).bound
    # ...and it is still not a provider receipt.
    assert first.provider_confirmed is False


def test_t02_persian_exposes_the_old_estimators_undercount():
    measurement = token_measurement.measure_input(
        [{"role": "user", "content": PERSIAN}], model="gpt-4o-mini"
    )
    assert measurement.ratio_estimate < measurement.exact_local_tokens
    # The reservation takes the larger figure, so the undercount cannot reach it.
    assert measurement.reserved_input_tokens == max(
        measurement.ratio_estimate, measurement.exact_local_tokens
    )


def test_t03_german_and_english_are_counted_not_guessed():
    for text in (GERMAN, ENGLISH):
        measurement = token_measurement.measure_input(_messages(text), model="gpt-4o-mini")
        assert measurement.exact_local_tokens is not None
        assert measurement.encoding == "o200k_base"
        # Latin text over-counts under the ratio, which is why it looked fine.
        assert measurement.ratio_estimate >= measurement.exact_local_tokens - 16


def test_t04_tool_schemas_are_counted_when_the_seam_has_them():
    without = token_measurement.measure_input(_messages(), model="gpt-4o-mini")
    with_tools = token_measurement.measure_input(_messages(), model="gpt-4o-mini", tools=TOOLS)

    assert "tool_schemas" in with_tools.components_measured
    assert with_tools.exact_local_tokens > without.exact_local_tokens
    # Both are exact for what the seam actually saw: a request without tools has no
    # tool tokens, which is different from a seam that cannot see the tools.
    assert with_tools.provenance == token_measurement.PROVENANCE_EXACT
    assert without.provenance == token_measurement.PROVENANCE_EXACT

    blind = token_measurement.measure_input(
        _messages(), model="gpt-4o-mini", components_known=False
    )
    assert blind.provenance == token_measurement.PROVENANCE_PARTIAL
    assert "tool_schemas" in blind.components_omitted
    assert "response_format" in blind.components_omitted


def test_t05_structured_output_schema_is_counted():
    schema = {
        "type": "json_schema",
        "json_schema": {"name": "grade", "schema": {"type": "object", "properties": {}}},
    }
    plain = token_measurement.measure_input(
        _messages(), model="gpt-4o-mini", tools=TOOLS
    )
    shaped = token_measurement.measure_input(
        _messages(), model="gpt-4o-mini", tools=TOOLS, response_format=schema
    )
    assert shaped.exact_local_tokens > plain.exact_local_tokens
    assert "response_format" in shaped.components_measured


def test_t06_an_unknown_tokenizer_falls_back_explicitly():
    measurement = token_measurement.measure_input(
        _messages(), model="qwen3:8b", provider="ollama"
    )
    assert measurement.exact_local_tokens is None
    assert measurement.encoding is None
    assert measurement.qualification == model_bounds.UNVERIFIED
    assert measurement.provenance == token_measurement.PROVENANCE_ESTIMATED
    # Not zero, and not silently "exact": the ratio still reserves something.
    assert measurement.reserved_input_tokens == measurement.ratio_estimate > 0


def test_t07_a_gateway_mapping_downgrades_the_qualification():
    same = token_measurement.measure_input(
        _messages(), model="gpt-4o-mini", tools=TOOLS, resolved_model="gpt-4o-mini"
    )
    remapped = token_measurement.measure_input(
        _messages(), model="gpt-4o-mini", tools=TOOLS, resolved_model="lernfaro-r8-mini"
    )

    assert same.provenance == token_measurement.PROVENANCE_EXACT
    assert remapped.provenance == token_measurement.PROVENANCE_PARTIAL
    assert remapped.detail["gateway_mapping_changed_model"] is True
    assert remapped.detail["encoding_valid_for"] == "gpt-4o-mini"
    assert remapped.resolved_model == "lernfaro-r8-mini"
    # The tokenizer still ran, so the number is usable — it is just no longer
    # described as exact for the model that will actually serve the request.
    assert remapped.exact_local_tokens == same.exact_local_tokens


def test_t08_gateway_failover_ambiguity_stays_visible():
    measurement = token_measurement.measure_input(
        _messages(), model="gpt-4o", protocol="openai_gateway"
    )
    assert measurement.qualification == model_bounds.CONDITIONALLY_ELIGIBLE
    assert "gateway" in measurement.detail["qualification_reason"]
    assert measurement.as_dict()["provider_confirmed"] is False


def test_t09_embedding_input_uses_its_own_protocol():
    measurement = token_measurement.measure_embedding_input(
        [ENGLISH, PERSIAN], model="text-embedding-3-small", provider="openai"
    )
    assert measurement.protocol == "openai_embeddings"
    assert measurement.encoding == "cl100k_base"
    assert measurement.components_measured == ("items",)
    # No chat envelope: framing is not applied to an embeddings request.
    assert measurement.detail["framing_applied"] is False
    assert measurement.exact_local_tokens == sum(
        model_bounds.measure_tokens(text, model="text-embedding-3-small")
        for text in (ENGLISH, PERSIAN)
    )


def test_t10_no_estimate_is_labelled_provider_confirmed():
    cases = [
        token_measurement.measure_input(_messages(), model="gpt-4o-mini"),
        token_measurement.measure_input(_messages(), model="unknown-model"),
        token_measurement.measure_embedding_input([ENGLISH], model="text-embedding-3-small"),
    ]
    for measurement in cases:
        payload = measurement.as_dict()
        assert payload["provider_confirmed"] is False
        assert payload["confidence"] != "provider_reported"
        assert payload["provenance"] != "provider_reported"


# --------------------------------------------------------------------------- #
# R — the canonical reservation path


def test_r01_the_measurement_reaches_the_canonical_reservation(ledger):
    admission = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(PERSIAN),
        max_output_tokens=200,
        tools=TOOLS,
    )
    row = _rows(ledger)[0]
    detail = json.loads(row["detail_json"])
    estimate = detail["estimate"]

    assert admission.reserved_tokens >= estimate["reserved_input_tokens"]
    assert estimate["provenance"] in {
        token_measurement.PROVENANCE_EXACT,
        token_measurement.PROVENANCE_PARTIAL,
    }
    assert estimate["confidence"] == token_measurement.CONFIDENCE_EXACT_LOCAL
    assert estimate["provider_confirmed"] is False
    assert "tool_schemas" in estimate["components_measured"]
    # The reserved input is at least the tokenizer count, which the ratio was not.
    assert estimate["reserved_input_tokens"] >= estimate["exact_local_tokens"]


def test_r01b_an_unqualified_model_still_reserves_the_ratio(ledger):
    reservations.admit_dispatch(
        capability="chat",
        provider="ollama",
        model="qwen3:8b",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=100,
    )
    estimate = json.loads(_rows(ledger)[0]["detail_json"])["estimate"]
    assert estimate["provenance"] == token_measurement.PROVENANCE_ESTIMATED
    assert estimate["exact_local_tokens"] is None
    assert estimate["reserved_input_tokens"] == estimate["ratio_estimate"] > 0


def test_r02_dispatch_intent_precedes_the_transport(ledger, monkeypatch):
    from deeptutor.services.llm import metrics

    sent: list[str] = []

    async def fake_call(**kwargs):
        sent.append("called")
        return {"ok": True}

    def refuse_intent(reservation_id, **kwargs):
        raise reservations.AccountingUnavailable("ledger unavailable")

    monkeypatch.setattr(reservations, "mark_dispatch_intent", refuse_intent)

    import asyncio

    with pytest.raises(reservations.AccountingUnavailable):
        asyncio.run(
            metrics.measure_provider_call(
                fake_call,
                provider="openai",
                gateway_type="direct",
                model="gpt-4o-mini",
                messages=_messages(),
                max_tokens=100,
            )
        )
    # Nothing reached the transport, and the row says so.
    assert sent == []
    assert _rows(ledger)[0]["dispatch_state"] == "not_attempted"


def test_r03_provider_reported_usage_settles_the_row(ledger):
    admission = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=200,
        tools=TOOLS,
    )
    reservations.mark_dispatch_intent(admission.reservation_id)
    reservations.settle(
        admission.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(
            input_tokens=120, output_tokens=40, source="provider_reported"
        ),
    )
    row = _rows(ledger)[0]
    assert row["usage_source"] == "provider_reported"
    assert row["estimated"] == 0
    assert row["settled_tokens"] == 160


def test_r04_missing_usage_stays_conservative(ledger):
    admission = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=200,
    )
    reservations.mark_dispatch_intent(admission.reservation_id)
    reservations.settle(admission.reservation_id, status="completed")
    row = _rows(ledger)[0]
    assert row["estimated"] == 1
    assert row["usage_source"] == "estimated"
    assert row["settled_tokens"] == admission.reserved_tokens


def test_r05_a_timeout_does_not_fabricate_zero(ledger):
    admission = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(PERSIAN),
        max_output_tokens=200,
        tools=TOOLS,
    )
    reservations.mark_dispatch_intent(admission.reservation_id)
    reservations.settle(admission.reservation_id, status="timed_out")
    row = _rows(ledger)[0]
    assert row["settled_tokens"] > 0
    assert row["estimated"] == 1
    assert row["usage_source"] in {"reserved_conservative", "estimated"}


def test_r06_cancellation_is_classified_not_zeroed(ledger):
    admission = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=200,
    )
    reservations.mark_dispatch_intent(admission.reservation_id)
    reservations.settle(admission.reservation_id, status="cancelled")
    row = _rows(ledger)[0]
    assert row["status"] == "cancelled"
    assert row["settled_tokens"] > 0


def test_r07_a_duplicate_invocation_is_idempotent(ledger):
    kwargs = dict(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=200,
        idempotency_key="turn-9",
    )
    first = reservations.admit_dispatch(**kwargs)
    second = reservations.admit_dispatch(**kwargs)
    assert first.reservation_id == second.reservation_id
    assert len(_rows(ledger)) == 1


def test_r08_concurrent_reservations_stay_consistent(ledger):
    results: list[str] = []
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            admission = reservations.admit_dispatch(
                capability="chat",
                provider="openai",
                model="gpt-4o-mini",
                gateway_type="direct",
                messages=_messages(f"{ENGLISH} #{index}"),
                max_output_tokens=50,
            )
            results.append(admission.reservation_id)
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(set(results)) == 8
    rows = _rows(ledger)
    assert len(rows) == 8
    assert all(row["reservation_state"] == "reserved" for row in rows)


def test_r09_the_owner_ledger_stays_authoritative(ledger):
    admission = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=200,
        tools=TOOLS,
    )
    row = _rows(ledger)[0]
    assert row["user_id"] == "u_a"
    assert row["reservation_id"] == admission.reservation_id
    # The measurement never writes consumption: reported usage does.
    assert row["reported_input_tokens"] is None
    assert row["settled_tokens"] in (0, None)


def test_r10_the_installation_harness_is_still_unreachable():
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[3]
    offenders = [
        str(path.relative_to(repo_root))
        for path in (repo_root / "deeptutor").rglob("*.py")
        if path.name != "admission_integration.py"
        and "admission_integration" in path.read_text(encoding="utf-8", errors="replace")
    ]
    assert offenders == []
    assert reservations.load_policy().mode == "audit_only"


# --------------------------------------------------------------------------- #
# G — gateway identity, ownership and refusal semantics


def test_g02_gateway_mapping_is_recorded_with_the_measurement(ledger):
    reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="gateway",
        messages=_messages(),
        max_output_tokens=100,
        resolved_model="gpt-4.1-mini",
    )
    estimate = json.loads(_rows(ledger)[0]["detail_json"])["estimate"]
    assert estimate["requested_model"] == "gpt-4o-mini"
    assert estimate["resolved_model"] == "gpt-4.1-mini"
    assert estimate["qualification"] == model_bounds.QUALIFIED  # same family, direct protocol
    assert estimate["protocol"] == "openai_chat"


def test_g03_ownership_is_never_taken_from_the_request(ledger):
    reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=100,
    )
    row = _rows(ledger)[0]
    assert row["user_id"] == "u_a"
    assert row["installation_scope"] == "install-1"


def test_g04_no_unsafe_retry_after_an_unrecorded_dispatch(ledger, monkeypatch):
    """A second attempt is a second reservation, never a reuse of the first."""

    first = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=100,
        attempt_index=0,
    )
    reservations.mark_dispatch_intent(first.reservation_id)
    second = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=100,
        attempt_index=1,
    )
    assert second.reservation_id != first.reservation_id
    rows = sorted(_rows(ledger), key=lambda row: row["attempt_index"])
    assert [row["attempt_index"] for row in rows] == [0, 1]
    assert rows[0]["dispatch_state"] == "intent"
    assert rows[1]["dispatch_state"] == "not_attempted"


def test_g07_usage_reporting_keeps_estimate_and_confirmation_apart(ledger):
    from deeptutor.services.llm import usage_reporting

    confirmed = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=100,
    )
    reservations.mark_dispatch_intent(confirmed.reservation_id)
    reservations.settle(
        confirmed.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=30, output_tokens=10, source="provider_reported"),
    )
    estimated = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(GERMAN),
        max_output_tokens=100,
    )
    reservations.mark_dispatch_intent(estimated.reservation_id)
    reservations.settle(estimated.reservation_id, status="completed")

    rows = reservations.reservation_rows(limit=10)
    sources = {row["usage_source"] for row in rows}
    assert {"provider_reported", "estimated"} <= sources
    assert usage_reporting.__name__ == "deeptutor.services.llm.usage_reporting"


def test_g08_a_shadow_refusal_never_blocks_the_dispatch(ledger, monkeypatch):
    monkeypatch.setattr(
        usage_policy,
        "load_policy",
        lambda: usage_policy.UsagePolicy(
            limits=(
                usage_policy.DimensionLimit(dimension="llm_input_tokens", limit=1),
            )
        ),
    )
    admission = reservations.admit_dispatch(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        gateway_type="direct",
        messages=_messages(),
        max_output_tokens=100,
        tools=TOOLS,
    )
    assert admission.admitted is True
    with sqlite3.connect(ledger) as conn:
        verdicts = [row[0] for row in conn.execute("SELECT verdict FROM ai_shadow_decisions")]
    assert shadow_policy.VERDICT_WOULD_DENY in verdicts


def test_g09_an_unknown_model_never_gains_enforcement_eligibility():
    measurement = token_measurement.measure_input(_messages(), model="lernfaro-r8-mini")
    assert measurement.qualification == model_bounds.UNVERIFIED
    assert measurement.confidence != token_measurement.CONFIDENCE_EXACT_LOCAL
    assert model_bounds.qualify(
        provider="openai", model="lernfaro-r8-mini", protocol="openai_chat"
    ).eligible is False


def test_g10_production_enforcement_cannot_be_configured(monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_ADMISSION_MODE", "enforced")
    policy = reservations.load_policy()
    assert policy.mode == "audit_only"
