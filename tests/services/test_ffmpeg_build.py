"""FFmpeg build identification and the codec licence gate.

The judgements are tested on *recorded* command output, so they run on a machine
with no FFmpeg at all. The installed binary is only inspected by the tests that
opt into it, and those tests skip rather than silently pass.
"""

from __future__ import annotations

import os

import pytest

from deeptutor.services.media import assembly, codec_policy, ffmpeg_build

GPL_VERSION = """ffmpeg version 2026-10-22-git-bf0e831606-essentials_build Copyright (c) 2000-2026
built with gcc 16.2.0
configuration: --enable-gpl --enable-version3 --enable-libx264 --enable-libx265 --enable-libvpx --enable-libopus
libavutil      61. 16.100 / 61. 16.100
"""

GPL_LICENSE = """ffmpeg is free software; you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation; either version 3 of the License, or
(at your option) any later version.
"""

LGPL_VERSION = """ffmpeg version n9.0.2-36-g6882969ce9 Copyright (c) 2000-2026
configuration: --enable-version3 --enable-shared --disable-libx264 --disable-libx265 --enable-libvpx --enable-libopus
"""

LGPL_LICENSE = """ffmpeg is free software; you can redistribute it and/or modify
it under the terms of the GNU Lesser General Public License as published by
the Free Software Foundation; either version 3 of the License, or
(at your option) any later version.
"""

ENCODERS = """
 V....D libvpx-vp9           libvpx VP9 (codec vp9)
 V....D libvpx               libvpx VP8 (codec vp8)
 A....D libopus              libopus Opus (codec opus)
"""

ENCODERS_WITH_X264 = ENCODERS + " V....D libx264              libx264 H.264 / AVC\n"


def _build(**overrides) -> ffmpeg_build.FFmpegBuild:
    defaults = dict(
        ffmpeg="/usr/bin/ffmpeg",
        ffprobe="/usr/bin/ffprobe",
        version_output=LGPL_VERSION,
        license_output=LGPL_LICENSE,
        encoder_output=ENCODERS,
    )
    defaults.update(overrides)
    return ffmpeg_build.build_from_outputs(**defaults)


# --- reading the binary ---------------------------------------------------


def test_version_and_configuration_are_read_from_the_banner():
    version, configuration = ffmpeg_build.parse_version_output(LGPL_VERSION)

    assert version.startswith("n9.0.2")
    assert "--enable-shared" in configuration


def test_license_banner_distinguishes_lgpl_from_gpl():
    assert "Lesser" in ffmpeg_build.parse_license_output(LGPL_LICENSE)
    gpl = ffmpeg_build.parse_license_output(GPL_LICENSE)
    assert "Lesser" not in gpl
    assert "General Public License" in gpl


def test_encoders_are_parsed_from_the_encoder_table():
    encoders = ffmpeg_build.parse_encoder_output(ENCODERS_WITH_X264)

    assert {"libvpx-vp9", "libopus", "libx264"} <= encoders


def test_a_gpl_build_is_identified_from_its_configuration():
    build = _build(version_output=GPL_VERSION, license_output=GPL_LICENSE)

    assert build.gpl is True
    assert build.redistributable is False
    assert build.license_key == "gpl"


def test_an_lgpl3_build_is_redistributable():
    build = _build()

    assert build.gpl is False
    assert build.nonfree is False
    assert build.redistributable is True
    assert build.license_key == "lgpl3"


def test_a_gpl_banner_overrides_a_clean_configuration_line():
    """A truncated configuration must not launder a GPL build."""

    build = _build(
        version_output="ffmpeg version 1\nconfiguration: --enable-version3\n",
        license_output=GPL_LICENSE,
    )

    assert build.gpl is True


def test_nonfree_is_detected_separately_from_gpl():
    build = _build(
        version_output=(
            "ffmpeg version 1\n"
            "configuration: --enable-nonfree --enable-libfdk-aac\n"
        ),
        license_output=LGPL_LICENSE,
    )

    assert build.nonfree is True
    assert build.redistributable is False
    assert build.license_key == "nonfree"


def test_gpl_obligated_encoders_are_reported():
    build = _build(encoder_output=ENCODERS_WITH_X264)

    assert ffmpeg_build.forbidden_encoders_present(build.encoders) == ("libx264",)


# --- choosing a codec -----------------------------------------------------


def test_a_clean_build_gets_the_vp9_opus_plan():
    plan = codec_policy.choose_codec_plan(_build())

    assert plan.container == "webm"
    assert plan.video_encoder == "libvpx-vp9"
    assert plan.audio_encoder == "libopus"
    assert plan.extension == "webm"


def test_a_gpl_build_is_refused_for_encoding():
    with pytest.raises(codec_policy.CodecUnavailable) as caught:
        codec_policy.choose_codec_plan(_build(version_output=GPL_VERSION, license_output=GPL_LICENSE))

    assert caught.value.reason_key == "gplBuild"


def test_a_build_offering_x264_is_refused_even_without_the_gpl_flag():
    """Defence in depth: the encoder itself is disqualifying."""

    build = _build(
        license_output=LGPL_LICENSE,
        version_output=LGPL_VERSION,
        encoder_output=ENCODERS_WITH_X264,
    )

    with pytest.raises(codec_policy.CodecUnavailable) as caught:
        codec_policy.choose_codec_plan(build)

    # The build is LGPL and still offers libx264, so it is refused on that ground.
    assert caught.value.reason_key == "gplEncoder"


def test_a_build_without_a_permitted_pair_is_refused():
    build = _build(encoder_output=" A....D libmp3lame  MP3 (codec mp3)")

    with pytest.raises(codec_policy.CodecUnavailable) as caught:
        codec_policy.choose_codec_plan(build)

    assert caught.value.reason_key == "noCompatibleEncoder"


def test_an_unidentified_build_cannot_encode():
    tools = assembly.MediaTools(ffmpeg="/usr/bin/ffmpeg", ffprobe="/usr/bin/ffprobe", build=None)

    with pytest.raises(codec_policy.CodecUnavailable) as caught:
        tools.codec_plan()

    assert caught.value.reason_key == "buildNotVerified"


def test_the_plan_never_names_a_gpl_encoder():
    plan = codec_policy.choose_codec_plan(_build())

    assert plan.video_encoder not in ffmpeg_build.FORBIDDEN_VIDEO_ENCODERS
    assert plan.audio_encoder not in ffmpeg_build.FORBIDDEN_VIDEO_ENCODERS


# --- the encode command ---------------------------------------------------


def test_the_encode_command_uses_the_plan_and_one_pass(tmp_path):
    from deeptutor.services.media.assembly import SceneAsset, build_encode_command

    scenes = [
        SceneAsset("s1", tmp_path / "a.png", tmp_path / "a.wav", 3.0),
        SceneAsset("s2", tmp_path / "b.png", tmp_path / "b.wav", 4.0),
    ]
    argv = build_encode_command(
        ffmpeg="/usr/bin/ffmpeg",
        scenes=scenes,
        plan=codec_policy.choose_codec_plan(_build()),
        output=tmp_path / "out.webm",
    )
    joined = " ".join(argv)

    assert "libvpx-vp9" in argv and "libopus" in argv
    assert "libx264" not in joined and "libx265" not in joined
    assert "concat=n=2:v=1:a=1" in joined
    # One image input and one audio input per scene, and no intermediate files.
    assert argv.count("-i") == 4


def test_the_configured_directory_wins_over_path(monkeypatch, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("ffmpeg", "ffprobe"):
        candidate = bin_dir / (name + (".exe" if os.name == "nt" else ""))
        candidate.write_bytes(b"")
    monkeypatch.setenv(ffmpeg_build.FFMPEG_DIR_ENV, str(bin_dir))

    ffmpeg, ffprobe, source = ffmpeg_build.resolve_binaries()

    assert source == "configured-directory"
    assert ffmpeg and str(bin_dir) in ffmpeg
    assert ffprobe and str(bin_dir) in ffprobe


def test_an_incomplete_configured_directory_does_not_fall_back_to_path(monkeypatch, tmp_path):
    """Asking for one build and getting another is worse than getting none."""

    monkeypatch.setenv(ffmpeg_build.FFMPEG_DIR_ENV, str(tmp_path / "missing"))

    ffmpeg, ffprobe, source = ffmpeg_build.resolve_binaries()

    assert (ffmpeg, ffprobe, source) == (None, None, "missing")
