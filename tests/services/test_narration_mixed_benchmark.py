"""The mixed-language benchmark runner, its gates and its artifacts.

The runner is the one thing an operator executes by hand, and it is the only code
in this phase that can spend money at two different vendors. What these tests prove
is therefore mostly about *not* spending: that a missing credential, a missing
budget or an unaffordable plan stops before any request, that a variant which could
not run is labelled as not generated rather than faked, and that no credential
reaches the artifacts.

Provider doubles are labelled as doubles. They prove the runner's bookkeeping and
its refusals; they prove nothing about Azure or Google speech.
"""

from __future__ import annotations

import asyncio
import io
import json
import pathlib
import struct
import sys
import wave

import pytest

from deeptutor.services.narration import codemix
from deeptutor.services.narration import gemini_tts as gem
from deeptutor.services.narration import mixed_benchmark as mb
from deeptutor.services.narration import mixed_corpus as corpus
from deeptutor.services.narration import voices as voice_map
from deeptutor.services.narration.contract import (
    NarrationCapabilities,
    NarrationError,
    NarrationResult,
)
from deeptutor.services.narration.pilot import PILOT_CEILING_USD

ROOT = pathlib.Path(__file__).resolve().parents[2]
FAKE_AZURE_KEY = "fake-azure-key-not-a-credential"
FAKE_GEMINI_KEY = "fake-gemini-key-not-a-credential"


def _wav(seconds: float = 0.6, rate: int = 24_000) -> bytes:
    """A real, decodable WAV so sniffing and duration parsing are exercised."""

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"".join(struct.pack("<h", 0) for _ in range(int(rate * seconds))))
    return buffer.getvalue()


class AzureDouble:
    """A provider double: real audio bytes, no network, no Azure.

    ``configured``/``enabled`` are switchable so the blocked path can be tested
    without an environment variable, and every request is recorded so a duplicate, a
    missing case or a wrong span order is visible.
    """

    provider_id = "azure_speech"
    model_version = "azure-neural-standard"

    def __init__(self, *, configured: bool = True, enabled: bool = True, seconds: float = 0.6):
        self._configured = configured
        self._enabled = enabled
        self.seconds = seconds
        self.requests: list = []

    def capabilities(self) -> NarrationCapabilities:
        return NarrationCapabilities(
            provider_id=self.provider_id,
            configured=self._configured,
            enabled=self._enabled,
            voices=("fa-IR-DilaraNeural", "en-US-JennyNeural"),
            formats=("audio-24khz-48kbitrate-mono-mp3",),
            reason_key="" if (self._configured and self._enabled) else "notConfigured",
        )

    async def synthesize(self, request) -> NarrationResult:
        self.requests.append(request)
        return NarrationResult(
            audio=_wav(self.seconds),
            content_type="audio/wav",
            output_format="audio/wav",
            provider=self.provider_id,
            model_version=self.model_version,
            voice=request.voice,
            locale=request.locale,
            characters=request.characters,
            duration_seconds=self.seconds,
            cost_usd=0.0005,
        )


class GeminiDouble:
    """A Gemini provider double with a real, approved budget object."""

    provider_id = gem.PROVIDER_ID
    model_version = gem.DEFAULT_MODEL
    synthetic = False

    def __init__(self, model: str, *, approved: bool = True):
        self.model_version = model
        self.budget = gem.GeminiBudget(0.25 if approved else None)
        self.requests: list = []
        self.last_usage: dict = {}

    def capabilities(self) -> NarrationCapabilities:
        return NarrationCapabilities(
            provider_id=self.provider_id,
            configured=True,
            enabled=True,
            voices=gem.PREBUILT_VOICES,
            formats=("audio/wav",),
            reason_key="",
        )

    async def synthesize(self, request) -> NarrationResult:
        self.requests.append(request)
        estimate = 0.001
        self.budget.check(estimate)
        self.budget.charge(cost_usd=estimate, input_tokens=10, audio_tokens=20)
        self.last_usage = {"model": self.model_version, "cost_usd": estimate}
        return NarrationResult(
            audio=_wav(0.5),
            content_type="audio/wav",
            output_format="audio/wav",
            provider=self.provider_id,
            model_version=self.model_version,
            voice=request.voice,
            locale=request.locale,
            characters=request.characters,
            duration_seconds=0.5,
            cost_usd=estimate,
        )


class _NoNetwork:
    """Fails if anything constructs an httpx client during a blocked run."""

    constructed = 0

    def __init__(self, *args, **kwargs):  # noqa: D107 - a deliberate tripwire
        type(self).constructed += 1
        raise AssertionError("a network client was constructed when it should not be")


# --------------------------------------------------------------------------- #
# The plan and its two ceilings
# --------------------------------------------------------------------------- #


def test_the_plan_has_four_variants_with_separate_ceilings():
    plan = mb.plan_benchmark({})

    assert plan["budgets_are_separate"] is True
    assert plan["azure_ceiling_usd"] == PILOT_CEILING_USD == 0.10
    assert plan["google_ceiling_usd"] == gem.EXPERIMENT_CEILING_USD == 0.25
    assert [variant.variant_id for variant in mb.variants({})] == [
        "azure-raw",
        "azure-segmented",
        "gemini-3.8-flash-tts",
        "gemini-3.8-flash-lite-tts",
    ]


def test_the_plan_is_recalculated_from_the_corpus_as_it_stands():
    plan = mb.plan_benchmark({})

    assert plan["characters"]["whole_sentence"] == corpus.total_characters()
    # The segmented variant sends the same words, so its character count can only be
    # smaller, and can never exceed the whole-sentence count.
    assert plan["characters"]["segmented"] <= plan["characters"]["whole_sentence"]
    assert plan["requests"]["azure_raw"] == len(corpus.CASES)
    assert plan["requests"]["azure_segmented"] == sum(len(case.spans) for case in corpus.CASES)
    assert plan["azure_total_usd"] == pytest.approx(
        sum(item["estimated_usd"] for item in plan["azure"]), abs=1e-9
    )


def test_the_corpus_totals_match_a_hand_computed_price():
    plan = mb.plan_benchmark({})
    azure = plan["azure"][0]

    expected = corpus.total_characters() * 15.0 / 1_000_000

    assert azure["usd_per_million_characters"] == 15.0
    assert azure["estimated_usd"] == pytest.approx(expected, abs=1e-9)


def test_both_halves_of_the_plan_sit_inside_their_own_ceiling():
    plan = mb.plan_benchmark({})

    assert plan["azure_within_ceiling"] is True
    assert plan["google_within_ceiling"] is True
    assert plan["azure_total_usd"] < PILOT_CEILING_USD
    assert plan["google_total_usd"] < gem.EXPERIMENT_CEILING_USD


def test_the_google_plan_prices_text_and_audio_at_each_model_rate():
    plan = mb.plan_benchmark({})
    by_model = {item["variant_id"]: item for item in plan["google"]}

    flash = by_model["gemini-3.8-flash-tts"]
    lite = by_model["gemini-3.8-flash-lite-tts"]

    assert flash["usd_per_million_audio_output_tokens"] == 9.00
    assert lite["usd_per_million_audio_output_tokens"] == 6.00
    assert flash["estimated_total_usd"] > lite["estimated_total_usd"]
    # Both see the same transcript, so both see the same number of audio tokens.
    assert flash["estimated_audio_tokens"] == lite["estimated_audio_tokens"]


def test_the_variant_voices_come_from_the_recorded_tables():
    by_id = {variant.variant_id: variant for variant in mb.variants({})}

    assert by_id["azure-raw"].voices == (voice_map.default_voice("fa-IR"),)
    assert by_id["azure-segmented"].voices == (
        voice_map.default_voice("fa-IR"),
        voice_map.default_voice("en-US"),
    )
    assert by_id["gemini-3.8-flash-tts"].voices == (gem.DEFAULT_VOICE,)


def test_the_plan_records_where_every_price_came_from():
    plan = mb.plan_benchmark({})

    assert plan["pricing"]["azure"]["source"].startswith("https://azure.microsoft.com")
    assert plan["pricing"]["azure"]["verified_on"] == "2026-10-26"
    for model in gem.MODELS:
        entry = plan["pricing"]["google"][model]
        assert entry["source"].startswith("https://ai.google.dev")
        assert entry["verified_on"] == "2026-10-27"


# --------------------------------------------------------------------------- #
# Nothing runs without credentials, and nothing touches the network
# --------------------------------------------------------------------------- #


def test_a_run_with_no_credentials_generates_nothing_and_says_so(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0

    manifest = asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    assert _NoNetwork.constructed == 0
    assert manifest["totals"]["ok"] == 0
    assert manifest["totals"]["failed"] == 0
    assert manifest["totals"]["not_generated"] == 4 * len(corpus.CASES)
    assert manifest["credentials_present"] == {
        "AZURE_SPEECH_KEY": False,
        "AZURE_SPEECH_REGION": False,
        "DEEPTUTOR_AZURE_SPEECH_PILOT": False,
        "GEMINI_API_KEY": False,
        "DEEPTUTOR_GEMINI_TTS_PILOT": False,
    }


def test_a_blocked_run_reports_no_calls_and_no_files(monkeypatch, tmp_path):
    """A variant that never ran must not be credited with the calls it was planned for.

    Every row is built with its planned spans attached so the plan is readable for a
    variant that never started, which made a blocked segmented variant look like 21
    completed calls. Nothing was requested here, so nothing may be counted.
    """

    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0

    manifest = asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    assert _NoNetwork.constructed == 0
    assert manifest["totals"]["ok"] == 0
    assert manifest["requests_made"] == 0, (
        f"{manifest['requests_made']} calls reported for a run that made none"
    )
    assert manifest["files_written"] == 0, (
        f"{manifest['files_written']} files reported for a run that wrote none"
    )
    on_disk = [path for path in tmp_path.rglob("*") if path.suffix in (".mp3", ".ogg", ".wav")]
    assert on_disk == []


def test_a_blocked_run_writes_an_index_that_marks_everything_missing(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)

    manifest = asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))
    page = (tmp_path / "index.html").read_text(encoding="utf-8")

    assert (tmp_path / "manifest.json").is_file()
    # No audio was produced, so no player may be rendered.
    assert "<audio" not in page
    assert page.count("not generated") >= 20
    assert "notConfigured" in page
    for case_id in ("A", "B", "C", "D", "E"):
        assert f"Case {case_id}" in page
    assert manifest["totals"]["bytes"] == 0
    # The Persian sentence is rendered right-to-left even with no audio.
    assert "dir='rtl'" in page


def test_the_blocked_variants_are_listed_with_a_reason(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)

    manifest = asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    outstanding = {item["variant_id"]: item for item in manifest["still_open"]}

    assert set(outstanding) == {
        "azure-raw",
        "azure-segmented",
        "gemini-3.8-flash-tts",
        "gemini-3.8-flash-lite-tts",
    }
    assert outstanding["azure-raw"]["reason_key"] == "notConfigured"
    assert outstanding["gemini-3.8-flash-tts"]["cases_missing"] == "5"


def test_the_review_is_pending_and_the_scorecard_is_empty(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)

    manifest = asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))
    review = manifest["human_review"]

    assert review["status"] == "pending"
    assert review["scores"] == {}
    assert [item["key"] for item in review["rubric"]] == [
        "persian_pronunciation",
        "english_terms",
        "transitions",
        "intelligibility",
        "educational_suitability",
    ]
    assert [item["score"] for item in review["scale"]] == [1, 2, 3, 4, 5]
    # No number was invented on the owner's behalf.
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "— / 5" in page


def test_an_azure_run_is_gated_by_the_pilot_budget_alone(tmp_path):
    # A configured provider with no approved budget in the environment must still be
    # blocked: the credential is not the spending decision.
    double = AzureDouble()

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={mb.AZURE_BUDGET_ENV: ""},
            output_dir=tmp_path,
            azure_provider=double,
        )
    )

    statuses = {row["variant_id"]: row["status"] for row in manifest["rows"]}
    assert set(statuses.values()) == {"not_generated"}
    assert double.requests == []


def test_a_disabled_azure_provider_is_blocked_without_a_request(tmp_path):
    double = AzureDouble(configured=True, enabled=False)

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={mb.AZURE_BUDGET_ENV: "0.10"},
            output_dir=tmp_path,
            azure_provider=double,
        )
    )

    assert double.requests == []
    assert all(row["status"] == "not_generated" for row in manifest["rows"])


# --------------------------------------------------------------------------- #
# A permitted run, against provider doubles
# --------------------------------------------------------------------------- #


def test_an_azure_run_speaks_every_case_exactly_once(tmp_path):
    double = AzureDouble()

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={mb.AZURE_BUDGET_ENV: "0.10"},
            output_dir=tmp_path,
            azure_provider=double,
            gemini_providers={
                model: GeminiDouble(model, approved=False) for model in gem.MODELS
            },
        )
    )

    raw = [row for row in manifest["rows"] if row["variant_id"] == mb.AZURE_RAW]

    assert [row["status"] for row in raw] == ["ok"] * 5
    assert [row["case_id"] for row in raw] == ["A", "B", "C", "D", "E"]
    # Five whole-sentence requests, and one per span. Nothing was sent twice.
    assert len(double.requests) == len(corpus.CASES) + sum(
        len(case.spans) for case in corpus.CASES
    )
    for row in raw:
        assert row["kind"] == "original"
        assert pathlib.Path(tmp_path / row["file"]).is_file()
        assert row["validation"]["level"] == "ffprobe"
        assert row["validation"]["is_audio"] is True


def test_the_counters_report_calls_and_files_not_completed_clips(tmp_path):
    """A segmented case is one clip, many calls and many span files.

    Counting completed clips understated a real run's billable calls (26 reported as
    10) and contradicted the budget gate recorded in the same manifest. The counters
    are cross-checked against what the provider double actually received and against
    the audio files a reviewer can find on disk, so neither can drift again.
    """

    double = AzureDouble()
    manifest = asyncio.run(
        mb.run_benchmark(
            environ={mb.AZURE_BUDGET_ENV: "0.10"},
            output_dir=tmp_path,
            azure_provider=double,
            gemini_providers={
                model: GeminiDouble(model, approved=False) for model in gem.MODELS
            },
            local_rehearsal=True,
        )
    )

    clips = [row for row in manifest["rows"] if row["status"] == "ok"]
    whole_sentence = [row for row in clips if row["kind"] == "original"]
    span_count = sum(len(row["spans"]) for row in clips if row["kind"] == "segmented")

    # Every call the double saw is counted, and there are more calls than clips.
    assert manifest["requests_made"] == len(double.requests), (
        f"counter says {manifest['requests_made']}, the provider received "
        f"{len(double.requests)}"
    )
    assert manifest["requests_made"] == len(whole_sentence) + span_count, (
        f"counter says {manifest['requests_made']}, but "
        f"{len(whole_sentence)} whole-sentence + {span_count} span calls were made"
    )
    assert manifest["requests_made"] > len(clips), (
        f"{manifest['requests_made']} calls for {len(clips)} clips is not the "
        "several-calls-per-clip the segmented variant makes"
    )

    # The double answers in WAV, so the whole-sentence clips land as .wav here while
    # a real Azure run writes .mp3 — the counter must match whichever it wrote.
    on_disk = [
        path for path in tmp_path.rglob("*") if path.suffix in (".mp3", ".ogg", ".wav")
    ]
    assert manifest["files_written"] == len(on_disk), (
        f"counter says {manifest['files_written']} files, {len(on_disk)} are on disk"
    )


def test_the_segmented_variant_keeps_the_span_order_and_says_it_was_joined(tmp_path):
    from deeptutor.services.media import assembly

    tools = assembly.probe_tools()
    if not tools.available or tools.build is None:
        pytest.skip("no usable ffmpeg/ffprobe pair is installed here")

    double = AzureDouble()
    manifest = asyncio.run(
        mb.run_benchmark(
            environ={mb.AZURE_BUDGET_ENV: "0.10"},
            output_dir=tmp_path,
            azure_provider=double,
            gemini_providers={
                model: GeminiDouble(model, approved=False) for model in gem.MODELS
            },
            local_rehearsal=True,
        )
    )

    segmented = [row for row in manifest["rows"] if row["variant_id"] == mb.AZURE_SEGMENTED]

    assert [row["status"] for row in segmented] == ["ok"] * 5
    for row in segmented:
        case_id = row["case_id"]
        expected = [span.text.strip() for span in corpus.case(case_id).spans]
        assert [span["plain"] for span in row["spans"]] == expected
        assert [span["index"] for span in row["spans"]] == list(range(len(expected)))
        # The locale recorded for each span is the one its script implies.
        for span, planned in zip(row["spans"], corpus.case(case_id).spans):
            assert span["locale"] == planned.locale
        assert row["kind"] == "segmented"
        assert row["usage"]["join"]["segments"] == len(expected)
        assert row["usage"]["join"]["gap_seconds"] == mb.assembly.AUDIO_GAP_SECONDS
        assert "not a single synthesis" in row["usage"]["note"]
        joined = pathlib.Path(tmp_path / row["file"])
        assert joined.is_file()
        assert joined.suffix == ".ogg"


def test_a_gemini_run_goes_through_the_model_it_names(tmp_path):
    providers = {model: GeminiDouble(model) for model in gem.MODELS}

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={},
            output_dir=tmp_path,
            azure_provider=AzureDouble(configured=False, enabled=False),
            gemini_providers=providers,
        )
    )

    for model in gem.MODELS:
        rows = [row for row in manifest["rows"] if row["variant_id"] == model]
        assert [row["status"] for row in rows] == ["ok"] * 5
        assert all(row["model"] == model for row in rows)
        assert len(providers[model].requests) == len(corpus.CASES)
        # The transcript is sent verbatim and the instruction rides in the style.
        for request in providers[model].requests:
            assert request.text in [case.text for case in corpus.CASES]
            assert request.style == gem.PERSIAN_STYLE_INSTRUCTION
            assert request.locale == corpus.PERSIAN_LOCALE


def test_a_gemini_variant_without_a_budget_is_blocked(tmp_path):
    providers = {model: GeminiDouble(model, approved=False) for model in gem.MODELS}

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={},
            output_dir=tmp_path,
            azure_provider=AzureDouble(configured=False, enabled=False),
            gemini_providers=providers,
        )
    )

    for model in gem.MODELS:
        rows = [row for row in manifest["rows"] if row["variant_id"] == model]
        assert [row["status"] for row in rows] == ["not_generated"] * 5
        assert providers[model].requests == []


def test_a_failing_case_is_recorded_and_does_not_end_the_run(tmp_path):
    class FlakyDouble(AzureDouble):
        async def synthesize(self, request):
            # Case A exactly, so one case fails and the rest of the run continues.
            # (A substring match would also catch case D, which embeds the same term.)
            if request.text == corpus.case("A").text:
                raise NarrationError(
                    "rate_limited", public_message="throttled", retryable=True
                )
            return await super().synthesize(request)

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={mb.AZURE_BUDGET_ENV: "0.10"},
            output_dir=tmp_path,
            azure_provider=FlakyDouble(),
            gemini_providers={
                model: GeminiDouble(model, approved=False) for model in gem.MODELS
            },
        )
    )

    raw = {row["case_id"]: row for row in manifest["rows"] if row["variant_id"] == mb.AZURE_RAW}

    assert raw["A"]["status"] == "failed"
    assert raw["A"]["error_code"] == "rate_limited"
    # The remaining cases still ran.
    assert [raw[case_id]["status"] for case_id in ("B", "C", "D", "E")] == ["ok"] * 4
    assert mb._outstanding(
        [
            mb.BenchmarkRow(
                variant_id=mb.AZURE_RAW,
                provider="azure_speech",
                model="m",
                case_id="A",
                text="t",
                kind="original",
                status="failed",
                error_code="rate_limited",
            )
        ]
    )[0]["reason_key"] == "rate_limited"


def test_the_plan_is_refused_when_it_would_cross_a_ceiling(monkeypatch, tmp_path):
    # A mock: the real corpus costs a fraction of both ceilings, so the refusal path
    # is reached by handing the runner an over-budget plan rather than by spending.
    over = mb.plan_benchmark({})
    over["google_within_ceiling"] = False
    over["google_total_usd"] = 9.99
    monkeypatch.setattr(mb, "plan_benchmark", lambda environ=None: over)

    with pytest.raises(mb.BenchmarkBlocked) as caught:
        asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    assert caught.value.reason_key == "googleBudgetExceeded"
    assert not (tmp_path / "manifest.json").exists()


def test_the_azure_plan_is_refused_when_it_would_cross_the_pilot_ceiling(monkeypatch, tmp_path):
    over = mb.plan_benchmark({})
    over["azure_within_ceiling"] = False
    over["azure_total_usd"] = 5.0
    monkeypatch.setattr(mb, "plan_benchmark", lambda environ=None: over)

    with pytest.raises(mb.BenchmarkBlocked) as caught:
        asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    assert caught.value.reason_key == "azureBudgetExceeded"


# --------------------------------------------------------------------------- #
# Credentials, and the production boundary
# --------------------------------------------------------------------------- #


def test_no_credential_reaches_the_artifacts(tmp_path):
    environ = {
        "AZURE_SPEECH_KEY": FAKE_AZURE_KEY,
        "AZURE_SPEECH_REGION": "swedencentral",
        "DEEPTUTOR_AZURE_SPEECH_PILOT": "1",
        "GEMINI_API_KEY": FAKE_GEMINI_KEY,
        "DEEPTUTOR_GEMINI_TTS_PILOT": "1",
        gem.BUDGET_ENV: "0.25",
        mb.AZURE_BUDGET_ENV: "0.10",
    }

    manifest = asyncio.run(
        mb.run_benchmark(
            environ=environ,
            output_dir=tmp_path,
            azure_provider=AzureDouble(configured=False, enabled=False),
            gemini_providers={
                model: GeminiDouble(model, approved=False) for model in gem.MODELS
            },
        )
    )

    written = (tmp_path / "manifest.json").read_text(encoding="utf-8")
    page = (tmp_path / "index.html").read_text(encoding="utf-8")

    for secret in (FAKE_AZURE_KEY, FAKE_GEMINI_KEY):
        assert secret not in written
        assert secret not in page
        assert secret not in json.dumps(manifest, ensure_ascii=False)
    # Presence is recorded, and only presence.
    assert manifest["credentials_present"]["GEMINI_API_KEY"] is True
    assert manifest["credentials_present"]["AZURE_SPEECH_KEY"] is True


def test_the_default_voice_table_is_untouched():
    assert voice_map.DEFAULT_VOICES == {
        "fa-IR": "fa-IR-DilaraNeural",
        "de-AT": "de-AT-IngridNeural",
        "en": "en-US-JennyNeural",
        "en-US": "en-US-JennyNeural",
    }
    assert voice_map.default_voice("fa-IR") == "fa-IR-DilaraNeural"
    assert voice_map.default_voice("de-AT") == "de-AT-IngridNeural"


def test_gemini_is_reachable_only_through_the_routing_table():
    """The adapter is never wired into a router or a readiness module directly.

    This used to assert the package never mentioned Gemini at all, which was the
    right invariant while it was experiment-only. The owner has since chosen it for
    Persian, so the invariant is narrower and still worth pinning: the product
    reaches it by resolving a *locale* through ``routing``, never by importing the
    adapter and choosing a vendor for itself. A router that imported the adapter
    could bypass route validation, the per-job ceiling and the production gate.
    """

    for relative in (
        "deeptutor/api/routers/learning_video.py",
        "deeptutor/services/media/readiness.py",
    ):
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "gemini_tts" not in source.lower()
        assert "google_gemini" not in source.lower()

    # The one module that does name it is the one that validates it.
    routing_source = (ROOT / "deeptutor/services/narration/routing.py").read_text(
        encoding="utf-8"
    )
    assert "gemini_tts" in routing_source
    assert "validate_route" in routing_source


def test_readiness_can_only_name_a_provider_the_routing_table_offers():
    """Readiness names the routed provider instead of a hardcoded vendor.

    It used to hardcode Azure, which is how the report and the runner came to
    disagree: the stage was decided in one place and the narrator built in another.
    The provider now comes from the resolution, and the closed set of providers is
    the routing table — so a report cannot name a vendor the runner cannot build.
    """

    from deeptutor.services.narration import routing
    from deeptutor.services.security.egress import provider_id

    source = (ROOT / "deeptutor/services/media/readiness.py").read_text(encoding="utf-8")
    # No vendor is *assigned* as the answer. The module may still import a
    # provider's settings to report its region or budget, but it must never write
    # the provider or the stage kind as a literal — that literal is what made the
    # report and the runner disagree once already.
    assert '"provider": "azure_speech"' not in source
    assert '"kind": "azure_speech"' not in source
    assert '"provider": "google_gemini_tts"' not in source
    assert 'state.get("provider")' in source
    assert "route_readiness" in source

    specs = routing.provider_specs()
    assert set(specs) == {routing.PROVIDER_AZURE, routing.PROVIDER_GEMINI}
    for spec in specs.values():
        # Each provider is approved independently, so one approval cannot carry
        # the other into production.
        assert spec.egress_category == "tts"
        assert provider_id(spec.egress_category, spec.provider_id) == f"tts:{spec.provider_id}"
    # Whether an operator has approved an external provider is still an
    # environment decision: the gate exists and is still asked.
    assert (ROOT / "deeptutor/services/security/egress.py").is_file()


def test_the_manifest_declares_that_no_production_change_was_made():
    manifest = asyncio.run(mb.run_benchmark(environ={}, output_dir=mb.benchmark_directory()))
    declared = manifest["no_production_change"]

    assert declared["default_voices_unchanged"] is True
    assert declared["provider_allowlist_unchanged"] is True
    # Gemini *is* selectable for narration now (the owner's listening decision),
    # so the manifest must not claim it is absent from the production path. What
    # the benchmark still guarantees is that it changed no default voice and no
    # egress allowlist entry.
    assert declared["gemini_in_production_path"] is True
    assert manifest["private"] is True
    assert manifest["published"] is False


def test_the_corpus_filename_is_not_reachable_from_the_package_public_api():
    # The benchmark modules are operator tools; they must not be re-exported as if
    # they were part of the narration surface the product uses.
    narration = sys.modules.get("deeptutor.services.narration")
    if narration is None:
        import deeptutor.services.narration as narration  # type: ignore[no-redef]

    names = set(getattr(narration, "__all__", ()))
    assert "GoogleGeminiTtsProvider" not in names
    assert "run_benchmark" not in names
    assert "AzureSpeechProvider" in names


def test_the_gap_and_version_are_recorded_in_the_manifest(tmp_path):
    manifest = asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    assert manifest["phase"] == "4.12.12"
    assert manifest["segmentation_version"] == codemix.SEGMENTATION_VERSION
    assert manifest["segment_gap_seconds"] == mb.assembly.AUDIO_GAP_SECONDS
    assert manifest["budgets"]["separate"] is True


# --------------------------------------------------------------------------- #
# Provider isolation: one half at a time, without losing the other
# --------------------------------------------------------------------------- #


def _prior_row(
    variant_id: str,
    case_id: str,
    *,
    file: str,
    cost: float = 0.001116,
    provider: str = "azure_speech",
    model: str = "azure-neural-standard",
    kind: str = "original",
) -> dict:
    """One row shaped exactly like an earlier run wrote it."""

    return mb.BenchmarkRow(
        variant_id=variant_id,
        provider=provider,
        model=model,
        case_id=case_id,
        text=corpus.case(case_id).text,
        kind=kind,
        status="ok",
        voices=[voice_map.default_voice("fa-IR")],
        file=file,
        format="audio-24khz-48kbitrate-mono-mp3",
        bytes=32,
        duration_seconds=0.6,
        cost_usd=cost,
        latency_ms=600,
        validation={"level": "bytes", "is_audio": True},
    ).as_dict()


def _write_prior_artifact(
    directory: pathlib.Path, variant_id: str, *, suffix: str = ".mp3", cost: float = 0.001116
) -> dict[str, bytes]:
    """Write an earlier run's manifest and its audio files, and return the bytes.

    A real manifest and real files, because the whole point of the merge is that it
    reads what is on disk: a manifest-only fixture would let a bug that overwrites
    existing audio pass.
    """

    written: dict[str, bytes] = {}
    rows: list[dict] = []
    for case_id in "ABCDE":
        relative = f"audio/{variant_id}/case-{case_id.lower()}{suffix}"
        target = directory / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = f"prior-{variant_id}-{case_id}".encode()
        target.write_bytes(payload)
        written[relative] = payload
        rows.append(_prior_row(variant_id, case_id, file=relative, cost=cost))
    (directory / "manifest.json").write_text(
        json.dumps({"rows": rows, "kind": "mixed-language-tts-benchmark"}), encoding="utf-8"
    )
    return written


def test_a_gemini_only_run_cannot_construct_the_azure_provider(monkeypatch, tmp_path):
    """The strongest form of "cannot call Azure": its class is never instantiated.

    A tripwire replaces the Azure provider class with one that raises when built,
    and the environment is given every Azure setting a real run needs — key, region,
    pilot switch and budget. If any Azure path were still reachable this run would
    fail loudly, instead of quietly re-spending the 26 calls that produced the
    Azure half this comparison already has.
    """

    class _AzureTripwire:
        def __init__(self, *args, **kwargs):  # noqa: D107 - a deliberate tripwire
            raise AssertionError("the Azure provider was constructed in a Gemini-only run")

    monkeypatch.setattr(mb, "AzureSpeechProvider", _AzureTripwire)
    environ = {
        "AZURE_SPEECH_KEY": FAKE_AZURE_KEY,
        "AZURE_SPEECH_REGION": "swedencentral",
        "DEEPTUTOR_AZURE_SPEECH_PILOT": "1",
        mb.AZURE_BUDGET_ENV: "0.10",
        "GEMINI_API_KEY": FAKE_GEMINI_KEY,
        "DEEPTUTOR_GEMINI_TTS_PILOT": "1",
        gem.BUDGET_ENV: "0.25",
    }
    providers = {model: GeminiDouble(model) for model in gem.MODELS}

    manifest = asyncio.run(
        mb.run_benchmark(
            environ=environ,
            output_dir=tmp_path,
            only=mb.SELECTION_GEMINI,
            gemini_providers=providers,
        )
    )

    azure_rows = [row for row in manifest["rows"] if row["variant_id"] in mb.AZURE_VARIANT_IDS]
    assert [row["status"] for row in azure_rows] == ["not_generated"] * 10
    assert {row["error_code"] for row in azure_rows} == {"notSelected"}
    # And nothing was written for the half that was not run.
    assert not (tmp_path / "audio" / mb.AZURE_RAW).exists()
    assert not (tmp_path / "spans").exists()
    assert manifest["this_run"]["requests_made"] == 10


def test_a_gemini_only_run_preserves_the_azure_clips_and_their_records(tmp_path):
    written = _write_prior_artifact(tmp_path, mb.AZURE_RAW)
    providers = {model: GeminiDouble(model) for model in gem.MODELS}

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={}, output_dir=tmp_path, only=mb.SELECTION_GEMINI,
            gemini_providers=providers,
        )
    )

    preserved = [row for row in manifest["rows"] if row["variant_id"] == mb.AZURE_RAW]
    assert [row["status"] for row in preserved] == ["ok"] * 5
    assert all(row["carried_forward"] is True for row in preserved)
    assert [row["cost_usd"] for row in preserved] == [0.001116] * 5
    # The bytes themselves are untouched, not merely re-described.
    for relative, expected in written.items():
        assert (tmp_path / relative).read_bytes() == expected
    assert manifest["this_run"]["carried_forward_clips"] == 5
    assert manifest["this_run"]["carried_forward_variants"] == [mb.AZURE_RAW]


def test_a_gemini_only_run_reuses_an_existing_gemini_clip_without_paying_again(tmp_path):
    written = _write_prior_artifact(
        tmp_path, gem.MODELS[0], suffix=".wav", cost=0.008503
    )
    providers = {model: GeminiDouble(model) for model in gem.MODELS}

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={}, output_dir=tmp_path, only=mb.SELECTION_GEMINI,
            gemini_providers=providers,
        )
    )

    reused = [
        row
        for row in manifest["rows"]
        if row["variant_id"] == gem.MODELS[0] and row["carried_forward"]
    ]
    assert len(reused) == 5
    # The one model with a complete set was not called again; the other still ran.
    assert providers[gem.MODELS[0]].requests == []
    assert len(providers[gem.MODELS[1]].requests) == len(corpus.CASES)
    assert manifest["this_run"]["requests_made"] == len(corpus.CASES)
    for relative, expected in written.items():
        assert (tmp_path / relative).read_bytes() == expected


def test_a_recorded_clip_missing_from_disk_is_requested_again(tmp_path):
    """A manifest entry is not evidence: if the audio is gone it is re-synthesised.

    Otherwise the page would offer a player for a file a listener cannot open, and
    the artifact would claim a sample it does not have.
    """

    rows = [_prior_row(gem.MODELS[0], case_id, file=f"audio/{gem.MODELS[0]}/gone-{case_id}.wav")
            for case_id in "ABCDE"]
    (tmp_path / "manifest.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    providers = {model: GeminiDouble(model) for model in gem.MODELS}

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={}, output_dir=tmp_path, only=mb.SELECTION_GEMINI,
            gemini_providers=providers,
        )
    )

    assert len(providers[gem.MODELS[0]].requests) == len(corpus.CASES)
    assert manifest["this_run"]["carried_forward_clips"] == 0
    assert manifest["this_run"]["requests_made"] == 10


def test_a_failed_case_is_recorded_without_disturbing_preserved_clips(tmp_path):
    _write_prior_artifact(tmp_path, mb.AZURE_RAW)

    class FlakyDouble(GeminiDouble):
        async def synthesize(self, request):
            if request.text == corpus.case("C").text:
                raise NarrationError("rate_limited", public_message="throttled", retryable=True)
            return await super().synthesize(request)

    providers = {model: FlakyDouble(model) for model in gem.MODELS}
    manifest = asyncio.run(
        mb.run_benchmark(
            environ={}, output_dir=tmp_path, only=mb.SELECTION_GEMINI,
            gemini_providers=providers,
        )
    )

    flash = {row["case_id"]: row for row in manifest["rows"] if row["variant_id"] == gem.MODELS[0]}
    assert flash["C"]["status"] == "failed"
    assert flash["C"]["error_code"] == "rate_limited"
    assert [flash[case_id]["status"] for case_id in ("A", "B", "D", "E")] == ["ok"] * 4
    # The partial failure is visible in this run's counters, not hidden by the merge.
    assert manifest["this_run"]["failed"] == 2
    assert manifest["this_run"]["clips_generated"] == 8
    azure_rows = [row for row in manifest["rows"] if row["variant_id"] == mb.AZURE_RAW]
    assert all(row["carried_forward"] and row["status"] == "ok" for row in azure_rows)
    # And the run is not presented as complete.
    outstanding = {item["variant_id"]: item for item in manifest["still_open"]}
    assert outstanding[gem.MODELS[0]]["reason_key"] == "rate_limited"


def test_a_full_run_refuses_to_overwrite_an_existing_artifact(tmp_path):
    """Audio already generated and already billed is never silently replaced."""

    written = _write_prior_artifact(tmp_path, mb.AZURE_RAW)
    before = (tmp_path / "manifest.json").read_text(encoding="utf-8")

    with pytest.raises(mb.BenchmarkBlocked) as caught:
        asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    assert caught.value.reason_key == "artifactsAlreadyPresent"
    assert (tmp_path / "manifest.json").read_text(encoding="utf-8") == before
    for relative, expected in written.items():
        assert (tmp_path / relative).read_bytes() == expected


def test_the_this_run_block_separates_this_run_from_the_whole_manifest(tmp_path):
    _write_prior_artifact(tmp_path, mb.AZURE_RAW, cost=0.001116)
    providers = {model: GeminiDouble(model) for model in gem.MODELS}

    manifest = asyncio.run(
        mb.run_benchmark(
            environ={}, output_dir=tmp_path, only=mb.SELECTION_GEMINI,
            gemini_providers=providers,
        )
    )

    # The artifact now holds 15 calls; this invocation made 10 of them.
    assert manifest["requests_made"] == 15
    assert manifest["this_run"]["requests_made"] == 10
    assert manifest["this_run"]["selection"] == mb.SELECTION_GEMINI
    assert manifest["this_run"]["planned_requests"] == 10
    assert manifest["selection"] == mb.SELECTION_GEMINI
    # A resumed run must not claim the preserved clips as its own spend.
    assert manifest["spent_usd"]["azure_speech"] == 0.0
    assert manifest["this_run"]["carried_forward_clips"] == 5


def test_a_merged_run_that_made_no_calls_reports_zero_for_this_run(tmp_path):
    """This run's count, not the artifact's, is what says whether anything was sent.

    A merged artifact always holds the preserved half's calls, so keying "did we send
    anything?" on the artifact total reported success for an invocation that sent
    nothing — which is how the Gemini-only command would have exited 0 with no key.
    """

    _write_prior_artifact(tmp_path, mb.AZURE_RAW)

    manifest = asyncio.run(
        mb.run_benchmark(environ={}, output_dir=tmp_path, only=mb.SELECTION_GEMINI)
    )

    # The artifact holds the preserved calls; this invocation made none of them.
    assert manifest["requests_made"] == 5
    assert manifest["this_run"]["requests_made"] == 0
    assert manifest["this_run"]["clips_generated"] == 0
    assert manifest["this_run"]["planned_requests"] == 10
    assert sum(1 for row in manifest["rows"] if row["carried_forward"]) == 5
    assert manifest["spent_usd"]["google_gemini_tts"] == 0.0


def test_an_unknown_selection_is_refused_before_anything_is_priced(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0

    with pytest.raises(mb.BenchmarkBlocked) as caught:
        asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path, only="google"))

    assert caught.value.reason_key == "invalidSelection"
    assert _NoNetwork.constructed == 0
    assert not (tmp_path / "manifest.json").exists()


def test_an_unpriced_plan_is_refused_before_the_http_client(monkeypatch, tmp_path):
    """A model with no recorded price must cost a refusal, not an unbilled request."""

    import httpx

    from deeptutor.services.narration.pricing import PriceUnknown

    def _unpriceable(environ=None):
        raise PriceUnknown("google_gemini_tts", "gemini-9.9-flash-tts")

    monkeypatch.setattr(mb, "plan_benchmark", _unpriceable)
    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0

    with pytest.raises(mb.BenchmarkBlocked) as caught:
        asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    assert caught.value.reason_key == "priceUnavailable"
    assert _NoNetwork.constructed == 0
    assert not (tmp_path / "manifest.json").exists()


def test_a_gemini_only_run_with_the_pilot_off_makes_no_request(monkeypatch, tmp_path):
    """The owner's reported condition exactly: key present, switch off.

    This is the state that blocked both Gemini models before any request last time,
    so it is asserted rather than assumed. No override provider is passed, so the
    real adapter's own refusal is what is under test.
    """

    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0
    environ = {"GEMINI_API_KEY": FAKE_GEMINI_KEY, gem.BUDGET_ENV: "0.25"}

    manifest = asyncio.run(
        mb.run_benchmark(
            environ=environ, output_dir=tmp_path, only=mb.SELECTION_GEMINI
        )
    )

    gemini_rows = [row for row in manifest["rows"] if row["variant_id"] in gem.MODELS]
    assert [row["status"] for row in gemini_rows] == ["not_generated"] * 10
    assert {row["error_code"] for row in gemini_rows} == {"pilotDisabled"}
    assert manifest["this_run"]["requests_made"] == 0
    assert _NoNetwork.constructed == 0
    # The credential's presence is recorded, and nothing else about it.
    assert manifest["credentials_present"]["GEMINI_API_KEY"] is True
    assert FAKE_GEMINI_KEY not in (tmp_path / "manifest.json").read_text(encoding="utf-8")


def test_the_default_selection_is_still_every_variant(tmp_path):
    """Backward compatible: an unflagged run is still the full four-variant set."""

    manifest = asyncio.run(mb.run_benchmark(environ={}, output_dir=tmp_path))

    assert mb.SELECTIONS == ("all", "azure", "gemini")
    assert manifest["selection"] == mb.SELECTION_ALL
    assert manifest["this_run"]["selection"] == mb.SELECTION_ALL
    assert manifest["planned_requests"] == 36
    assert manifest["totals"]["not_generated"] == 4 * len(corpus.CASES)


# --------------------------------------------------------------------------- #
# The voice catalogue: a documented GET, never a synthesis
# --------------------------------------------------------------------------- #


def test_the_voice_catalogue_is_not_queried_without_a_key(monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.constructed = 0

    findings = asyncio.run(gem.list_voices(environ={}))

    assert _NoNetwork.constructed == 0
    assert findings["attempted"] is False
    assert findings["reason_key"] == "notConfigured"
    # It is never a paid call, whatever else it is.
    assert findings["synthesis"] is False
    assert findings["cost_usd"] == 0.0
    assert findings["persian_matches"] == []


def test_the_voice_catalogue_reports_matches_and_never_synthesises():
    import httpx

    class _Catalogue(httpx.AsyncBaseTransport):
        """A transport double: it records the request and answers a fixed payload."""

        def __init__(self, payload):
            self.payload = payload
            self.requests = []

        async def handle_async_request(self, request):
            self.requests.append(request)
            return httpx.Response(200, json=self.payload, request=request)

    payload = {
        "voices": [
            {
                "voice_id": "fa-IR-VahidNeural",
                "language_code": "fa-IR",
                "accent": "Iranian Persian",
                "description": "Catalogue entry",
                "type": "prebuilt",
            },
            {"voice_id": "Kore", "language_code": "en-US", "accent": "American"},
        ]
    }
    transport = _Catalogue(payload)

    findings = asyncio.run(
        gem.list_voices(
            environ={"GEMINI_API_KEY": FAKE_GEMINI_KEY}, transport=transport
        )
    )

    assert findings["available"] is True
    assert findings["count"] == 2
    assert findings["persian_matches"] == ["fa-IR-VahidNeural"]
    assert findings["synthesis"] is False
    assert findings["cost_usd"] == 0.0
    # It is a GET, it asks for the language, and it authenticates.
    request = transport.requests[0]
    assert request.method == "GET"
    assert "fa-IR" in str(request.url)
    assert request.headers.get("x-goog-api-key") == FAKE_GEMINI_KEY
    # The key is sent and never recorded.
    assert FAKE_GEMINI_KEY not in json.dumps(findings)
    assert findings["prebuilt_list_note"]


def test_a_catalogue_without_a_persian_voice_says_so_rather_than_substituting():
    import httpx

    class _Catalogue(httpx.AsyncBaseTransport):
        def __init__(self, payload):
            self.payload = payload

        async def handle_async_request(self, request):
            return httpx.Response(200, json=self.payload, request=request)

    payload = {"voices": [{"voice_id": "Kore", "language_code": "en-US"}]}

    findings = asyncio.run(
        gem.list_voices(
            environ={"GEMINI_API_KEY": FAKE_GEMINI_KEY}, transport=_Catalogue(payload)
        )
    )

    assert findings["available"] is True
    assert findings["count"] == 1
    assert findings["persian_matches"] == []
    assert findings["reason_key"] == "noMatchingVoice"
    assert "none of which reports" in findings["detail"]


def test_the_catalogue_query_builder_omits_empty_filters():
    settings = gem.GeminiTtsSettings(api_key="x")

    assert gem.voices_url(settings) == (
        "https://generativelanguage.googleapis.com/v1beta/voices"
    )
    assert gem.voices_url(settings, language_code="fa-IR") == (
        "https://generativelanguage.googleapis.com/v1beta/voices?language_code=fa-IR"
    )
