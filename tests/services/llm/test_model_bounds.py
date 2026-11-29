"""C11 acceptance: Q1–Q10, per-model token bounds.

The measured numbers in this file are real tokenizer output from the encodings that
ship in the environment, and the comparison they make is the one that matters for a
reservation: **is the Product's own estimate an upper bound?** For Persian it is not.
"""

from __future__ import annotations

import pytest

from deeptutor.services.llm import model_bounds

PERSIAN = "تبدیل فوریه را گام به گام برای یک دانشجوی سال اول توضیح دهید."
GERMAN = "Erkläre die Fourier-Transformation einem Erstsemester Schritt für Schritt."
ENGLISH = "Explain the Fourier transform to a first-year student, step by step."
LONG = " ".join([ENGLISH] * 40)


def _messages(text: str, *, system: str = "You are a tutor.") -> list[dict]:
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": text},
    ]


# Q1 ------------------------------------------------------------------------


def test_q01_a_qualification_names_the_exact_tuple():
    qualified = model_bounds.qualify(provider="openai", model="gpt-4o-mini", protocol="openai_chat")
    assert qualified.verdict == model_bounds.QUALIFIED
    assert (qualified.provider, qualified.model, qualified.protocol) == (
        "openai",
        "gpt-4o-mini",
        "openai_chat",
    )
    assert qualified.encoding == "o200k_base"
    assert qualified.eligible is True

    # Same model, a gateway protocol: the encoding is known, the serialized shape
    # is not the Product's, so it cannot be called qualified.
    gateway = model_bounds.qualify(provider="openai", model="gpt-4o-mini", protocol="openai_gateway")
    assert gateway.verdict == model_bounds.CONDITIONALLY_ELIGIBLE
    assert "gateway" in gateway.reason


def test_q01b_a_family_is_not_qualified_from_one_member():
    families = ["gpt-4o-mini", "text-embedding-3-small", "o3-mini"]
    verdicts = {
        model: model_bounds.qualify(provider="openai", model=model, protocol="openai_chat").verdict
        for model in families
    }
    # Each model carries its own encoding; nothing here says "all of OpenAI".
    assert verdicts == {model: model_bounds.QUALIFIED for model in families}
    assert all(
        model_bounds.qualify(provider="openai", model=model, protocol="openai_chat").universal is False
        for model in families
    )


# Q2 ------------------------------------------------------------------------


@pytest.mark.parametrize("text", [ENGLISH, GERMAN, PERSIAN, LONG])
def test_q02_multilingual_input_is_counted_with_a_real_tokenizer(text):
    bound = model_bounds.bound_for(_messages(text), model="gpt-4o-mini")
    assert bound.counted_tokens > 0
    assert bound.bound >= bound.counted_tokens
    assert bound.scope == "fixture_set_verified"


def test_q02b_the_production_estimate_UNDER_counts_persian():
    """The C10 finding, now measured rather than suspected."""

    persian = model_bounds.bound_for(_messages(PERSIAN), model="gpt-4o-mini")
    english = model_bounds.bound_for(_messages(ENGLISH), model="gpt-4o-mini")

    # Persian needs more tokens per character than Latin text, so `len / 3.5`
    # lands below the real count before any framing is added.
    assert persian.counted_tokens > persian.production_estimate
    assert persian.estimate_is_upper_bound is False
    assert english.counted_tokens <= english.production_estimate
    # A reservation built from the estimate alone would admit this request short.
    assert persian.estimate_shortfall > 0


# Q3 ------------------------------------------------------------------------


def test_q03_tool_schemas_are_prompt_tokens():
    tools = [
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
    plain = model_bounds.bound_for(_messages(ENGLISH), model="gpt-4o-mini")
    with_tools = model_bounds.bound_for(_messages(ENGLISH), model="gpt-4o-mini", tools=tools)
    assert with_tools.bound > plain.bound

    schema = {"type": "json_schema", "json_schema": {"name": "answer", "schema": {"type": "object"}}}
    with_schema = model_bounds.bound_for(
        _messages(ENGLISH), model="gpt-4o-mini", response_format=schema
    )
    assert with_schema.bound > plain.bound


# Q4 ------------------------------------------------------------------------


def test_q04_dated_aliases_keep_their_family_encoding():
    assert model_bounds.encoding_for("gpt-4o-mini-2024-07-18") == "o200k_base"
    assert model_bounds.encoding_for("gpt-4.1-nano") == "o200k_base"
    assert model_bounds.encoding_for("text-embedding-3-large") == "cl100k_base"
    # A gateway alias that hides the upstream model cannot be resolved to a
    # tokenizer at all, and must not borrow one from a neighbouring family.
    assert model_bounds.encoding_for("lernfaro-r8-mini") is None
    assert model_bounds.encoding_for("qwen3:8b") is None


# Q5 ------------------------------------------------------------------------


def test_q05_unknown_tokenizer_stays_unqualified():
    verdict = model_bounds.qualify(provider="ollama", model="qwen3:8b", protocol="openai_chat")
    assert verdict.verdict == model_bounds.UNVERIFIED
    assert verdict.encoding is None
    assert "not a substitute" in verdict.reason

    with pytest.raises(model_bounds.EncodingUnavailable):
        model_bounds.bound_for(_messages(ENGLISH), model="qwen3:8b")
    with pytest.raises(model_bounds.EncodingUnavailable):
        model_bounds.measure_tokens(ENGLISH, model="lernfaro-r8-mini")


# Q6/Q7 ---------------------------------------------------------------------


def test_q06_the_output_cap_parameter_is_chosen_per_family():
    modern = model_bounds.assess_output_cap(provider="openai", model="gpt-5.1", protocol="openai_chat")
    legacy = model_bounds.assess_output_cap(provider="openai", model="gpt-3.5-turbo", protocol="openai_chat")

    assert modern["parameter"] == "max_completion_tokens"
    assert legacy["parameter"] == "max_tokens"
    # Correct parameter, unverified adherence: never QUALIFIED without a paid call.
    assert modern["verdict"] == model_bounds.CONDITIONALLY_ELIGIBLE
    assert modern["adherence_verified"] is False


def test_q07_an_unsettable_cap_is_not_eligible():
    verdict = model_bounds.assess_output_cap(
        provider="openai", model="gpt-4o-mini", protocol="gateway_streaming"
    )
    assert verdict["verdict"] == model_bounds.NOT_ELIGIBLE
    assert "cannot set an output cap" in verdict["reason"]


# Q8 ------------------------------------------------------------------------


def test_q08_gateway_failover_uncertainty_is_carried_not_hidden():
    verdict = model_bounds.qualify(provider="openai", model="gpt-4o", protocol="openai_gateway")
    assert verdict.verdict == model_bounds.CONDITIONALLY_ELIGIBLE
    cap = model_bounds.assess_output_cap(provider="openai", model="gpt-4o", protocol="openai_gateway")
    assert cap["verdict"] == model_bounds.NOT_ELIGIBLE
    assert cap["adherence_verified"] is False


# Q9 ------------------------------------------------------------------------


def test_q09_nothing_here_is_provider_reported():
    bound = model_bounds.bound_for(_messages(ENGLISH), model="gpt-4o-mini")
    payload = bound.as_dict()
    assert payload["scope"] == "fixture_set_verified"
    assert "provider_reported" not in payload.values()
    # The reserved amount is a pre-dispatch bound, so there is no "confirmed" flag
    # to mistake for a provider receipt.
    assert "confirmed" not in payload


def test_q09b_derived_speech_units_are_not_provider_confirmed():
    from deeptutor.services.llm import usage_policy

    dimensions = usage_policy.DIMENSIONS
    assert dimensions["tts_audio_seconds"].evidence == "measured"
    assert dimensions["tts_audio_tokens"].evidence == "derived"
    assert all(dimension.evidence != "provider_reported" for dimension in dimensions.values())


# Q10 -----------------------------------------------------------------------


def test_q10_a_fixture_set_is_not_a_universal_bound():
    families = ["gpt-4o-mini", "gpt-4.1", "text-embedding-3-small", "o3-mini"]
    for model in families:
        verdict = model_bounds.qualify(provider="openai", model=model, protocol="openai_chat")
        assert verdict.eligible is True
        assert verdict.universal is False
        assert verdict.source == "documented model family encoding"

    bound = model_bounds.bound_for(_messages(LONG), model="gpt-4o-mini")
    assert bound.scope == "fixture_set_verified"
    assert "universal" not in bound.as_dict()


# The framing allowance can only widen the bound ---------------------------------


def test_the_framing_allowance_is_additive():
    bound = model_bounds.bound_for(_messages(ENGLISH), model="gpt-4o-mini")
    expected = (
        bound.counted_tokens
        + model_bounds.FRAMING_TOKENS_BASE
        + model_bounds.FRAMING_TOKENS_PER_MESSAGE * 2
    )
    assert bound.framing_tokens > 0
    assert bound.bound == expected
