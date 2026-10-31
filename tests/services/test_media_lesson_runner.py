"""The narrated lesson pipeline: every scene spoken, drawn, encoded, validated.

These tests exercise the orchestration without a provider and without FFmpeg —
which is exactly how the runner is built: the TTS service, the image service and
:func:`assemble` are injected callables. What is *real* here is the decision
logic: which scenes may be rendered, in what order the gates run, what a provider
may return, and what a ``ready`` result is allowed to claim.

The one thing these tests deliberately do **not** prove is that FFmpeg encodes a
correct video; ``assemble`` is replaced by a double, so a passing test says the
runner asked it for the right scenes and published only its validated output.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest

from deeptutor.services.media import assembly
from deeptutor.services.media.lesson_runner import (
    NARRATION_PADDING_SECONDS,
    LessonBlocked,
    LessonQuote,
    run_lesson_job,
    scene_requests,
    synchronised_seconds,
)
from tests.fixtures.synthetic_media import mp4_bytes, mp3_bytes, png_bytes, wav_bytes

def _close(actual, expected, tol: float = 1e-6) -> bool:
    """Float comparison with an explicit tolerance, so no plugin is required."""

    return actual is not None and abs(float(actual) - float(expected)) <= tol


READY = {
    "narration": {"configured": True, "approved": True, "provider": "test-tts", "model": "voice"},
    "visuals": {"configured": True, "approved": True, "provider": "test-img", "model": "image"},
    "assembly": {"available": True, "missing": [], "ffmpeg": True, "ffprobe": True},
}


def _verified_build():
    """An LGPL build advertising VP9 and Opus.

    The runner checks the encoder licence before it spends anything, so a tool
    double without an identified build would be blocked — correctly. This is the
    smallest build that a deployment able to encode would report.
    """

    from deeptutor.services.media import ffmpeg_build

    return ffmpeg_build.build_from_outputs(
        ffmpeg="/usr/bin/ffmpeg",
        ffprobe="/usr/bin/ffprobe",
        version_output="ffmpeg version n9.0\nconfiguration: --enable-version3 --enable-libvpx --enable-libopus\n",
        license_output="GNU Lesser General Public License version 3",
        encoder_output=" V....D libvpx-vp9  VP9\n A....D libopus  Opus\n",
    )


TOOLS = assembly.MediaTools(
    ffmpeg="/usr/bin/ffmpeg", ffprobe="/usr/bin/ffprobe", build=_verified_build()
)
QUOTE = LessonQuote(
    currency="USD", narration_usd_per_second=0.0001, visuals_usd_per_scene=0.01
)


def _segments(*, count: int = 2, support: str = "supported", seconds: float = 8.0):
    return [
        {
            "segment_id": f"s{index + 1}",
            "narration": f"Scene {index + 1} narrates the passage that supports it.",
            "visual_direction": "structureSketch",
            "estimated_seconds": seconds,
            "support": support,
            "sources": [{"source_sid": f"src-{index + 1}", "quote": "passage"}],
        }
        for index in range(count)
    ]


class Recorder:
    """Counts provider calls: a gate that refuses must not reach a paid stage."""

    def __init__(self, *, audio=None, image=None, error=None):
        self.audio = audio if audio is not None else wav_bytes(seconds=3)
        self.image = image if image is not None else png_bytes()
        self.error = error
        self.spoken: list[str] = []
        self.drawn: list[str] = []

    async def speak(self, text: str) -> tuple[bytes, str]:
        self.spoken.append(text)
        if self.error is not None:
            raise self.error
        return self.audio, "audio/wav"

    async def illustrate(self, prompt: str) -> tuple[bytes, str]:
        self.drawn.append(prompt)
        if self.error is not None:
            raise self.error
        return self.image, "image/png"


def _assembler(seen: list[list], *, fail: str = "") -> object:
    async def encode(scenes, *, target: Path, tools):
        seen.append([scene.scene_id for scene in scenes])
        if fail == "tool":
            raise assembly.MediaToolUnavailable(("ffmpeg",))
        if fail == "assembly":
            raise assembly.MediaAssemblyError("ffmpeg failed")
        if fail == "validation":
            raise assembly.MediaValidationError(["The file has no audio stream."])
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = mp4_bytes(seconds=sum(scene.seconds for scene in scenes))
        target.write_bytes(payload)
        return {
            "path": str(target),
            "size_bytes": len(payload),
            "duration_seconds": sum(scene.seconds for scene in scenes),
            "video_streams": 1,
            "audio_streams": 1,
            "container": "mov,mp4",
            "validation_level": "ffprobe",
            "streams_verified": True,
            "track_count": 2,
        }

    return encode


def _run(tmp_path: Path, *, plan=None, readiness=None, quote=None, recorder=None, **kwargs):
    recorder = recorder or Recorder()
    seen: list[list] = []
    outcome = asyncio.run(
        run_lesson_job(
            plan=plan or {"segments": _segments()},
            target=tmp_path / "video.mp4",
            readiness=READY if readiness is None else readiness,
            quote=QUOTE if quote is None else quote,
            narration=recorder.speak,
            visuals=recorder.illustrate,
            assemble_fn=kwargs.pop("assemble_fn", _assembler(seen)),
            tools=kwargs.pop("tools", TOOLS),
            **kwargs,
        )
    )
    return outcome, recorder, seen


# --- The happy path -------------------------------------------------------


def test_every_scene_is_spoken_drawn_and_assembled_in_order(tmp_path):
    outcome, recorder, seen = _run(tmp_path)

    assert outcome.status == "ready", outcome.detail
    assert outcome.clip_only is False
    assert len(recorder.spoken) == 2
    assert len(recorder.drawn) == 2
    assert seen == [["s1", "s2"]]
    artifact = outcome.artifact
    assert artifact is not None
    assert artifact["kind"] == "lesson"
    assert artifact["clip_only"] is False
    assert artifact["scene_count"] == 2
    assert _close(artifact["duration_seconds"], 6.8)
    assert artifact["size_bytes"] > 0
    assert len(artifact["sha256"]) == 64
    assert [scene["scene_id"] for scene in artifact["scenes"]] == ["s1", "s2"]
    for scene in artifact["scenes"]:
        assert scene["narration_source"] == "measured"
        assert _close(scene["narration_seconds"], 3.0)
        assert scene["narration_container"] == "wav"
        assert scene["still_format"] == "png"
        assert len(scene["narration_sha256"]) == 64


def test_the_artifact_checksum_matches_the_published_bytes(tmp_path):
    outcome, _recorder, _seen = _run(tmp_path)

    payload = (tmp_path / "video.mp4").read_bytes()
    assert outcome.artifact["sha256"] == hashlib.sha256(payload).hexdigest()
    assert outcome.artifact["size_bytes"] == len(payload)


def test_scene_assets_are_kept_beside_the_video(tmp_path):
    _run(tmp_path)

    scenes = tmp_path / "scenes"
    assert (scenes / "s1.wav").is_file()
    assert (scenes / "s1.png").is_file()
    assert (scenes / "s2.wav").is_file()
    assert (scenes / "s2.png").is_file()


def test_narration_longer_than_the_plan_extends_the_scene(tmp_path):
    plan = {"segments": _segments(count=1, seconds=5.0)}
    outcome, _recorder, _seen = _run(
        tmp_path, plan=plan, recorder=Recorder(audio=wav_bytes(seconds=9.5))
    )

    scene = outcome.artifact["scenes"][0]
    assert _close(scene["seconds"], 9.9)
    assert _close(scene["planned_seconds"], 5.0)


def test_unmeasured_audio_falls_back_to_the_planned_duration_and_says_so(tmp_path):
    plan = {"segments": _segments(count=1, seconds=7.0)}
    outcome, _recorder, _seen = _run(
        tmp_path, plan=plan, recorder=Recorder(audio=b"OggS" + b"\x00" * 64)
    )

    scene = outcome.artifact["scenes"][0]
    assert scene["narration_source"] == "planned"
    assert scene["narration_seconds"] is None
    assert _close(scene["seconds"], 7.0)


def test_an_mp3_narration_reports_a_measured_duration(tmp_path):
    plan = {"segments": _segments(count=1, seconds=1.0)}
    outcome, _recorder, _seen = _run(
        tmp_path, plan=plan, recorder=Recorder(audio=mp3_bytes(frames=38))
    )

    scene = outcome.artifact["scenes"][0]
    assert scene["narration_container"] == "mp3"
    assert scene["narration_source"] == "measured"
    assert 0.9 <= scene["narration_seconds"] <= 1.1
    assert _close(scene["seconds"], scene["narration_seconds"] + 0.4, tol=0.01)


def test_a_stale_scene_directory_is_not_reused(tmp_path):
    stale = tmp_path / "scenes"
    stale.mkdir()
    (stale / "leftover.png").write_bytes(b"old")

    _run(tmp_path, plan={"segments": _segments(count=1)})

    assert not (stale / "leftover.png").exists()
    assert (stale / "s1.png").is_file()


# --- Gates that refuse before anything is bought --------------------------


def test_missing_assembly_tools_stop_before_any_provider_is_called(tmp_path):
    readiness = {**READY, "assembly": {"available": False, "missing": ["ffmpeg"], "ffmpeg": False}}
    recorder = Recorder()
    outcome, recorder, seen = _run(tmp_path, readiness=readiness, recorder=recorder)

    assert outcome.status == "blocked"
    assert outcome.reason_key == "toolMissing"
    assert recorder.spoken == [] and recorder.drawn == []
    assert seen == []
    assert not (tmp_path / "video.mp4").exists()


def test_an_unconfigured_narration_provider_blocks(tmp_path):
    readiness = {**READY, "narration": {"configured": False, "approved": False}}
    outcome, recorder, _seen = _run(tmp_path, readiness=readiness)

    assert outcome.status == "blocked"
    assert outcome.reason_key == "narrationProviderNotConfigured"
    assert recorder.spoken == []


def test_an_unapproved_visual_provider_blocks(tmp_path):
    readiness = {**READY, "visuals": {"configured": True, "approved": False, "provider": "x"}}
    outcome, recorder, _seen = _run(tmp_path, readiness=readiness)

    assert outcome.status == "blocked"
    assert outcome.reason_key == "visualsProviderNotApproved"
    assert recorder.drawn == []


def test_unpriced_narration_and_stills_block_a_paid_run(tmp_path):
    outcome, recorder, _seen = _run(tmp_path, quote=LessonQuote(currency="USD"))

    assert outcome.status == "blocked"
    assert outcome.reason_key == "priceUnverified"
    assert outcome.estimate["priced"] is False
    assert recorder.spoken == []


def test_a_quote_over_the_ceiling_blocks(tmp_path):
    plan = {"segments": _segments(count=2, seconds=60.0)}
    outcome, recorder, _seen = _run(tmp_path, plan=plan, max_cost_usd=0.02)

    assert outcome.status == "blocked"
    assert outcome.reason_key == "budgetExceeded"
    assert outcome.estimate["estimated_total"] > 0.02
    assert recorder.spoken == []


def test_a_scene_without_a_supported_passage_refuses_the_whole_lesson(tmp_path):
    plan = {"segments": _segments(count=2)}
    plan["segments"][1]["support"] = "unsupported"
    recorder = Recorder()
    outcome, recorder, seen = _run(tmp_path, plan=plan, recorder=recorder)

    assert outcome.status == "blocked"
    assert outcome.reason_key == "sceneUnsupported"
    assert recorder.spoken == [] and seen == []


def test_a_plan_with_no_scenes_blocks(tmp_path):
    outcome, recorder, _seen = _run(tmp_path, plan={"segments": []})

    assert outcome.status == "blocked"
    assert outcome.reason_key == "noGroundedScene"
    assert recorder.spoken == []


def test_too_many_scenes_blocks(tmp_path):
    outcome, recorder, _seen = _run(tmp_path, plan={"segments": _segments(count=9)})

    assert outcome.status == "blocked"
    assert outcome.reason_key == "sceneLimitExceeded"
    assert recorder.spoken == []


# --- Provider output that cannot be used ----------------------------------


def test_narration_that_is_not_audio_fails_and_removes_partial_assets(tmp_path):
    outcome, _recorder, seen = _run(tmp_path, recorder=Recorder(audio=b"definitely not audio"))

    assert outcome.status == "failed"
    assert outcome.reason_key == "narrationInvalid"
    assert seen == []
    assert not (tmp_path / "scenes").exists()
    assert not (tmp_path / "video.mp4").exists()


def test_an_image_that_is_not_an_image_fails_and_removes_partial_assets(tmp_path):
    outcome, _recorder, seen = _run(tmp_path, recorder=Recorder(image=b"%PDF-1.7 not an image"))

    assert outcome.status == "failed"
    assert outcome.reason_key == "visualInvalid"
    assert seen == []
    assert not (tmp_path / "scenes").exists()


def test_a_provider_error_is_reported_as_a_failed_stage(tmp_path):
    outcome, _recorder, _seen = _run(
        tmp_path, recorder=Recorder(error=RuntimeError("provider said no"))
    )

    assert outcome.status == "failed"
    assert outcome.reason_key == "narrationFailed"
    assert "provider said no" in outcome.detail


def test_assembly_failure_publishes_nothing(tmp_path):
    outcome, _recorder, _seen = _run(tmp_path, assemble_fn=_assembler([], fail="assembly"))

    assert outcome.status == "failed"
    assert outcome.reason_key == "assemblyFailed"
    assert not (tmp_path / "video.mp4").exists()
    assert not (tmp_path / "scenes").exists()


def test_validation_failure_publishes_nothing(tmp_path):
    outcome, _recorder, _seen = _run(tmp_path, assemble_fn=_assembler([], fail="validation"))

    assert outcome.status == "failed"
    assert outcome.reason_key == "assemblyFailed"
    assert not (tmp_path / "video.mp4").exists()


def test_tools_disappearing_mid_run_blocks_rather_than_fails(tmp_path):
    outcome, _recorder, _seen = _run(tmp_path, assemble_fn=_assembler([], fail="tool"))

    assert outcome.status == "blocked"
    assert outcome.reason_key == "toolMissing"
    assert not (tmp_path / "video.mp4").exists()


def test_an_assembler_that_returns_nothing_is_not_a_success(tmp_path):
    async def silent(scenes, *, target, tools):
        return {}

    outcome, _recorder, _seen = _run(tmp_path, assemble_fn=silent)

    assert outcome.status == "failed"
    assert outcome.reason_key == "assemblyFailed"


# --- Pure helpers ---------------------------------------------------------


def test_scene_requests_are_ordered_and_bounded():
    requests = scene_requests({"segments": _segments(count=3)})

    assert [request.scene_id for request in requests] == ["s1", "s2", "s3"]
    assert requests[0].source_ids == ("src-1",)
    assert "No text, no letters, no captions" in requests[0].visual_prompt


def test_scene_requests_refuse_a_missing_narration():
    plan = {"segments": _segments(count=1)}
    plan["segments"][0]["narration"] = ""

    with pytest.raises(LessonBlocked) as raised:
        scene_requests(plan)
    assert raised.value.reason_key == "sceneUnsupported"


def test_a_measured_scene_follows_its_narration_not_the_estimate():
    # The estimate said 8s; the audio is 3s. Holding the frame for 8s would leave
    # five seconds of silence on screen.
    assert _close(synchronised_seconds(8, 3), 3.4)
    assert _close(synchronised_seconds(8, 12), 12.4)
    # One second is the floor even for a single spoken word.
    assert _close(synchronised_seconds(0, 0), 1.0)
    # Without a measurement the estimate is the only number there is.
    assert _close(synchronised_seconds(8, None), 8)
    assert _close(synchronised_seconds(0, None), 1)
    assert _close(synchronised_seconds(900, None), assembly.MAX_SCENE_SECONDS)
