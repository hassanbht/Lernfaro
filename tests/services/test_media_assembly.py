"""Media assembly: what counts as a video, and what refuses to pretend.

FFmpeg is not installed on every machine that runs these tests, so the suite is
split along that line honestly:

* the *judgement* — does this container hold a video stream, an audio stream and
  a duration? — is tested directly on ``ffprobe`` output, with no subprocess;
* the *refusal* when the tool is missing is tested for real;
* the encode path itself is **not** exercised here. It needs FFmpeg, and a test
  that skipped itself would not tell anyone whether the argv is right.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deeptutor.services.media import assembly


def _probe_document(*, video=True, audio=True, duration="12.5", video_frames=75) -> str:
    streams = []
    if video:
        streams.append({"codec_type": "video", "codec_name": "h264", "nb_frames": video_frames})
    if audio:
        streams.append({"codec_type": "audio", "codec_name": "aac"})
    return json.dumps(
        {
            "streams": streams,
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": duration},
        }
    )


def test_a_real_container_passes_validation_judgement():
    described = assembly.parse_probe_output(_probe_document())

    assert described["problems"] == []
    assert described["video_streams"] == 1
    assert described["audio_streams"] == 1
    assert described["duration_seconds"] == 12.5
    assert described["container"].startswith("mov,mp4")


def test_a_silent_file_is_not_a_lesson_video():
    described = assembly.parse_probe_output(_probe_document(audio=False))

    assert described["problems"] == ["The file has no audio stream."]


def test_a_cover_image_does_not_count_as_a_video_stream():
    described = assembly.parse_probe_output(_probe_document(video_frames=1))

    assert "The file has no video stream." in described["problems"]


def test_a_file_with_no_duration_is_refused():
    described = assembly.parse_probe_output(_probe_document(duration="0"))

    assert "The file reports no duration." in described["problems"]


def test_unreadable_metadata_is_refused_rather_than_guessed():
    with pytest.raises(assembly.MediaValidationError):
        assembly.parse_probe_output("not json at all")


def test_probing_reports_both_required_tools():
    report = assembly.probe_tools().as_dict()

    # The report also carries the identified build and the codec plan, because a
    # deployment can have both binaries and still be unable to encode.
    assert {"available", "missing", "ffmpeg", "ffprobe"} <= set(report)
    assert {"source", "build", "codec", "codec_blocked"} <= set(report)
    assert report["available"] == (not report["missing"])
    for name in report["missing"]:
        assert name in {assembly.TOOL_FFMPEG, assembly.TOOL_FFPROBE}


def test_validation_refuses_without_the_tools(tmp_path):
    target = tmp_path / "clip.mp4"
    target.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    with pytest.raises(assembly.MediaToolUnavailable) as caught:
        assembly.validate_artifact(
            target, expected_seconds=10, tools=assembly.MediaTools(ffmpeg=None, ffprobe=None)
        )
    assert set(caught.value.missing) == {"ffmpeg", "ffprobe"}


def test_assembly_refuses_without_the_tools(tmp_path):
    scene = assembly.SceneAsset(
        scene_id="seg_01",
        still=tmp_path / "still.png",
        narration=tmp_path / "line.wav",
        seconds=10,
    )

    with pytest.raises(assembly.MediaToolUnavailable):
        import asyncio

        asyncio.run(
            assembly.assemble(
                [scene], target=tmp_path / "out.mp4", tools=assembly.MediaTools(None, None)
            )
        )


def test_assembly_refuses_a_scene_that_was_never_prepared(tmp_path):
    fake_tool = str(tmp_path / "fake-ffmpeg")
    Path(fake_tool).write_text("", encoding="utf-8")
    tools = assembly.MediaTools(ffmpeg=fake_tool, ffprobe=fake_tool)
    scene = assembly.SceneAsset(
        scene_id="seg_01", still=None, narration=tmp_path / "line.wav", seconds=10
    )

    import asyncio

    with pytest.raises(assembly.MediaAssemblyError) as caught:
        asyncio.run(assembly.assemble([scene], target=tmp_path / "out.mp4", tools=tools))
    assert "no prepared image" in str(caught.value)


def test_assembly_refuses_an_empty_scene_list(tmp_path):
    fake_tool = str(tmp_path / "fake-ffmpeg")
    Path(fake_tool).write_text("", encoding="utf-8")
    tools = assembly.MediaTools(ffmpeg=fake_tool, ffprobe=fake_tool)

    import asyncio

    with pytest.raises(assembly.MediaAssemblyError):
        asyncio.run(assembly.assemble([], target=tmp_path / "out.mp4", tools=tools))
