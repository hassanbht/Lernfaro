"""Provider eligibility: the gate that sits before credentials, switches and egress.

Google's Gemini API Additional Terms exclude applications likely to be accessed by
people under 18, and this product's audience includes them. That is not a
credential problem, a billing problem or an egress problem, so it cannot be
reported as one — and it cannot be waived by any setting the interface offers.

These tests pin four properties:

* the default is *unresolved*, which blocks;
* a recorded determination is the only thing that changes that, and a bare flag is
  not a determination;
* the gate is reported as its own fact, in its own words, ahead of the egress
  approval it would be wrong to grant first;
* the adapter itself refuses, so no future caller can reach the socket by
  skipping the readiness report.

Nothing here contacts Google, therefore every path that could reach the network is
driven to a pre-request refusal. No money is spent and no audio exists.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from deeptutor.services.narration import eligibility, routing

_DETERMINATION = "approved:counsel-opinion-2026-10-27"

_ALL_FACTS = {
    "GEMINI_API_KEY": "k",
    "DEEPTUTOR_GEMINI_TTS_PRODUCTION": "1",
    "DEEPTUTOR_GEMINI_TTS_JOB_BUDGET_USD": "1.0",
}


def _env(*, determination: str | None = None, **overrides: str) -> dict[str, str]:
    values = dict(_ALL_FACTS)
    if determination is not None:
        values[eligibility.GEMINI_ELIGIBILITY_ENV] = determination
    values.update(overrides)
    return values


def _request():
    from deeptutor.services.narration.contract import NarrationRequest

    return NarrationRequest(
        text="سلام",
        locale="fa-IR",
        voice="Charon",
        provider=routing.PROVIDER_GEMINI,
        model_version="gemini-3.8-flash-tts",
    )


# --- the policy facts are recorded, not implied -----------------------------


def test_the_restriction_is_recorded_with_its_source_and_date():
    """A report must be able to name the clause instead of gesturing at it."""

    decision = eligibility.determination_for(routing.PROVIDER_GEMINI, {})
    codes = {item.code for item in decision.restrictions}
    assert "minors" in codes
    assert "eeaPaidService" in codes

    minors = [item for item in decision.restrictions if item.code == "minors"][0]
    assert minors.effective == "2026-03-23"
    assert minors.source
    assert "under 18" in minors.summary


def test_an_undeclared_audience_is_assumed_to_include_minors():
    """The fact the restriction turns on is now a declaration, read not memorised.

    Absent a declaration the restriction must be assumed to apply: a deployment
    that never said who it serves cannot be given the benefit of the doubt.
    """

    facts = eligibility.audience_facts({})
    assert facts["audience_mode"] == "unresolved"
    assert facts["audience_configured"] is False
    assert facts["audience_includes_minors"] is True
    payload = eligibility.eligibility_state(routing.PROVIDER_GEMINI, {})
    assert payload["audience_includes_minors"] is True


def test_declaring_an_adult_only_audience_clears_nothing_by_itself():
    """The product decision this phase records is not a provider determination.

    An adult-only deployment is genuinely no longer obviously inside the under-18
    clause, so the audience fact flips. The provider is still not eligible, because
    whether the clause is displaced is a question only Google can answer — and a
    code change that answered it would be inventing a legal result.
    """

    env = {
        eligibility.GEMINI_ELIGIBILITY_ENV: "",
        "DEEPTUTOR_PRODUCT_AUDIENCE": "adults_only",
        **_ALL_FACTS,
    }
    facts = eligibility.audience_facts(env)
    assert facts["audience_mode"] == "adults_only"
    assert facts["audience_includes_minors"] is False

    decision = eligibility.determination_for(routing.PROVIDER_GEMINI, env)
    assert decision.eligible is False
    assert decision.status == eligibility.STATUS_UNRESOLVED
    assert decision.reason_key == "providerEligibilityUnresolved"
    assert decision.audience["audience_mode"] == "adults_only"

    requirements = eligibility.outstanding_requirements(routing.PROVIDER_GEMINI, env)
    assert "adult-only" in requirements[0]
    # The question to the provider is still about the same clause.
    assert any("under-18" in item or "under 18" in item for item in requirements)


# --- fail closed ------------------------------------------------------------


def test_no_recorded_determination_means_not_eligible():
    decision = eligibility.determination_for(routing.PROVIDER_GEMINI, {})
    assert decision.status == eligibility.STATUS_UNRESOLVED
    assert decision.eligible is False
    assert decision.determined is False
    assert decision.reason_key == "providerEligibilityUnresolved"
    assert "No eligibility determination" in decision.detail


@pytest.mark.parametrize(
    "raw",
    [
        "approved",  # a bare flag is an assertion with nothing behind it
        "1",
        "true",
        "yes",
        "ok",
        "approved:",
        "approved:1",
        "approved:  short  ",
        "guess:whatever-reference",
    ],
)
def test_a_value_that_is_not_a_reference_is_not_an_approval(raw: str):
    decision = eligibility.determination_for(
        routing.PROVIDER_GEMINI, {eligibility.GEMINI_ELIGIBILITY_ENV: raw}
    )
    assert decision.eligible is False
    assert decision.status == eligibility.STATUS_UNRESOLVED


def test_a_recorded_determination_makes_the_provider_eligible():
    decision = eligibility.determination_for(
        routing.PROVIDER_GEMINI,
        {eligibility.GEMINI_ELIGIBILITY_ENV: _DETERMINATION},
    )
    assert decision.status == eligibility.STATUS_APPROVED
    assert decision.eligible is True
    assert decision.reference == "counsel-opinion-2026-10-27"
    assert decision.reason_key == ""


def test_a_negative_determination_is_kept_and_blocks_with_its_own_reason():
    """\"Somebody decided no\" is not the same fact as \"nobody has decided\"."""

    decision = eligibility.determination_for(
        routing.PROVIDER_GEMINI,
        {eligibility.GEMINI_ELIGIBILITY_ENV: ("prohibited:terms-do-not-cover-our-audience")},
    )
    assert decision.status == eligibility.STATUS_PROHIBITED
    assert decision.eligible is False
    assert decision.determined is True
    assert decision.reason_key == "providerEligibilityProhibited"


def test_azure_requires_no_audience_determination():
    """No restriction is recorded for it, so none is outstanding."""

    decision = eligibility.determination_for(routing.PROVIDER_AZURE, {})
    assert decision.status == eligibility.STATUS_NOT_REQUIRED
    assert decision.eligible is True
    assert decision.reason_key == ""


# --- readiness reports it as its own fact ----------------------------------


def test_readiness_names_eligibility_before_egress_approval(monkeypatch):
    """Even with egress denied, the missed determination is what is reported.

    Approving egress for a provider whose terms do not cover this audience would
    be the wrong first move, so the operator is told about the determination
    first.
    """

    from deeptutor.services.security import egress

    monkeypatch.setattr(egress, "provider_allowed", lambda *a, **k: False)
    state = routing.route_readiness("fa-IR", environ=_env(), routes=routing.default_routes())
    assert state["credential_present"] is True
    assert state["available"] is True
    assert state["eligible"] is False
    assert state["approved"] is False
    assert state["ready"] is False
    assert state["reason_key"] == "providerEligibilityUnresolved"


def test_eligibility_is_a_fact_of_its_own_not_a_credential_or_egress_result(monkeypatch):
    from deeptutor.services.security import egress

    monkeypatch.setattr(egress, "provider_allowed", lambda *a, **k: True)

    # Credentials, switch, budget and egress all satisfied, determination missing.
    state = routing.route_readiness("fa-IR", environ=_env(), routes=routing.default_routes())
    assert state["approved"] is True
    assert state["eligible"] is False
    assert state["ready"] is False

    # The determination alone flips it, which proves the gate was what blocked.
    state = routing.route_readiness(
        "fa-IR",
        environ=_env(determination=_DETERMINATION),
        routes=routing.default_routes(),
    )
    assert state["ready"] is True
    assert state["reason_key"] == ""


def test_the_report_carries_the_requirements_an_owner_must_meet():
    state = routing.route_readiness("fa-IR", environ=_env(), routes=routing.default_routes())
    requirements = " ".join(state["eligibility_requirements"])
    assert eligibility.GEMINI_ELIGIBILITY_ENV in requirements
    assert "under 18" in requirements
    # Egress approval is named as the *last* step, not the first.
    assert "tts:google_gemini_tts" in requirements


def test_the_report_repeats_no_credential_value():
    state = routing.route_readiness(
        "fa-IR",
        environ=_env(GEMINI_API_KEY="a-real-looking-key-value"),
        routes=routing.default_routes(),
    )
    serialized = json.dumps(state)
    assert "a-real-looking-key-value" not in serialized
    # Presence is reported as a boolean, which is all a report may know.
    assert state["credential_present"] is True


# --- the adapter refuses too ------------------------------------------------


@pytest.mark.asyncio
async def test_a_production_request_is_refused_without_a_determination():
    """No transport is supplied, so a network attempt would raise a different error."""

    from deeptutor.services.narration.contract import NarrationError
    from deeptutor.services.narration.gemini_tts import provider_for_production

    provider = provider_for_production(environ=_env(), job_max_usd=1.0)
    with pytest.raises(NarrationError) as error:
        await provider.synthesize(_request())
    assert error.value.code == "provider_not_eligible"


@pytest.mark.asyncio
async def test_eligibility_reads_the_map_the_settings_came_from(monkeypatch):
    """A developer's shell must not be able to approve a test's route.

    ``os.environ`` carries a valid determination; the map this provider was built
    from does not. The provider is still refused for eligibility, which is only
    true if the gate reads the same map its settings came from.
    """

    from deeptutor.services.narration.contract import NarrationError
    from deeptutor.services.narration.gemini_tts import provider_for_production

    monkeypatch.setenv(eligibility.GEMINI_ELIGIBILITY_ENV, _DETERMINATION)
    provider = provider_for_production(environ=_env(), job_max_usd=1.0)
    with pytest.raises(NarrationError) as error:
        await provider.synthesize(_request())
    assert error.value.code == "provider_not_eligible"


@pytest.mark.asyncio
async def test_a_recorded_determination_moves_the_refusal_past_eligibility():
    """With the determination present, the *next* gate is the one that refuses.

    The assertion is about which gate spoke, not about success: this path still
    makes no request, because no budget was approved for it.
    """

    from deeptutor.services.narration.contract import NarrationError
    from deeptutor.services.narration.gemini_tts import provider_for_production

    env = _env(determination=_DETERMINATION)
    env.pop("DEEPTUTOR_GEMINI_TTS_JOB_BUDGET_USD", None)
    provider = provider_for_production(environ=env, job_max_usd=None)
    with pytest.raises(NarrationError) as error:
        await provider.synthesize(_request())
    assert error.value.code == "budget_unconfigured"


@pytest.mark.asyncio
async def test_an_unresolved_determination_sends_nothing_at_all():
    """Not "refused with an error" as a proxy — the transport is counted."""

    import httpx

    from deeptutor.services.narration.contract import NarrationError
    from deeptutor.services.narration.gemini_tts import provider_for_production

    requests: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"steps": []})

    provider = provider_for_production(
        environ=_env(),  # eligible key absent
        job_max_usd=1.0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(NarrationError) as error:
        await provider.synthesize(_request())
    assert error.value.code == "provider_not_eligible"
    assert requests == []


@pytest.mark.asyncio
async def test_a_prohibited_determination_sends_nothing_at_all():
    """ "Somebody decided no" must be as hard a stop as "nobody has decided"."""

    import httpx

    from deeptutor.services.narration.contract import NarrationError
    from deeptutor.services.narration.gemini_tts import provider_for_production

    requests: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"steps": []})

    provider = provider_for_production(
        environ=_env(determination="prohibited:terms-do-not-cover-our-audience"),
        job_max_usd=1.0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(NarrationError) as error:
        await provider.synthesize(_request())
    assert error.value.code == "provider_not_eligible"
    assert requests == []


def test_a_prohibited_determination_is_not_reported_as_unresolved(monkeypatch):
    """The two facts need different words, even though both block."""

    from deeptutor.services.security import egress

    monkeypatch.setattr(egress, "provider_allowed", lambda *a, **k: True)
    state = routing.route_readiness(
        "fa-IR",
        environ=_env(determination="prohibited:terms-do-not-cover-our-audience"),
        routes=routing.default_routes(),
    )
    assert state["eligible"] is False
    assert state["ready"] is False
    assert state["reason_key"] == "providerEligibilityProhibited"
    assert state["eligibility"]["determined"] is True


def test_the_experiment_switch_does_not_consult_the_audience_determination():
    """A benchmark run is not this product serving its audience.

    Conflating the two would make the outstanding decision look resolved, so the
    pilot path is deliberately not gated by it.
    """

    from deeptutor.services.narration.gemini_tts import GeminiTtsSettings

    settings = GeminiTtsSettings.from_env({"DEEPTUTOR_GEMINI_TTS_PILOT": "1"})
    assert settings.pilot_enabled is True
    assert settings.production_enabled is False
    # The determination is still outstanding, and the experiment does not pretend
    # otherwise.
    assert eligibility.determination_for(routing.PROVIDER_GEMINI, {}).eligible is False


# --- the runner agrees with the report -------------------------------------


def test_an_ineligible_route_yields_no_narrator(monkeypatch):
    from deeptutor.api.routers import learning_video
    from deeptutor.services.media import readiness
    from deeptutor.services.security import egress

    class Policy:
        per_job_max = 0.05

    monkeypatch.setattr(egress, "provider_allowed", lambda *a, **k: True)
    routes = routing.default_routes()

    blocked = readiness._narration_stage(routes=routes, environ=_env())
    assert blocked["provider"] == routing.PROVIDER_GEMINI
    assert blocked["provider_eligible"] is False
    assert blocked["approved"] is False
    assert blocked["reason_key"] == "providerEligibilityUnresolved"
    assert learning_video._lesson_narrator("u_test", {"narration": blocked}, Policy()) is None

    env = _env(determination=_DETERMINATION)
    allowed = readiness._narration_stage(routes=routes, environ=env)
    assert allowed["provider_eligible"] is True
    assert allowed["approved"] is True
    # The same map drives the report and the narrator, so the adapter's own gates
    # are evaluated against the configuration that was approved rather than
    # whatever the shell happens to hold.
    narrator = learning_video._lesson_narrator(
        "u_test", {"narration": allowed}, Policy(), environ=env
    )
    assert narrator is not None
    assert narrator.binding.voice == allowed["selected_voice"]
    assert narrator.binding.style == allowed["style"]
    assert narrator.service.provider.provider_id == routing.PROVIDER_GEMINI


def test_the_stage_carries_the_policy_facts_the_report_needs():
    from deeptutor.services.media import readiness

    stage = readiness._narration_stage(routes=routing.default_routes(), environ=_env())
    assert stage["eligibility"]["status"] == eligibility.STATUS_UNRESOLVED
    assert stage["eligibility_requirements"]
    assert stage["provider_approved"] is True
    assert stage["provider_eligible"] is False


# --- it cannot be set from the settings interface --------------------------


def test_the_settings_payload_model_has_no_eligibility_field():
    """No checkbox, no parameter: the gate is an operator act with a reference."""

    from deeptutor.api.routers import settings as settings_router

    fields = set(settings_router.NarrationRoutePayload.model_fields)
    assert fields == {"locale", "provider", "model", "voice", "style", "enabled"}
    assert not any("eligib" in name for name in fields)


def test_an_eligibility_field_smuggled_into_a_save_is_ignored(monkeypatch, tmp_path):
    from deeptutor.api.routers import settings as settings_router
    from deeptutor.services.config import runtime_settings

    service = runtime_settings.RuntimeSettingsService(tmp_path, process_env={})
    monkeypatch.setattr(runtime_settings, "get_runtime_settings_service", lambda: service)
    monkeypatch.setattr(settings_router, "_require_settings_admin", lambda: None)

    payload = settings_router.NarrationRoutesUpdate.model_validate(
        {
            "routes": [
                {
                    "locale": "fa-IR",
                    "provider": routing.PROVIDER_GEMINI,
                    "model": "gemini-3.8-flash-tts",
                    "voice": "Charon",
                    "eligibility": "approved:injected",
                }
            ]
        }
    )
    asyncio.run(settings_router.update_narration_routes(payload))

    stored = (tmp_path / f"{routing.SETTINGS_NAME}.json").read_text(encoding="utf-8")
    assert "eligib" not in stored
    # Saving a route never approves a provider: the determination lives in the
    # environment and is still absent.
    assert eligibility.determination_for(routing.PROVIDER_GEMINI, {}).eligible is False


def test_every_locale_bundle_carries_the_eligibility_copy():
    """A block that appears untranslated would be worse than no block at all."""

    web = Path(__file__).resolve().parents[2] / "web" / "locales"
    required = {
        "Eligibility determined",
        "Audience eligibility unresolved",
        (
            # The wording the settings section actually renders. It states the
            # audience includes people under 18, which is the fact a prompt
            # approving this route has to consider; the copy is asserted against
            # the component below so the bundle cannot drift from it again.
            "No eligibility determination is recorded for this provider. Its terms "
            "must be confirmed to cover this product's audience — which includes "
            "users under 18 — before this route may narrate."
        ),
        (
            "The provider's terms were determined not to cover this product's "
            "audience, so this route may not narrate."
        ),
        "Before this route can narrate",
        (
            "A recorded determination is set on the server, not on this page: it "
            "cannot be granted by a setting here."
        ),
    }
    en = json.loads((web / "en" / "app.json").read_text(encoding="utf-8"))
    assert required <= set(en)

    # The reason copy is looked up as ``t(REASON_COPY[issueKey])``: the sentence
    # is the key. A sentence the section renders but no bundle holds is therefore
    # untranslatable by construction, which is what let the two long messages
    # reach administrators in English only. Pin the bundle to the component.
    section = (
        Path(__file__).resolve().parents[2]
        / "web"
        / "features"
        / "settings"
        / "sections"
        / "NarrationProvidersSettingsSection.tsx"
    ).read_text(encoding="utf-8")
    for key in required:
        assert key in section, f"the bundle carries copy the settings section never renders: {key!r}"

    for locale in ("zh", "fa-IR", "de", "de-AT", "uk", "pl", "fr"):
        bundle = json.loads((web / locale / "app.json").read_text(encoding="utf-8"))
        assert required <= set(bundle), f"{locale} is missing the eligibility copy"
        assert any(bundle[key] != en[key] for key in required), (
            f"{locale} left the eligibility copy in English"
        )


@pytest.mark.asyncio
async def test_an_adult_only_deployment_still_sends_no_request():
    """The product decision changes the audience, not the transport's answer.

    This is the test that keeps a future reader from wiring "we are adults-only
    now" to "the provider is approved". The transport is counted, so a refusal is
    proven by zero requests rather than by an exception's message.
    """

    import httpx

    from deeptutor.services.narration.contract import NarrationError
    from deeptutor.services.narration.gemini_tts import provider_for_production

    requests: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"steps": []})

    provider = provider_for_production(
        environ=_env(DEEPTUTOR_PRODUCT_AUDIENCE="adults_only"),
        job_max_usd=1.0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(NarrationError) as error:
        await provider.synthesize(_request())
    assert error.value.code == "provider_not_eligible"
    assert requests == []


def test_the_admin_api_reports_eligibility_read_only(monkeypatch):
    from deeptutor.api.routers import settings as settings_router

    monkeypatch.setattr(
        settings_router,
        "get_current_user",
        lambda: type("U", (), {"id": "r", "is_admin": True})(),
    )
    monkeypatch.setattr(routing, "load_routes", routing.default_routes)

    payload = settings_router._narration_routes_payload()
    persian = [s for s in payload["states"] if s["locale"] == "fa-IR"][0]
    assert persian["eligible"] is False
    assert persian["eligibility"]["status"] == eligibility.STATUS_UNRESOLVED
    # Reported, never writable: the provider spec offers no toggle for it either.
    for spec in payload["providers"]:
        assert not any("eligib" in key for key in spec)
