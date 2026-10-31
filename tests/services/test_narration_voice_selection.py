"""Which voice a lesson speaks in is a recorded decision, resolved per locale.

The owner has chosen a narrator for each narrated language, so the answer now
comes from a table rather than from an environment export — but it must still be
impossible to obtain a voice by *position* in a list, or by borrowing a nearby
locale. These tests pin the resolution rules: recorded defaults per locale, an
override that applies only to its own language, and a hard refusal for a locale
whose voice nobody has decided.
"""

from __future__ import annotations

from deeptutor.services.narration import azure_speech as az
from deeptutor.services.narration.pilot import _comparison_page

CONFIGURED = {
    "AZURE_SPEECH_KEY": "k" * 32,
    "AZURE_SPEECH_REGION": "westeurope",
    "DEEPTUTOR_AZURE_SPEECH_PILOT": "1",
    "DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD": "1.00",
}


def _configured(**overrides: str) -> dict[str, str]:
    values = dict(CONFIGURED)
    values.update(overrides)
    return values


# --- reading the setting ---------------------------------------------------


def test_no_override_is_configured_by_default():
    """Unset means "use the recorded default", never "use the first one"."""

    assert az.selected_voice({}) == ""
    assert az.selected_voice({"DEEPTUTOR_AZURE_SPEECH_VOICE": "   "}) == ""


def test_a_recognised_voice_is_returned():
    for voice in (*az.FA_IR_VOICES, "de-AT-IngridNeural", "en-US-JennyNeural"):
        assert az.selected_voice({"DEEPTUTOR_AZURE_SPEECH_VOICE": voice}) == voice


def test_a_setting_that_is_not_a_narration_voice_is_not_passed_through():
    """A typo must fail here, not after a lesson has already been planned."""

    # Not a neural voice identifier at all.
    assert az.selected_voice({"DEEPTUTOR_AZURE_SPEECH_VOICE": "fa-IR-Nobody"}) == ""
    assert az.selected_voice({"DEEPTUTOR_AZURE_SPEECH_VOICE": "Dilara"}) == ""
    # A perfectly valid voice for a language this product does not narrate.
    assert az.selected_voice({"DEEPTUTOR_AZURE_SPEECH_VOICE": "ja-JP-NanamiNeural"}) == ""


def test_an_override_for_one_locale_never_becomes_another_locale_s_narrator():
    """The old default was "first in a tuple"; this is the new way to get it wrong.

    One environment variable is shared by a deployment that narrates three
    languages, so an English override must not withdraw the Persian narrator and
    a Persian override must not speak English.
    """

    english = {"DEEPTUTOR_AZURE_SPEECH_VOICE": "en-US-AriaNeural"}
    assert az.selected_voice_for("fa-IR", english) == "fa-IR-DilaraNeural"
    assert az.selected_voice_for("en-US", english) == "en-US-AriaNeural"

    persian = {"DEEPTUTOR_AZURE_SPEECH_VOICE": "fa-IR-FaridNeural"}
    assert az.selected_voice_for("fa-IR", persian) == "fa-IR-FaridNeural"
    assert az.selected_voice_for("de-AT", persian) == "de-AT-IngridNeural"


def test_the_recorded_defaults_are_the_three_owner_decisions():
    from deeptutor.services.narration import voices

    assert voices.default_voice("fa-IR") == "fa-IR-DilaraNeural"
    assert voices.default_voice("de-AT") == "de-AT-IngridNeural"
    assert voices.default_voice("en") == "en-US-JennyNeural"
    assert voices.default_voice("en-US") == "en-US-JennyNeural"


def test_standard_german_is_not_silently_austrian_german():
    """`de` has no recorded voice, and `de-AT` is a different locale."""

    from deeptutor.services.narration import voices

    selection = voices.resolve("de")
    assert selection.voice == ""
    assert selection.reason_key == "voiceNotSelected"
    assert "de-AT" in selection.detail

    # The Austrian voice does not speak `de`, and German narration is not
    # substituted with it.
    assert voices.voice_matches_locale("de", "de-AT-IngridNeural") is False
    assert az.selected_voice_for("de", {}) == ""


def test_the_pilot_state_reports_the_resolved_voice_and_its_provenance():
    from deeptutor.services.narration import pilot_narration_state

    defaulted = pilot_narration_state(_configured())
    assert defaulted["selected_voice"] == "fa-IR-DilaraNeural"
    assert defaulted["voice_source"] == "default"
    assert defaulted["configured"] is True
    # The locale without a recorded voice is still reported, so `de` is a known
    # gap rather than a surprise at lesson time.
    assert any(item["locale"] == "de" for item in defaulted["unresolved_locales"])

    chosen = pilot_narration_state(
        _configured(DEEPTUTOR_AZURE_SPEECH_VOICE="fa-IR-FaridNeural")
    )
    assert chosen["selected_voice"] == "fa-IR-FaridNeural"
    assert chosen["voice_source"] == "override"


# --- the readiness gate ----------------------------------------------------


def _clear_azure(monkeypatch) -> None:
    for name in (
        *CONFIGURED,
        "AZURE_SPEECH_ENDPOINT",
        "DEEPTUTOR_AZURE_SPEECH_VOICE",
    ):
        monkeypatch.delenv(name, raising=False)


def _clear_gemini(monkeypatch) -> None:
    for name in (
        "GEMINI_API_KEY",
        "DEEPTUTOR_GEMINI_TTS_PILOT",
        "DEEPTUTOR_GEMINI_TTS_PILOT_BUDGET_USD",
        "DEEPTUTOR_GEMINI_TTS_PRODUCTION",
        "DEEPTUTOR_GEMINI_TTS_JOB_BUDGET_USD",
        "DEEPTUTOR_GEMINI_TTS_VOICE",
        "DEEPTUTOR_GEMINI_TTS_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


def _azure_routes():
    """The recorded routes with Persian pointed back at Azure.

    The shipped default sends ``fa-IR`` to Gemini — the owner's listening
    decision — so a test about Azure says out loud that it is exercising the Azure
    route instead of relying on that route being the default. That is the
    difference between testing the Azure gate and testing whichever provider
    happens to ship.
    """

    from deeptutor.services.narration import routing

    routes = routing.default_routes()
    routes["fa-IR"] = routing.LocaleRoute(
        locale="fa-IR",
        provider=routing.PROVIDER_AZURE,
        model="neural",
        voice="fa-IR-DilaraNeural",
        enabled=True,
    )
    return routes


def test_a_configured_pilot_narrates_with_the_recorded_default(monkeypatch):
    """The owner's Persian decision makes the stage ready without an export."""

    from deeptutor.services.media import readiness
    from deeptutor.services.security import egress

    _clear_azure(monkeypatch)
    # The provider is on the approved egress list; that is a separate question
    # from which voice to use, so it must not mask the answer here.
    monkeypatch.setattr(egress, "provider_allowed", lambda *args, **kwargs: True)
    for name, value in _configured().items():
        monkeypatch.setenv(name, value)

    stage = readiness._narration_stage(routes=_azure_routes())
    assert stage["configured"] is True
    assert stage["approved"] is True
    assert stage["reason_key"] == ""
    assert stage["provider"] == "azure_speech"
    assert stage["selected_voice"] == "fa-IR-DilaraNeural"
    # Provenance: the voice came from the stored route, not from an export.
    assert stage["voice_source"] == "configured"
    assert stage["locale"] == "fa-IR"
    # The mapping is surfaced, including the locale that still has no voice.
    mapped = {row["locale"]: row["voice"] for row in stage["locale_voices"]}
    assert mapped["de-AT"] == "de-AT-IngridNeural"
    assert any(row["locale"] == "de" for row in stage["unresolved_locales"])


def test_the_shipped_default_narrates_persian_with_gemini(monkeypatch):
    """The owner's listening decision, resolved without any export.

    Persian moved to Gemini and German/English did not: that asymmetry is the
    whole point of a per-locale route, so it is asserted per locale rather than
    once for the deployment.
    """

    from deeptutor.services.media import readiness
    from deeptutor.services.narration import routing

    _clear_azure(monkeypatch)
    _clear_gemini(monkeypatch)

    # Provenance: with nothing stored, ``resolve`` answers from the recorded
    # decision rather than from a stored override.
    assert routing.resolve("fa-IR").source == "default"
    stage = readiness._narration_stage(routes=routing.default_routes())
    assert stage["provider"] == "google_gemini_tts"
    assert stage["selected_voice"] == "Charon"
    assert stage["style"], "the tested accent/verbatim instruction must be stored"
    # Not approved yet in this environment — and the reason must name the
    # credential rather than claiming the route is missing.
    assert stage["approved"] is False
    assert stage["reason_key"] == "credentialMissing"





def test_an_override_replaces_only_its_own_locale(monkeypatch):
    from deeptutor.services.media import readiness
    from deeptutor.services.security import egress

    _clear_azure(monkeypatch)
    monkeypatch.setattr(egress, "provider_allowed", lambda *args, **kwargs: True)
    for name, value in _configured().items():
        monkeypatch.setenv(name, value)

    monkeypatch.setenv("DEEPTUTOR_AZURE_SPEECH_VOICE", "fa-IR-FaridNeural")
    overridden = readiness._narration_stage(routes=_azure_routes())
    assert overridden["selected_voice"] == "fa-IR-FaridNeural"
    assert overridden["voice_source"] == "override"

    # An English override leaves the Persian narrator alone instead of breaking it.
    monkeypatch.setenv("DEEPTUTOR_AZURE_SPEECH_VOICE", "en-US-AriaNeural")
    stage = readiness._narration_stage(routes=_azure_routes())
    assert stage["selected_voice"] == "fa-IR-DilaraNeural"
    assert stage["approved"] is True


def test_the_voice_reason_does_not_mask_a_disabled_pilot(monkeypatch):
    """The reason always names the *next* thing an operator has to do."""

    from deeptutor.services.media import readiness
    from deeptutor.services.security import egress

    _clear_azure(monkeypatch)
    monkeypatch.setattr(egress, "provider_allowed", lambda *args, **kwargs: True)
    for name, value in _configured().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("DEEPTUTOR_AZURE_SPEECH_PILOT", "0")

    stage = readiness._narration_stage(routes=_azure_routes())
    assert stage["reason_key"] == "pilotDisabled"
    assert stage["approved"] is False
    # The route is still stored and its credential is still there: the operator's
    # next action is the switch, not the settings page.
    assert stage["configured"] is True
    assert stage["credential_present"] is True
    assert stage["provider_available"] is False


def test_the_pipeline_stage_reports_the_narrator_it_will_use(monkeypatch):
    """The whole pipeline reads the same resolution, not a second opinion."""

    from deeptutor.services.media import readiness
    from deeptutor.services.narration import routing
    from deeptutor.services.security import egress

    _clear_azure(monkeypatch)
    monkeypatch.setattr(egress, "provider_allowed", lambda *args, **kwargs: True)
    for name, value in _configured().items():
        monkeypatch.setenv(name, value)

    # ``probe()`` reads the stored configuration; patching the loader keeps this
    # test independent of whatever the developer's own settings file contains.
    monkeypatch.setattr(routing, "load_routes", _azure_routes)
    stages = {item["stage"]: item for item in readiness.stage_summary(readiness.probe())}
    assert stages["narration"]["ready"] is True
    assert stages["narration"]["reason_key"] == ""


def test_the_router_narrates_with_the_same_route_readiness_reports(monkeypatch):
    """Readiness and the job must not disagree about the provider or the voice.

    They used to read different things: readiness resolved the voice while the
    router read the raw setting, so without an export the stage said approved and
    the job fell back to a provider that cannot narrate. The router now rebuilds
    its route from the readiness payload, which is the resolution the gate used.
    """

    from deeptutor.api.routers import learning_video
    from deeptutor.services.media import readiness
    from deeptutor.services.security import egress

    class Policy:
        per_job_max = 0.05

    _clear_azure(monkeypatch)
    _clear_gemini(monkeypatch)
    monkeypatch.setattr(egress, "provider_allowed", lambda *args, **kwargs: True)
    for name, value in _configured().items():
        monkeypatch.setenv(name, value)

    stage = readiness._narration_stage(routes=_azure_routes())
    assert stage["approved"] is True
    narrator = learning_video._lesson_narrator(
        "u_test", {"narration": stage}, Policy()
    )
    assert narrator is not None
    assert narrator.binding.voice == stage["selected_voice"]
    assert narrator.service.provider.provider_id == stage["provider"]

    # A locale whose gate is closed yields no narrator at all — never another
    # vendor's voice. This is the no-silent-fallback rule, asserted where it lives.
    blocked = readiness._narration_stage(routes=_azure_routes(), environ={})
    assert blocked["approved"] is False
    assert (
        learning_video._lesson_narrator("u_test", {"narration": blocked}, Policy())
        is None
    )


# --- the private comparison page -------------------------------------------


def _manifest(voices: list[str]) -> dict:
    rows = []
    for sentence_id in ("fa-01", "fa-02"):
        for voice in voices:
            rows.append(
                {
                    "voice": voice,
                    "sentence_id": sentence_id,
                    "status": "ok",
                    "file": f"audio/{voice}/{sentence_id}.mp3",
                    "duration_seconds": 2.5,
                    "bytes": 16000,
                }
            )
    return {
        "voices": voices,
        "rows": rows,
        "format": "audio-24khz-48kbitrate-mono-mp3",
        "totals": {"ok": len(rows), "cost_usd": 0.0042},
        "human_review": {"status": "pending"},
    }


def test_the_comparison_page_pairs_the_voices_and_makes_no_network_calls():
    page = _comparison_page(_manifest(list(az.FA_IR_VOICES)))

    # Side by side, one column per candidate.
    for voice in az.FA_IR_VOICES:
        assert voice in page
        assert f"audio/{voice}/" in page

    # Local only: the page is opened from a temporary directory, so any absolute
    # URL would be a request leaving the machine.
    assert "http://" not in page
    assert "https://" not in page
    assert "<script" not in page


def test_the_comparison_page_renders_persian_right_to_left():
    page = _comparison_page(_manifest(list(az.FA_IR_VOICES)))

    assert "dir='rtl'" in page
    assert "lang='fa'" in page


def test_the_page_never_claims_the_voice_was_reviewed():
    """Automated checks prove a file is audio; only a listener can judge it."""

    page = _comparison_page(_manifest(list(az.FA_IR_VOICES)))

    assert "pending" in page
    assert "approved" not in page.lower().replace("not approved", "")
