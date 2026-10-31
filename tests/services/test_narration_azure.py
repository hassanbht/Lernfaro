"""The Azure Speech adapter, exercised without contacting Azure.

``httpx.MockTransport`` lets the request be inspected exactly as it would leave
the process — URL, headers, SSML body — and lets every failure mode be produced
deterministically. No test here makes a network call, and no test asserts
anything about how real Persian sounds.
"""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
import wave

import httpx
import pytest

from deeptutor.services.narration import azure_speech as az
from deeptutor.services.narration.contract import NarrationError, NarrationRequest


def wav_bytes(seconds: float = 1.0, rate: int = 24_000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return buffer.getvalue()


def settings(**overrides) -> az.AzureSpeechSettings:
    defaults = dict(
        key="test-key-not-real", region="westeurope", pilot_enabled=True, budget_usd=1.0
    )
    defaults.update(overrides)
    return az.AzureSpeechSettings(**defaults)


def request(**overrides) -> NarrationRequest:
    defaults = dict(
        text="این یک جملهٔ آزمایشی است.",
        locale="fa-IR",
        voice="fa-IR-DilaraNeural",
        provider="azure_speech",
        model_version="azure-neural-standard",
        output_format="riff-24khz-16bit-mono-pcm",
    )
    defaults.update(overrides)
    return NarrationRequest(**defaults)


def provider(handler, **overrides) -> az.AzureSpeechProvider:
    return az.AzureSpeechProvider(settings(**overrides), transport=httpx.MockTransport(handler))


# --- request formation ----------------------------------------------------


def test_the_request_uses_the_official_real_time_endpoint():
    seen: dict = {}

    def handler(call: httpx.Request) -> httpx.Response:
        seen["url"] = str(call.url)
        seen["method"] = call.method
        seen["headers"] = {key.lower(): value for key, value in call.headers.items()}
        seen["body"] = call.content.decode("utf-8")
        return httpx.Response(200, content=wav_bytes(), headers={"content-type": "audio/wav"})

    asyncio.run(provider(handler).synthesize(request()))

    assert seen["method"] == "POST"
    assert seen["url"] == "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1"
    assert seen["headers"]["ocp-apim-subscription-key"] == "test-key-not-real"
    assert seen["headers"]["content-type"] == "application/ssml+xml"
    assert seen["headers"]["x-microsoft-outputformat"] == "riff-24khz-16bit-mono-pcm"
    assert "<voice name='fa-IR-DilaraNeural'>" in seen["body"]
    assert "xml:lang='fa-IR'" in seen["body"]


def test_the_ssml_escapes_text_rather_than_interpolating_it():
    seen: dict = {}

    def handler(call: httpx.Request) -> httpx.Response:
        seen["body"] = call.content.decode("utf-8")
        return httpx.Response(200, content=wav_bytes(), headers={"content-type": "audio/wav"})

    asyncio.run(provider(handler).synthesize(request(text="a < b & c > d")))

    assert "&lt; b &amp; c &gt;" in seen["body"]
    assert "< b & c >" not in seen["body"]


def test_prosody_is_only_emitted_when_requested():
    seen: dict = {}

    def handler(call: httpx.Request) -> httpx.Response:
        seen["body"] = call.content.decode("utf-8")
        return httpx.Response(200, content=wav_bytes(), headers={"content-type": "audio/wav"})

    asyncio.run(provider(handler).synthesize(request()))
    assert "<prosody" not in seen["body"]

    asyncio.run(provider(handler).synthesize(request(rate="-10%")))
    assert 'rate="-10%"' in seen["body"]


def test_a_measured_duration_and_cost_come_back_with_the_audio():
    call = request()
    result = asyncio.run(
        provider(
            lambda _req: httpx.Response(
                200, content=wav_bytes(2.0), headers={"content-type": "audio/wav"}
            )
        ).synthesize(call)
    )

    assert result.duration_seconds == pytest.approx(2.0, abs=0.05)
    assert result.provider == "azure_speech"
    assert result.synthetic is False
    # $15 per million characters, priced from the request's own character count.
    assert result.cost_usd == pytest.approx(call.characters * 15.0 / 1_000_000, rel=1e-3)


# --- configuration gates --------------------------------------------------


def test_missing_credentials_refuse_before_any_request():
    calls: list[int] = []

    def handler(call: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        calls.append(1)
        return httpx.Response(200, content=wav_bytes())

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider(handler, key="").synthesize(request()))

    assert caught.value.code == "not_configured"
    assert calls == []


def test_a_disabled_pilot_refuses_before_any_request():
    calls: list[int] = []

    def handler(call: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        calls.append(1)
        return httpx.Response(200, content=wav_bytes())

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider(handler, pilot_enabled=False).synthesize(request()))

    assert caught.value.code == "pilot_disabled"
    assert calls == []


def test_settings_report_every_missing_piece():
    problems = az.AzureSpeechSettings().problems()

    assert any("AZURE_SPEECH_KEY" in problem for problem in problems)
    assert any("AZURE_SPEECH_REGION" in problem for problem in problems)
    assert any("PILOT" in problem for problem in problems)
    assert any("BUDGET" in problem for problem in problems)


def test_an_invalid_region_is_reported():
    problems = settings(region="not a region!").problems()

    assert any("region" in problem.lower() for problem in problems)


def test_the_credential_is_not_in_the_settings_repr():
    assert "test-key-not-real" not in repr(settings())


def test_the_eu_preference_is_recorded():
    assert settings(region="westeurope").eu_region is True
    assert settings(region="eastus").eu_region is False


def test_an_undocumented_persian_voice_is_refused():
    with pytest.raises(NarrationError) as caught:
        az.build_ssml(request(voice="fa-IR-UnknownNeural"))

    assert caught.value.code == "unsupported_voice"


def test_both_documented_persian_voices_are_accepted():
    for voice in az.FA_IR_VOICES:
        assert "<voice name='" + voice + "'>" in az.build_ssml(request(voice=voice))


def test_an_unsupported_output_format_is_refused():
    with pytest.raises(NarrationError) as caught:
        asyncio.run(
            provider(lambda call: httpx.Response(200, content=wav_bytes())).synthesize(
                request(output_format="audio-999khz")
            )
        )

    assert caught.value.code == "unsupported_format"


# --- response handling ----------------------------------------------------


def test_a_json_error_body_with_status_200_is_not_audio():
    def handler(call: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b'{"error":"nope"}', headers={"content-type": "application/json"}
        )

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider(handler).synthesize(request()))

    assert caught.value.code == "invalid_audio"


def test_an_empty_audio_body_is_refused():
    def handler(call: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"", headers={"content-type": "audio/mpeg"})

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider(handler).synthesize(request()))

    assert caught.value.code == "invalid_audio"


def test_unauthorized_is_reported_without_retrying():
    calls: list[int] = []

    def handler(call: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401, content=b"denied")

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider(handler).synthesize(request()))

    assert caught.value.code == "unauthorized"
    assert caught.value.retryable is False
    assert len(calls) == 1


def test_rate_limiting_is_marked_retryable_but_not_retried_here():
    calls: list[int] = []

    def handler(call: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, content=b"slow down")

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider(handler).synthesize(request()))

    assert caught.value.code == "rate_limited"
    assert caught.value.retryable is True
    assert len(calls) == 1, "a retry here would bill twice"


def test_a_server_error_is_marked_retryable():
    with pytest.raises(NarrationError) as caught:
        asyncio.run(
            provider(lambda call: httpx.Response(503, content=b"down")).synthesize(request())
        )

    assert caught.value.code == "provider_error"
    assert caught.value.retryable is True


def test_a_timeout_is_reported_as_a_timeout():
    def handler(call: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=call)

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider(handler).synthesize(request()))

    assert caught.value.code == "timeout"


def test_the_error_never_carries_the_upstream_body():
    def handler(call: httpx.Request) -> httpx.Response:
        return httpx.Response(400, content="SECRET-ECHOED-TEXT".encode())

    with pytest.raises(NarrationError) as caught:
        asyncio.run(provider(handler).synthesize(request()))

    assert "SECRET-ECHOED-TEXT" not in str(caught.value)
    assert caught.value.code == "request_rejected"


# --- capabilities ---------------------------------------------------------


def test_capabilities_report_not_configured_without_credentials():
    capabilities = az.AzureSpeechProvider(az.AzureSpeechSettings()).capabilities()

    assert capabilities.configured is False
    assert capabilities.enabled is False
    assert capabilities.reason_key == "notConfigured"
    # Every recorded default is advertised, not only the Persian pair: the
    # deployment narrates three locales, and readiness must be able to describe
    # all of them. The documented Persian candidates remain listed too.
    assert set(capabilities.voices) == set(az.documented_voices())
    assert set(az.FA_IR_VOICES) <= set(capabilities.voices)


def _settings(**overrides):
    base = {
        "key": "k" * 32,
        "region": "westeurope",
        "pilot_enabled": True,
        "budget_usd": 1.0,
    }
    base.update(overrides)
    return az.AzureSpeechSettings(**base)


def test_capabilities_name_the_switch_that_is_off():
    """Each blocked state gets its own reason, because the fix differs."""

    assert (
        az.AzureSpeechProvider(_settings(pilot_enabled=False)).capabilities().reason_key
        == "pilotDisabled"
    )
    assert (
        az.AzureSpeechProvider(_settings(budget_usd=None)).capabilities().reason_key
        == "budgetUnconfigured"
    )
    # A zero ceiling is not a ceiling: it would permit a request that can never
    # be afforded, so it is reported as unconfigured rather than as enabled.
    assert (
        az.AzureSpeechProvider(_settings(budget_usd=0.0)).capabilities().reason_key
        == "budgetUnconfigured"
    )


def test_an_unusable_value_is_reported_rather_than_left_unexplained():
    """A malformed region used to yield ``enabled: false`` with no reason at all.

    The interface rendered that as a bare "Unavailable", which reads as an
    outage instead of a configuration mistake an operator can correct.
    """

    capabilities = az.AzureSpeechProvider(_settings(region="Not A Region!")).capabilities()

    assert capabilities.enabled is False
    assert capabilities.reason_key == "invalidConfiguration"
    # The detail still names the variable that has to change.
    assert az.REGION_ENV in capabilities.detail


def test_the_credential_is_an_environment_secret_and_nothing_else():
    """The key is read from the environment, and only from the environment.

    There is deliberately no settings field and no database column for it: a
    plaintext resource key in ``model_catalog.json`` would be written by an
    admin form, copied into every backup and echoed back to the browser as its
    own masked value. A later change that "helpfully" persists it should fail
    here first.
    """

    source = Path(az.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "model_catalog",
        "load_auth_settings",
        "load_system_settings",
        "sqlite3",
        "psycopg",
    ):
        assert forbidden not in source, (
            f"the narration adapter must not read {forbidden}: the key is an "
            "environment secret, never a stored setting"
        )

    loaded = az.AzureSpeechSettings.from_env({az.KEY_ENV: "from-the-environment"})
    assert loaded.key == "from-the-environment"
    # A stray log line cannot print it, and no other variable name supplies it.
    assert "from-the-environment" not in repr(loaded)
    assert az.AzureSpeechSettings.from_env({"AZURE_SPEECH_API_KEY": "x"}).key == ""


def test_a_fully_configured_pilot_reports_ready_with_no_reason():
    capabilities = az.AzureSpeechProvider(_settings()).capabilities()

    assert capabilities.configured is True
    assert capabilities.enabled is True
    assert capabilities.reason_key == ""
    assert capabilities.detail == ""
    assert set(capabilities.voices) == set(az.documented_voices())
