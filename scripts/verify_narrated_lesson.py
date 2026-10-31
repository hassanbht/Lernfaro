"""Rehearse the narrated-lesson pipeline without spending anything.

This script runs the real pipeline — three grounded scenes, three locally
rendered diagrams, real FFmpeg encoding, real FFprobe stream validation — with a
deterministic stand-in voice instead of Azure Speech.

It exists so the *mechanics* can be proven on a machine with no speech
credential, and so the exact blocker can be named when a real narrated lesson
cannot be produced. It is explicit about what it is:

* the narrator is :class:`StubNarrationProvider`, which emits a tone, not speech;
* the artifact therefore records ``narration_synthetic: true`` and
  ``narration_provider: "stub"``;
* the printed verdict says **rehearsal**, never "narrated lesson produced".

Usage::

    python scripts/verify_narrated_lesson.py
    python scripts/verify_narrated_lesson.py --output-dir /tmp/rehearsal

Requires a licence-compatible FFmpeg. Point ``DEEPTUTOR_FFMPEG_DIR`` at one, or
the run will stop at the codec gate — which is the correct behaviour.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deeptutor.services.media import assembly
from deeptutor.services.media.lesson_runner import LessonQuote, run_lesson_job
from deeptutor.services.media.local_visuals import LocalSceneIllustrator
from deeptutor.services.narration.pricing import price_for
from deeptutor.services.narration.service import NarrationService, NarratorBinding
from deeptutor.services.narration.stub import StubNarrationProvider

#: A synthetic Persian lesson about fractions. No book, no learner, no person.
LESSON_TITLE = "کسرها: مفهوم، مقایسه و جمع"
PLAN = {
    "segments": [
        {
            "segment_id": "s1",
            "narration": (
                "در این درس، مفهوم کسر را با یک مثال ساده بررسی می‌کنیم. "
                "شکل را به قسمت‌های مساوی تقسیم می‌کنیم و تعداد قسمت‌های رنگ‌شده را می‌شماریم."
            ),
            "visual_direction": "diagramAndDefinition",
            "estimated_seconds": 9,
            "support": "supported",
            "sources": [{"source_sid": "src-fractions", "quote": "synthetic source paragraph"}],
        },
        {
            "segment_id": "s2",
            "narration": (
                "برای مقایسهٔ دو کسر با مخرج‌های نابرابر، ابتدا آن‌ها را هم‌مخرج می‌کنیم "
                "و سپس صورت‌ها را با هم مقایسه می‌کنیم."
            ),
            "visual_direction": "keyTermsList",
            "estimated_seconds": 10,
            "support": "supported",
            "sources": [{"source_sid": "src-fractions", "quote": "synthetic source paragraph"}],
        },
        {
            "segment_id": "s3",
            "narration": (
                "وقتی دو کسر را جمع می‌کنیم، اگر مخرج‌ها یکی باشند تنها صورت‌ها را جمع می‌کنیم. "
                "حاصل دو سوم به‌علاوهٔ یک چهارم، یازده دوازدهم است."
            ),
            "visual_direction": "workedExample",
            "estimated_seconds": 11,
            "support": "supported",
            "sources": [{"source_sid": "src-fractions", "quote": "synthetic source paragraph"}],
        },
    ],
    "source_summary": [{"name": "synthetic fractions note", "rights": "verified", "used": True}],
}


def _rehearsal_readiness() -> dict:
    """Readiness for a rehearsal: the real assembly probe, a declared stub voice.

    The narration entry is *not* a claim that Azure is approved. It says, in the
    record itself, that the voice for this run is the synthetic stub, so a
    reader cannot mistake the output for a real narrated lesson.
    """

    from deeptutor.services.media.readiness import probe

    report = dict(probe())
    report["narration"] = {
        "configured": True,
        "approved": True,
        "provider": "stub",
        "model": "stub-tone-v1",
        "kind": "stub",
        "reason_key": "",
        "detail": "Rehearsal only: a deterministic tone, not speech.",
    }
    return report


def _ffprobe_report(path: Path, tools: assembly.MediaTools) -> dict:
    """An independent second read of the published file."""

    argv = [
        str(tools.ffprobe),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    completed = subprocess.run(argv, capture_output=True, timeout=60, check=False)  # nosec B603
    if completed.returncode:
        return {"ok": False, "error": completed.stderr.decode(errors="replace")[:300]}
    document = json.loads(completed.stdout.decode(errors="replace") or "{}")
    streams = [
        {
            "type": stream.get("codec_type"),
            "codec": stream.get("codec_name"),
            "duration": stream.get("duration"),
        }
        for stream in document.get("streams") or []
        if isinstance(stream, dict)
    ]
    return {
        "ok": True,
        "format": (document.get("format") or {}).get("format_name"),
        "duration": (document.get("format") or {}).get("duration"),
        "streams": streams,
        "has_video": any(stream["type"] == "video" for stream in streams),
        "has_audio": any(stream["type"] == "audio" for stream in streams),
    }


async def rehearse(output_dir: Path) -> dict:
    tools = assembly.probe_tools()
    if not tools.available:
        return {
            "verdict": "blocked",
            "reason": "toolMissing",
            "detail": "FFmpeg and FFprobe are not available on this server.",
            "hint": "Set DEEPTUTOR_FFMPEG_DIR to a verified LGPL build's bin directory.",
        }
    try:
        plan = tools.codec_plan()
    except Exception as exc:  # noqa: BLE001 - the reason is the report
        return {
            "verdict": "blocked",
            "reason": getattr(exc, "reason_key", type(exc).__name__),
            "detail": getattr(exc, "detail", str(exc)),
            "build": tools.build.as_dict() if tools.build else None,
        }

    target = output_dir / "lesson-video" / "video.mp4"
    scene_rows = [
        {"scene_id": row["segment_id"], "visual_direction": row["visual_direction"]}
        for row in PLAN["segments"]
    ]
    narrator = NarrationService(StubNarrationProvider(), cache=None, budget=None).narrator(
        NarratorBinding(locale="fa-IR", voice="fa-IR-DilaraNeural", output_format="wav")
    )
    price = price_for("azure_speech")
    quote = LessonQuote(
        currency="USD",
        narration_usd_per_character=price.usd_per_million_characters / 1_000_000,
        visuals_usd_per_scene=0.0,
    )

    outcome = await run_lesson_job(
        plan=PLAN,
        target=target,
        readiness=_rehearsal_readiness(),
        quote=quote,
        narration=narrator,
        visuals=LocalSceneIllustrator(scene_rows),
        tools=tools,
        max_cost_usd=0.05,
    )

    published = Path(str((outcome.artifact or {}).get("path") or ""))
    if not published.is_file() and outcome.artifact:
        published = target.with_name(str(outcome.artifact.get("filename") or target.name))

    report = {
        "verdict": "rehearsal-ready" if outcome.ok else outcome.status,
        "reason_key": outcome.reason_key,
        "detail": outcome.detail,
        "build": tools.build.as_dict() if tools.build else None,
        "codec_plan": plan.as_dict(),
        "estimate": outcome.estimate,
        "artifact": outcome.artifact,
        "scenes": [record.as_dict() for record in outcome.scenes],
        "file": str(published) if published.is_file() else "",
        "ffprobe": _ffprobe_report(published, tools) if published.is_file() else None,
        "narrated_lesson": False,
        "note": (
            "The narration in this run is a deterministic stub tone. The mechanics "
            "(scene order, diagram rendering, encode, stream validation) are real; the "
            "voice is not. A narrated lesson requires the Azure pilot."
        ),
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Where to write the rehearsal (default: a fresh temporary directory).",
    )
    parser.add_argument("--keep", action="store_true", help="Keep the temporary directory.")
    args = parser.parse_args()

    created = args.output_dir is None
    output_dir = args.output_dir or Path(tempfile.mkdtemp(prefix="deeptutor-lesson-rehearsal-"))
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        report = asyncio.run(rehearse(output_dir))
        (output_dir / "rehearsal-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {k: report[k] for k in ("verdict", "reason_key", "detail", "file")},
                ensure_ascii=False,
                indent=2,
            )
        )
        if report.get("ffprobe"):
            print(json.dumps(report["ffprobe"], ensure_ascii=False, indent=2))
        print(f"report: {output_dir / 'rehearsal-report.json'}")
        return 0 if report["verdict"] == "rehearsal-ready" else 1
    finally:
        if created and not args.keep:
            # Keep the report path printable but leave nothing behind by default.
            shutil.rmtree(output_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
