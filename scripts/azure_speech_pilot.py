"""Run the narration voice pilot against Azure Speech.

The plan is the owner's decision, priced before anything is sent:

* the fixed 20-sentence Persian corpus for ``fa-IR-DilaraNeural``, the narrator
  the owner selected;
* three short synthetic samples for ``de-AT-IngridNeural`` and three for
  ``en-US-JennyNeural``, so the other two recorded defaults are proven to exist
  on *this* resource and to return audio.

The script refuses to run — before the first billable request — unless the key,
the region, the pilot switch and a budget are all present in the environment, and
unless the estimated total is under the pilot's ceiling.

It never prints the key, never writes it anywhere, and never sends anything but
the synthetic corpus. ``--check-voices`` reads the resource's voice catalog
instead of synthesising, and ``--estimate-only`` contacts nothing at all.

Usage::

    # 1. Put the credential in the environment (never in a file in the repo)
    set AZURE_SPEECH_KEY=...            # Windows cmd
    set AZURE_SPEECH_REGION=swedencentral
    set DEEPTUTOR_AZURE_SPEECH_PILOT=1
    set DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD=0.10

    # 2. Estimate first; this makes no request
    python scripts/azure_speech_pilot.py --estimate-only

    # 3. Confirm each voice exists on this resource (read-only)
    python scripts/azure_speech_pilot.py --check-voices

    # 4. Run it
    python scripts/azure_speech_pilot.py --output-dir %TEMP%\\tts-pilot
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deeptutor.services.narration import corpus
from deeptutor.services.narration.azure_speech import (
    FA_IR_VOICES,
    AzureSpeechProvider,
    AzureSpeechSettings,
    verify_voices,
)
from deeptutor.services.narration.pilot import (
    PILOT_CEILING_USD,
    PilotBlocked,
    estimate_pilot_cost,
    pilot_directory,
    pilot_groups,
    planned_characters,
    run_pilot,
)

#: The Persian narrator the owner selected. ``--voices`` still accepts Farid so a
#: later comparison is possible, but the default is a decision, not a first item.
DEFAULT_VOICE = "fa-IR-DilaraNeural"


def _progress(row) -> None:
    mark = "ok " if row.status == "ok" else "ERR"
    duration = f"{row.duration_seconds:.2f}s" if row.duration_seconds else "-"
    print(
        f"  [{mark}] {row.locale or '?':6s} {row.voice:22s} {row.sentence_id}  "
        f"{duration:>7s}  {row.bytes:>7d}B  {row.error_code or ''}".rstrip()
    )


def _print_plan(groups, estimate) -> None:
    print(f"  plan             : {len(groups)} groups, {planned_characters(groups)} characters")
    for group in groups:
        print(
            f"      {group.locale:6s} {group.voice:22s} "
            f"{len(group.sentences):>2d} sentences · {group.characters:>4d} chars"
        )
    print(
        f"  estimated cost   : ${estimate['estimated_usd']:.4f} for "
        f"{estimate['characters_total']} characters at "
        f"${estimate['usd_per_million_characters']}/1M ({estimate['verified_on']})"
    )


async def _run(args) -> int:
    settings = AzureSpeechSettings.from_env()
    provider = AzureSpeechProvider(settings)

    groups = pilot_groups(args.voices, locale_samples=args.locale_samples)
    estimate = estimate_pilot_cost(voices=len(args.voices), locale_samples=args.locale_samples)

    print("Azure Speech narration pilot")
    print(f"  corpus           : {len(corpus.SENTENCES)} synthetic Persian sentences")
    print(f"  voices           : {', '.join(args.voices)}")
    print(
        f"  region           : {settings.region or '(not set)'}"
        f"{' [EU]' if settings.eu_region else ''}"
    )
    print(f"  pilot enabled    : {settings.pilot_enabled}")
    print(f"  budget (USD)     : {settings.budget_usd}")
    if settings.budget_usd is not None:
        effective = min(float(settings.budget_usd), PILOT_CEILING_USD)
        note = "" if float(settings.budget_usd) <= PILOT_CEILING_USD else "  (clamped)"
        print(
            f"  effective ceiling: ${effective:.2f} of a ${PILOT_CEILING_USD:.2f} pilot cap{note}"
        )
    _print_plan(groups, estimate)

    if args.estimate_only:
        return 0

    # A read-only catalog check is useful before the credential is complete too:
    # it says whether the voices exist on this resource, and costs nothing.
    if args.check_voices:
        report = await verify_voices(settings, [group.voice for group in groups])
        print("\nVoice availability")
        print(f"  endpoint         : {report['endpoint_host'] or '(not set)'}")
        print(f"  checked          : {report['checked']}")
        if not report["checked"]:
            print(f"  reason           : {report['reason_key']}")
            print("  No synthesis request was made.")
            return 2
        print(f"  resource voices  : {report['resource_voices']}")
        for row in report["voices"]:
            status = row["status"]
            extra = f" ({row.get('reported_locale')})" if status == "locale_mismatch" else ""
            print(f"  [{status:14s}] {row['voice']}{extra}")
        if not report["verified"]:
            print(
                "\nRefusing to synthesise: at least one voice is not available for its "
                "locale on this resource. No request was made."
            )
            return 2
        print("\nAll required voices are present on this resource.")

    problems = settings.problems()
    if problems:
        print("\nCannot run the pilot:")
        for problem in problems:
            print(f"  - {problem}")
        print("\nNo request was made and nothing was charged.")
        return 2

    output_dir = Path(args.output_dir) if args.output_dir else pilot_directory()
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"\nWriting to {output_dir}\n")

    try:
        manifest = await run_pilot(
            provider=provider,
            voices=args.voices,
            output_dir=output_dir,
            budget_usd=settings.budget_usd,
            locale_samples=args.locale_samples,
            groups=groups,
            on_progress=_progress,
        )
    except PilotBlocked as exc:
        print(f"\nBlocked: {exc.reason_key} — {exc.detail}")
        return 2

    totals = manifest["totals"]
    print(
        f"\n{int(totals['ok'])}/{int(totals['requests'])} files · "
        f"{totals['duration_seconds']:.1f}s of audio · ${totals['cost_usd']:.4f} spent"
    )
    by_locale = {}
    for row in manifest["rows"]:
        bucket = by_locale.setdefault(row["locale"], {"ok": 0, "total": 0})
        bucket["total"] += 1
        bucket["ok"] += 1 if row["status"] == "ok" else 0
    for locale in sorted(by_locale):
        bucket = by_locale[locale]
        print(f"  {locale:6s} {bucket['ok']}/{bucket['total']}")
    print(f"comparison page : {output_dir / 'index.html'}")
    print(f"manifest        : {output_dir / 'manifest.json'}")
    print(
        "\nHuman review is PENDING. Listen to the samples before relying on a default; "
        "automated checks only proved the files are audio. No voice was selected by this run."
    )
    if args.json:
        print(json.dumps(manifest["totals"], ensure_ascii=False))
    return 0 if totals["failed"] == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--voices",
        nargs="+",
        default=[DEFAULT_VOICE],
        choices=list(FA_IR_VOICES),
        help=(
            "Persian voices to synthesise the corpus in "
            f"(default: {DEFAULT_VOICE}, the owner's selection)."
        ),
    )
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument(
        "--no-locale-samples",
        dest="locale_samples",
        action="store_false",
        help="Skip the de-AT and en-US samples and synthesise Persian only.",
    )
    parser.add_argument(
        "--check-voices",
        action="store_true",
        help="Read the regional voice catalog and verify each voice (no synthesis).",
    )
    parser.add_argument(
        "--estimate-only",
        action="store_true",
        help="Print the cost estimate and exit without contacting Azure.",
    )
    parser.add_argument("--json", action="store_true", help="Also print totals as JSON.")
    args = parser.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
