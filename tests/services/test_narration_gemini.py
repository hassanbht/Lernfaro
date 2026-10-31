"""The Google Gemini TTS adapter, without ever contacting Google.

Every test here either reads a pure function or drives the adapter through an
``httpx`` transport double. The double is labelled as such: a request that the
transport answers proves the adapter's request shape, its response handling and its
refusals, and proves nothing about Google's service, its voices or the quality of
any speech.

The refusals matter most. This adapter spends money on someone else's account, so
the tests that matter are the ones that show it does *not* spend: no key, no pilot
flag, no budget, a model nobody documented, an unaffordable request.
"""

from __future__ import annotations

import base64
import io
import struct
import wave

import pytest

from deeptutor.services.narration import gemini_tts as gem
from deeptutor.services.narration.contract import NarrationError, NarrationRequest
from deeptutor.services.narration.pricing import (
    AUDIO_TOKENS_PER_SECOND,
    PriceUnknown,
    audio_tokens_for_seconds,
    gemini_price,
)

FAKE_KEY = "fake-key-for-tests-not-a-credential"
PERSIAN = "الگوریتم جستجوی دودویی یا Binary Search، هر بار فضای جستجو را نصف می‌کند."


def _wav(seconds: float = 1.0, rate: int = 24_000) -> bytes:
    """A real, decodable WAV so sniffing and duration parsing are exercised."""

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"".join(struct.pack("<h", 0) for _ in range(int(rate * seconds))))
    return buffer.getvalue()


def _payload(audio: bytes | None = None, *, mime: str = "audio/wav") -> dict:
    data = base64.b64encode(_wav() if audio is None else audio).decode("ascii")
    return {
        "steps": [
            {
                "type": "model_output",
                "content": [{"type": "audio", "data": data, "mime_type": mime}],
            }
        ]
    }


class _NoNetwork:
    """Stands in for ``httpx.AsyncClient`` and fails if anything constructs it.

    A refusal that happens *after* the socket was opened is not the refusal this
    project claims, so these tests make the construction itself an error.
    """

    constructed = 0

    def __init__(self, *args, **kwargs):  # noqa: D107 - a deliberate tripwire
        type(self).constructed += 1
        raise AssertionError("a network client was constructed when it should not be")


def _recording_transport(status: int, payload: dict, *, seen: list | None = None):
    """An httpx transport double that records the request and returns ``payload``."""

    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=payload)

    return httpx.MockTransport(handler)


def _ready_env(**overrides: str) -> dict[str, str]:
    env = {
        gem.KEY_ENV: FAKE_KEY,
        gem.PILOT_ENV: "1",
        gem.BUDGET_ENV: "0.25",
    }
    env.update(overrides)
    return env


def _provider(environ: dict[str, str], transport=None) -> gem.GoogleGeminiTtsProvider:
    return gem.GoogleGeminiTtsProvider(
        gem.GeminiTtsSettings.from_env(environ),
        budget=gem.GeminiBudget.from_env(environ),
        transport=transport,
    )


def _request(**overrides) -> NarrationRequest:
    fields = {
        "text": PERSIAN,
        "locale": "fa-IR",
        "voice": gem.DEFAULT_VOICE,
        "provider": gem.PROVIDER_ID,
        "model_version": "gemini-3.8-flash-tts",
        "output_format": "audio/wav",
        "style": gem.PERSIAN_STYLE_INSTRUCTION,
    }
    fields.update(overrides)
    return NarrationRequest(**fields)


# --------------------------------------------------------------------------- #
# Documented surface
# --------------------------------------------------------------------------- #


def test_only_the_two_documented_models_are_named():
    assert gem.MODELS == ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
    assert gem.DEFAULT_MODEL in gem.MODELS


def test_the_interactions_path_and_header_are_the_documented_ones():
    settings = gem.GeminiTtsSettings.from_env(_ready_env())

    assert settings.endpoint_url == (
        "https://generativelanguage.googleapis.com/v1beta/interactions"
    )
    assert gem.INTERACTIONS_PATH == "v1beta/interactions"


def test_the_recorded_prices_are_the_published_standard_rates():
    flash = gemini_price("gemini-3.8-flash-tts")
    lite = gemini_price("gemini-3.8-flash-lite-tts")

    assert flash.usd_per_million_input_tokens == 0.50
    assert flash.usd_per_million_audio_output_tokens == 9.00
    assert lite.usd_per_million_audio_output_tokens == 6.00
    assert flash.verified_on == "2026-10-27"
    assert flash.schedule_change_on == "2027-01-01"


def test_the_free_tier_training_term_is_recorded_per_model():
    # The published terms differ between tiers, and that difference is a privacy
    # decision, not a pricing one.
    for model in gem.MODELS:
        price = gemini_price(model)
        assert price.free_tier is True
        assert price.free_tier_used_for_training is True
        assert "improve Google's products" in price.note


def test_an_unrecorded_model_has_no_price_at_all():
    with pytest.raises(PriceUnknown):
        gemini_price("gemini-9-imaginary-tts")


def test_audio_tokens_follow_the_published_25_per_second():
    assert AUDIO_TOKENS_PER_SECOND == 25.0
    assert audio_tokens_for_seconds(10) == 250


def test_the_prebuilt_voice_list_is_recorded():
    assert len(gem.PREBUILT_VOICES) == 30
    assert gem.DEFAULT_VOICE in gem.PREBUILT_VOICES


def test_the_style_instruction_carries_every_required_asking():
    style = gem.PERSIAN_STYLE_INSTRUCTION

    assert "Iranian Persian" in style
    assert "Tehran" in style
    assert "never Persian (Afghanistan)" in style
    assert "standard English" in style
    assert "do not translate" in style.lower()
    # It must not be able to smuggle an inline vocal tag into the transcript.
    assert "<" not in style and ">" not in style


# --------------------------------------------------------------------------- #
# Request shape
# --------------------------------------------------------------------------- #


def test_the_request_body_puts_the_transcript_verbatim_and_style_in_metadata():
    body = gem.build_interaction_body(
        model="gemini-3.8-flash-tts",
        voice="Charon",
        text=PERSIAN,
        style="warm narration",
    )

    content = body["input"][0]["content"][0]
    assert body["model"] == "gemini-3.8-flash-tts"
    assert content["type"] == "text"
    assert content["text"] == PERSIAN
    assert content["annotations"] == [{"type": "speech_metadata", "style": "warm narration"}]
    assert body["generation_config"]["speech_config"] == [{"voice": "Charon"}]
    assert body["response_format"] == {"type": "audio"}


def test_the_body_carries_no_style_annotation_when_there_is_no_style():
    body = gem.build_interaction_body(model="gemini-3.8-flash-tts", voice="Charon", text="سلام")

    assert "annotations" not in body["input"][0]["content"][0]


def test_a_prose_style_is_accepted_and_an_angle_bracket_is_refused():
    _request(style="Clear educational narration at a moderate pace.").validate()

    with pytest.raises(Exception):
        _request(style="read this <laugh> aloud").validate()


# --------------------------------------------------------------------------- #
# Response handling
# --------------------------------------------------------------------------- #


def test_the_last_audio_block_wins():
    first = base64.b64encode(b"first").decode()
    second = base64.b64encode(b"second").decode()
    payload = {
        "steps": [
            {"type": "model_output", "content": [{"type": "audio", "data": first}]},
            {"type": "model_output", "content": [{"type": "audio", "data": second}]},
        ]
    }

    audio, _mime = gem.extract_audio(payload)

    assert audio == b"second"


def test_a_response_with_no_audio_is_an_error_not_an_empty_file():
    with pytest.raises(NarrationError) as caught:
        gem.extract_audio({"steps": [{"type": "model_output", "content": []}]})

    assert caught.value.code == "invalid_response"


def test_a_non_dict_response_is_refused():
    with pytest.raises(NarrationError):
        gem.extract_audio(["not", "a", "document"])


def test_a_decode_of_garbage_yields_no_audio():
    audio, _mime = gem.extract_audio(
        {"steps": [{"type": "model_output", "content": [{"type": "audio", "data": "!!!!"}]}]}
    )

    assert audio == b""


# --------------------------------------------------------------------------- #
# Cost estimates
# --------------------------------------------------------------------------- #


def test_the_style_counts_towards_input_tokens_but_never_towards_duration():
    without = gem.estimate_request_cost("gemini-3.8-flash-tts", characters=372)
    with_style = gem.estimate_request_cost(
        "gemini-3.8-flash-tts", characters=372, style=gem.PERSIAN_STYLE_INSTRUCTION
    )

    assert with_style["estimated_input_tokens"] > without["estimated_input_tokens"]
    # The instruction is consumed, not spoken: it must not inflate the audio estimate.
    assert with_style["estimated_audio_seconds"] == without["estimated_audio_seconds"]
    assert with_style["estimated_audio_tokens"] == without["estimated_audio_tokens"]


def test_the_estimate_uses_the_recorded_rate_for_the_named_model():
    estimate = gem.estimate_request_cost("gemini-3.8-flash-lite-tts", characters=100)

    assert estimate["usd_per_million_audio_output_tokens"] == 6.00
    assert estimate["source"] == "https://ai.google.dev/gemini-api/docs/pricing"


def test_an_unpriced_model_cannot_be_estimated():
    with pytest.raises(PriceUnknown):
        gem.estimate_request_cost("gemini-9-imaginary-tts", characters=10)


def test_the_input_token_estimate_is_deliberately_pessimistic():
    # Fewer characters per token means more tokens, which over-estimates the bill.
    assert gem.ESTIMATED_CHARS_PER_INPUT_TOKEN < 4.0
    assert gem.estimate_input_tokens(30) > 30 / 4


# --------------------------------------------------------------------------- #
# The hard ceiling
# --------------------------------------------------------------------------- #


def test_a_configured_budget_cannot_raise_the_absolute_ceiling():
    budget = gem.GeminiBudget.from_env(_ready_env(**{gem.BUDGET_ENV: "99"}))

    assert budget.max_usd == gem.EXPERIMENT_CEILING_USD
    assert budget.clamped is True
    assert gem.EXPERIMENT_CEILING_USD == 0.25


def test_a_configured_budget_may_lower_the_ceiling():
    budget = gem.GeminiBudget.from_env(_ready_env(**{gem.BUDGET_ENV: "0.05"}))

    assert budget.max_usd == 0.05
    assert budget.clamped is False


def test_a_missing_or_nonsensical_budget_is_unapproved():
    for value in ("", "abc", "-5", "0", "nan"):
        budget = gem.GeminiBudget.from_env({gem.BUDGET_ENV: value})
        assert budget.approved is False, f"{value!r} was approved"


def test_a_request_that_does_not_fit_the_ceiling_is_refused_and_sent_nowhere(monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0
    provider = _provider(_ready_env(**{gem.BUDGET_ENV: "0.0001"}))

    with pytest.raises(NarrationError) as caught:
        import asyncio

        asyncio.run(provider.synthesize(_request()))

    assert caught.value.code == "budget_exceeded"
    assert _NoNetwork.constructed == 0
    assert provider.budget is not None and provider.budget.spent_usd == 0.0


def test_spending_stops_exactly_at_the_ceiling():
    budget = gem.GeminiBudget(0.01)

    budget.check(0.009)
    budget.charge(cost_usd=0.009, input_tokens=10, audio_tokens=100)

    assert budget.remaining_usd == pytest.approx(0.001, abs=1e-9)
    with pytest.raises(NarrationError) as caught:
        budget.check(0.002)
    assert caught.value.code == "budget_exceeded"
    # Spending exactly up to the ceiling is allowed; a cent past it is not.
    budget.check(0.001)


def test_the_budget_reports_its_own_arithmetic():
    budget = gem.GeminiBudget(0.25)
    budget.charge(cost_usd=0.00225, input_tokens=266, audio_tokens=250)

    reported = budget.as_dict()

    assert reported["requests"] == 1
    assert reported["audio_tokens"] == 250
    assert reported["ceiling_usd"] == 0.25
    assert reported["remaining_usd"] == pytest.approx(0.24775, abs=1e-9)


def test_no_budget_means_no_request(monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0
    provider = _provider({gem.KEY_ENV: FAKE_KEY, gem.PILOT_ENV: "1"})

    with pytest.raises(NarrationError) as caught:
        import asyncio

        asyncio.run(provider.synthesize(_request()))

    assert caught.value.code == "budget_unconfigured"
    assert _NoNetwork.constructed == 0


# --------------------------------------------------------------------------- #
# Credential and model refusals
# --------------------------------------------------------------------------- #


def test_a_missing_key_makes_no_request_at_all(monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0
    provider = _provider({gem.PILOT_ENV: "1", gem.BUDGET_ENV: "0.25"})

    assert provider.capabilities().configured is False
    assert provider.capabilities().reason_key == "notConfigured"

    with pytest.raises(NarrationError) as caught:
        import asyncio

        asyncio.run(provider.synthesize(_request()))

    assert caught.value.code == "not_configured"
    assert _NoNetwork.constructed == 0


def test_the_pilot_flag_is_separate_from_the_key(monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0
    provider = _provider({gem.KEY_ENV: FAKE_KEY, gem.BUDGET_ENV: "0.25"})

    assert provider.capabilities().reason_key == "pilotDisabled"

    with pytest.raises(NarrationError) as caught:
        import asyncio

        asyncio.run(provider.synthesize(_request()))

    assert caught.value.code == "pilot_disabled"
    assert _NoNetwork.constructed == 0


def test_an_undocumented_model_is_refused_rather_than_substituted(monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0
    environ = _ready_env(**{gem.MODEL_ENV: "gemini-9-imaginary-tts"})
    provider = _provider(environ)

    capabilities = provider.capabilities()
    assert capabilities.configured is False
    assert capabilities.reason_key == "invalidModel"
    assert any(gem.MODEL_ENV in problem for problem in provider.settings.problems())

    with pytest.raises(NarrationError) as caught:
        import asyncio

        asyncio.run(provider.synthesize(_request(model_version="gemini-9-imaginary-tts")))

    assert caught.value.code == "invalid_configuration"
    assert _NoNetwork.constructed == 0


def test_an_undocumented_voice_in_the_request_is_refused(monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0
    provider = _provider(_ready_env())

    with pytest.raises(NarrationError) as caught:
        import asyncio

        asyncio.run(provider.synthesize(_request(voice="NotAVoiceAtAll")))

    assert caught.value.code == "unsupported_voice"
    assert _NoNetwork.constructed == 0


def test_an_undocumented_voice_in_the_environment_is_a_reported_problem():
    provider = _provider(_ready_env(**{gem.VOICE_ENV: "NotAVoiceAtAll"}))

    assert provider.capabilities().enabled is False
    assert provider.capabilities().reason_key == "invalidConfiguration"


def test_the_api_key_is_not_in_the_settings_repr_or_the_usage_record():
    settings = gem.GeminiTtsSettings.from_env(_ready_env())

    # ``repr=False`` keeps the whole field out, so a stray log line cannot print the
    # credential or even its length.
    assert FAKE_KEY not in repr(settings)
    assert "api_key" not in repr(settings)
    assert settings.api_key == FAKE_KEY


# --------------------------------------------------------------------------- #
# A successful call, against a transport double
# --------------------------------------------------------------------------- #


def test_a_successful_call_parses_audio_charges_the_budget_and_records_usage():
    import asyncio

    seen: list = []
    provider = _provider(_ready_env(), transport=_recording_transport(200, _payload(), seen=seen))

    result = asyncio.run(provider.synthesize(_request()))

    assert result.synthetic is False
    assert result.provider == gem.PROVIDER_ID
    assert result.model_version == "gemini-3.8-flash-tts"
    assert result.voice == gem.DEFAULT_VOICE
    assert result.duration_seconds == pytest.approx(1.0, abs=0.05)
    assert result.cost_usd is not None and result.cost_usd > 0

    assert len(seen) == 1
    request = seen[0]
    assert str(request.url).endswith("/v1beta/interactions")
    assert request.headers.get("x-goog-api-key") == FAKE_KEY
    assert request.headers.get("content-type") == "application/json"
    assert PERSIAN.encode("utf-8") in request.content

    usage = provider.last_usage
    assert usage["measured_seconds"] == pytest.approx(1.0, abs=0.05)
    assert usage["audio_tokens_from_measured_seconds"] == audio_tokens_for_seconds(1.0)
    assert usage["input_tokens_are_estimated"] is True
    assert usage["price_verified_on"] == "2026-10-27"
    assert FAKE_KEY not in str(usage)

    assert provider.budget is not None
    assert provider.budget.requests == 1
    assert provider.budget.spent_usd == pytest.approx(result.cost_usd, abs=1e-9)


def test_a_200_that_is_not_audio_is_refused():
    import asyncio

    payload = {
        "steps": [
            {
                "type": "model_output",
                "content": [{"type": "audio", "data": base64.b64encode(b"no").decode()}],
            }
        ]
    }
    provider = _provider(_ready_env(), transport=_recording_transport(200, payload))

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider.synthesize(_request()))

    assert caught.value.code == "invalid_audio"
    assert provider.budget is not None and provider.budget.spent_usd == 0.0


def test_each_status_code_becomes_a_stable_error_code():
    import asyncio

    expected = {
        401: "unauthorized",
        403: "unauthorized",
        404: "model_unavailable",
        429: "rate_limited",
        418: "request_rejected",
        500: "provider_error",
    }
    for status, code in expected.items():
        provider = _provider(_ready_env(), transport=_recording_transport(status, {"error": "x"}))
        with pytest.raises(NarrationError) as caught:
            asyncio.run(provider.synthesize(_request()))
        assert caught.value.code == code, f"{status} produced {caught.value.code}"
        assert caught.value.status_code == status


def test_an_upstream_body_never_reaches_the_error_message():
    import asyncio

    provider = _provider(
        _ready_env(),
        transport=_recording_transport(400, {"detail": "SENTINEL-CANARY-FROM-UPSTREAM"}),
    )

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider.synthesize(_request()))

    assert "SENTINEL-CANARY-FROM-UPSTREAM" not in str(caught.value)
    assert "SENTINEL-CANARY-FROM-UPSTREAM" not in caught.value.public_message


def test_the_readiness_report_is_presence_only():
    state = gem.planned_experiment_state(_ready_env())

    assert state["api_key_present"] is True
    assert FAKE_KEY not in str(state)
    assert state["ceiling_usd"] == 0.25
    assert state["models"] == list(gem.MODELS)
    assert state["endpoint_host"] == "generativelanguage.googleapis.com"
    assert set(state["pricing"]) == set(gem.MODELS)
