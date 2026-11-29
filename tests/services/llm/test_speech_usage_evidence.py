"""C11 acceptance: P1–P4, speech usage provenance and the preserved USD budget.

The question is not "can we estimate speech cost" — the Product already does. It is
"does any speech provider hand back a usage receipt, and does the Product claim one
anyway?" For both supported providers the answer is no, and the code must say so.
"""

from __future__ import annotations

import io
import wave
from dataclasses import fields

import pytest

from deeptutor.services.llm import usage_policy
from deeptutor.services.narration import gemini_tts
from deeptutor.services.narration.contract import NarrationResult
from deeptutor.services.narration.service import NarrationBudget


def _wav_bytes(seconds: float, *, rate: int = 24000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return buffer.getvalue()


# P1 ------------------------------------------------------------------------


def test_p01_the_speech_result_contract_carries_no_provider_usage():
    """There is no field in which a provider receipt could arrive."""

    names = {field.name for field in fields(NarrationResult)}
    assert "usage" not in names
    assert "provider_usage" not in names
    assert "provider_tokens" not in names
    # What it does carry: the client-known input size and the measured output.
    assert {"characters", "duration_seconds", "cost_usd"} <= names


def test_p01b_duration_is_measured_from_the_returned_bytes():
    measured, container = gemini_tts.audio_duration_seconds(_wav_bytes(1.5))
    assert container in {"wav", "wave"}
    assert measured is not None and abs(measured - 1.5) < 0.05


# P2 ------------------------------------------------------------------------


def test_p02_missing_provider_usage_is_labelled_unknown_not_confirmed():
    dimensions = usage_policy.DIMENSIONS
    assert dimensions["tts_audio_seconds"].evidence == "measured"
    assert dimensions["tts_audio_tokens"].evidence == "derived"
    # Nothing in the speech dimensions claims a provider-reported figure, and the
    # two speech-token dimensions are marked as not directly measurable.
    speech = {name: spec for name, spec in dimensions.items() if name.startswith("tts_")}
    assert speech
    assert all(spec.evidence in {"measured", "derived", "unsupported"} for spec in speech.values())
    assert all(spec.evidence != "provider_reported" for spec in dimensions.values())


# P3 ------------------------------------------------------------------------


def test_p03_derived_audio_units_are_quantized_from_duration():
    per_second = gemini_tts.AUDIO_TOKENS_PER_SECOND
    assert gemini_tts.audio_tokens_for_seconds(1.0) == per_second
    assert gemini_tts.audio_tokens_for_seconds(4.0) == per_second * 4
    # A ten-second clip is a derived figure, and stays one: the constant is a price
    # table input, not a provider measurement.
    assert gemini_tts.audio_tokens_for_seconds(10.0) == per_second * 10


# P4 ------------------------------------------------------------------------


def test_p04_the_narration_usd_budget_still_gates_before_dispatch():
    budget = NarrationBudget(max_usd=0.02)
    assert budget.approved is True

    budget.check(0.015)  # fits
    budget.charge(0.015, 900)
    assert budget.remaining_usd == pytest.approx(0.005)
    assert budget.requests == 1 and budget.characters == 900

    with pytest.raises(Exception) as exceeded:
        budget.check(0.01)
    assert getattr(exceeded.value, "code", "") == "budget_exceeded"
    # A refusal does not charge.
    assert budget.requests == 1


def test_p04b_an_unapproved_budget_blocks_every_request():
    budget = NarrationBudget(max_usd=None)
    assert budget.approved is False
    with pytest.raises(Exception) as blocked:
        budget.check(0.001)
    assert getattr(blocked.value, "code", "") == "budget_unconfigured"
    assert budget.spent_usd == 0.0


def test_p04c_the_usd_budget_is_separate_from_token_caps():
    """The USD ceiling and any future token cap are different instruments."""

    budget = NarrationBudget(max_usd=0.05)
    budget.charge(0.05, 4000)
    assert budget.remaining_usd == 0.0
    # Exhausting the USD budget says nothing about installation token capacity, and
    # vice versa: the USD ceiling is not one of the native-unit dimensions, and no
    # dimension is derived from it.
    dimensions = usage_policy.DIMENSIONS
    assert "narration_usd" not in dimensions
    assert "llm_input_tokens" in dimensions
    assert "tts_audio_seconds" in dimensions
