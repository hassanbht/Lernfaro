"""The Azure Persian voice pilot: twenty sentences, two voices, one manifest.

This module is the operator-facing half of Workstream C. It is deliberately
*not* part of the request path: nothing in the product calls it, and it refuses
to run unless the pilot is explicitly enabled with a budget.

What it produces, in a private directory outside the repository:

* ``audio/<voice>/<sentence>.mp3`` — one file per sentence per voice;
* ``manifest.json`` — voice, sentence id, category, format, measured duration,
  file size, status, latency and cost, plus the totals;
* ``index.html`` — a local comparison page with the two voices side by side for
  the same sentence.

The page is **not published**. It exists so the owner can listen, and the
manifest records ``human_review`` as ``pending`` until they do — automated checks
can prove a file is audio, never that a language sounds right.
"""

from __future__ import annotations

from dataclasses import dataclass
import html
import json
import logging
from pathlib import Path
import tempfile
import time
from typing import Any, Callable, Iterable, Sequence
from urllib.parse import urlparse

from deeptutor.services.narration import corpus
from deeptutor.services.narration import voices as voice_map
from deeptutor.services.narration.accounting import accounted_synthesize
from deeptutor.services.narration.azure_speech import LESSON_LOCALE
from deeptutor.services.narration.contract import (
    NarrationError,
    NarrationRequest,
    NarrationResult,
)
from deeptutor.services.narration.pricing import price_for

logger = logging.getLogger(__name__)

#: A small, mono format: the review is about pronunciation, not fidelity.
PILOT_FORMAT = "audio-24khz-48kbitrate-mono-mp3"

#: Hard ceiling for this voice-evaluation pilot, total across both voices. An
#: owner may configure something *lower*; nothing may raise it. The configured
#: value is clamped rather than trusted, so a copied example, a stale export or
#: a decimal-point typo cannot authorise more spend than the pilot was approved
#: for. The full corpus costs about $0.043, well inside this.
PILOT_CEILING_USD = 0.10


class PilotBlocked(RuntimeError):
    """The pilot cannot run, and says exactly what is missing."""

    def __init__(self, reason_key: str, detail: str = "") -> None:
        self.reason_key = reason_key
        self.detail = detail
        super().__init__(detail or reason_key)


@dataclass(frozen=True, slots=True)
class PilotGroup:
    """One voice speaking one locale's sentences.

    A group is the unit the pilot plans, prices and renders: Persian gets the
    twenty-sentence corpus for each candidate voice, and each other locale gets
    its short samples. Keeping the locale beside the voice means the cost
    estimate, the request and the comparison page cannot disagree about which
    language is being spoken.
    """

    locale: str
    voice: str
    sentences: tuple[corpus.Sentence, ...]

    @property
    def characters(self) -> int:
        return sum(sentence.characters for sentence in self.sentences)

    def as_dict(self) -> dict[str, Any]:
        return {
            "locale": self.locale,
            "voice": self.voice,
            "sentences": [sentence.sentence_id for sentence in self.sentences],
            "characters": self.characters,
        }


def pilot_groups(voices: Sequence[str], *, locale_samples: bool = False) -> tuple[PilotGroup, ...]:
    """The plan: which sentences each voice speaks, in which language.

    ``locale_samples`` adds the short per-locale samples for every locale that
    has a recorded default voice, so a single run proves the Persian narrator
    *and* that the German and English defaults exist and return audio. It never
    adds a locale whose voice cannot be resolved: there is nothing to send.
    """

    groups: list[PilotGroup] = []
    seen: set[str] = set()
    for voice in voices:
        locale = voice_map.locale_of_voice(voice) or LESSON_LOCALE
        sentences = (
            corpus.SENTENCES
            if locale == LESSON_LOCALE
            else tuple(corpus.LOCALE_SAMPLES.get(locale, ()))
        )
        if not sentences:
            raise PilotBlocked(
                "noSamplesForLocale",
                f"There are no pilot samples for {locale}, so {voice} was not sent.",
            )
        groups.append(PilotGroup(locale=locale, voice=voice, sentences=sentences))
        seen.add(voice)

    if locale_samples:
        for locale in sorted(corpus.LOCALE_SAMPLES):
            if locale == LESSON_LOCALE:
                continue
            voice = voice_map.default_voice(locale)
            if not voice or voice in seen:
                continue
            groups.append(
                PilotGroup(
                    locale=locale,
                    voice=voice,
                    sentences=tuple(corpus.LOCALE_SAMPLES[locale]),
                )
            )
            seen.add(voice)
    return tuple(groups)


def planned_characters(groups: Sequence[PilotGroup]) -> int:
    return sum(group.characters for group in groups)


@dataclass(slots=True)
class PilotRow:
    """One sentence spoken by one voice."""

    voice: str
    sentence_id: str
    category: str
    text: str
    status: str
    locale: str = ""
    format: str = PILOT_FORMAT
    file: str = ""
    bytes: int = 0
    duration_seconds: float | None = None
    latency_ms: int = 0
    cost_usd: float | None = None
    characters: int = 0
    error_code: str = ""
    synthetic: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "voice": self.voice,
            "locale": self.locale,
            "sentence_id": self.sentence_id,
            "category": self.category,
            "status": self.status,
            "format": self.format,
            "file": self.file,
            "bytes": self.bytes,
            "duration_seconds": (
                None if self.duration_seconds is None else round(self.duration_seconds, 3)
            ),
            "latency_ms": self.latency_ms,
            "cost_usd": None if self.cost_usd is None else round(self.cost_usd, 6),
            "characters": self.characters,
            "error_code": self.error_code,
            "synthetic": self.synthetic,
        }


def pilot_directory(prefix: str = "deeptutor-tts-pilot-") -> Path:
    """A fresh private working directory outside the repository."""

    return Path(tempfile.mkdtemp(prefix=prefix))


def _endpoint_provenance(provider: Any) -> dict[str, str]:
    """Which host actually produced these files.

    A manifest that records only counts, durations and costs is
    indistinguishable from a real pilot when the audio came from a stand-in
    endpoint (a local mock, a proxy, a wrong region). The host is not a secret,
    and recording it is what lets a reviewer tell genuine Azure speech from a
    rehearsal afterwards — the difference between an artifact and evidence.
    """

    settings = getattr(provider, "settings", None)
    url = str(getattr(settings, "endpoint_url", "") or "")
    if not url:
        return {"endpoint_host": "", "provenance": "unknown"}
    host = (urlparse(url).hostname or "").lower()
    azure = host.endswith(".tts.speech.microsoft.com") or host.endswith(
        ".api.cognitive.microsoft.com"
    )
    return {
        "endpoint_host": host,
        "provenance": "azure_speech" if azure else "non_azure_endpoint",
    }


def estimate_pilot_cost(*, voices: int, locale_samples: bool = False) -> dict[str, Any]:
    """What the full pilot would cost, before anything is sent.

    Recalculated per plan rather than carried over: adding the German and English
    samples changes the number of characters, and a pilot whose estimate predates
    its plan would authorise the wrong total.
    """

    price = price_for("azure_speech")
    characters = corpus.total_characters()
    persian_characters = characters * max(1, int(voices))
    sample_characters = (
        sum(corpus.sample_characters(locale) for locale in corpus.LOCALE_SAMPLES)
        if locale_samples
        else 0
    )
    total_characters = persian_characters + sample_characters
    return {
        "sentences": len(corpus.SENTENCES),
        "characters_per_voice": characters,
        "voices": voices,
        "persian_characters": persian_characters,
        "locale_samples": locale_samples,
        "sample_characters": sample_characters,
        "characters_total": total_characters,
        "usd_per_million_characters": price.usd_per_million_characters,
        "estimated_usd": price.estimate_usd(total_characters),
        "free_tier_characters_per_month": price.free_tier_characters_per_month,
        "source": price.source_url,
        "verified_on": price.verified_on,
    }


async def run_pilot(
    *,
    provider: Any,
    voices: Sequence[str],
    output_dir: Path | None = None,
    budget_usd: float | None = None,
    locale_samples: bool = False,
    groups: Sequence[PilotGroup] | None = None,
    on_progress: Callable[[PilotRow], None] | None = None,
) -> dict[str, Any]:
    """Speak the corpus in every voice and write the comparison artifacts.

    Refuses before the first request when the provider is unconfigured, the
    pilot is disabled, or no budget is approved. Those are the same three gates
    the product uses, checked here so a pilot run cannot be the one place that
    spends without them.
    """

    corpus.check_integrity()
    corpus.check_sample_integrity()
    plan = tuple(groups) if groups else pilot_groups(voices, locale_samples=locale_samples)
    capabilities = provider.capabilities()
    if not capabilities.configured:
        raise PilotBlocked(
            "notConfigured",
            "Azure Speech is not configured; set the key and region in the environment.",
        )
    if not capabilities.enabled:
        raise PilotBlocked(
            capabilities.reason_key or "pilotDisabled",
            "The pilot is configured but not enabled for spending.",
        )
    if budget_usd is None or budget_usd <= 0:
        raise PilotBlocked(
            "budgetUnconfigured",
            "Set DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD before running the pilot.",
        )

    estimate = estimate_pilot_cost(voices=len(voices), locale_samples=locale_samples)
    # The estimate above is per plan shape; the plan is what is actually sent, so
    # the gate below uses the plan's own character count. A group added without
    # updating the estimate can therefore never spend past the ceiling.
    planned_usd = price_for("azure_speech").estimate_usd(planned_characters(plan))
    estimate["characters_total"] = planned_characters(plan)
    estimate["estimated_usd"] = planned_usd
    requested_budget = float(budget_usd)
    effective_budget = min(requested_budget, PILOT_CEILING_USD)
    if planned_usd > effective_budget:
        raise PilotBlocked(
            "budgetExceeded",
            f"The full pilot is estimated at ${planned_usd:.4f}, above the "
            f"${effective_budget:.2f} ceiling.",
        )

    directory = Path(output_dir) if output_dir else pilot_directory()
    audio_root = directory / "audio"
    rows: list[PilotRow] = []
    spent = 0.0
    started = time.time()

    for group in plan:
        voice = group.voice
        voice_dir = audio_root / voice
        voice_dir.mkdir(parents=True, exist_ok=True)
        for sentence in group.sentences:
            request = NarrationRequest(
                text=sentence.text,
                locale=group.locale,
                voice=voice,
                provider=str(getattr(provider, "provider_id", "azure_speech")),
                model_version=str(getattr(provider, "model_version", "")),
                output_format=PILOT_FORMAT,
            )
            row = PilotRow(
                voice=voice,
                locale=group.locale,
                sentence_id=sentence.sentence_id,
                category=sentence.category,
                text=sentence.text,
                status="pending",
                characters=request.characters,
            )
            try:
                # A pilot speaks through a real provider: it is a billable
                # dispatch and is accounted exactly like a lesson request.
                result: NarrationResult = await accounted_synthesize(
                    provider, request, operation="pilot"
                )
            except NarrationError as exc:
                row.status = "failed"
                row.error_code = exc.code
                rows.append(row)
                if on_progress:
                    on_progress(row)
                continue
            except Exception as exc:  # noqa: BLE001 - one sentence must not end the pilot
                row.status = "failed"
                row.error_code = type(exc).__name__
                rows.append(row)
                if on_progress:
                    on_progress(row)
                continue

            target = voice_dir / f"{sentence.sentence_id}.mp3"
            target.write_bytes(result.audio)
            row.status = "ok"
            row.file = str(target.relative_to(directory)).replace("\\", "/")
            row.bytes = len(result.audio)
            row.duration_seconds = result.duration_seconds
            row.latency_ms = result.latency_ms
            row.cost_usd = result.cost_usd
            row.synthetic = result.synthetic
            spent += float(result.cost_usd or 0.0)
            rows.append(row)
            if on_progress:
                on_progress(row)

    manifest = {
        "kind": "azure-speech-persian-pilot",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "duration_seconds": round(time.time() - started, 2),
        "locale": LESSON_LOCALE,
        "locales": sorted({group.locale for group in plan}),
        "endpoint": _endpoint_provenance(provider),
        "format": PILOT_FORMAT,
        "voices": list(voices),
        "groups": [group.as_dict() for group in plan],
        "corpus": corpus.check_integrity(),
        "samples": corpus.check_sample_integrity(),
        "estimate": estimate,
        "budget_usd": effective_budget,
        "requested_budget_usd": requested_budget,
        "pilot_ceiling_usd": PILOT_CEILING_USD,
        "spent_usd": round(spent, 6),
        "rows": [row.as_dict() for row in rows],
        "totals": _totals(rows),
        # Automated checks prove these are audio files. Only a listener can
        # judge pronunciation, so this stays pending until the owner says so.
        "human_review": {
            "status": "pending",
            "reviewer": "",
            "reviewed_at": "",
            "criteria": [
                "pronunciation quality",
                "Persian fluency",
                "numerals and decimals",
                "technical vocabulary and English terms",
                "pauses and punctuation",
                "clipping, volume, artifacts, intelligibility",
            ],
        },
        "private": True,
        "published": False,
    }
    (directory / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (directory / "index.html").write_text(_comparison_page(manifest), encoding="utf-8")
    manifest["directory"] = str(directory)
    return manifest


def _totals(rows: Iterable[PilotRow]) -> dict[str, Any]:
    rows = list(rows)
    ok = [row for row in rows if row.status == "ok"]
    durations = [row.duration_seconds for row in ok if row.duration_seconds]
    return {
        "requests": len(rows),
        "ok": len(ok),
        "failed": len(rows) - len(ok),
        "bytes": sum(row.bytes for row in ok),
        "duration_seconds": round(sum(durations), 3) if durations else 0.0,
        "cost_usd": round(sum(float(row.cost_usd or 0.0) for row in ok), 6),
        "characters": sum(row.characters for row in ok),
    }


def _legacy_groups(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Rebuild per-voice groups for a manifest written before groups existed.

    Old manifests remain readable, so a pilot run from an earlier revision can
    still be reviewed instead of becoming an opaque JSON file.
    """

    return [
        {
            "locale": LESSON_LOCALE,
            "voice": voice,
            "sentences": [sentence.sentence_id for sentence in corpus.SENTENCES],
        }
        for voice in manifest.get("voices") or []
    ]


def _comparison_page(manifest: dict[str, Any]) -> str:
    """A self-contained listening page, one section per voice. No network, no scripts."""

    groups = list(manifest.get("groups") or []) or _legacy_groups(manifest)
    rows = {
        (str(row.get("sentence_id") or ""), str(row.get("voice") or "")): row
        for row in manifest.get("rows") or []
    }

    sections: list[str] = []
    for group in groups:
        locale = str(group.get("locale") or "")
        voice = str(group.get("voice") or "")
        sentence_ids = [str(item) for item in group.get("sentences") or []]
        # Persian is right-to-left; German and English are not. The direction is
        # taken from the row's own locale, so a mixed page reads correctly.
        rtl = locale.lower().startswith("fa")
        direction = "rtl" if rtl else "ltr"
        language = locale.split("-")[0] or "und"
        rows_html: list[str] = []
        for sentence_id in sentence_ids:
            sentence = corpus.ALL_SENTENCES.get(sentence_id)
            text = sentence.text if sentence is not None else sentence_id
            category = sentence.category if sentence is not None else ""
            row = rows.get((sentence_id, voice)) or {}
            if row.get("status") == "ok":
                player = (
                    "<audio controls preload='none' src='"
                    + html.escape(str(row.get("file") or ""))
                    + "'></audio><div class='meta'>"
                    + f"{row.get('duration_seconds') or 0:.2f}s · {row.get('bytes') or 0} bytes"
                    + "</div>"
                )
            else:
                # A missing sample is labelled as missing. Never rendered as a
                # player, because an empty player reads as "the audio was quiet".
                player = (
                    "<div class='failed'>no audio · "
                    + html.escape(str(row.get("error_code") or "not attempted"))
                    + "</div>"
                )
            rows_html.append(
                "<tr><th scope='row'><span class='sid'>"
                + html.escape(sentence_id)
                + "</span><span class='cat'>"
                + html.escape(category)
                + f"</span><p dir='{direction}' lang='{html.escape(language)}'>"
                + html.escape(text)
                + "</p></th><td>"
                + player
                + "</td></tr>"
            )
        sections.append(
            "<section><h2>"
            + html.escape(voice)
            + "<span class='locale'>"
            + html.escape(locale)
            + f" · {len(sentence_ids)} sentences</span></h2>"
            + "<table><tbody>"
            + "".join(rows_html)
            + "</tbody></table></section>"
        )

    totals = manifest.get("totals") or {}
    endpoint = manifest.get("endpoint") or {}
    if str(endpoint.get("provenance") or "") == "azure_speech":
        provenance_note = "endpoint " + html.escape(str(endpoint.get("endpoint_host") or "unknown"))
    else:
        provenance_note = (
            "<strong class='warn'>not produced by Azure Speech — this page is not "
            "evidence of a provider pilot</strong>"
        )
    locales = ", ".join(html.escape(str(item)) for item in manifest.get("locales") or [])
    return f"""<!doctype html>
<html lang="en" dir="ltr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Narration voice pilot — private comparison</title>
<style>
  body {{ font: 15px/1.55 system-ui, sans-serif; margin: 0; padding: 24px; background: #f8fafc; color: #0f172a; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; }}
  h2 {{ font: 600 14px ui-monospace, monospace; margin: 24px 0 8px; color: #334155; }}
  .locale {{ margin-inline-start: 10px; font-weight: 400; color: #64748b; }}
  p.note {{ margin: 0 0 20px; color: #475569; max-width: 70ch; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; }}
  th, td {{ border: 1px solid #e2e8f0; padding: 10px 12px; vertical-align: top; text-align: left; }}
  tbody th {{ width: 58%; font-weight: 400; }}
  tbody th p {{ margin: 6px 0 0; font-size: 15px; }}
  .sid {{ display: inline-block; font: 600 12px ui-monospace, monospace; color: #2563eb; }}
  .cat {{ display: inline-block; margin-inline-start: 8px; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #64748b; }}
  audio {{ width: 100%; min-width: 220px; }}
  .meta, .failed {{ font-size: 12px; color: #64748b; margin-top: 4px; }}
  .failed {{ color: #b91c1c; }}
  .warn {{ color: #b91c1c; }}
  footer {{ margin-top: 20px; font-size: 13px; color: #475569; }}
</style>
</head>
<body>
<h1>Narration voice pilot — private comparison</h1>
<p class="note">
  Generated locally from synthetic sentences. Nothing here is published. Listen to every
  voice for every sentence in a language and judge pronunciation, fluency, numerals,
  technical terms, pauses and artefacts. The manifest records the review as
  <strong>{html.escape(str((manifest.get("human_review") or {}).get("status") or "pending"))}</strong>
  until a person has actually listened. A locale with a recorded default is a product
  decision, not a claim that the voice was found pleasant or that it is the most popular.
</p>
{"".join(sections)}
<footer>
  {int(totals.get("ok") or 0)} audio files · {totals.get("cost_usd") or 0} USD ·
  format {html.escape(str(manifest.get("format") or ""))} · locales {locales or "(none)"} · {provenance_note}
</footer>
</body>
</html>
"""


__all__ = [
    "PILOT_CEILING_USD",
    "PILOT_FORMAT",
    "PilotBlocked",
    "PilotGroup",
    "PilotRow",
    "estimate_pilot_cost",
    "pilot_directory",
    "pilot_groups",
    "planned_characters",
    "run_pilot",
]
