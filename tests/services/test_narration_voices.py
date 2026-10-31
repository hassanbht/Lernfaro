"""The locale→voice table, the regional check, and the multi-locale plan.

Three questions are pinned here, all offline.

1. **Which voice speaks which language?** The defaults are an owner decision
   recorded in a table, so a voice is found by key — never by being first in a
   list — and a locale nobody decided fails closed instead of borrowing a
   neighbour's voice.
2. **Does this resource actually have them?** A documented identifier and a voice
   available on the subscription are different facts; the catalog read answers
   the second, and its three outcomes (present, missing, present-in-another-locale)
   are kept distinct.
3. **What does the pilot plan cost?** Adding German and English samples changes
   the character count, so the estimate is recalculated per plan and the plan's
   own characters are what the budget gate uses.

No test here contacts Azure, and none claims speech was produced.
"""

from __future__ import annotations

import asyncio
import io
import struct
import wave

import httpx
import pytest

from deeptutor.services.narration import azure_speech as az
from deeptutor.services.narration import corpus, voices
from deeptutor.services.narration.contract import (
    NarrationCapabilities,
    NarrationResult,
)
from deeptutor.services.narration.pilot import (
    PILOT_CEILING_USD,
    PilotBlocked,
    _comparison_page,
    estimate_pilot_cost,
    pilot_groups,
    planned_characters,
    run_pilot,
)

PERSIAN = "fa-IR-DilaraNeural"
AUSTRIAN = "de-AT-IngridNeural"
AMERICAN = "en-US-JennyNeural"


# --- the mapping -----------------------------------------------------------


def test_each_narrated_locale_has_its_recorded_default():
    assert voices.default_voice("fa-IR") == PERSIAN
    assert voices.default_voice("de-AT") == AUSTRIAN
    assert voices.default_voice("en-US") == AMERICAN


def test_english_without_a_region_uses_the_recorded_english_voice():
    """`en` expresses no regional preference, so it gets the recorded default."""

    assert voices.resolve("en").voice == AMERICAN
    assert voices.resolve("en").source == "default"


def test_locale_lookup_ignores_case():
    assert voices.canonical_locale("fa-ir") == "fa-IR"
    assert voices.resolve("DE-at").voice == AUSTRIAN
    assert voices.default_voice("FA-IR") == PERSIAN


def test_a_locale_with_no_recorded_voice_resolves_to_nothing():
    for locale in ("fr-FR", "de", "ja-JP"):
        selection = voices.resolve(locale)
        assert selection.voice == ""
        assert selection.resolved is False
        assert selection.reason_key == "voiceNotSelected"


def test_standard_german_does_not_borrow_the_austrian_voice():
    detail = voices.resolve("de").detail
    assert "de-AT" in detail
    assert voices.voice_matches_locale("de", AUSTRIAN) is False
    # Even as an explicit override: a wrong-language voice is refused, not used.
    assert voices.resolve("de", override=AUSTRIAN).resolved is False


def test_an_override_for_another_language_is_refused_rather_than_used():
    selection = voices.resolve("fa-IR", override=AMERICAN)

    assert selection.voice == ""
    assert selection.reason_key == "voiceNotSelected"
    assert "en-US" in selection.detail


def test_an_override_in_the_voice_s_own_language_is_honoured():
    selection = voices.resolve("fa-IR", override="fa-IR-FaridNeural")

    assert selection.voice == "fa-IR-FaridNeural"
    assert selection.source == "override"


def test_no_voice_is_obtained_by_position():
    """Every answer is a table lookup, so list order cannot change narration."""

    for locale, voice in voices.DEFAULT_VOICES.items():
        assert voices.resolve(locale).voice == voice
    # The order the table happens to be written in is irrelevant to the answer.
    shuffled = dict(reversed(list(voices.DEFAULT_VOICES.items())))
    for locale, voice in shuffled.items():
        assert voices.resolve(locale).voice == voice
    # And an unmapped locale is still empty, not "nearest supported".
    assert voices.default_voice("de") == ""


def test_the_supported_voices_have_no_duplicates():
    known = voices.known_voices()
    assert len(set(known)) == len(known)
    assert set(known) == {PERSIAN, AUSTRIAN, AMERICAN}


def test_a_voice_identifier_that_is_not_a_voice_has_no_locale():
    for value in ("Dilara", "fa-IR-Nobody", "fa-IR-Dilara", ""):
        assert voices.locale_of_voice(value) == ""


# --- the regional catalog check -------------------------------------------


def _settings(**overrides) -> az.AzureSpeechSettings:
    base = dict(
        key="k" * 32,
        region="swedencentral",
        pilot_enabled=True,
        budget_usd=0.10,
    )
    base.update(overrides)
    return az.AzureSpeechSettings(**base)


def _catalog(*rows: tuple[str, str]) -> list[dict[str, str]]:
    return [
        {"ShortName": voice, "Locale": locale, "Gender": "Female"}
        for voice, locale in rows
    ]


def _verify(rows, required, *, status: int = 200, settings=None) -> dict:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=rows))
    return asyncio.run(
        az.verify_voices(settings or _settings(), required, transport=transport)
    )


def test_every_required_voice_on_the_resource_verifies():
    report = _verify(
        _catalog(
            (PERSIAN, "fa-IR"),
            (AUSTRIAN, "de-AT"),
            (AMERICAN, "en-US"),
        ),
        [PERSIAN, AUSTRIAN, AMERICAN],
    )

    assert report["checked"] is True
    assert report["verified"] is True
    assert report["reason_key"] == ""
    assert report["endpoint_host"] == "swedencentral.tts.speech.microsoft.com"
    assert report["resource_voices"] == 3
    for row in report["voices"]:
        assert row["status"] == "ok"
        assert row["present"] is True


def test_a_voice_missing_from_the_region_is_reported_not_synthesised():
    report = _verify(_catalog((PERSIAN, "fa-IR")), [PERSIAN, AUSTRIAN])

    assert report["checked"] is True
    assert report["verified"] is False
    assert report["missing"] == [AUSTRIAN]
    assert AUSTRIAN not in [row["voice"] for row in report["voices"] if row["present"]]
    assert report["reason_key"] == "voiceUnavailable"


def test_a_voice_served_under_another_locale_is_not_accepted():
    """Present is not the same as correct: `de-AT` reported as `de-DE` is a mismatch."""

    report = _verify(_catalog((AUSTRIAN, "de-DE")), [AUSTRIAN])

    assert report["verified"] is False
    assert report["locale_mismatch"] == [AUSTRIAN]
    row = next(row for row in report["voices"] if row["voice"] == AUSTRIAN)
    assert row["status"] == "locale_mismatch"
    assert row["reported_locale"] == "de-DE"


def test_the_catalog_is_read_from_the_configured_region_with_the_key():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_catalog((PERSIAN, "fa-IR")))

    asyncio.run(
        az.verify_voices(
            _settings(),
            [PERSIAN],
            transport=httpx.MockTransport(handler),
        )
    )

    assert len(seen) == 1
    assert str(seen[0].url) == (
        "https://swedencentral.tts.speech.microsoft.com/cognitiveservices/voices/list"
    )
    # Authenticated, but read-only: one GET, no body, no corpus text.
    assert seen[0].method == "GET"
    assert seen[0].content == b""
    assert seen[0].headers["Ocp-Apim-Subscription-Key"] == "k" * 32


def test_verification_without_a_credential_makes_no_request():
    report = _verify([], [PERSIAN], settings=az.AzureSpeechSettings())

    assert report["checked"] is False
    assert report["verified"] is False
    assert report["reason_key"] == "not_configured"
    assert report["missing"] == [PERSIAN]


def test_a_rejected_catalog_read_is_reported_without_the_body():
    report = _verify([], [PERSIAN], status=401)

    assert report["checked"] is False
    assert report["reason_key"] == "unauthorized"
    # Nothing from the response is echoed back: an error body can quote a request.
    assert "body" not in report


# --- the multi-locale plan -------------------------------------------------


def test_the_plan_speaks_each_locale_in_its_own_voice():
    groups = pilot_groups([PERSIAN], locale_samples=True)

    assert [(group.locale, group.voice) for group in groups] == [
        ("fa-IR", PERSIAN),
        ("de-AT", AUSTRIAN),
        ("en-US", AMERICAN),
    ]
    # The Persian group is the whole corpus; the others are three samples each.
    assert len(groups[0].sentences) == 20
    assert len(groups[1].sentences) == 3
    assert len(groups[2].sentences) == 3


def test_a_locale_without_samples_is_refused_instead_of_borrowing_another_s():
    # `en-GB` has no sample set, so it must not be narrated with the en-US text.
    with pytest.raises(PilotBlocked) as caught:
        pilot_groups(["en-GB-SoniaNeural"], locale_samples=False)
    assert caught.value.reason_key == "noSamplesForLocale"


def test_the_estimate_is_recalculated_for_the_new_plan():
    persian_only = estimate_pilot_cost(voices=1)
    with_samples = estimate_pilot_cost(voices=1, locale_samples=True)

    assert persian_only["characters_total"] == corpus.total_characters()
    assert with_samples["sample_characters"] == sum(
        corpus.sample_characters(locale) for locale in corpus.LOCALE_SAMPLES
    )
    assert with_samples["characters_total"] == (
        persian_only["characters_total"] + with_samples["sample_characters"]
    )
    # A stale estimate would authorise the wrong total.
    assert with_samples["estimated_usd"] > persian_only["estimated_usd"]
    assert with_samples["estimated_usd"] < PILOT_CEILING_USD


def test_the_plan_characters_are_what_the_budget_gate_uses():
    groups = pilot_groups([PERSIAN], locale_samples=True)
    characters = planned_characters(groups)

    # 1,430 Persian characters plus 376 across the two sample sets.
    assert characters == 1_806
    assert estimate_pilot_cost(voices=1, locale_samples=True)["characters_total"] == characters


def test_the_sample_corpus_stays_synthetic_and_complete():
    report = corpus.check_sample_integrity()

    assert set(report) == set(corpus.LOCALE_SAMPLES)
    for locale, row in report.items():
        assert row["samples"] == 3
        assert row["characters"] > 0
    # The German and English defaults are exercised by real sentences, not ids.
    ids = {sentence.sentence_id for sentence in corpus.LOCALE_SAMPLES["de-AT"]}
    assert ids == {"de-at-01", "de-at-02", "de-at-03"}
    assert ids.isdisjoint(
        {sentence.sentence_id for sentence in corpus.LOCALE_SAMPLES["en-US"]}
    )


class _FakeProvider:
    """A provider double: decodable bytes, no network, no speech."""

    provider_id = "azure_speech"
    model_version = "azure-neural-standard"

    def __init__(self) -> None:
        from types import SimpleNamespace

        self.settings = SimpleNamespace(
            endpoint_url="https://swedencentral.tts.speech.microsoft.com/cognitiveservices/v1"
        )
        self.calls: list[tuple[str, str, str]] = []

    def capabilities(self) -> NarrationCapabilities:
        return NarrationCapabilities(
            provider_id=self.provider_id,
            configured=True,
            enabled=True,
            voices=az.documented_voices(),
            formats=(az.DEFAULT_FORMAT,),
        )

    async def synthesize(self, request) -> NarrationResult:
        self.calls.append((request.locale, request.voice, request.text))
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
            cost_usd=0.0001,
        )


def _wav(seconds: float = 0.4) -> bytes:
    buffer = io.BytesIO()
    rate = 24_000
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"".join(struct.pack("<h", 0) for _ in range(int(rate * seconds))))
    return buffer.getvalue()


def _run(tmp_path, provider, *, budget=0.10, locale_samples=True):
    return asyncio.run(
        run_pilot(
            provider=provider,
            voices=[PERSIAN],
            output_dir=tmp_path / "pilot",
            budget_usd=budget,
            locale_samples=locale_samples,
        )
    )


def test_the_pilot_runs_all_three_locales_and_records_them(tmp_path):
    provider = _FakeProvider()
    manifest = _run(tmp_path, provider)

    assert manifest["totals"]["requests"] == 26
    assert manifest["totals"]["ok"] == 26
    assert manifest["locales"] == ["de-AT", "en-US", "fa-IR"]
    assert {row["locale"] for row in manifest["rows"]} == {"fa-IR", "de-AT", "en-US"}
    # Each request carried the locale of its own group, not the lesson default.
    assert {(locale, voice) for locale, voice, _ in provider.calls} == {
        ("fa-IR", PERSIAN),
        ("de-AT", AUSTRIAN),
        ("en-US", AMERICAN),
    }
    assert len(list((tmp_path / "pilot" / "audio").rglob("*.mp3"))) == 26


def test_the_comparison_page_renders_each_locale_in_its_own_direction(tmp_path):
    manifest = _run(tmp_path, _FakeProvider())
    page = _comparison_page(manifest)

    for voice in (PERSIAN, AUSTRIAN, AMERICAN):
        assert voice in page
    # Persian right-to-left, German and English not.
    assert "dir='rtl'" in page and "lang='fa'" in page
    assert "dir='ltr'" in page and "lang='de'" in page
    assert "lang='en'" in page
    # Still a local file with no network reference and no script.
    assert "http://" not in page
    assert "https://" not in page
    assert "<script" not in page
    assert manifest["human_review"]["status"] == "pending"


def test_a_plan_above_the_budget_is_refused_before_any_request(tmp_path):
    provider = _FakeProvider()
    # The sample-inclusive plan is ~$0.027, so two cents is not enough.
    with pytest.raises(PilotBlocked) as caught:
        _run(tmp_path, provider, budget=0.02)

    assert caught.value.reason_key == "budgetExceeded"
    assert provider.calls == []
    assert not (tmp_path / "pilot").exists()


def test_the_pilot_ceiling_cannot_be_raised_by_configuration(tmp_path):
    manifest = _run(tmp_path, _FakeProvider(), budget=9.0)

    assert manifest["budget_usd"] == pytest.approx(PILOT_CEILING_USD)
    assert manifest["requested_budget_usd"] == 9.0
