"""The pilot runner, end to end, without Azure.

``run_pilot`` is the one code path an operator runs by hand, once, against a
paid endpoint. Everything it depends on is tested elsewhere (the adapter's
request shape, the corpus, the page) but the orchestration itself — forty
requests, forty files, a manifest, a refusal before the first billable call —
had no test. A defect there costs money to discover.

These tests use a provider double, so they prove the runner's bookkeeping and
its refusals. They prove nothing about Azure: no request leaves the process and
no claim is made that speech was synthesised.
"""

from __future__ import annotations

import asyncio
import io
import json
import pathlib
import struct
from types import SimpleNamespace
import wave

import pytest

from deeptutor.services.narration import azure_speech as az
from deeptutor.services.narration import corpus
from deeptutor.services.narration.contract import (
    NarrationCapabilities,
    NarrationError,
    NarrationResult,
)
from deeptutor.services.narration.pilot import (
    PILOT_CEILING_USD,
    PilotBlocked,
    _comparison_page,
    estimate_pilot_cost,
    run_pilot,
)

AZURE_HOST = "https://swedencentral.tts.speech.microsoft.com"
FORMAT = "audio-24khz-48kbitrate-mono-mp3"


def _wav(seconds: float = 0.5) -> bytes:
    """A real, decodable WAV so sniffing and duration parsing are exercised."""

    buffer = io.BytesIO()
    rate = 24_000
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"".join(struct.pack("<h", 0) for _ in range(int(rate * seconds))))
    return buffer.getvalue()


class FakeProvider:
    """A provider double: real bytes, no network, no speech."""

    provider_id = "azure_speech"
    model_version = "azure-neural-standard"

    def __init__(
        self,
        *,
        endpoint: str = AZURE_HOST,
        fail: frozenset[tuple[str, str]] = frozenset(),
        configured: bool = True,
        enabled: bool = True,
        reason_key: str = "",
    ) -> None:
        self.settings = SimpleNamespace(endpoint_url=f"{endpoint}/cognitiveservices/v1")
        self.calls: list = []
        self._fail = fail
        self._configured = configured
        self._enabled = enabled
        self._reason_key = reason_key

    def capabilities(self) -> NarrationCapabilities:
        return NarrationCapabilities(
            provider_id=self.provider_id,
            configured=self._configured,
            enabled=self._enabled,
            voices=az.FA_IR_VOICES,
            formats=(FORMAT,),
            reason_key=self._reason_key,
        )

    async def synthesize(self, request) -> NarrationResult:
        self.calls.append((request.voice, request.text))
        if (request.voice, request.text) in self._fail:
            raise NarrationError("rate_limited", public_message="slow down", retryable=True)
        return NarrationResult(
            audio=_wav(),
            content_type="audio/wav",
            output_format=request.output_format,
            provider=self.provider_id,
            model_version=self.model_version,
            voice=request.voice,
            locale=request.locale,
            characters=request.characters,
            duration_seconds=0.5,
            cost_usd=0.0,
            synthetic=False,
            latency_ms=1,
        )


def _run(tmp_path: pathlib.Path, provider, *, budget=0.10, voices=None):
    return asyncio.run(
        run_pilot(
            provider=provider,
            voices=list(voices or az.FA_IR_VOICES),
            output_dir=tmp_path / "pilot",
            budget_usd=budget,
        )
    )


def test_the_pilot_writes_one_file_per_sentence_per_voice(tmp_path):
    provider = FakeProvider()
    manifest = _run(tmp_path, provider)

    assert manifest["totals"]["requests"] == 40
    assert manifest["totals"]["ok"] == 40
    assert manifest["totals"]["failed"] == 0
    assert len(provider.calls) == 40

    files = sorted((tmp_path / "pilot" / "audio").rglob("*.mp3"))
    assert len(files) == 40
    for voice in az.FA_IR_VOICES:
        assert len(list((tmp_path / "pilot" / "audio" / voice).glob("*.mp3"))) == 20

    # Both voices read the identical corpus; that is the whole point of a
    # comparison, and a drift here would silently compare different sentences.
    spoken = {
        name: [text for called_voice, text in provider.calls if called_voice == name]
        for name in az.FA_IR_VOICES
    }
    assert len({tuple(texts) for texts in spoken.values()}) == 1
    assert [sentence.text for sentence in corpus.SENTENCES] == spoken[az.FA_IR_VOICES[0]]


def test_the_manifest_stays_private_and_pending_review(tmp_path):
    manifest = _run(tmp_path, FakeProvider())

    assert manifest["private"] is True
    assert manifest["published"] is False
    # Automated checks proved the files are audio. Only a listener can judge
    # pronunciation, so the runner must never record this as reviewed.
    assert manifest["human_review"]["status"] == "pending"
    assert manifest["human_review"]["reviewed_at"] == ""
    assert manifest["corpus"]["sentences"] == 20
    assert manifest["format"] == FORMAT


def test_the_pilot_refuses_without_a_budget_before_any_request(tmp_path):
    provider = FakeProvider()
    for budget in (None, 0, -1):
        with pytest.raises(PilotBlocked) as caught:
            _run(tmp_path, provider, budget=budget)
        assert caught.value.reason_key == "budgetUnconfigured"
    assert provider.calls == []


def test_the_pilot_refuses_before_any_request_when_not_configured(tmp_path):
    provider = FakeProvider(configured=False, enabled=False, reason_key="notConfigured")
    with pytest.raises(PilotBlocked) as caught:
        _run(tmp_path, provider)
    assert caught.value.reason_key == "notConfigured"
    assert provider.calls == []


def test_a_disabled_pilot_refuses_even_with_a_budget(tmp_path):
    provider = FakeProvider(enabled=False, reason_key="pilotDisabled")
    with pytest.raises(PilotBlocked) as caught:
        _run(tmp_path, provider)
    assert caught.value.reason_key == "pilotDisabled"
    assert provider.calls == []


def test_an_estimate_above_the_budget_is_refused_before_spending(tmp_path):
    provider = FakeProvider()
    with pytest.raises(PilotBlocked) as caught:
        _run(tmp_path, provider, budget=0.001)
    assert caught.value.reason_key == "budgetExceeded"
    assert provider.calls == []


def test_a_budget_above_the_pilot_cap_is_clamped_not_trusted(tmp_path):
    # A copied example or a decimal typo must not authorise a larger spend.
    manifest = _run(tmp_path, FakeProvider(), budget=5.0)

    assert PILOT_CEILING_USD == 0.10
    assert manifest["budget_usd"] == pytest.approx(PILOT_CEILING_USD)
    assert manifest["requested_budget_usd"] == 5.0
    assert manifest["pilot_ceiling_usd"] == PILOT_CEILING_USD


def test_a_lower_budget_is_honoured_exactly(tmp_path):
    manifest = _run(tmp_path, FakeProvider(), budget=0.05)
    assert manifest["budget_usd"] == pytest.approx(0.05)


def test_a_failed_sentence_is_recorded_and_leaves_no_file(tmp_path):
    broken = frozenset({(az.FA_IR_VOICES[0], corpus.SENTENCES[6].text)})
    provider = FakeProvider(fail=broken)
    manifest = _run(tmp_path, provider)

    failed = [row for row in manifest["rows"] if row["status"] != "ok"]
    assert len(failed) == 1
    assert failed[0]["sentence_id"] == corpus.SENTENCES[6].sentence_id
    assert failed[0]["error_code"] == "rate_limited"
    assert failed[0]["file"] == ""

    # The other voice still produced this sentence, so the comparison page must
    # show a real failure for one column rather than an empty success for both.
    assert manifest["totals"]["ok"] == 39
    missing = (
        tmp_path / "pilot" / "audio" / az.FA_IR_VOICES[0] / f"{corpus.SENTENCES[6].sentence_id}.mp3"
    )
    assert not missing.exists()

    page = (tmp_path / "pilot" / "index.html").read_text(encoding="utf-8")
    assert "rate_limited" in page


def test_the_manifest_records_which_host_produced_the_audio(tmp_path):
    manifest = _run(tmp_path, FakeProvider(endpoint=AZURE_HOST))
    assert manifest["endpoint"] == {
        "endpoint_host": "swedencentral.tts.speech.microsoft.com",
        "provenance": "azure_speech",
    }


def test_a_non_azure_endpoint_is_labelled_and_the_page_says_so(tmp_path):
    # A rehearsal against a local stand-in must not be mistakable for a pilot.
    manifest = _run(tmp_path, FakeProvider(endpoint="http://127.0.0.1:8123"))
    assert manifest["endpoint"]["provenance"] == "non_azure_endpoint"

    page = _comparison_page(manifest)
    assert "not produced by Azure Speech" in page


def test_the_pilot_never_records_a_credential(tmp_path):
    manifest = _run(tmp_path, FakeProvider())
    blob = json.dumps(manifest, ensure_ascii=False)
    page = (tmp_path / "pilot" / "index.html").read_text(encoding="utf-8")

    for needle in ("Ocp-Apim", "subscription-key", "AZURE_SPEECH_KEY"):
        assert needle not in blob
        assert needle not in page


def test_the_estimate_covers_both_voices_and_the_whole_corpus():
    estimate = estimate_pilot_cost(voices=2)
    assert estimate["sentences"] == 20
    assert estimate["characters_per_voice"] == corpus.total_characters()
    # Twenty sentences, spoken twice. An estimate that forgot the second voice
    # would halve the number the operator approves.
    assert estimate["characters_total"] == corpus.total_characters() * 2
    assert estimate["estimated_usd"] < PILOT_CEILING_USD
