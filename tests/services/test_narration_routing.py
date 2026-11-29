"""Per-locale provider routing: one recorded answer, resolved once, failing closed.

The owner listened to both vendors and chose Gemini for Persian narration. That
turns "which provider speaks this language" into configuration, which has to be
*validated* (a saved value must be a provider this code can build and a voice that
provider offers), *persisted* without credentials, and *resolved* the same way by
the readiness report and the narration runner.

These tests pin the three failure directions that matter:

* a wrong-but-well-formed value is refused at save time rather than billed later;
* a locale with no usable route speaks nowhere instead of somewhere else;
* readiness and execution cannot disagree, because a job narrates the route the
  gate approved rather than re-reading the settings.

Everything here is a unit test. Nothing contacts Azure or Google, no synthesis
request is made, and no audio is produced. Where a transport is substituted the
test says so in its own docstring.
"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import types

import pytest

from deeptutor.services.narration import routing

# --- the shipped decision ---------------------------------------------------


def test_each_locale_records_its_own_provider():
    """A locale is a key, never a position: adding one cannot change another."""

    defaults = routing.default_routes()
    assert defaults["fa-IR"].provider == routing.PROVIDER_GEMINI
    assert defaults["de-AT"].provider == routing.PROVIDER_AZURE
    assert defaults["en-US"].provider == routing.PROVIDER_AZURE
    assert defaults["en"].provider == routing.PROVIDER_AZURE


def test_persian_is_the_only_route_the_listening_decision_moved():
    """Azure keeps the two locales whose voices the owner never questioned."""

    defaults = routing.default_routes()
    assert defaults["fa-IR"].voice == "Charon"
    assert defaults["de-AT"].voice == "de-AT-IngridNeural"
    assert defaults["en-US"].voice == "en-US-JennyNeural"
    assert defaults["fa-IR"].model == "gemini-3.8-flash-tts"


def test_the_persian_route_carries_the_tested_instruction():
    """The accent and verbatim-reading guidance is stored, not re-invented."""

    from deeptutor.services.narration.gemini_tts import PERSIAN_STYLE_INSTRUCTION

    assert routing.default_routes()["fa-IR"].style == PERSIAN_STYLE_INSTRUCTION


def test_both_gemini_models_stay_selectable():
    """Flash-Lite stays available; choosing it must not require code changes."""

    gemini = routing.provider_specs()[routing.PROVIDER_GEMINI]
    assert set(gemini.models) == {
        "gemini-3.8-flash-tts",
        "gemini-3.8-flash-lite-tts",
    }
    route = replace(routing.default_routes()["fa-IR"], model="gemini-3.8-flash-lite-tts")
    assert routing.validate_route(route).model == "gemini-3.8-flash-lite-tts"


# --- validation is per provider, not per name shape -------------------------


def test_a_gemini_voice_is_not_judged_by_the_azure_naming_rule():
    """``Charon`` is a valid Gemini voice and an invalid Azure one.

    This is the asymmetry the validation exists for: a name-shaped check would
    have refused Charon for having the wrong *shape* instead of the wrong
    *provider*, and would have accepted an Azure voice for Gemini because it looks
    like one.
    """

    fa = routing.default_routes()["fa-IR"]
    assert routing.validate_route(fa).voice == "Charon"

    # The model is set to a valid one for the target provider so the *voice* is
    # what the check reaches — otherwise the model is refused first and the test
    # would pass for the wrong reason.
    with pytest.raises(routing.RouteError) as error:
        routing.validate_route(replace(fa, provider=routing.PROVIDER_AZURE, model="neural"))
    assert error.value.code == "unsupportedVoice"

    azure = routing.default_routes()["de-AT"]
    with pytest.raises(routing.RouteError) as error:
        routing.validate_route(
            replace(azure, provider=routing.PROVIDER_GEMINI, model="gemini-3.8-flash-tts")
        )
    assert error.value.code == "unsupportedVoice"


def test_an_azure_voice_may_not_read_another_language():
    de = routing.default_routes()["de-AT"]
    with pytest.raises(routing.RouteError) as error:
        routing.validate_route(replace(de, voice="en-US-JennyNeural"))
    assert error.value.code == "voiceLocaleMismatch"


def test_a_style_is_refused_where_the_provider_ignores_it():
    """Storing a style Azure drops would let the form claim an accent it never applied."""

    azure = routing.default_routes()["de-AT"]
    with pytest.raises(routing.RouteError) as error:
        routing.validate_route(replace(azure, style="Speak like a narrator."))
    assert error.value.code == "styleUnsupported"


def test_a_style_longer_than_the_request_contract_is_refused_at_save_time():
    fa = routing.default_routes()["fa-IR"]
    with pytest.raises(routing.RouteError) as error:
        routing.validate_route(replace(fa, style="x" * 601))
    assert error.value.code == "styleTooLong"


def test_standard_german_is_not_silently_austrian_german():
    azure = routing.default_routes()["en-US"]
    with pytest.raises(routing.RouteError) as error:
        routing.validate_route(replace(azure, locale="de", voice="de-AT-IngridNeural"))
    assert error.value.code == "localeNotSupported"


def test_an_unknown_provider_id_is_refused():
    """A route names a provider this code builds, so it can never name a URL."""

    fa = routing.default_routes()["fa-IR"]
    for candidate in ("https://evil.example/speak", "elevenlabs", ""):
        with pytest.raises(routing.RouteError) as error:
            routing.validate_route(replace(fa, provider=candidate))
        assert error.value.code == "unknownProvider"


def test_an_unknown_model_is_refused_rather_than_substituted():
    fa = routing.default_routes()["fa-IR"]
    with pytest.raises(routing.RouteError) as error:
        routing.validate_route(replace(fa, model="gemini-9.9-ultra-tts"))
    assert error.value.code == "unsupportedModel"


# --- resolution fails closed ------------------------------------------------


def test_a_locale_with_no_route_speaks_nowhere():
    resolution = routing.resolve("fa-IR", routes={})
    assert resolution.resolved is False
    assert resolution.reason_key == "providerNotConfigured"


def test_a_disabled_route_resolves_to_nothing():
    routes = routing.default_routes()
    routes["fa-IR"] = replace(routes["fa-IR"], enabled=False)
    resolution = routing.resolve("fa-IR", routes=routes)
    assert resolution.resolved is False
    assert resolution.reason_key == "routeDisabled"


def test_an_invalid_stored_route_is_reported_not_repaired():
    routes = routing.default_routes()
    # Bypass validation, as a hand-edited file would.
    routes["fa-IR"] = replace(routes["fa-IR"], voice="NotAVoice")
    resolution = routing.resolve("fa-IR", routes=routes)
    assert resolution.resolved is False
    assert resolution.reason_key == "invalidRoute"


def test_a_missing_credential_is_not_reported_as_missing_configuration():
    """Three different problems, three different sentences for the operator."""

    state = routing.route_readiness("fa-IR", environ={}, routes=routing.default_routes())
    assert state["configured"] is True
    assert state["credential_present"] is False
    assert state["ready"] is False
    assert state["reason_key"] == "credentialMissing"


def _production_env(**overrides: str) -> dict[str, str]:
    """A fully-configured production Gemini environment, eligible by default.

    Every fact the route needs is supplied explicitly, so a test that changes one
    of them is testing that one and not an accidental side effect of the
    developer's own shell. The eligibility determination is included because a
    production route now requires it; tests that are specifically about the
    missing determination pass ``eligible=False`` to remove it.
    """

    values = {
        "GEMINI_API_KEY": "k",
        "DEEPTUTOR_GEMINI_TTS_PRODUCTION": "1",
        "DEEPTUTOR_GEMINI_TTS_JOB_BUDGET_USD": "1.0",
        "DEEPTUTOR_GEMINI_TTS_ELIGIBILITY": "approved:legal-review-2026-10-27",
    }
    values.update(overrides)
    return values


def _without_eligibility(**overrides: str) -> dict[str, str]:
    values = _production_env(**overrides)
    values.pop("DEEPTUTOR_GEMINI_TTS_ELIGIBILITY", None)
    return values


def test_a_provider_the_policy_has_not_approved_is_not_ready(monkeypatch):
    from deeptutor.services.security import egress

    monkeypatch.setattr(egress, "provider_allowed", lambda *a, **k: False)
    state = routing.route_readiness(
        "fa-IR", environ=_production_env(), routes=routing.default_routes()
    )
    assert state["credential_present"] is True
    assert state["available"] is True
    assert state["eligible"] is True
    assert state["approved"] is False
    assert state["ready"] is False
    assert state["reason_key"] == "providerNotApproved"


def test_a_ready_route_is_ready_only_with_all_five_facts(monkeypatch):
    from deeptutor.services.security import egress

    monkeypatch.setattr(egress, "provider_allowed", lambda *a, **k: True)
    state = routing.route_readiness(
        "fa-IR", environ=_production_env(), routes=routing.default_routes()
    )
    assert state["configured"] is True
    assert state["credential_present"] is True
    assert state["available"] is True
    assert state["eligible"] is True
    assert state["approved"] is True
    assert state["ready"] is True
    assert state["reason_key"] == ""


def test_german_and_english_do_not_follow_persian_to_gemini():
    """Routing one locale must not move the others."""

    routes = routing.default_routes()
    for locale, voice in (
        ("de-AT", "de-AT-IngridNeural"),
        ("en-US", "en-US-JennyNeural"),
    ):
        resolution = routing.resolve(locale, routes=routes)
        assert resolution.route is not None
        assert resolution.route.provider == routing.PROVIDER_AZURE
        assert resolution.route.voice == voice


# --- the production gate is not the experiment switch -----------------------


def test_the_pilot_switch_does_not_enable_production_narration():
    from deeptutor.services.narration.gemini_tts import (
        GeminiTtsSettings,
        production_gate,
    )

    gate = production_gate({"DEEPTUTOR_GEMINI_TTS_PILOT": "1"})
    assert gate.enabled is False
    settings = GeminiTtsSettings.from_env({"DEEPTUTOR_GEMINI_TTS_PILOT": "1"})
    assert settings.production_enabled is False


def test_the_production_switch_does_not_enable_the_experiment():
    from deeptutor.services.narration.gemini_tts import (
        GeminiProductionBudget,
        GeminiTtsSettings,
    )

    settings = GeminiTtsSettings.from_env({"DEEPTUTOR_GEMINI_TTS_PRODUCTION": "1"})
    assert settings.pilot_enabled is False
    # The experiment's own budget variable is untouched by the production gate.
    assert (
        GeminiProductionBudget.from_env({"DEEPTUTOR_GEMINI_TTS_PRODUCTION": "1"}).approved is False
    )


def test_the_production_budget_cannot_exceed_its_own_ceiling():
    from deeptutor.services.narration.gemini_tts import (
        PRODUCTION_CEILING_USD,
        GeminiProductionBudget,
    )

    budget = GeminiProductionBudget.from_env(
        {"DEEPTUTOR_GEMINI_TTS_JOB_BUDGET_USD": str(PRODUCTION_CEILING_USD * 4)}
    )
    assert budget.max_usd == PRODUCTION_CEILING_USD
    assert budget.clamped is True

    lowered = GeminiProductionBudget.from_env({"DEEPTUTOR_GEMINI_TTS_JOB_BUDGET_USD": "0.75"})
    assert lowered.max_usd == 0.75


def test_an_unpriced_production_job_sends_nothing():
    from deeptutor.services.narration.contract import NarrationError
    from deeptutor.services.narration.gemini_tts import GeminiProductionBudget

    budget = GeminiProductionBudget.from_env({})
    assert budget.approved is False
    with pytest.raises(NarrationError) as error:
        budget.check(0.001)
    assert error.value.code == "budget_unconfigured"


@pytest.mark.asyncio
async def test_a_disabled_gate_refuses_before_any_socket_is_opened():
    """The gate is a pre-request check: the transport is never even constructed."""

    from deeptutor.services.narration.contract import NarrationError, NarrationRequest
    from deeptutor.services.narration.gemini_tts import provider_for_production

    provider = provider_for_production(
        environ={"GEMINI_API_KEY": "k"},
        job_max_usd=1.0,
    )
    request = NarrationRequest(
        text="سلام", locale="fa-IR", voice="Charon", model_version="gemini-3.8-flash-tts"
    )
    with pytest.raises(NarrationError) as error:
        await provider.synthesize(request)
    assert error.value.code == "pilot_disabled"


@pytest.mark.asyncio
async def test_the_route_reaches_the_wire_body_unchanged():
    """MOCKED transport: asserts the request we would send, not real speech.

    The response deliberately carries no audio, so the provider raises after the
    request — which is expected and is why this is not evidence of synthesis.
    """

    import httpx

    from deeptutor.services.narration.contract import NarrationError, NarrationRequest
    from deeptutor.services.narration.gemini_tts import provider_for_production

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"steps": []})

    provider = provider_for_production(
        # A recorded eligibility determination, because a production request now
        # requires one; without it the provider refuses before this transport is
        # ever used, which is asserted separately.
        environ=_production_env(),
        job_max_usd=1.0,
        transport=httpx.MockTransport(handler),
    )
    route = routing.default_routes()["fa-IR"]
    request = NarrationRequest(
        text="الگوریتم جستجوی دودویی یا Binary Search",
        locale=route.locale,
        voice=route.voice,
        provider=route.provider,
        model_version=route.model,
        output_format="audio/wav",
        style=route.style,
    )
    with pytest.raises(NarrationError) as error:
        await provider.synthesize(request)
    assert error.value.code == "invalid_response"

    body = captured["body"]
    assert isinstance(body, dict)
    assert body["model"] == "gemini-3.8-flash-tts"
    assert body["generation_config"]["speech_config"][0]["voice"] == "Charon"
    content = body["input"][0]["content"][0]
    assert content["text"].startswith("الگوریتم")
    assert content["annotations"][0]["style"] == route.style


# --- persistence ------------------------------------------------------------


def _tmp_settings_service(monkeypatch, tmp_path: Path):
    from deeptutor.services.config import runtime_settings

    service = runtime_settings.RuntimeSettingsService(tmp_path, process_env={})
    monkeypatch.setattr(runtime_settings, "get_runtime_settings_service", lambda: service)
    return service


def test_routes_round_trip_through_the_settings_store(monkeypatch, tmp_path):
    _tmp_settings_service(monkeypatch, tmp_path)

    routes = routing.default_routes()
    routes["fa-IR"] = replace(routes["fa-IR"], model="gemini-3.8-flash-lite-tts")
    routing.save_routes(routes)

    stored = json.loads((tmp_path / f"{routing.SETTINGS_NAME}.json").read_text(encoding="utf-8"))
    assert stored["version"] == routing.ROUTE_VERSION
    assert stored["routes"]

    reloaded = routing.load_routes()
    assert reloaded["fa-IR"].model == "gemini-3.8-flash-lite-tts"
    assert reloaded["de-AT"].provider == routing.PROVIDER_AZURE


def test_saving_an_invalid_route_writes_nothing(monkeypatch, tmp_path):
    _tmp_settings_service(monkeypatch, tmp_path)
    routes = routing.default_routes()
    routes["fa-IR"] = replace(routes["fa-IR"], provider="not-a-provider")

    with pytest.raises(routing.RouteError):
        routing.save_routes(routes)
    # A refusal is not a partial write: nothing was persisted at all.
    assert not (tmp_path / f"{routing.SETTINGS_NAME}.json").exists()


def test_a_fresh_store_receives_the_recorded_defaults(monkeypatch, tmp_path):
    _tmp_settings_service(monkeypatch, tmp_path)
    routes = routing.load_routes()
    assert routes["fa-IR"].provider == routing.PROVIDER_GEMINI
    assert (tmp_path / f"{routing.SETTINGS_NAME}.json").exists()


def test_a_hand_edited_row_that_does_not_validate_is_dropped_not_fatal():
    """One bad row must not stop the server, and must not be repaired silently."""

    payload = {
        "version": routing.ROUTE_VERSION,
        "routes": [
            routing.default_routes()["de-AT"].as_dict(),
            {
                "locale": "fa-IR",
                "provider": "google_gemini_tts",
                "model": "gemini-3.8-flash-tts",
                "voice": "NotAVoice",
                "style": "",
                "enabled": True,
            },
        ],
    }
    routes = routing.normalise_routes(payload)
    # The valid row survives; the invalid one is dropped, and the locale added by
    # the product later inherits its recorded default.
    assert routes["de-AT"].voice == "de-AT-IngridNeural"
    assert "fa-IR" in routes
    assert routes["fa-IR"].voice == "Charon"


def test_an_explicitly_empty_table_is_not_refilled_with_defaults():
    """Removing every route is a decision, and it is honoured."""

    assert routing.normalise_routes({"version": 1, "routes": []}) == {}


def test_the_settings_file_holds_no_credential_field():
    """Routing is identifiers only: there is nowhere for a key to be stored."""

    payload = routing.routes_to_payload(routing.default_routes())
    serialized = json.dumps(payload)
    for forbidden in ("api_key", "key", "token", "secret", "password"):
        assert forbidden not in serialized


# --- the admin API ----------------------------------------------------------


def _admin(monkeypatch, *, is_admin: bool) -> None:
    from deeptutor.api.routers import settings as settings_router

    monkeypatch.setattr(
        settings_router,
        "get_current_user",
        lambda: types.SimpleNamespace(id="root", is_admin=is_admin),
    )


@pytest.mark.asyncio
async def test_reading_the_routes_is_admin_only(monkeypatch):
    from fastapi import HTTPException

    from deeptutor.api.routers import settings as settings_router

    _admin(monkeypatch, is_admin=False)
    with pytest.raises(HTTPException) as error:
        await settings_router.get_narration_routes()
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_writing_the_routes_is_admin_only(monkeypatch):
    from fastapi import HTTPException

    from deeptutor.api.routers import settings as settings_router

    _admin(monkeypatch, is_admin=False)
    payload = settings_router.NarrationRoutesUpdate(
        routes=[
            settings_router.NarrationRoutePayload(
                locale="fa-IR",
                provider=routing.PROVIDER_GEMINI,
                model="gemini-3.8-flash-tts",
                voice="Charon",
            )
        ]
    )
    with pytest.raises(HTTPException) as error:
        await settings_router.update_narration_routes(payload)
    assert error.value.status_code == 403


def test_the_api_reports_the_closed_lists_the_form_must_offer(monkeypatch):
    from deeptutor.api.routers import settings as settings_router

    _admin(monkeypatch, is_admin=True)
    from deeptutor.services.config import runtime_settings

    # ``_narration_routes_payload`` reads through the settings loader.
    monkeypatch.setattr(routing, "load_routes", routing.default_routes)
    del runtime_settings

    payload = settings_router._narration_routes_payload()
    assert {item["provider"] for item in payload["providers"]} == {
        routing.PROVIDER_AZURE,
        routing.PROVIDER_GEMINI,
    }
    assert set(payload["locales"]) == set(routing.known_locales())
    assert payload["lesson_locale"] == "fa-IR"
    # Per-locale state, so the form can say *which* fact is missing.
    assert {state["locale"] for state in payload["states"]} == set(payload["locales"])


def test_the_api_response_never_contains_a_credential(monkeypatch):
    from deeptutor.api.routers import settings as settings_router

    _admin(monkeypatch, is_admin=True)
    monkeypatch.setattr(routing, "load_routes", routing.default_routes)
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-value-that-must-not-leak")
    monkeypatch.setenv("AZURE_SPEECH_KEY", "another-secret-value")

    payload = settings_router._narration_routes_payload()
    serialized = json.dumps(payload)
    assert "super-secret-value-that-must-not-leak" not in serialized
    assert "another-secret-value" not in serialized
    # Presence is reported as a boolean, which is all the interface may know.
    gemini = [s for s in payload["states"] if s["locale"] == "fa-IR"][0]
    assert isinstance(gemini["credential_present"], bool)


@pytest.mark.asyncio
async def test_validation_is_a_pure_check_without_a_network_call(monkeypatch):
    from deeptutor.api.routers import settings as settings_router

    _admin(monkeypatch, is_admin=True)
    payload = settings_router.NarrationRoutesUpdate(
        routes=[
            settings_router.NarrationRoutePayload(
                locale="fa-IR",
                provider=routing.PROVIDER_GEMINI,
                model="gemini-3.8-flash-tts",
                voice="NotAVoice",
            )
        ]
    )
    result = await settings_router.validate_narration_routes(payload)
    assert result["valid"] is False
    assert result["results"][0]["reason_key"] == "unsupportedVoice"


@pytest.mark.asyncio
async def test_saving_through_the_api_persists_only_valid_table(monkeypatch, tmp_path):
    from deeptutor.api.routers import settings as settings_router

    _tmp_settings_service(monkeypatch, tmp_path)
    _admin(monkeypatch, is_admin=True)
    payload = settings_router.NarrationRoutesUpdate(
        routes=[
            settings_router.NarrationRoutePayload(
                locale="fa-IR",
                provider=routing.PROVIDER_AZURE,
                model="neural",
                voice="fa-IR-DilaraNeural",
                enabled=True,
            )
        ]
    )
    body = await settings_router.update_narration_routes(payload)
    stored = {row["locale"]: row for row in body["routes"]}
    assert stored["fa-IR"]["provider"] == routing.PROVIDER_AZURE
    # The locales not submitted keep the recorded default rather than vanishing.
    assert stored["de-AT"]["provider"] == routing.PROVIDER_AZURE

    invalid = settings_router.NarrationRoutesUpdate(
        routes=[
            settings_router.NarrationRoutePayload(
                locale="fa-IR",
                provider=routing.PROVIDER_GEMINI,
                model="gemini-3.8-flash-tts",
                voice="fa-IR-DilaraNeural",
            )
        ]
    )
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        await settings_router.update_narration_routes(invalid)
    assert error.value.status_code == 400
    # The previously stored route is untouched by the refusal.
    assert routing.load_routes()["fa-IR"].provider == routing.PROVIDER_AZURE


# --- saved settings reach the narrator that actually speaks ----------------


def test_a_saved_route_is_the_configured_route_the_readiness_report_resolves(monkeypatch, tmp_path):
    """Store → report → narrator: one answer, and it is the one an admin saved."""

    from deeptutor.services.media import readiness

    _tmp_settings_service(monkeypatch, tmp_path)
    _admin(monkeypatch, is_admin=True)

    saved = replace(
        routing.default_routes()["fa-IR"],
        model="gemini-3.8-flash-lite-tts",
        voice="Puck",
        style="Read warmly.",
    )
    routing.save_routes({"fa-IR": saved})

    # No ``routes=`` argument: this is the production path, which loads the store.
    stage = readiness._narration_stage(
        environ={"GEMINI_API_KEY": "k", "DEEPTUTOR_GEMINI_TTS_PRODUCTION": "1"}
    )
    assert stage["provider"] == routing.PROVIDER_GEMINI
    assert stage["model"] == "gemini-3.8-flash-lite-tts"
    assert stage["selected_voice"] == "Puck"
    assert stage["style"] == "Read warmly."
    assert stage["voice_source"] == "configured"


@pytest.mark.asyncio
async def test_the_stored_voice_and_style_reach_the_wire_body(monkeypatch, tmp_path):
    """MOCKED transport: the request is asserted, not the speech.

    The response carries no audio on purpose, so this is not evidence that
    synthesis works — only that what an administrator recorded is what would be
    sent. It is also the end-to-end proof that the report and the runner agree.
    """

    import httpx

    from deeptutor.services.media import readiness
    from deeptutor.services.narration import narrator_for_route
    from deeptutor.services.narration.gemini_tts import provider_for_production

    _tmp_settings_service(monkeypatch, tmp_path)
    saved = replace(
        routing.default_routes()["fa-IR"],
        model="gemini-3.8-flash-lite-tts",
        voice="Aoede",
        style="Speak the transcript exactly as written.",
    )
    routing.save_routes({"fa-IR": saved})

    environ = {
        "GEMINI_API_KEY": "k",
        "DEEPTUTOR_GEMINI_TTS_PRODUCTION": "1",
        "DEEPTUTOR_GEMINI_TTS_JOB_BUDGET_USD": "0.50",
        "DEEPTUTOR_GEMINI_TTS_ELIGIBILITY": "approved:legal-review-2026-10-27",
    }
    stage = readiness._narration_stage(environ=environ)
    route = routing.LocaleRoute(
        locale=stage["locale"],
        provider=stage["provider"],
        model=stage["model"],
        voice=stage["selected_voice"],
        style=stage["style"],
    )

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"steps": []})

    provider = provider_for_production(
        environ=environ, job_max_usd=0.5, transport=httpx.MockTransport(handler)
    )
    narrator = narrator_for_route(
        route,
        user_id=None,
        budget_usd=0.5,
        provider=provider,
        environ=environ,
    )
    from deeptutor.services.narration.contract import NarrationError

    with pytest.raises(NarrationError):
        await narrator("الگوریتم جستجوی دودویی یا Binary Search")

    body = captured["body"]
    assert isinstance(body, dict)
    assert body["model"] == "gemini-3.8-flash-lite-tts"
    assert body["generation_config"]["speech_config"][0]["voice"] == "Aoede"
    content = body["input"][0]["content"][0]
    assert content["annotations"][0]["style"] == "Speak the transcript exactly as written."


def test_a_job_narrates_the_route_its_gate_approved_not_a_later_edit(monkeypatch, tmp_path):
    """A settings change affects the *next* job, never the one already gated.

    The reader rebuilds the route from the readiness payload for exactly this
    reason: re-reading the store between the gate and the narrator could narrate a
    provider the gate never approved.
    """

    from deeptutor.api.routers import learning_video

    _tmp_settings_service(monkeypatch, tmp_path)
    # The store now selects Gemini for Persian…
    assert routing.load_routes()["fa-IR"].provider == routing.PROVIDER_GEMINI

    # …while the report this job is running on approved Azure.
    azure_stage = {
        "locale": "fa-IR",
        "provider": routing.PROVIDER_AZURE,
        "model": "neural",
        "selected_voice": "fa-IR-DilaraNeural",
        "style": "",
        "approved": True,
    }

    class Policy:
        per_job_max = 0.05

    narrator = learning_video._lesson_narrator("u_test", {"narration": azure_stage}, Policy())
    assert narrator is not None
    assert narrator.service.provider.provider_id == routing.PROVIDER_AZURE
    assert narrator.binding.voice == "fa-IR-DilaraNeural"


# --- localization and RTL ---------------------------------------------------


def test_every_supported_locale_bundle_has_the_new_strings():
    web = Path(__file__).resolve().parents[2] / "web" / "locales"
    en = json.loads((web / "en" / "app.json").read_text(encoding="utf-8"))
    required = {
        "Narration providers",
        "Ready to narrate",
        "Cannot narrate yet",
        "Credential missing",
        "Not approved for external egress",
        "Save routes",
        "Speaking style (optional)",
    }
    assert required <= set(en)

    for locale in ("zh", "fa-IR", "de", "de-AT", "uk", "pl"):
        bundle = json.loads((web / locale / "app.json").read_text(encoding="utf-8"))
        assert required <= set(bundle), f"{locale} is missing narration copy"


def test_the_persian_and_german_copy_is_actually_translated():
    """A copied English string would be a locale that silently is not one."""

    web = Path(__file__).resolve().parents[2] / "web" / "locales"
    en = json.loads((web / "en" / "app.json").read_text(encoding="utf-8"))
    for locale in ("zh", "fa-IR", "de", "de-AT"):
        bundle = json.loads((web / locale / "app.json").read_text(encoding="utf-8"))
        differing = [
            key
            for key in ("Narration providers", "Ready to narrate", "Save routes")
            if bundle[key] != en[key]
        ]
        assert differing, f"{locale} left the narration copy in English"


def test_the_style_field_is_direction_agnostic_for_persian_and_latin():
    """Persian with embedded Latin terms must not be forced to one direction."""

    source = (
        Path(__file__).resolve().parents[2]
        / "web"
        / "features"
        / "settings"
        / "sections"
        / "NarrationProvidersSettingsSection.tsx"
    ).read_text(encoding="utf-8")
    assert 'dir="auto"' in source
