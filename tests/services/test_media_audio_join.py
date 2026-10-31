"""Joining narration spans into one clip, and the licence gate around it.

The command construction and the probe parsing are tested without FFmpeg. The
tests that actually run a join are skipped when no usable FFmpeg is installed, and
they are the only ones in this project that execute the encoder — so they are also
the tests that prove the argv is real rather than plausible.

They also exercise the licence gate honestly. On a machine whose FFmpeg is a GPL
build (this development checkout is one), the default path must refuse, and the
explicit local-rehearsal path must say in its result that the build is not the one
the product may ship with.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import shutil
import subprocess

import pytest

from deeptutor.services.media import assembly
from deeptutor.services.media.assets import audio_duration_seconds, sniff_audio


def _clip(directory: pathlib.Path, name: str, seconds: float, frequency: int = 440) -> pathlib.Path:
    """A real, short MPEG clip produced by FFmpeg itself."""

    target = directory / f"{name}.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={frequency}:duration={seconds}:sample_rate=24000",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "48k",
            "-ac",
            "1",
            str(target),
        ],
        check=True,
        timeout=60,
    )
    return target


def _clip_with_seconds(directory: pathlib.Path, name: str, seconds: float) -> assembly.AudioClip:
    path = _clip(directory, name, seconds)
    measured, _container = audio_duration_seconds(path.read_bytes())
    return assembly.AudioClip(path=path, label=name, seconds=measured)


def _require_ffmpeg():
    tools = assembly.probe_tools()
    if not tools.available or tools.build is None:
        pytest.skip("no usable ffmpeg/ffprobe pair is installed here")
    return tools


def _build(encoders: str) -> object:
    from deeptutor.services.media.ffmpeg_build import build_from_outputs

    return build_from_outputs(
        ffmpeg="ffmpeg",
        ffprobe="ffprobe",
        version_output="ffmpeg version 7.0\nconfiguration: --enable-version3\n",
        license_output="GNU Lesser General Public License version 3",
        encoder_output=encoders,
    )


ENCODER_ROW = " A....D libopus              libopus Opus\n A....D libvorbis            libvorbis\n A....D pcm_s16le            PCM signed 16-bit little-endian\n"


# --------------------------------------------------------------------------- #
# The command, without running it
# --------------------------------------------------------------------------- #


def test_the_join_command_resamples_rewinds_and_separates_every_span():
    plan = assembly.choose_audio_plan(_build(ENCODER_ROW))
    argv = assembly.build_audio_join_command(
        ffmpeg="ffmpeg",
        clips=[
            assembly.AudioClip(path=pathlib.Path("a.mp3"), seconds=1.0),
            assembly.AudioClip(path=pathlib.Path("b.mp3"), seconds=1.0),
            assembly.AudioClip(path=pathlib.Path("c.mp3"), seconds=1.0),
        ],
        plan=plan,
        gap_seconds=0.25,
        output=pathlib.Path("out.ogg"),
    )

    graph = argv[argv.index("-filter_complex") + 1]

    # Every input is resampled to one rate/format/layout and rewound, because
    # concat refuses a segment that disagrees or that does not start at zero.
    assert graph.count("aresample=48000") == 3
    assert graph.count("aformat=sample_fmts=fltp:channel_layouts=mono") == 3
    assert graph.count("asetpts=PTS-STARTPTS") == 5  # three spans plus two gaps
    # A gap after every span but the last.
    assert graph.count("anullsrc=r=48000:cl=mono") == 2
    assert graph.count("atrim=duration=0.250") == 2
    # The order the spans are concatenated in is the order they were planned in.
    assert "[c0][g0][c1][g1][c2]concat=n=5:v=0:a=1" in graph
    assert "loudnorm=I=-16:TP=-1.5:LRA=11" in graph
    assert argv[argv.index("-c:a") + 1] == "libopus"
    assert argv[-1] == "out.ogg"


def test_normalisation_can_be_switched_off_and_the_label_follows():
    plan = assembly.choose_audio_plan(_build(ENCODER_ROW))
    argv = assembly.build_audio_join_command(
        ffmpeg="ffmpeg",
        clips=[assembly.AudioClip(path=pathlib.Path("a.mp3"), seconds=1.0)],
        plan=plan,
        gap_seconds=0.25,
        output=pathlib.Path("out.ogg"),
        normalize_loudness=False,
    )

    graph = argv[argv.index("-filter_complex") + 1]

    assert "loudnorm" not in graph
    assert "anullsrc" not in graph
    assert "concat=n=1:v=0:a=1" in graph
    assert argv[argv.index("-map") + 1] == "[joined]"


def test_a_single_span_needs_no_gap():
    plan = assembly.choose_audio_plan(_build(ENCODER_ROW))
    argv = assembly.build_audio_join_command(
        ffmpeg="ffmpeg",
        clips=[assembly.AudioClip(path=pathlib.Path("a.mp3"), seconds=1.0)],
        plan=plan,
        gap_seconds=0.25,
        output=pathlib.Path("out.ogg"),
    )

    assert "anullsrc" not in argv[argv.index("-filter_complex") + 1]


# --------------------------------------------------------------------------- #
# Plan selection
# --------------------------------------------------------------------------- #


def test_opus_is_preferred_when_the_build_has_it():
    plan = assembly.choose_audio_plan(_build(ENCODER_ROW))

    assert plan.encoder == "libopus"
    assert plan.extension == "ogg"


def test_a_build_without_opus_falls_back_to_uncompressed_pcm():
    plan = assembly.choose_audio_plan(
        _build(" A....D pcm_s16le            PCM signed 16-bit little-endian\n")
    )

    assert plan.encoder == "pcm_s16le"
    assert plan.muxer == "wav"


def test_a_build_with_no_usable_audio_encoder_is_refused():
    with pytest.raises(assembly.MediaAssemblyError):
        assembly.choose_audio_plan(_build(" V....D libx264              H.264\n"))


# --------------------------------------------------------------------------- #
# Probe parsing
# --------------------------------------------------------------------------- #


def test_a_valid_audio_document_passes():
    document = json.dumps(
        {
            "streams": [
                {"codec_type": "audio", "codec_name": "opus", "sample_rate": "48000", "channels": 1}
            ],
            "format": {"duration": "2.5", "format_name": "ogg"},
        }
    )

    described = assembly.parse_audio_probe_output(document)

    assert described["problems"] == []
    assert described["audio_streams"] == 1
    assert described["duration_seconds"] == 2.5
    assert described["container"] == "ogg"


def test_a_file_with_no_audio_stream_is_refused():
    document = json.dumps(
        {"streams": [{"codec_type": "video", "codec_name": "vp9"}], "format": {"duration": "2.5"}}
    )

    described = assembly.parse_audio_probe_output(document)

    assert "The file has no audio stream." in described["problems"]


def test_a_file_with_no_duration_is_refused():
    document = json.dumps({"streams": [{"codec_type": "audio"}], "format": {}})

    described = assembly.parse_audio_probe_output(document)

    assert "The file reports no duration." in described["problems"]


def test_unreadable_metadata_is_refused_rather_than_guessed():
    with pytest.raises(assembly.MediaValidationError):
        assembly.parse_audio_probe_output("not json at all")


# --------------------------------------------------------------------------- #
# Running a real join
# --------------------------------------------------------------------------- #


def test_a_real_join_produces_a_file_the_probe_calls_audio(tmp_path):
    tools = _require_ffmpeg()
    clips = [
        _clip_with_seconds(tmp_path, name, seconds)
        for name, seconds in (("a", 0.6), ("b", 0.4), ("c", 0.5))
    ]

    facts = asyncio.run(
        assembly.join_audio_segments(
            clips=clips,
            target=tmp_path / "joined.ogg",
            gap_seconds=0.25,
            tools=tools,
            local_rehearsal=True,
        )
    )

    target = pathlib.Path(facts["path"])

    assert target.is_file()
    assert facts["segments"] == 3
    assert facts["gap_seconds"] == 0.25
    assert facts["audio_streams"] == 1
    assert facts["validation_level"] == "ffprobe"
    assert sniff_audio(target.read_bytes()) == "ogg"
    # Two gaps were added between three spans.
    assert facts["expected_seconds"] > sum(clip.seconds for clip in clips)
    assert facts["duration_seconds"] > 0


def test_the_result_says_whether_the_build_may_ship_with_the_product(tmp_path):
    tools = _require_ffmpeg()
    clips = [_clip_with_seconds(tmp_path, "a", 0.4), _clip_with_seconds(tmp_path, "b", 0.4)]

    facts = asyncio.run(
        assembly.join_audio_segments(
            clips=clips, target=tmp_path / "joined.ogg", tools=tools, local_rehearsal=True
        )
    )

    assert facts["ffmpeg_license_key"] == tools.build.license_key
    assert facts["ffmpeg_redistributable"] == tools.build.redistributable
    assert facts["local_rehearsal"] == (not tools.build.redistributable)


def test_a_non_redistributable_build_is_refused_without_the_rehearsal_flag(tmp_path):
    tools = _require_ffmpeg()
    if tools.build.redistributable:
        pytest.skip("this machine's FFmpeg is redistributable, so there is nothing to refuse")
    clips = [_clip_with_seconds(tmp_path, "a", 0.4), _clip_with_seconds(tmp_path, "b", 0.4)]

    with pytest.raises(assembly.MediaAssemblyError) as caught:
        asyncio.run(
            assembly.join_audio_segments(clips=clips, target=tmp_path / "joined.ogg", tools=tools)
        )

    assert tools.build.license_key in str(caught.value)
    assert not (tmp_path / "joined.ogg").exists()


def test_a_failed_join_leaves_no_partial_file_behind(tmp_path):
    tools = _require_ffmpeg()
    good = _clip_with_seconds(tmp_path, "a", 0.4)
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"this is not audio at all")

    with pytest.raises(assembly.MediaAssemblyError):
        asyncio.run(
            assembly.join_audio_segments(
                clips=[good, assembly.AudioClip(path=broken, label="broken", seconds=1.0)],
                target=tmp_path / "joined.ogg",
                tools=tools,
                local_rehearsal=True,
            )
        )

    assert not (tmp_path / "joined.ogg").exists()
    assert [p.name for p in tmp_path.glob("*.part.*")] == []
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".joined")] == []


def test_the_join_refuses_an_empty_span_list(tmp_path):
    tools = _require_ffmpeg()

    with pytest.raises(assembly.MediaAssemblyError):
        asyncio.run(
            assembly.join_audio_segments(clips=[], target=tmp_path / "joined.ogg", tools=tools)
        )


def test_the_join_reports_a_missing_span_by_its_label(tmp_path):
    tools = _require_ffmpeg()
    good = _clip_with_seconds(tmp_path, "a", 0.4)

    with pytest.raises(assembly.MediaAssemblyError) as caught:
        asyncio.run(
            assembly.join_audio_segments(
                clips=[good, assembly.AudioClip(path=tmp_path / "gone.mp3", label="fa-IR:2")],
                target=tmp_path / "joined.ogg",
                tools=tools,
                local_rehearsal=True,
            )
        )

    assert "fa-IR:2" in str(caught.value)


def test_an_absurd_gap_is_refused(tmp_path):
    tools = _require_ffmpeg()
    good = _clip_with_seconds(tmp_path, "a", 0.4)

    with pytest.raises(assembly.MediaAssemblyError):
        asyncio.run(
            assembly.join_audio_segments(
                clips=[good], target=tmp_path / "joined.ogg", gap_seconds=30, tools=tools
            )
        )


# --------------------------------------------------------------------------- #
# Validation without the tools
# --------------------------------------------------------------------------- #


def test_validation_refuses_without_the_tools(tmp_path):
    empty = tmp_path / "nothing.ogg"

    with pytest.raises(assembly.MediaToolUnavailable):
        assembly.validate_audio_artifact(
            empty, tools=assembly.MediaTools(ffmpeg=None, ffprobe=None)
        )


def test_validation_refuses_a_missing_file(tmp_path):
    tools = _require_ffmpeg()

    with pytest.raises(assembly.MediaValidationError):
        assembly.validate_audio_artifact(tmp_path / "absent.ogg", tools=tools)


def test_validation_refuses_an_empty_file(tmp_path):
    tools = _require_ffmpeg()
    empty = tmp_path / "empty.ogg"
    empty.write_bytes(b"")

    with pytest.raises(assembly.MediaValidationError):
        assembly.validate_audio_artifact(empty, tools=tools)


def test_the_join_refuses_when_the_configured_tools_are_incomplete(tmp_path):
    with pytest.raises(assembly.MediaToolUnavailable):
        asyncio.run(
            assembly.join_audio_segments(
                clips=[assembly.AudioClip(path=tmp_path / "a", seconds=1.0)],
                target=tmp_path / "out.ogg",
                tools=assembly.MediaTools(ffmpeg=shutil.which("ffmpeg"), ffprobe=None),
            )
        )
