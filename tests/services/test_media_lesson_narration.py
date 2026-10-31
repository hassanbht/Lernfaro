"""Three-scene orchestration with real local diagrams and a stand-in voice.

The assembler is doubled here so the test says nothing about FFmpeg — the
encode path has its own tests. What is real: the scene list, the diagram bytes,
the narration bytes, the ordering, the provenance recorded on the artifact, and
the refusal to publish when a stage did not happen.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from deeptutor.services.media import assembly, ffmpeg_build
from deeptutor.services.media.lesson_runner import LessonQuote, run_lesson_job
from deeptutor.services.media.local_visuals import LocalSceneIllustrator
from deeptutor.services.narration.service import NarrationService, NarratorBinding
from deeptutor.services.narration.stub import StubNarrationProvider

READY = {
    "narration": {"configured": True, "approved": True, "provider": "stub", "kind": "stub"},
    "visuals": {
        "configured": True,
        "approved": True,
        "provider": "local-abstract",
        "kind": "local",
    },
    "assembly": {"available": True, "missing": [], "ffmpeg": True, "ffprobe": True},
}


def _lgpl_build() -> ffmpeg_build.FFmpegBuild:
    """A build that advertises VP9 and Opus and no GPL component."""

    return ffmpeg_build.build_from_outputs(
        ffmpeg="/usr/bin/ffmpeg",
        ffprobe="/usr/bin/ffprobe",
        version_output="ffmpeg version n9.0\nconfiguration: --enable-version3 --enable-libvpx --enable-libopus\n",
        license_output="GNU Lesser General Public License version 3",
        encoder_output=" V....D libvpx-vp9  VP9\n A....D libopus  Opus\n",
    )


TOOLS = assembly.MediaTools(
    ffmpeg="/usr/bin/ffmpeg", ffprobe="/usr/bin/ffprobe", build=_lgpl_build()
)
QUOTE = LessonQuote(currency="USD", narration_usd_per_character=0.000015, visuals_usd_per_scene=0.0)


def _plan(count: int = 3) -> dict:
    return {
        "segments": [
            {
                "segment_id": f"s{index + 1}",
                "narration": f"صحنهٔ شمارهٔ {index + 1} این متن را روایت می‌کند.",
                "visual_direction": ["diagramAndDefinition", "keyTermsList", "workedExample"][
                    index % 3
                ],
                "estimated_seconds": 6,
                "support": "supported",
                "sources": [{"source_sid": "src-1", "quote": "passage"}],
            }
            for index in range(count)
        ]
    }


def _assembler(seen: list[list[str]], *, produce: bool = True):
    async def encode(scenes, *, target: Path, tools):
        seen.append([scene.scene_id for scene in scenes])
        if not produce:
            return {"path": str(target), "size_bytes": 0}
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 512
        target.write_bytes(payload)
        return {
            "path": str(target),
            "filename": target.name,
            "size_bytes": len(payload),
            "duration_seconds": sum(scene.seconds for scene in scenes),
            "validation_level": "ffprobe",
            "streams_verified": True,
            "video_codec": "libvpx-vp9",
            "audio_codec": "libopus",
            "container_name": "webm",
            "container": "matroska,webm",
        }

    return encode


def _run(tmp_path: Path, *, plan=None, assemble_fn=None, narration=None):
    scenes = [
        {"scene_id": row["segment_id"], "visual_direction": row["visual_direction"]}
        for row in (plan or _plan())["segments"]
    ]
    narrator = narration or NarrationService(
        StubNarrationProvider(), cache=None, budget=None
    ).narrator(NarratorBinding(locale="fa-IR", voice="fa-IR-DilaraNeural", output_format="wav"))
    seen: list[list[str]] = []
    outcome = asyncio.run(
        run_lesson_job(
            plan=plan or _plan(),
            target=tmp_path / "video.mp4",
            readiness=READY,
            quote=QUOTE,
            narration=narrator,
            visuals=LocalSceneIllustrator(scenes),
            assemble_fn=assemble_fn or _assembler(seen),
            tools=TOOLS,
        )
    )
    return outcome, seen


def test_three_scenes_are_spoken_drawn_and_assembled_in_order(tmp_path):
    outcome, seen = _run(tmp_path)

    assert outcome.status == "ready", outcome.detail
    assert seen == [["s1", "s2", "s3"]]
    assert outcome.artifact["scene_count"] == 3
    assert outcome.artifact["clip_only"] is False
    assert outcome.artifact["kind"] == "lesson"


def test_each_scene_gets_a_distinct_diagram(tmp_path):
    outcome, _ = _run(tmp_path)

    stills = [scene["still_sha256"] for scene in outcome.artifact["scenes"]]
    assert len(set(stills)) == 3


def test_the_artifact_records_the_voice_that_actually_spoke(tmp_path):
    outcome, _ = _run(tmp_path)

    assert outcome.artifact["narration_provider"] == "stub"
    assert outcome.artifact["narration_synthetic"] is True
    assert outcome.artifact["narration_voice"] == "fa-IR-DilaraNeural"
    assert outcome.artifact["visuals_provider"] == "local-abstract"


def test_the_estimate_is_priced_per_character_not_per_second(tmp_path):
    outcome, _ = _run(tmp_path)

    assert outcome.estimate["priced"] is True
    assert "narration_characters" in outcome.estimate["units"]
    assert outcome.estimate["estimated_total"] > 0


def test_a_measured_narration_sets_the_scene_duration(tmp_path):
    outcome, _ = _run(tmp_path)

    for scene in outcome.artifact["scenes"]:
        assert scene["narration_seconds"] is not None
        assert scene["seconds"] >= scene["narration_seconds"]


def test_an_assembler_that_produces_nothing_is_not_a_success(tmp_path):
    outcome, _ = _run(tmp_path, assemble_fn=_assembler([], produce=False))

    assert outcome.status == "failed"
    assert outcome.reason_key == "assemblyFailed"


def test_a_blocked_narration_stage_produces_no_file(tmp_path):
    seen: list[list[str]] = []
    outcome = asyncio.run(
        run_lesson_job(
            plan=_plan(),
            target=tmp_path / "video.mp4",
            readiness={
                **READY,
                "narration": {
                    "configured": False,
                    "approved": False,
                    "reason_key": "notConfigured",
                },
            },
            quote=QUOTE,
            assemble_fn=_assembler(seen),
            tools=TOOLS,
        )
    )

    assert outcome.status == "blocked"
    assert outcome.reason_key == "narrationProviderNotConfigured"
    assert seen == []
    assert not (tmp_path / "video.mp4").exists()


def test_a_scene_without_a_source_is_never_rendered(tmp_path):
    plan = _plan()
    plan["segments"][1]["support"] = "unsupported"

    outcome, seen = _run(tmp_path, plan=plan)

    assert outcome.status == "blocked"
    assert outcome.reason_key == "sceneUnsupported"
    assert seen == []
