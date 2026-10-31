"""The Phase 4.12.12 mixed-language benchmark: four variants, two gates, one index.

This is an operator tool, like :mod:`deeptutor.services.narration.pilot`. Nothing
in the product calls it. It speaks five fixed synthetic sentences four ways and
writes a private listening index beside them:

* ``azure-raw`` — the existing Azure Persian voice reading each sentence whole,
  with the text unchanged. The current production voice, untouched.
* ``azure-segmented`` — the same sentence split at its language boundaries, each
  span spoken by a voice recorded for its own language, joined with a short pause.
* ``gemini-3.8-flash-tts`` and ``gemini-3.8-flash-lite-tts`` — Google's two current
  Gemini TTS models reading each sentence whole.

Three rules it will not bend.

* **Two separate budgets.** Azure requests run under the existing pilot's USD 0.10
  ceiling, its existing adapter and its existing narration service; Google requests
  run under this phase's USD 0.25 ceiling and its own adapter. Neither can borrow
  the other's headroom, and neither is an OpenRouter credit balance.
* **A missing credential is a result, not an error to work around.** When a
  variant cannot run, its rows are recorded as ``not_generated`` with the reason
  and the page says so. Nothing is substituted, approximated or filled with a tone,
  and no request is made from an unconfigured process.
* **Automated checks never score the voice.** The manifest can prove a file is
  decodable audio of a plausible length. Every judgement about accent, English
  pronunciation and naturalness is left blank for the owner, and the manifest marks
  the review ``pending`` until they fill it in.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import json
import logging
import os
from pathlib import Path
import tempfile
import time
from typing import Any, Callable, Sequence

from deeptutor.services.media import assembly
from deeptutor.services.media.assets import audio_duration_seconds, sniff_audio
from deeptutor.services.narration import codemix
from deeptutor.services.narration import gemini_tts as gem
from deeptutor.services.narration import mixed_corpus as corpus
from deeptutor.services.narration import voices as voice_map
from deeptutor.services.narration.azure_speech import (
    AzureSpeechProvider,
    AzureSpeechSettings,
    verify_code_switch_voices,
)
from deeptutor.services.narration.contract import (
    NarrationError,
    NarrationProvider,
    NarrationRequest,
    NarrationResult,
)
from deeptutor.services.narration.pilot import PILOT_CEILING_USD
from deeptutor.services.narration.pricing import PriceUnknown, gemini_price, price_for
from deeptutor.services.narration.service import service_for

logger = logging.getLogger(__name__)

AZURE_RAW = "azure-raw"
AZURE_SEGMENTED = "azure-segmented"
GEMINI_MODELS: tuple[str, ...] = gem.MODELS

#: Which provider half one invocation may call. ``all`` is the original behaviour
#: and stays the default. ``azure`` and ``gemini`` exist so a comparison can be
#: *finished* without re-paying for the half already done: a Gemini-only run makes
#: no Azure request at all, so it cannot duplicate the 26 calls a full run costs
#: or overwrite the Azure clips those calls produced.
SELECTION_ALL = "all"
SELECTION_AZURE = "azure"
SELECTION_GEMINI = "gemini"
SELECTIONS: tuple[str, ...] = (SELECTION_ALL, SELECTION_AZURE, SELECTION_GEMINI)

#: The variants that belong to the Azure half, so a selection can be mapped onto
#: variants by identity rather than by matching a provider string.
AZURE_VARIANT_IDS: tuple[str, ...] = (AZURE_RAW, AZURE_SEGMENTED)

#: The audio format the Azure pilot already requests; unchanged here so a raw and a
#: segmented clip are the same kind of file at the same rate.
BENCH_FORMAT = "audio-24khz-48kbitrate-mono-mp3"

AZURE_BUDGET_ENV = "DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD"

#: The listening rubric. Deliberately unanswered here: the four axes are the
#: owner's to score, and a filled-in number nobody heard would be evidence of
#: nothing. The scale is written down so the scores mean the same thing twice.
RUBRIC: tuple[dict[str, str], ...] = (
    {
        "key": "persian_pronunciation",
        "label": "Natural Iranian Persian pronunciation",
        "guidance": "Iranian Persian rather than Afghan/Dari; natural stress and rhythm.",
    },
    {
        "key": "english_terms",
        "label": "English technical-term pronunciation",
        "guidance": "Binary Search, Flutter, API, JSON, Big O and O of n as standard English.",
    },
    {
        "key": "transitions",
        "label": "Naturalness of mixed-language transitions",
        "guidance": "Audible pauses and voice changes at the switch; no clipped syllables.",
    },
    {
        "key": "intelligibility",
        "label": "Intelligibility",
        "guidance": (
            "Could a learner follow it without replaying? Rates clarity on its own, "
            "separately from whether it sounds right."
        ),
    },
    {
        "key": "educational_suitability",
        "label": "Educational narration suitability",
        "guidance": (
            "Consistent, steady and calm enough to teach with across a whole lesson; "
            "not just correct on one sentence."
        ),
    },
)

#: What each point on the scale means, so two sessions can be compared.
SCALE: tuple[dict[str, Any], ...] = (
    {"score": 1, "meaning": "Wrong or unusable; would confuse a learner."},
    {"score": 2, "meaning": "Understandable but clearly wrong in places."},
    {"score": 3, "meaning": "Acceptable; a learner would follow it."},
    {"score": 4, "meaning": "Good; the weakness is noticeable but minor."},
    {"score": 5, "meaning": "Correct and natural; nothing to fix."},
)

#: Extension per recorded output format. Recorded rather than derived from the file
#: the join already wrote, because a listener opening a `.mp3` that is really an Ogg
#: stream is a small lie the manifest should not tell.
_EXTENSIONS: dict[str, str] = {
    "audio/wav": ".wav",
    "wav": ".wav",
    "audio/ogg": ".ogg",
    "ogg": ".ogg",
    "audio/l16": ".pcm",
    "audio-24khz-48kbitrate-mono-mp3": ".mp3",
}


class BenchmarkBlocked(RuntimeError):
    """The whole benchmark cannot run, and says exactly what is missing."""

    def __init__(self, reason_key: str, detail: str = "") -> None:
        self.reason_key = reason_key
        self.detail = detail
        super().__init__(detail or reason_key)


@dataclass(frozen=True, slots=True)
class Variant:
    """One way of speaking the corpus."""

    variant_id: str
    provider: str
    model: str
    #: ``"original"`` for a whole-sentence synthesis, ``"segmented"`` for one that
    #: was split and joined. Recorded per clip so a listener is never told a joined
    #: file is a single provider utterance.
    kind: str
    label: str
    voices: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "variant_id": self.variant_id,
            "provider": self.provider,
            "model": self.model,
            "kind": self.kind,
            "label": self.label,
            "voices": list(self.voices),
        }


def variants(environ: dict[str, str] | None = None) -> tuple[Variant, ...]:
    """The four variants, with every voice resolved from the recorded tables.

    No voice identifier is written down here. The Persian and English voices come
    from :mod:`deeptutor.services.narration.voices` and the Gemini voice from its
    own recorded default, so this benchmark cannot become a second place where a
    default voice is decided.
    """

    persian = voice_map.default_voice("fa-IR")
    english = voice_map.default_voice("en-US")
    gemini_voice = gem.GeminiTtsSettings.from_env(environ).voice
    return (
        Variant(
            variant_id=AZURE_RAW,
            provider="azure_speech",
            model="azure-neural-standard",
            kind="original",
            label="Azure, unchanged text",
            voices=(persian,),
        ),
        Variant(
            variant_id=AZURE_SEGMENTED,
            provider="azure_speech",
            model="azure-neural-standard",
            kind="segmented",
            label="Azure, segmented by language",
            voices=(persian, english),
        ),
        Variant(
            variant_id=GEMINI_MODELS[0],
            provider=gem.PROVIDER_ID,
            model=GEMINI_MODELS[0],
            kind="original",
            label="Google Gemini 3.8 Flash TTS",
            voices=(gemini_voice,),
        ),
        Variant(
            variant_id=GEMINI_MODELS[1],
            provider=gem.PROVIDER_ID,
            model=GEMINI_MODELS[1],
            kind="original",
            label="Google Gemini 3.8 Flash-Lite TTS",
            voices=(gemini_voice,),
        ),
    )


@dataclass(slots=True)
class BenchmarkRow:
    """One case spoken by one variant."""

    variant_id: str
    provider: str
    model: str
    case_id: str
    text: str
    kind: str
    status: str = "pending"
    voices: list[str] = field(default_factory=list)
    spans: list[dict[str, Any]] = field(default_factory=list)
    file: str = ""
    format: str = BENCH_FORMAT
    bytes: int = 0
    duration_seconds: float | None = None
    cost_usd: float | None = None
    latency_ms: int = 0
    error_code: str = ""
    blocked_reason: str = ""
    validation: dict[str, Any] = field(default_factory=dict)
    usage: dict[str, Any] = field(default_factory=dict)
    #: True when this row was read back from an earlier run's manifest instead of
    #: being produced now. The distinction is what keeps the request counters
    #: honest: a preserved clip was billed by *that* run, not this one.
    carried_forward: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "variant_id": self.variant_id,
            "provider": self.provider,
            "model": self.model,
            "case_id": self.case_id,
            "text": self.text,
            "kind": self.kind,
            "status": self.status,
            "voices": list(self.voices),
            "spans": list(self.spans),
            "file": self.file,
            "format": self.format,
            "bytes": self.bytes,
            "duration_seconds": (
                None if self.duration_seconds is None else round(self.duration_seconds, 3)
            ),
            "cost_usd": None if self.cost_usd is None else round(self.cost_usd, 6),
            "latency_ms": self.latency_ms,
            "error_code": self.error_code,
            "blocked_reason": self.blocked_reason,
            "validation": dict(self.validation),
            "usage": dict(self.usage),
            "carried_forward": self.carried_forward,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BenchmarkRow":
        """Rebuild a row written by an earlier run.

        Tolerant on purpose: the manifest being read may have been written by an
        older revision, and an unknown or missing optional field must not discard a
        clip that is already on disk and already paid for.
        """

        known = set(cls.__slots__)
        return cls(**{key: value for key, value in raw.items() if key in known})


def benchmark_directory(prefix: str = "deeptutor-mixed-tts-") -> Path:
    """A fresh private working directory outside the repository."""

    return Path(tempfile.mkdtemp(prefix=prefix))


# --------------------------------------------------------------------------- #
# Cost planning
# --------------------------------------------------------------------------- #


def azure_estimate(*, characters: int, requests: int) -> dict[str, Any]:
    """The Azure half of the plan, under the existing pilot price and ceiling."""

    price = price_for("azure_speech")
    return {
        "provider": "azure_speech",
        "characters": int(characters),
        "requests": int(requests),
        "usd_per_million_characters": price.usd_per_million_characters,
        "estimated_usd": price.estimate_usd(int(characters)),
        "ceiling_usd": PILOT_CEILING_USD,
        "source": price.source_url,
        "verified_on": price.verified_on,
    }


def gemini_estimate(*, model: str, characters: int, requests: int) -> dict[str, Any]:
    """The Google half of the plan for one model, under its own ceiling.

    Priced per request and multiplied by the number of requests, because the Gemini
    models bill text input *and* audio output per token — there is no per-character
    figure to reuse, and inventing one would put a wrong number behind the gate.
    """

    per_request = gem.estimate_request_cost(
        model, characters=characters, style=gem.PERSIAN_STYLE_INSTRUCTION
    )
    count = max(1, int(requests))
    return {
        **per_request,
        "characters": int(characters),
        "requests": int(requests),
        "ceiling_usd": gem.EXPERIMENT_CEILING_USD,
        "estimated_total_usd": round(float(per_request["estimated_usd"]) * count, 8),
    }


def plan_benchmark(environ: dict[str, str] | None = None) -> dict[str, Any]:
    """Recalculate the whole plan from the corpus as it stands now.

    Recomputed per invocation rather than quoted from an earlier report: the corpus
    decides the character count, the character count decides the bill, and a plan
    carried over from a previous revision would authorise the wrong total.
    """

    source = os.environ if environ is None else environ
    corpus.check_integrity()

    whole_sentence = corpus.total_characters()
    segmented_characters = sum(span.characters for case in corpus.CASES for span in case.spans)
    segmented_requests = sum(len(case.spans) for case in corpus.CASES)
    cases = len(corpus.CASES)

    azure = [
        {**azure_estimate(characters=whole_sentence, requests=cases), "variant_id": AZURE_RAW},
        {
            **azure_estimate(characters=segmented_characters, requests=segmented_requests),
            "variant_id": AZURE_SEGMENTED,
        },
    ]
    google = [
        {
            **gemini_estimate(model=model, characters=whole_sentence, requests=cases),
            "variant_id": model,
        }
        for model in GEMINI_MODELS
    ]
    azure_total = round(sum(float(item["estimated_usd"]) for item in azure), 8)
    google_total = round(sum(float(item["estimated_total_usd"]) for item in google), 8)
    return {
        "cases": cases,
        "cases_detail": [
            {"case_id": case.case_id, "characters": case.characters, "spans": len(case.spans)}
            for case in corpus.CASES
        ],
        "characters": {"whole_sentence": whole_sentence, "segmented": segmented_characters},
        "requests": {
            "azure_raw": cases,
            "azure_segmented": segmented_requests,
            "gemini_per_model": cases,
        },
        "azure": azure,
        "azure_total_usd": azure_total,
        "azure_ceiling_usd": PILOT_CEILING_USD,
        "azure_within_ceiling": azure_total <= PILOT_CEILING_USD,
        "google": google,
        "google_total_usd": google_total,
        "google_ceiling_usd": gem.EXPERIMENT_CEILING_USD,
        "google_within_ceiling": google_total <= gem.EXPERIMENT_CEILING_USD,
        "budgets_are_separate": True,
        "pricing": {
            "azure": price_for("azure_speech").as_dict(),
            "google": {model: gemini_price(model).as_dict() for model in GEMINI_MODELS},
        },
    }


# --------------------------------------------------------------------------- #
# Execution
# --------------------------------------------------------------------------- #


def _extension(output_format: str) -> str:
    text = str(output_format or "").strip().lower()
    if text in _EXTENSIONS:
        return _EXTENSIONS[text]
    if text.endswith("audio-24khz-48kbitrate-mono-mp3"):
        return ".mp3"
    return ".bin"


def _validate_written(path: Path, *, expected_seconds: float | None) -> dict[str, Any]:
    """Validate one written clip for real, and say how far the check went.

    Two levels are possible and both are recorded: ``ffprobe`` when the tool is
    present, and ``bytes`` — container sniff plus an in-process duration — when it
    is not. The weaker level is never described as stream validation.
    """

    data = path.read_bytes()
    sniffed = sniff_audio(data)
    measured, container = audio_duration_seconds(data)
    facts: dict[str, Any] = {
        "level": "bytes",
        "container_sniffed": sniffed or "",
        "measured_seconds": measured,
        "container_internal": container or "",
        "size_bytes": len(data),
        "is_audio": sniffed is not None,
        "problems": [],
    }
    if sniffed is None:
        facts["problems"].append("The bytes are not a recognised audio container.")
    try:
        probed = assembly.validate_audio_artifact(path, expected_seconds=expected_seconds)
        facts.update(
            {
                "level": "ffprobe",
                "decodable": True,
                "audio_streams": probed["audio_streams"],
                "streams": probed["streams"],
                "probed_seconds": probed["duration_seconds"],
            }
        )
    except assembly.MediaError as exc:
        # ffprobe is the stronger check; its absence is reported, never hidden.
        facts["decodable"] = None
        facts["ffprobe_unavailable"] = type(exc).__name__
    return facts


def _record(
    *,
    variant: Variant,
    case: corpus.Case,
    row: BenchmarkRow,
    directory: Path,
    result: NarrationResult,
    existing: Path | None = None,
) -> None:
    """Record one produced clip, writing the bytes unless a file already exists."""

    if existing is not None:
        target = Path(existing)
    else:
        target = (
            directory
            / "audio"
            / variant.variant_id
            / f"case-{case.case_id.lower()}{_extension(result.output_format)}"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(result.audio)
    row.status = "ok"
    row.file = str(target.relative_to(directory)).replace("\\", "/")
    row.bytes = target.stat().st_size
    row.duration_seconds = result.duration_seconds
    row.cost_usd = result.cost_usd
    row.latency_ms = result.latency_ms
    row.format = result.output_format or BENCH_FORMAT
    row.validation = _validate_written(target, expected_seconds=result.duration_seconds)


def _row_for(variant: Variant, case: corpus.Case) -> BenchmarkRow:
    return BenchmarkRow(
        variant_id=variant.variant_id,
        provider=variant.provider,
        model=variant.model,
        case_id=case.case_id,
        text=case.text,
        kind=variant.kind,
        voices=list(variant.voices),
        spans=[span.as_dict() for span in case.spans],
    )


def _block_variant(
    *, variant: Variant, rows: list[BenchmarkRow], reason_key: str, detail: str
) -> None:
    """Mark every case of a variant as not generated, with the reason.

    A blocked variant produces no file and no player. The alternative — writing a
    tone or a silence so the page looks complete — would be a lie of exactly the
    kind this benchmark exists to avoid.
    """

    for case in corpus.CASES:
        row = _row_for(variant, case)
        row.status = "not_generated"
        row.error_code = reason_key
        row.blocked_reason = detail
        rows.append(row)


def _azure_provider(environ: dict[str, str], override: NarrationProvider | None) -> NarrationProvider:
    if override is not None:
        return override
    return AzureSpeechProvider(AzureSpeechSettings.from_env(environ))


def _gemini_provider_for(
    environ: dict[str, str], model: str
) -> gem.GoogleGeminiTtsProvider:
    """A Gemini provider with this variant's model forced.

    The model is the one thing that must differ between the two Gemini variants;
    the key, pilot flag, voice and budget come from the environment unchanged.
    Passing the model explicitly means the two variants cannot silently become the
    same model because an environment value was left over.
    """

    settings = gem.GeminiTtsSettings.from_env(environ)
    return gem.GoogleGeminiTtsProvider(
        gem.GeminiTtsSettings(
            api_key=settings.api_key,
            model=model,
            voice=settings.voice,
            base_url=settings.base_url,
            pilot_enabled=settings.pilot_enabled,
            budget_usd=settings.budget_usd,
            timeout_seconds=settings.timeout_seconds,
        ),
        budget=gem.GeminiBudget.from_env(environ),
    )


def _configured_azure_budget(environ: dict[str, str]) -> float:
    raw = str(environ.get(AZURE_BUDGET_ENV, "") or "").strip()
    if not raw:
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        return 0.0
    return value if value > 0 else 0.0


def validate_selection(only: str) -> str:
    """Refuse an unknown selection before anything is planned, priced or built."""

    value = str(only or "").strip().lower() or SELECTION_ALL
    if value not in SELECTIONS:
        raise BenchmarkBlocked(
            "invalidSelection",
            f"{only!r} is not one of the supported selections ({', '.join(SELECTIONS)}).",
        )
    return value


def selected_providers(only: str) -> tuple[bool, bool]:
    """Whether the Azure and Gemini halves respectively are in scope."""

    return (
        only in (SELECTION_ALL, SELECTION_AZURE),
        only in (SELECTION_ALL, SELECTION_GEMINI),
    )


def planned_requests(plan: dict[str, Any], only: str) -> int:
    """How many synthesis requests a full run of this selection would make.

    Separate from the requests actually made, because the two mean different
    things: a plan is what the corpus implies, and a count of calls is what the
    operator was billed for.
    """

    azure, gemini = selected_providers(only)
    requests = plan.get("requests") or {}
    total = 0
    if azure:
        total += int(requests.get("azure_raw") or 0)
        total += int(requests.get("azure_segmented") or 0)
    if gemini:
        total += int(requests.get("gemini_per_model") or 0) * len(GEMINI_MODELS)
    return total


def _preserved_rows(directory: Path) -> dict[tuple[str, str], BenchmarkRow]:
    """Rows from an earlier run in this directory, if its manifest is readable.

    Read rather than assumed, because a second run has to tell which clips already
    exist to avoid paying for them twice. A manifest that will not parse degrades
    to "nothing preserved" rather than raising: losing a whole run over an
    unreadable earlier one would be the worse failure.
    """

    path = directory / "manifest.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    rows: dict[tuple[str, str], BenchmarkRow] = {}
    for raw in data.get("rows") or []:
        if not isinstance(raw, dict):
            continue
        row = BenchmarkRow.from_dict(raw)
        if row.variant_id and row.case_id:
            rows[(row.variant_id, row.case_id)] = row
    return rows


def _row_file_exists(row: BenchmarkRow, directory: Path) -> bool:
    """Whether a recorded clip is really on disk.

    A manifest entry is not evidence by itself: if the audio was moved or deleted,
    carrying the row forward would advertise a sample a listener cannot play, so
    the case is re-requested instead.
    """

    if not row.file:
        return False
    return (directory / row.file).is_file()


def inspect_existing(directory: Path) -> dict[str, Any]:
    """What an existing artifact directory already holds, without calling anything.

    Read-only and network-free, so a plan can name the clips that will be preserved
    and the cases that will be requested before the operator commits to a run.
    """

    directory = Path(directory)
    preserved = _preserved_rows(directory)
    by_variant: dict[str, dict[str, int]] = {}
    valid = 0
    for row in preserved.values():
        entry = by_variant.setdefault(
            row.variant_id, {"recorded": 0, "ok": 0, "valid_on_disk": 0}
        )
        entry["recorded"] += 1
        if row.status == "ok":
            entry["ok"] += 1
            if _row_file_exists(row, directory):
                entry["valid_on_disk"] += 1
                valid += 1
    return {
        "directory": str(directory),
        "manifest_present": (directory / "manifest.json").is_file(),
        "rows": len(preserved),
        "rows_ok_on_disk": valid,
        "by_variant": by_variant,
    }


def _merge_rows(
    *,
    produced: Sequence[BenchmarkRow],
    preserved: dict[tuple[str, str], BenchmarkRow],
    only: str,
    directory: Path,
    variant_list: Sequence[Variant],
) -> tuple[list[BenchmarkRow], dict[str, Any]]:
    """This run's rows, merged with whatever the directory already held.

    Three rules, in order, per variant and case:

    * a clip this run produced is used;
    * otherwise an earlier valid clip is carried forward untouched, which is what
      stops a Gemini-only run erasing the Azure half it never touched;
    * otherwise the case is recorded as this run's outcome — failed or not
      generated — so a missing sample is never quietly inherited from a run that
      did not produce it either.
    """

    produced_by_key = {(row.variant_id, row.case_id): row for row in produced}
    azure_selected, gemini_selected = selected_providers(only)
    merged: list[BenchmarkRow] = []
    carried: list[str] = []
    not_selected: list[str] = []
    for variant in variant_list:
        selected = (
            azure_selected if variant.variant_id in AZURE_VARIANT_IDS else gemini_selected
        )
        for case in corpus.CASES:
            key = (variant.variant_id, case.case_id)
            fresh = produced_by_key.get(key)
            if fresh is not None and fresh.status == "ok":
                merged.append(fresh)
                continue
            prior = preserved.get(key)
            if (
                prior is not None
                and prior.status == "ok"
                and _row_file_exists(prior, directory)
            ):
                carried_row = BenchmarkRow.from_dict(prior.as_dict())
                carried_row.carried_forward = True
                merged.append(carried_row)
                carried.append(variant.variant_id)
                continue
            if fresh is not None:
                merged.append(fresh)
                continue
            row = _row_for(variant, case)
            row.status = "not_generated"
            row.error_code = "notSelected"
            row.blocked_reason = (
                f"This run selected only {only!r}, so {variant.variant_id} was not "
                "called and produced no audio."
            )
            merged.append(row)
            not_selected.append(variant.variant_id)
    summary = {
        "carried_forward_clips": len(carried),
        "carried_forward_variants": sorted(set(carried)),
        "not_selected_clips": len(not_selected),
        "not_selected_variants": sorted(set(not_selected)),
        "preserved_rows_available": len(preserved),
    }
    return merged, summary


def _run_counters(
    rows: Sequence[BenchmarkRow], *, only: str, planned: int
) -> dict[str, Any]:
    """What *this* invocation did, as opposed to what the manifest now holds.

    Counted from the rows this run produced, so a preserved clip cannot be
    reported as a call this run made. That is the whole point: a Gemini-only run
    resumed twice must show zero requests the second time, not ten.
    """

    own = [row for row in rows if not row.carried_forward]
    own_serialized = [row.as_dict() for row in own]
    return {
        "selection": only,
        "planned_requests": int(planned),
        "requests_made": _provider_requests(own_serialized),
        "files_written": _audio_files_written(own_serialized),
        "clips_generated": sum(1 for row in own if row.status == "ok"),
        "failed": sum(1 for row in own if row.status == "failed"),
        "not_generated": sum(1 for row in own if row.status == "not_generated"),
        "cost_usd": round(
            sum(float(row.cost_usd or 0.0) for row in own if row.status == "ok"), 6
        ),
    }


async def run_benchmark(
    *,
    output_dir: Path | None = None,
    environ: dict[str, str] | None = None,
    azure_provider: NarrationProvider | None = None,
    gemini_providers: dict[str, NarrationProvider] | None = None,
    azure_budget_usd: float | None = None,
    gap_seconds: float = assembly.AUDIO_GAP_SECONDS,
    local_rehearsal: bool = False,
    only: str = SELECTION_ALL,
    on_progress: Callable[[BenchmarkRow], None] | None = None,
) -> dict[str, Any]:
    """Run whatever is permitted, record what is not, and write the index.

    Returns the manifest, and always returns one: a run in which nothing could be
    generated is still a result, and the artifact says so case by case instead of
    failing at the first missing credential.

    ``only`` decides which provider half this invocation may call. With anything
    other than ``"all"`` the halves that are not selected are neither requested nor
    overwritten: their recorded rows and their audio files are carried forward, and
    a case that already has a valid clip is reused rather than paid for again.
    """

    source = os.environ if environ is None else environ
    selection = validate_selection(only)
    corpus.check_integrity()
    try:
        plan = plan_benchmark(source)
    except PriceUnknown as exc:
        # A plan that cannot be priced must not reach a socket. Raising here, before
        # any provider or HTTP client is constructed, turns a missing price record
        # into a refusal instead of an unbounded bill.
        raise BenchmarkBlocked(
            "priceUnavailable",
            f"A model in this plan has no verified price ({exc}), so nothing was sent.",
        ) from exc
    run_azure, run_gemini = selected_providers(selection)
    # Only the ceiling of a half that is actually being called can block this run.
    # A Gemini-only run spends nothing on Azure, so an Azure plan over its own
    # ceiling is not a reason to refuse it.
    if run_gemini and not plan["google_within_ceiling"]:
        raise BenchmarkBlocked(
            "googleBudgetExceeded",
            f"The Google plan is estimated at ${plan['google_total_usd']:.4f}, above the "
            f"${gem.EXPERIMENT_CEILING_USD:.2f} ceiling for this phase.",
        )
    if run_azure and not plan["azure_within_ceiling"]:
        raise BenchmarkBlocked(
            "azureBudgetExceeded",
            f"The Azure plan is estimated at ${plan['azure_total_usd']:.4f}, above the "
            f"existing ${PILOT_CEILING_USD:.2f} pilot ceiling.",
        )

    if output_dir:
        # An explicit destination is created if absent; a caller naming a directory
        # means that directory, and failing on a missing one would waste a run.
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
    else:
        directory = benchmark_directory()
    preserved = _preserved_rows(directory)
    if preserved and selection == SELECTION_ALL:
        # Audio that was already generated and already billed is not overwritten
        # silently. A full run has nothing to merge with, so it is refused here
        # rather than regenerating 26 paid calls over the top of an existing set.
        raise BenchmarkBlocked(
            "artifactsAlreadyPresent",
            f"{directory} already holds {len(preserved)} recorded cases from an earlier "
            "run, and running every variant again would overwrite audio that has "
            "already been generated and billed. Run one half with '--only azure' or "
            "'--only gemini' to merge into it, or point --output-dir at an empty "
            "directory for a fresh artifact.",
        )
    rows: list[BenchmarkRow] = []
    events: list[str] = []
    spent = {"azure_speech": 0.0, "google_gemini_tts": 0.0}
    started = time.time()
    #: Guards against a second paid request for a pair that already has one. A blind
    #: retry that succeeded on the second attempt would otherwise be billed twice for
    #: one sample.
    done: set[tuple[str, str]] = set()
    variant_list = variants(source)
    by_id = {variant.variant_id: variant for variant in variant_list}
    if selection != SELECTION_ALL:
        events.append(
            f"selection: {selection} — the unselected half is neither called nor "
            "overwritten"
        )
    if preserved:
        events.append(f"preserved {len(preserved)} recorded cases from an earlier run")
    #: Cases an earlier run already generated and whose audio is still on disk. These
    #: are skipped *before* the request rather than resolved in the merge, because the
    #: merge only runs after the money is spent: re-synthesising a sample that already
    #: exists is a duplicate paid request for one clip, whatever the merge then says
    #: about which row it prefers.
    reusable = {
        key
        for key, row in preserved.items()
        if row.status == "ok" and _row_file_exists(row, directory)
    }
    if reusable:
        events.append(
            f"reusing {len(reusable)} valid clips from the earlier run without "
            "requesting them again"
        )

    if run_azure:
        await _run_azure(
            source=source,
            directory=directory,
            by_id=by_id,
            provider=_azure_provider(source, azure_provider),
            requested_budget=(
                float(azure_budget_usd)
                if azure_budget_usd is not None
                else _configured_azure_budget(source)
            ),
            rows=rows,
            events=events,
            done=done,
            spent=spent,
            gap_seconds=gap_seconds,
            local_rehearsal=local_rehearsal,
            reusable=reusable,
            on_progress=on_progress,
        )
    else:
        # The Azure provider is never constructed on this path: not its settings,
        # not its budget, not an HTTP client. That is what makes "cannot call Azure"
        # a property of the code rather than a promise in a report.
        for variant_id in AZURE_VARIANT_IDS:
            events.append(f"{variant_id}: not selected (only {selection})")

    if run_gemini:
        await _run_gemini(
            source=source,
            directory=directory,
            by_id=by_id,
            overrides=gemini_providers or {},
            rows=rows,
            events=events,
            done=done,
            spent=spent,
            reusable=reusable,
            on_progress=on_progress,
        )
    else:
        for model in GEMINI_MODELS:
            events.append(f"{model}: not selected (only {selection})")

    merged, merge_summary = _merge_rows(
        produced=rows,
        preserved=preserved,
        only=selection,
        directory=directory,
        variant_list=variant_list,
    )
    this_run = {
        **_run_counters(
            merged, only=selection, planned=planned_requests(plan, selection)
        ),
        **merge_summary,
        "preserved_from": str(directory / "manifest.json") if preserved else "",
    }
    manifest = _manifest(
        plan=plan,
        rows=merged,
        spent=spent,
        events=events,
        elapsed=round(time.time() - started, 2),
        source=source,
        gap_seconds=gap_seconds,
        variant_list=variant_list,
        directory=directory,
        only=selection,
        this_run=this_run,
    )
    (directory / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (directory / "index.html").write_text(_comparison_page(manifest), encoding="utf-8")
    return manifest


async def _run_azure(
    *,
    source: dict[str, str],
    directory: Path,
    by_id: dict[str, Variant],
    provider: NarrationProvider,
    requested_budget: float,
    rows: list[BenchmarkRow],
    events: list[str],
    done: set[tuple[str, str]],
    spent: dict[str, float],
    gap_seconds: float,
    local_rehearsal: bool,
    on_progress: Callable[[BenchmarkRow], None] | None,
    reusable: set[tuple[str, str]] | None = None,
) -> None:
    """Both Azure variants, through the existing narration service."""

    reuse = reusable or set()

    capabilities = provider.capabilities()
    # The configured ceiling may lower the pilot's, never raise it.
    budget_usd = min(float(requested_budget), PILOT_CEILING_USD) if requested_budget > 0 else 0.0
    if not capabilities.configured or not capabilities.enabled or budget_usd <= 0:
        reason = capabilities.reason_key or "notConfigured"
        detail = (
            "Azure Speech is not usable from this process, so no Azure audio was "
            "produced."
        )
        if capabilities.configured and capabilities.enabled and budget_usd <= 0:
            reason = "budgetUnconfigured"
        for variant_id in (AZURE_RAW, AZURE_SEGMENTED):
            _block_variant(
                variant=by_id[variant_id], rows=rows, reason_key=reason, detail=detail
            )
            events.append(f"{variant_id}: blocked ({reason})")
        return

    voices = verify_code_switch_voices(source)
    if not voices["verified"]:
        _block_variant(
            variant=by_id[AZURE_SEGMENTED],
            rows=rows,
            reason_key=str(voices["reason_key"] or "voiceUnavailable"),
            detail=str(voices["detail"]),
        )
        events.append(f"{AZURE_SEGMENTED}: blocked ({voices['reason_key']})")
    else:
        events.append(
            "code-switch voices verified locally: "
            + json.dumps(voices["voices"], ensure_ascii=False)
        )

    service = service_for(provider, budget_usd=budget_usd)
    for variant_id in (AZURE_RAW, AZURE_SEGMENTED):
        if variant_id == AZURE_SEGMENTED and not voices["verified"]:
            continue
        variant = by_id[variant_id]
        for case in corpus.CASES:
            row = _row_for(variant, case)
            key = (variant.variant_id, case.case_id)
            if key in done:
                row.status = "failed"
                row.error_code = "duplicate_request_refused"
                rows.append(row)
                if on_progress:
                    on_progress(row)
                continue
            if key in reuse:
                # Already generated, still on disk, already paid for. Nothing is sent;
                # the merge carries the existing clip forward instead.
                continue
            done.add(key)
            try:
                if variant_id == AZURE_RAW:
                    result = await service.synthesize(
                        NarrationRequest(
                            text=case.text,
                            locale=corpus.PERSIAN_LOCALE,
                            voice=variant.voices[0],
                            provider=variant.provider,
                            model_version=variant.model,
                            output_format=BENCH_FORMAT,
                        )
                    )
                    existing = None
                else:
                    result, existing = await _azure_segmented_case(
                        service=service,
                        variant=variant,
                        case=case,
                        directory=directory,
                        gap_seconds=gap_seconds,
                        local_rehearsal=local_rehearsal,
                        row=row,
                    )
            except NarrationError as exc:
                row.status = "failed"
                row.error_code = exc.code
            except assembly.MediaError as exc:
                row.status = "failed"
                row.error_code = f"assembly_{type(exc).__name__}"
                row.blocked_reason = str(exc)[:300]
            except Exception as exc:  # noqa: BLE001 - one case must not end the run
                row.status = "failed"
                row.error_code = type(exc).__name__
            else:
                _record(
                    variant=variant,
                    case=case,
                    row=row,
                    directory=directory,
                    result=result,
                    existing=existing,
                )
                spent["azure_speech"] += float(result.cost_usd or 0.0)
            rows.append(row)
            if on_progress:
                on_progress(row)
    if service.budget is not None:
        events.append(f"azure budget: {json.dumps(service.budget.as_dict())}")


async def _azure_segmented_case(
    *,
    service: Any,
    variant: Variant,
    case: corpus.Case,
    directory: Path,
    gap_seconds: float,
    local_rehearsal: bool,
    row: BenchmarkRow,
) -> tuple[NarrationResult, Path]:
    """Speak each span in its own language, then join the spans.

    The individual spans are written beside the eventual joined file so a reviewer
    can hear *which* span is wrong when the joined clip is wrong — the failure this
    variant is most likely to have, and the one a single joined file hides.
    """

    span_root = directory / "spans" / variant.variant_id / f"case-{case.case_id.lower()}"
    span_root.mkdir(parents=True, exist_ok=True)
    clips: list[assembly.AudioClip] = []
    span_records: list[dict[str, Any]] = []
    # Attached to the row before the first request rather than after the last: if a
    # later span or the join fails, the calls already billed are still on the record
    # instead of vanishing with the failed clip.
    row.spans = span_records
    total_characters = 0
    total_cost = 0.0
    measured_total = 0.0
    for span in case.spans:
        voice = voice_map.default_voice(span.locale)
        if not voice:
            raise NarrationError(
                "voiceNotSelected",
                public_message=f"No narration voice is recorded for {span.locale}.",
            )
        result = await service.synthesize(
            NarrationRequest(
                text=span.text.strip(),
                locale=span.locale,
                voice=voice,
                provider=variant.provider,
                model_version=variant.model,
                output_format=BENCH_FORMAT,
            )
        )
        target = span_root / f"span-{span.index}.mp3"
        target.write_bytes(result.audio)
        measured = result.duration_seconds or 0.0
        clips.append(
            assembly.AudioClip(
                path=target, label=f"{span.locale}:{span.index}", seconds=measured
            )
        )
        total_characters += result.characters
        total_cost += float(result.cost_usd or 0.0)
        measured_total += measured
        span_records.append(
            {
                **span.as_dict(),
                "voice": voice,
                "plain": " ".join(span.text.split()),
                "file": str(target.relative_to(directory)).replace("\\", "/"),
                "bytes": len(result.audio),
                "seconds": measured,
                "cost_usd": round(float(result.cost_usd or 0.0), 6),
            }
        )

    joined_target = (
        directory / "audio" / variant.variant_id / f"case-{case.case_id.lower()}.ogg"
    )
    joined = await assembly.join_audio_segments(
        clips=clips,
        target=joined_target,
        gap_seconds=gap_seconds,
        local_rehearsal=local_rehearsal,
    )
    joined_path = Path(joined["path"])
    row.usage = {
        "join": {
            key: joined[key]
            for key in (
                "segments",
                "gap_seconds",
                "expected_seconds",
                "duration_seconds",
                "audio_encoder",
                "container_name",
                "normalized_loudness",
                "ffmpeg_license_key",
                "ffmpeg_redistributable",
                "local_rehearsal",
            )
        },
        "segment_seconds_total": round(measured_total, 3),
        "note": (
            "Segmented audio is one provider utterance per language span, joined with a "
            "pause. It is not a single synthesis and must not be presented as one."
        ),
    }
    return (
        NarrationResult(
            audio=joined_path.read_bytes(),
            content_type="audio/ogg",
            output_format="audio/ogg",
            provider=variant.provider,
            model_version=variant.model,
            voice="+".join(variant.voices),
            locale=corpus.PERSIAN_LOCALE,
            characters=total_characters,
            duration_seconds=joined["duration_seconds"],
            cost_usd=total_cost,
            synthetic=False,
        ),
        joined_path,
    )


async def _run_gemini(
    *,
    source: dict[str, str],
    directory: Path,
    by_id: dict[str, Variant],
    overrides: dict[str, NarrationProvider],
    rows: list[BenchmarkRow],
    events: list[str],
    done: set[tuple[str, str]],
    spent: dict[str, float],
    on_progress: Callable[[BenchmarkRow], None] | None,
    reusable: set[tuple[str, str]] | None = None,
) -> None:
    """Both Gemini variants, each under the experiment's single shared ceiling."""

    reuse = reusable or set()
    for model in GEMINI_MODELS:
        variant = by_id[model]
        provider = overrides.get(model) or _gemini_provider_for(source, model)
        capabilities = provider.capabilities()
        budget = getattr(provider, "budget", None)
        if (
            not capabilities.configured
            or not capabilities.enabled
            or budget is None
            or not budget.approved
        ):
            reason = capabilities.reason_key or "budgetUnconfigured"
            _block_variant(
                variant=variant,
                rows=rows,
                reason_key=reason,
                detail=(
                    "Google Gemini TTS is not usable from this process, so no Gemini "
                    "audio was produced."
                ),
            )
            events.append(f"{model}: blocked ({reason})")
            continue
        for case in corpus.CASES:
            row = _row_for(variant, case)
            key = (variant.variant_id, case.case_id)
            if key in done:
                row.status = "failed"
                row.error_code = "duplicate_request_refused"
                rows.append(row)
                if on_progress:
                    on_progress(row)
                continue
            if key in reuse:
                # An earlier run produced this clip and it is still playable. Sending it
                # again would be a second paid request for one sample.
                continue
            done.add(key)
            request = NarrationRequest(
                text=case.text,
                locale=corpus.PERSIAN_LOCALE,
                voice=variant.voices[0],
                provider=variant.provider,
                model_version=variant.model,
                output_format="audio/wav",
                style=gem.PERSIAN_STYLE_INSTRUCTION,
            )
            try:
                result = await provider.synthesize(request)
            except NarrationError as exc:
                row.status = "failed"
                row.error_code = exc.code
            except Exception as exc:  # noqa: BLE001 - one case must not end the run
                row.status = "failed"
                row.error_code = type(exc).__name__
            else:
                _record(
                    variant=variant, case=case, row=row, directory=directory, result=result
                )
                row.usage = dict(getattr(provider, "last_usage", {}) or {})
                spent["google_gemini_tts"] += float(result.cost_usd or 0.0)
            rows.append(row)
            if on_progress:
                on_progress(row)
        if budget is not None:
            events.append(f"{model} budget: {json.dumps(budget.as_dict())}")


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #


def _manifest(
    *,
    plan: dict[str, Any],
    rows: Sequence[BenchmarkRow],
    spent: dict[str, float],
    events: Sequence[str],
    elapsed: float,
    source: dict[str, str],
    gap_seconds: float,
    variant_list: Sequence[Variant],
    directory: Path,
    only: str = SELECTION_ALL,
    this_run: dict[str, Any] | None = None,
) -> dict[str, Any]:
    serialized = [row.as_dict() for row in rows]
    # Credential *presence* only. No value is read, printed, hashed or truncated,
    # and no key is ever copied into a manifest.
    presence = {
        "AZURE_SPEECH_KEY": bool(str(source.get("AZURE_SPEECH_KEY", "") or "").strip()),
        "AZURE_SPEECH_REGION": bool(str(source.get("AZURE_SPEECH_REGION", "") or "").strip()),
        "DEEPTUTOR_AZURE_SPEECH_PILOT": bool(
            str(source.get("DEEPTUTOR_AZURE_SPEECH_PILOT", "") or "").strip()
        ),
        "GEMINI_API_KEY": bool(str(source.get("GEMINI_API_KEY", "") or "").strip()),
        "DEEPTUTOR_GEMINI_TTS_PILOT": bool(
            str(source.get("DEEPTUTOR_GEMINI_TTS_PILOT", "") or "").strip()
        ),
    }
    return {
        "kind": "mixed-language-tts-benchmark",
        #: The artifact format this file follows. ``runner_revision`` names the code
        #: that wrote it, so a merged artifact can be traced to the run that made it.
        "phase": "4.12.12",
        "runner_revision": "4.12.14",
        "selection": str(only),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_seconds": elapsed,
        "corpus": corpus.check_integrity(),
        "segmentation_version": codemix.SEGMENTATION_VERSION,
        "cases": corpus.span_plan(),
        "variants": [variant.as_dict() for variant in variant_list],
        "plan": plan,
        "budgets": {
            "azure_ceiling_usd": PILOT_CEILING_USD,
            "google_ceiling_usd": gem.EXPERIMENT_CEILING_USD,
            "separate": True,
            "note": (
                "Two independent ceilings. Neither borrows the other's headroom, and "
                "neither is an OpenRouter credit balance."
            ),
        },
        "segment_gap_seconds": float(gap_seconds),
        "credentials_present": presence,
        # Both counters are counted per *call* and per *file*, not per completed
        # clip: the segmented variant spends one provider call and writes one span
        # file per language span. Counting clips here would understate the billable
        # calls by more than half and contradict the budget gate in this same file.
        # ``requests_made`` and ``files_written`` describe the whole artifact, which
        # is what a reviewer can verify against the directory: every recorded call
        # and every audio file in it, including the ones an earlier run paid for.
        # ``this_run`` below describes only this invocation, so a resumed run cannot
        # report calls it never made.
        "requests_made": _provider_requests(serialized),
        "files_written": _audio_files_written(serialized),
        "planned_requests": int((this_run or {}).get("planned_requests") or 0),
        "this_run": dict(this_run or {"selection": str(only)}),
        "spent_usd": {key: round(value, 6) for key, value in spent.items()},
        "still_open": _outstanding(rows),
        "rows": serialized,
        "totals": _totals(serialized),
        "events": list(events),
        "human_review": {
            "status": "pending",
            "reviewer": "",
            "reviewed_at": "",
            "note": (
                "Every number in this file is a technical check. None of it says whether "
                "the Persian sounds Iranian, whether 'Binary Search' is correct, or "
                "whether a learner could follow the lesson. Only the owner's listening "
                "can say that."
            ),
            "rubric": [dict(item) for item in RUBRIC],
            "scale": [dict(item) for item in SCALE],
            "scores": {},
        },
        "private": True,
        "published": False,
        "no_production_change": {
            "default_voices_unchanged": True,
            "provider_allowlist_unchanged": True,
            # No longer ``False``: the owner listened to both vendors and chose
            # Gemini for Persian narration, so it *is* in the production path. The
            # benchmark still changes neither a default voice nor the egress
            # allowlist — which routing a locale uses is decided by
            # ``data/user/settings/narration_routes.json``, not by this runner.
            "gemini_in_production_path": True,
            "note": (
                "This benchmark changes no default voice and adds no provider to the "
                "egress allowlist. Gemini is now selectable for lesson narration "
                "through the per-locale narration route table; this runner only "
                "measures it."
            ),
        },
        #: Whether the Azure segmented join is shippable. Recorded next to the audio
        #: rather than only in a report, because a listener cannot hear a licensing
        #: restriction and this clip is the one that carries it.
        "distributable": {
            "azure_raw": True,
            "azure_segmented": _segmented_is_redistributable(serialized),
            "note": (
                "False means the joined audio was assembled with a non-redistributable "
                "FFmpeg build and is a private listening artifact only."
            ),
        },
        "directory": str(directory),
    }


def _segmented_is_redistributable(rows: Sequence[dict[str, Any]]) -> bool:
    """Whether every joined clip was assembled with a redistributable FFmpeg.

    A segmented row that never reached the join carries no opinion and does not
    make the artifact unshippable on its own; only a real joined clip written by a
    GPL build does.
    """

    joined = [
        row
        for row in rows
        if row.get("kind") == "segmented" and row.get("status") == "ok"
    ]
    if not joined:
        return True
    for row in joined:
        join = (row.get("usage") or {}).get("join") or {}
        if not join.get("ffmpeg_redistributable"):
            return False
    return True


def _outstanding(rows: Sequence[BenchmarkRow]) -> list[dict[str, str]]:
    """What did not happen, per variant, so nothing looks finished that is not."""

    grouped: dict[str, list[BenchmarkRow]] = {}
    for row in rows:
        if row.status == "ok":
            continue
        grouped.setdefault(row.variant_id, []).append(row)
    outstanding: list[dict[str, str]] = []
    for variant_id, missing in sorted(grouped.items()):
        first = missing[0]
        outstanding.append(
            {
                "variant_id": variant_id,
                "cases_missing": str(len(missing)),
                "reason_key": first.error_code or first.status,
                "reason": first.blocked_reason
                or (first.error_code or first.status),
            }
        )
    return outstanding


def _synthesized_spans(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The spans that were really sent, not the ones the case was planned to have.

    Every row is built with its *planned* spans already attached, so the plan can be
    read for a variant that never ran. A synthesized span is the one that got as far
    as writing its audio, and is the only kind that can be billed — counting planned
    spans would report 21 calls for a variant that made none.
    """

    return [span for span in (row.get("spans") or []) if span.get("file")]


def _provider_requests(rows: Sequence[dict[str, Any]]) -> int:
    """Provider calls recorded as attempted: one per case, one per span if segmented.

    A case that failed is counted by the spans it got through, because those calls
    were billed whether or not the clip was finished. A case with no synthesized
    spans failed before its first request for that case, so it adds nothing.
    """

    total = 0
    for row in rows:
        if row.get("kind") == "segmented":
            total += len(_synthesized_spans(row))
        elif row["status"] == "ok":
            total += 1
    return total


def _audio_files_written(rows: Sequence[dict[str, Any]]) -> int:
    """Audio files on disk: the clip, plus each span kept beside it for review.

    A span file is written as its call returns, so an unfinished case still leaves
    its spans on disk even though it produced no clip. Counting only finished cases
    would report fewer files than a reviewer can find in the directory.
    """

    total = 0
    for row in rows:
        if row.get("kind") == "segmented":
            total += len(_synthesized_spans(row))
            if row["status"] == "ok":
                total += 1
        elif row["status"] == "ok":
            total += 1
    return total


def _totals(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    ok = [row for row in rows if row["status"] == "ok"]
    durations = [row["duration_seconds"] for row in ok if row.get("duration_seconds")]
    return {
        "requests": len(rows),
        "ok": len(ok),
        "not_generated": sum(1 for row in rows if row["status"] == "not_generated"),
        "failed": sum(1 for row in rows if row["status"] == "failed"),
        "bytes": sum(int(row.get("bytes") or 0) for row in ok),
        "audio_seconds": round(sum(durations), 3) if durations else 0.0,
        "cost_usd": round(sum(float(row.get("cost_usd") or 0.0) for row in ok), 6),
    }


def _comparison_page(manifest: dict[str, Any]) -> str:
    """A self-contained listening page. No network, no scripts, nothing published."""

    rows = {
        (str(row.get("variant_id") or ""), str(row.get("case_id") or "")): row
        for row in manifest.get("rows") or []
    }
    cases = {str(item.get("case_id") or ""): item for item in manifest.get("cases") or []}

    sections: list[str] = []
    for variant in manifest.get("variants") or []:
        variant_id = str(variant.get("variant_id") or "")
        rows_html: list[str] = []
        for case_id, case in cases.items():
            row = rows.get((variant_id, case_id)) or {}
            text = str(row.get("text") or case.get("text") or "")
            # Persian is right-to-left. Each Latin term is isolated in a <bdi> so the
            # bidirectional algorithm cannot reorder the technical names around it.
            spans = case.get("spans") or []
            rendered = "".join(
                f"<bdi dir='ltr'>{html.escape(str(span.get('text') or '').strip())}</bdi>"
                if span.get("script") == codemix.LATIN
                else html.escape(str(span.get("text") or ""))
                for span in spans
            ) or html.escape(text)
            if row.get("status") == "ok":
                player = (
                    "<audio controls preload='none' src='"
                    + html.escape(str(row.get("file") or ""))
                    + "'></audio><div class='meta'>"
                    + f"{row.get('duration_seconds') or 0:.2f}s · {row.get('bytes') or 0} bytes · "
                    + html.escape(str(row.get("kind") or ""))
                    + " · "                        + html.escape(str(row.get("format") or ""))
                        + "</div>"
                    )
                if row.get("carried_forward"):
                    # Marked on the page, not just in the manifest: a listener must be
                    # able to tell a clip this run made from one an earlier run paid for.
                    player += (
                        "<div class='carried'>carried forward from the earlier run — "
                        "not re-generated and not re-billed</div>"
                    )
                if row.get("kind") == "segmented":
                    player += (
                        "<details><summary>spans</summary><ul class='spans'>"
                        + "".join(
                            "<li><span class='tag'>"
                            + html.escape(str(span.get("locale") or ""))
                            + "</span> "
                            + html.escape(str(span.get("voice") or ""))
                            + " → <code>"
                            + html.escape(str(span.get("file") or ""))
                            + "</code> ("
                            + f"{span.get('seconds') or 0:.2f}s</li>"
                            for span in (row.get("spans") or [])
                        )
                        + "</ul></details>"
                    )
            else:
                # A missing sample is labelled missing. It is never rendered as an
                # empty player, which reads as "the audio was quiet".
                player = (
                    "<div class='missing'>not generated · "
                    + html.escape(str(row.get("error_code") or "not attempted"))
                    + "</div>"
                )
            rows_html.append(
                "<tr><th scope='row'><span class='sid'>Case "
                + html.escape(case_id)
                + "</span><span class='cat'>"
                + html.escape(str(case.get("title") or ""))
                + "</span><p dir='rtl' lang='fa'>"
                + rendered
                + "</p></th><td>"
                + player
                + "</td></tr>"
            )
        sections.append(
            "<section><h2>"
            + html.escape(str(variant.get("label") or variant_id))
            + "<span class='locale'>"
            + html.escape(variant_id)
            + " · "
            + html.escape(str(variant.get("kind") or ""))
            + " · "
            + html.escape(", ".join(variant.get("voices") or []))
            + "</span></h2><table><tbody>"
            + "".join(rows_html)
            + "</tbody></table></section>"
        )

    total = manifest.get("totals") or {}
    missing_html = "".join(
        "<li><code>"
        + html.escape(str(item.get("variant_id") or ""))
        + "</code> <span class='tag'>"
        + html.escape(str(item.get("reason_key") or ""))
        + "</span> — "
        + html.escape(str(item.get("reason") or ""))
        + " ("
        + html.escape(str(item.get("cases_missing") or "0"))
        + " cases)</li>"
        for item in (manifest.get("still_open") or [])
    )
    review = manifest.get("human_review") or {}
    rubric_html = "".join(
        "<tr><th scope='row'>"
        + html.escape(str(item.get("label") or ""))
        + "</th><td>"
        + html.escape(str(item.get("guidance") or ""))
        + "</td><td class='score'>— / 5</td></tr>"
        for item in (review.get("rubric") or [])
    )
    scale_html = " · ".join(
        f"<strong>{item.get('score')}</strong> {html.escape(str(item.get('meaning') or ''))}"
        for item in (review.get("scale") or [])
    )
    generated = int(total.get("ok") or 0)
    this_run = manifest.get("this_run") or {}
    # What this invocation did, kept separate from what the artifact now holds: a
    # resumed run shows zero calls here even though the page lists every clip.
    run_html = (
        "this run: <strong>"
        + html.escape(str(this_run.get("selection") or "all"))
        + "</strong> · "
        + f"{int(this_run.get('requests_made') or 0)} provider calls · "
        + f"{int(this_run.get('clips_generated') or 0)} clips generated · "
        + f"{int(this_run.get('carried_forward_clips') or 0)} carried forward · "
        + f"{int(this_run.get('not_selected_clips') or 0)} not selected"
    )
    # The case list is always rendered, even when every variant is blocked: the rows
    # are then labelled "not generated" with the reason, which is a more useful
    # artifact than a page that shows nothing and explains nothing.
    body = (
        "".join(sections)
        if sections
        else "<p class='note'>No variant was configured, so there is nothing to listen to.</p>"
    )
    return f"""<!doctype html>
<html lang="en" dir="ltr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mixed-language narration benchmark — private comparison</title>
<style>
  body {{ font: 15px/1.55 system-ui, sans-serif; margin: 0; padding: 24px; background: #f8fafc; color: #0f172a; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; }}
  h2 {{ font: 600 14px ui-monospace, monospace; margin: 26px 0 8px; color: #334155; }}
  h3 {{ font-size: 15px; margin: 26px 0 8px; }}
  .locale {{ margin-inline-start: 10px; font-weight: 400; color: #64748b; }}
  p.note {{ margin: 0 0 20px; color: #475569; max-width: 78ch; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; }}
  th, td {{ border: 1px solid #e2e8f0; padding: 10px 12px; vertical-align: top; text-align: left; }}
  tbody th {{ width: 58%; font-weight: 400; }}
  tbody th p {{ margin: 6px 0 0; font-size: 16px; }}
  .sid {{ display: inline-block; font: 600 12px ui-monospace, monospace; color: #2563eb; }}
  .cat {{ display: inline-block; margin-inline-start: 8px; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #64748b; }}
  audio {{ width: 100%; min-width: 220px; }}
  .meta {{ font-size: 12px; color: #64748b; margin-top: 4px; }}
  .missing {{ color: #b91c1c; font-size: 13px; }}
  .carried {{ color: #0369a1; font-size: 12px; margin-top: 4px; }}
  .tag {{ display: inline-block; font: 600 11px ui-monospace, monospace; color: #0f172a; background: #e2e8f0; padding: 0 5px; border-radius: 3px; }}
  ul.spans {{ margin: 6px 0 0; padding-inline-start: 18px; font-size: 12px; color: #475569; }}
  .score {{ width: 80px; color: #94a3b8; }}
  footer {{ margin-top: 24px; font-size: 13px; color: #475569; }}
</style>
</head>
<body>
<h1>Mixed-language narration benchmark — private comparison</h1>
<p class="note">
  Synthetic sentences only, generated locally and never published. Play every variant of
  every case and judge three things: is the Persian contemporary Iranian Persian rather
  than Dari, is each English term read as English, and does the switch between languages
  sound like narration rather than an edit? A case marked <em>not generated</em> produced
  no audio — nothing was substituted for it. Nothing on this page has been scored: the
  review is <strong>{html.escape(str(review.get("status") or "pending"))}</strong> until
  the owner listens and fills in the scorecard below.
</p>
{body}
<h3>Not generated</h3>
<ul>{missing_html or "<li>nothing — every variant generated</li>"}</ul>
<h3>Listening scorecard (owner)</h3>
<table><tbody>{rubric_html}</tbody></table>
<p class="note">Scale: {scale_html}</p>
<footer>
  {generated} of {int(total.get("requests") or 0)} clips generated ·
  {total.get("cost_usd") or 0} USD estimated spend ·
  pause at every language switch: {manifest.get("segment_gap_seconds")}s ·
  segmentation {html.escape(str(manifest.get("segmentation_version") or ""))}<br>
  {run_html}
</footer>
</body>
</html>
"""


__all__ = [
    "AZURE_RAW",
    "AZURE_SEGMENTED",
    "AZURE_VARIANT_IDS",
    "BENCH_FORMAT",
    "BenchmarkBlocked",
    "BenchmarkRow",
    "GEMINI_MODELS",
    "RUBRIC",
    "SCALE",
    "SELECTIONS",
    "SELECTION_ALL",
    "SELECTION_AZURE",
    "SELECTION_GEMINI",
    "Variant",
    "azure_estimate",
    "benchmark_directory",
    "gemini_estimate",
    "inspect_existing",
    "plan_benchmark",
    "planned_requests",
    "run_benchmark",
    "selected_providers",
    "validate_selection",
    "variants",
]
