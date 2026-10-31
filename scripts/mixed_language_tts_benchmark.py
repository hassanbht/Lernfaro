"""Run the Phase 4.12.12 mixed-language narration benchmark.

Four variants of the same five synthetic sentences, so the owner can hear whether
a Persian voice reads an English technical term correctly, and whether splitting
the sentence by language fixes it:

* ``azure-raw`` — ``fa-IR-DilaraNeural`` reading each sentence whole, text unchanged;
* ``azure-segmented`` — the same sentence split at its language boundaries, the
  Persian spans in ``fa-IR-DilaraNeural`` and the English spans in
  ``en-US-JennyNeural``, joined with a short pause;
* ``gemini-3.8-flash-tts`` and ``gemini-3.8-flash-lite-tts`` — Google's two current
  Gemini TTS models reading each sentence whole.

This is an experiment, not a product change. It adds no provider to the product,
changes no default voice, and routes no lesson data anywhere.

**Two budgets, both hard.** Azure runs under the existing pilot ceiling of USD 0.10
and its existing adapter. Google runs under this phase's ceiling of USD 0.25 and its
own adapter. Neither can borrow the other's headroom. The Azure ceiling is clamped
in code, the Google ceiling is clamped in code, and a plan that would cross either
is refused before anything is sent.

Nothing is sent unless a key, the matching pilot switch and a budget are all present
in the environment, and the process that runs this never prints a key. Missing
settings are reported as *absences*, and a variant that could not run is written into
the index as "not generated" — no tone, no silence and no stand-in is ever written
in place of speech.

Usage::

    # 1. Put the credentials in the environment (never in a file in the repo)
    #    PowerShell:
    $env:AZURE_SPEECH_KEY="..."
    $env:AZURE_SPEECH_REGION="swedencentral"
    $env:DEEPTUTOR_AZURE_SPEECH_PILOT="1"
    $env:DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD="0.10"
    $env:GEMINI_API_KEY="..."
    $env:DEEPTUTOR_GEMINI_TTS_PILOT="1"
    $env:DEEPTUTOR_GEMINI_TTS_PILOT_BUDGET_USD="0.25"

    # 2. See the plan and what it costs; this contacts nothing
    python scripts/mixed_language_tts_benchmark.py --plan-only

    # 3. Ask the provider's own voice catalogue whether an Iranian Persian voice
    #    exists. One GET, no synthesis, no charge. Needs the key, not the switch.
    python scripts/mixed_language_tts_benchmark.py --list-voices

    # 4. Run one half. `--only gemini` makes no Azure request and preserves the
    #    Azure clips already in the directory; `--only azure` does the reverse.
    python scripts/mixed_language_tts_benchmark.py --output-dir "$env:TEMP\\mixed-tts-4-12-12" --only gemini

    # 5. Listen, then fill in the scorecard in the manifest by hand

Running every variant into a directory that already holds a manifest is refused
rather than performed: that would overwrite audio that has already been generated
and billed. Use `--only` to add a half, or an empty `--output-dir` for a fresh set.

``--local-rehearsal`` exists for this development machine only: its FFmpeg build is
GPL, so the segmented variant's audio join is refused by default. The flag allows the
join for a private, never-distributed listening artifact and records
``ffmpeg_redistributable: false`` in the manifest so the artifact cannot be mistaken
for something the product may ship.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deeptutor.services.narration import gemini_tts as gem
from deeptutor.services.narration import mixed_benchmark as bench
from deeptutor.services.narration.mixed_corpus import check_integrity
from deeptutor.services.narration.pilot import PILOT_CEILING_USD


def _presence(name: str) -> str:
    import os

    return "present" if str(os.environ.get(name, "") or "").strip() else "absent"


def _print_plan(plan: dict, only: str = bench.SELECTION_ALL) -> None:
    print("Mixed-language TTS benchmark — plan (nothing was sent)")
    print()
    print(f"  selection: only {only!r}")
    print(
        f"  corpus: {check_integrity()['cases']} synthetic cases, "
        f"{plan['characters']['whole_sentence']} characters whole-sentence"
    )
    print(
        f"  requests: azure-raw {plan['requests']['azure_raw']} · "
        f"azure-segmented {plan['requests']['azure_segmented']} · "
        f"each Gemini model {plan['requests']['gemini_per_model']}"
    )
    print(
        f"  this selection would make {bench.planned_requests(plan, only)} "
        f"synthesis requests in total"
    )
    print()
    print(f"  Azure   (ceiling ${PILOT_CEILING_USD:.2f})")
    for item in plan["azure"]:
        print(
            f"    {item['variant_id']:<18} {item['characters']:>4} chars → "
            f"${item['estimated_usd']:.6f}"
        )
    print(
        f"    {'total':<18} ${plan['azure_total_usd']:.6f} "
        f"({'within' if plan['azure_within_ceiling'] else 'OVER'} its ceiling)"
    )
    print()
    print(f"  Google  (ceiling ${gem.EXPERIMENT_CEILING_USD:.2f})")
    for item in plan["google"]:
        print(
            f"    {item['variant_id']:<26} {item['requests']} requests · "
            f"{item['estimated_input_tokens']} input tokens · "
            f"{item['estimated_audio_tokens']} audio tokens → "
            f"${item['estimated_total_usd']:.6f}"
        )
    print(
        f"    {'total':<26} ${plan['google_total_usd']:.6f} "
        f"({'within' if plan['google_within_ceiling'] else 'OVER'} its ceiling)"
    )
    print()
    print("  The two budgets are separate: neither borrows the other's headroom and")
    print("  neither is an OpenRouter credit balance.")
    print()
    # Counted apart from the numbers above, because it is a different kind of call: a
    # catalogue read costs nothing and synthesises nothing, and a run never makes one.
    print("  Voice catalogue: not queried by a run. `--list-voices` makes one free GET of")
    print("  the documented voice list — it is not a synthesis request and is excluded")
    print("  from every count and cost above.")
    print()


def _report_preserved(only: str, output_dir) -> None:
    """Name what a run into this directory will keep, before anything is sent.

    Read-only: it inspects an existing manifest and the files beside it. It is what
    lets an operator see that a Gemini-only run will not touch the Azure clips, and
    that a full run into a non-empty directory will be refused outright.
    """

    if output_dir is None:
        return
    facts = bench.inspect_existing(output_dir)
    print(f"  destination: {facts['directory']}")
    if not facts["manifest_present"]:
        print("    no earlier run here, so every case in scope will be requested")
        print()
        return
    azure_in_scope = only in (bench.SELECTION_ALL, bench.SELECTION_AZURE)
    gemini_in_scope = only in (bench.SELECTION_ALL, bench.SELECTION_GEMINI)
    print(
        f"    an earlier run is present: {facts['rows']} recorded cases, "
        f"{facts['rows_ok_on_disk']} with audio on disk"
    )
    for variant_id, counts in sorted(facts["by_variant"].items()):
        in_scope = azure_in_scope if variant_id in bench.AZURE_VARIANT_IDS else gemini_in_scope
        valid = int(counts["valid_on_disk"])
        if not in_scope:
            action = "out of scope this run — preserved untouched"
        elif valid:
            action = "already valid — will not be requested again"
        else:
            action = "nothing valid yet — will be requested"
        print(f"    {variant_id:<26} {valid} valid · {action}")
    if only == bench.SELECTION_ALL:
        print("    note: running every variant here is refused, so that audio already")
        print("          generated and billed is never overwritten. Use --only.")
    print()


def _report_blockers() -> None:
    print("Nothing was sent. Missing settings, by provider (presence only):")
    azure = (
        "AZURE_SPEECH_KEY",
        "AZURE_SPEECH_REGION",
        "DEEPTUTOR_AZURE_SPEECH_PILOT",
        "DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD",
    )
    google = (
        "GEMINI_API_KEY",
        "DEEPTUTOR_GEMINI_TTS_PILOT",
        "DEEPTUTOR_GEMINI_TTS_PILOT_BUDGET_USD",
    )
    for label, names in (("Azure", azure), ("Google", google)):
        print(f"  {label}:")
        for name in names:
            print(f"    {name}: {_presence(name)}")
    print()
    print("  Set the variables for whichever half you intend to run, in the shell that")
    print("  will run it, then re-run. `--plan-only` contacts nothing and needs no key.")


async def _list_voices(args: argparse.Namespace) -> int:
    """Query the provider's own voice catalogue: one GET, no synthesis, no charge."""

    findings = await gem.list_voices(language_code=args.voice_language)
    print("Gemini voice catalogue — one GET, nothing synthesised, nothing charged")
    print()
    print(f"  endpoint: {findings['endpoint']}")
    print(f"  filter:   language_code={findings['query']['language_code'] or '(none)'}")
    print()
    if not findings["attempted"]:
        print(f"  not queried · {findings['reason_key']}: {findings['detail']}")
        print()
        print("  The key is absent from this process, so the catalogue was not contacted.")
        print("  Run this in the session that holds GEMINI_API_KEY.")
        return 2
    if not findings["available"]:
        print(f"  query failed · {findings['reason_key']}: {findings['detail']}")
        return 2
    print(f"  {findings['count']} voices returned")
    for entry in findings["entries"][:40]:
        label = entry["name"] or entry["voice_id"]
        print(f"    {label:<22} {entry['language_code']:<10} {entry['accent']}")
    print()
    if findings["persian_matches"]:
        print("  Iranian Persian matches: " + ", ".join(findings["persian_matches"]))
        print("  Select one with DEEPTUTOR_GEMINI_TTS_VOICE before the live run.")
    else:
        print("  No voice in the catalogue reports the requested language, so the")
        print("  documented prebuilt default remains the only recorded option.")
    print()
    print(f"  {findings['prebuilt_list_note']}")
    return 0


async def _run(args: argparse.Namespace) -> int:
    plan = bench.plan_benchmark()
    _print_plan(plan, args.only)
    _report_preserved(args.only, args.output_dir)

    if args.plan_only:
        print("Plan only: no request was made and nothing was charged.")
        return 0

    try:
        manifest = await bench.run_benchmark(
            output_dir=args.output_dir,
            gap_seconds=args.gap_seconds,
            local_rehearsal=args.local_rehearsal,
            only=args.only,
        )
    except bench.BenchmarkBlocked as exc:
        print(f"Refused before any request: {exc.reason_key} — {exc}")
        return 2

    totals = manifest["totals"]
    this_run = manifest.get("this_run") or {}
    directory = Path(manifest["directory"])
    print(
        f"  selection: {manifest.get('selection')} · "
        f"this run made {this_run.get('requests_made')} provider calls "
        f"(planned {this_run.get('planned_requests')}) and generated "
        f"{this_run.get('clips_generated')} clips"
    )
    print(
        f"  artefact now holds: {manifest['requests_made']} calls · "
        f"{manifest['files_written']} files · "
        f"audio: {totals['audio_seconds']}s · "
        f"estimated spend: ${totals['cost_usd']}"
    )
    if this_run.get("carried_forward_clips"):
        print(
            f"  carried forward untouched: {this_run['carried_forward_clips']} clips "
            f"({', '.join(this_run.get('carried_forward_variants') or [])})"
        )
    for entry in manifest["still_open"]:
        print(
            f"  not generated · {entry['variant_id']}: {entry['reason_key']} "
            f"({entry['cases_missing']} cases)"
        )
    print()
    print(f"  index:    {directory / 'index.html'}")
    print(f"  manifest: {directory / 'manifest.json'}")
    print()
    print("  Listen to every clip, then fill in 'human_review' in the manifest by hand.")
    print("  Nothing in this tool scores the voice: automated checks can prove a file is")
    print("  decodable audio, never that the Persian sounds Iranian or that an English")
    print("  term is pronounced correctly.")
    if args.json:
        print()
        print(
            json.dumps(
                {key: manifest[key] for key in ("totals", "spent_usd", "still_open")},
                ensure_ascii=False,
                indent=2,
            )
        )

    # Decided on *this run's* calls, not the artifact's: a merged artifact always
    # holds the preserved half's calls, and using that total would report success for
    # an invocation that sent nothing at all.
    if not this_run.get("requests_made"):
        print()
        _report_blockers()
        return 2
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="Print the recalculated plan and cost, then exit. Contacts nothing.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Where to write the audio, manifest and index (default: a temp dir).",
    )
    parser.add_argument(
        "--gap-seconds",
        type=float,
        default=None,
        help=f"Pause inserted at each language switch in the segmented "
        f"variant (default {bench.assembly.AUDIO_GAP_SECONDS}).",
    )
    parser.add_argument(
        "--local-rehearsal",
        action="store_true",
        help="Allow the segmented join on a non-redistributable FFmpeg build. "
        "Private listening artifacts only; never for distribution.",
    )
    parser.add_argument(
        "--only",
        choices=bench.SELECTIONS,
        default=bench.SELECTION_ALL,
        help="Which provider half to run. 'gemini' makes no Azure request "
        "and preserves the Azure clips already present; 'azure' does "
        "the reverse. Default: all (refused into a non-empty "
        "artifact, so nothing already billed is overwritten).",
    )
    parser.add_argument(
        "--list-voices",
        action="store_true",
        help="Query the provider's documented voice catalogue and exit. "
        "One GET: it synthesises nothing and costs nothing.",
    )
    parser.add_argument(
        "--voice-language",
        default=gem.PERSIAN_LANGUAGE_CODE,
        help=f"Language filter for --list-voices (default {gem.PERSIAN_LANGUAGE_CODE}).",
    )
    parser.add_argument("--json", action="store_true", help="Also print totals as JSON.")
    args = parser.parse_args()
    if args.list_voices:
        return asyncio.run(_list_voices(args))
    if args.gap_seconds is None:
        args.gap_seconds = bench.assembly.AUDIO_GAP_SECONDS
    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
