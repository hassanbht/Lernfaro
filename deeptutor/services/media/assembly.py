"""Media tooling for lesson videos: probe, assembly, artifact validation.

Media assembly is the only stage that needs a system binary. DeepTutor already
depends on FFmpeg for audio conversion, clip extraction and Manim rendering, so
this module uses the same tool the rest of the product uses rather than adding a
second renderer.

Four rules the rest of the pipeline depends on:

* **No tool, no video.** :func:`probe_tools` reports what is missing and
  :func:`assemble` refuses to run; the job is marked blocked, never ready. The
  pipeline has no fallback renderer, and a "video" that was never produced is
  worse than an honest blocker.
* **No licence, no encoder.** The encoder pair comes from
  :mod:`deeptutor.services.media.codec_policy`, which refuses a GPL or nonfree
  build and refuses ``libx264``/``libx265``. A GPL FFmpeg on the machine is not
  an invitation to use it.
* **One pass, exact timing.** Every scene contributes one image input and one
  audio input, joined by a single ``concat`` filter and trimmed to the scene's
  measured duration, so the audio of scene *n* can never drift into scene *n+1*.
* **A file is not an artifact.** :func:`validate_artifact` reads the container
  back with ``ffprobe`` and checks it has a video stream, an audio stream, a
  plausible duration and a non-zero size. Only a passing result may move a job
  to ``ready``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Sequence

from deeptutor.services.media.codec_policy import (
    CodecPlan,
    CodecPolicyError,
    CodecUnavailable,
    choose_codec_plan,
)
from deeptutor.services.media.ffmpeg_build import (
    FFmpegBuild,
    FFmpegInspectionError,
    inspect_build,
    resolve_binaries,
)

TOOL_FFMPEG = "ffmpeg"
TOOL_FFPROBE = "ffprobe"

#: One scene may not render longer than this even if its narration says so; a
#: stalled audio file must not hold a render open.
MAX_SCENE_SECONDS = 600
#: Wall-clock ceiling for one ffmpeg invocation.
RENDER_TIMEOUT_SECONDS = 900
PROBE_TIMEOUT_SECONDS = 30

#: Output frame size. Fixed so every scene concatenates without rescaling, and
#: 16:9 because that is what the player in the product reserves.
VIDEO_WIDTH = 1280
VIDEO_HEIGHT = 720
VIDEO_FPS = 25
AUDIO_SAMPLE_RATE = 48000


class MediaError(RuntimeError):
    """Base class for media-stage failures."""


class MediaToolUnavailable(MediaError):
    """A required system tool is not installed or not usable."""

    def __init__(self, missing: Sequence[str]) -> None:
        self.missing = tuple(missing)
        super().__init__(
            "Video assembly needs "
            + ", ".join(self.missing)
            + " on the server; no video file was produced."
        )


class MediaAssemblyError(MediaError):
    """FFmpeg ran and did not produce a usable container."""


class MediaValidationError(MediaError):
    """An artifact exists but is not a playable video."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems) or "The video file is not valid.")


@dataclass(frozen=True, slots=True)
class MediaTools:
    """What the deployment actually has, resolved from the environment."""

    ffmpeg: str | None
    ffprobe: str | None
    #: ``"configured-directory"``, ``"path"`` or ``"missing"``.
    source: str = "path"
    #: Facts read back from the binary itself. ``None`` means the build could
    #: not be queried, which is a blocker for encoding, not for probing.
    build: FFmpegBuild | None = None

    @property
    def available(self) -> bool:
        """Both tools are needed: encoding without probing cannot be verified."""

        return bool(self.ffmpeg and self.ffprobe)

    @property
    def missing(self) -> tuple[str, ...]:
        missing: list[str] = []
        if not self.ffmpeg:
            missing.append(TOOL_FFMPEG)
        if not self.ffprobe:
            missing.append(TOOL_FFPROBE)
        return tuple(missing)

    def codec_plan(self) -> CodecPlan:
        """The encoder pair to use, or :class:`CodecUnavailable`."""

        if self.build is None:
            raise CodecUnavailable(
                "buildNotVerified",
                "The installed FFmpeg build could not be identified, so its licence and "
                "encoders are unknown; no video was encoded.",
            )
        return choose_codec_plan(self.build)

    def as_dict(self) -> dict[str, Any]:
        try:
            plan: dict[str, Any] | None = self.codec_plan().as_dict()
            codec_reason = ""
        except CodecUnavailable as exc:
            plan = None
            codec_reason = exc.reason_key
        return {
            "available": self.available,
            "missing": list(self.missing),
            "ffmpeg": bool(self.ffmpeg),
            "ffprobe": bool(self.ffprobe),
            "source": self.source,
            "build": self.build.as_dict() if self.build else None,
            "codec": plan,
            "codec_blocked": codec_reason,
        }


def probe_tools() -> MediaTools:
    """Locate FFmpeg/ffprobe and identify the build. Never installs anything.

    A configured ``DEEPTUTOR_FFMPEG_DIR`` wins over ``PATH``; if it is
    incomplete the pair is reported missing rather than falling back to another
    build, because "use this build" and "use whatever is around" are different
    instructions.
    """

    ffmpeg, ffprobe, source = resolve_binaries()
    build: FFmpegBuild | None = None
    if ffmpeg and ffprobe:
        try:
            build = inspect_build(ffmpeg, ffprobe, source=source)
        except FFmpegInspectionError:
            build = None
    return MediaTools(ffmpeg=ffmpeg, ffprobe=ffprobe, source=source, build=build)


@dataclass(frozen=True, slots=True)
class SceneAsset:
    """One scene's prepared inputs.

    ``still`` is a rendered or approved image; ``narration`` is a real audio file.
    Either being absent means the scene is not ready, and assembly refuses rather
    than substituting a placeholder frame or silent track — a video with a blank
    scene is presented as content it does not contain.
    """

    scene_id: str
    still: Path | None
    narration: Path | None
    seconds: float


def _require_tools(tools: MediaTools) -> None:
    if not tools.available:
        raise MediaToolUnavailable(tools.missing)


async def _run(argv: Sequence[str], *, timeout: int) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(timeout):
            _, stderr = await process.communicate()
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise MediaAssemblyError("Video assembly timed out; no file was published.") from None
    return process.returncode or 0, stderr.decode(errors="replace")[:400]


def validate_artifact(
    path: Path,
    *,
    expected_seconds: float,
    tools: MediaTools | None = None,
    duration_tolerance: float = 0.25,
    duration_tolerance_seconds: float = 3.0,
) -> dict[str, Any]:
    """Read the container back and check it is a real, playable video.

    Returns the measured facts and an empty ``problems`` list on success. The
    duration check is deliberately loose in absolute terms: a scene's audio may
    round differently per encoder, and a two-second drift on a three-minute
    lesson video is not a delivery failure — a *missing* stream or a zero-byte
    file is.
    """

    resolved = tools or probe_tools()
    _require_tools(resolved)
    path = Path(path)
    problems: list[str] = []
    if not path.is_file():
        raise MediaValidationError(["The video file does not exist."])
    size = path.stat().st_size
    if size <= 0:
        raise MediaValidationError(["The video file is empty."])

    argv = [
        str(resolved.ffprobe),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    import subprocess  # nosec B404 - fixed argv, no shell; validation is synchronous and short

    try:
        completed = subprocess.run(  # nosec B603 - fixed argv list, no shell
            argv,
            capture_output=True,
            timeout=PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaValidationError([f"The video file could not be inspected: {exc}"]) from exc
    if completed.returncode:
        raise MediaValidationError(
            ["The video file could not be read: " + completed.stderr.decode(errors="replace")[:200]]
        )
    described = parse_probe_output(completed.stdout.decode(errors="replace"))
    problems.extend(described["problems"])
    if problems:
        raise MediaValidationError(problems)

    duration = float(described["duration_seconds"])
    allowed = max(float(expected_seconds) * float(duration_tolerance), duration_tolerance_seconds)
    if expected_seconds > 0 and abs(duration - float(expected_seconds)) > allowed:
        raise MediaValidationError(
            [
                "The video duration does not match the plan "
                f"({duration:.1f}s rendered, {float(expected_seconds):.1f}s expected)."
            ]
        )
    return {
        "path": str(path),
        "size_bytes": size,
        "duration_seconds": duration,
        "video_streams": described["video_streams"],
        "audio_streams": described["audio_streams"],
        "container": described["container"],
    }


def parse_probe_output(raw: str) -> dict[str, Any]:
    """Interpret one ``ffprobe -print_format json`` document.

    Split out from the subprocess call so the judgement — "does this container
    hold a video stream and an audio stream?" — is testable without FFmpeg.
    """

    try:
        document = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise MediaValidationError(["The video metadata could not be parsed."]) from exc
    if not isinstance(document, dict):
        raise MediaValidationError(["The video metadata could not be parsed."])
    streams = document.get("streams")
    streams = streams if isinstance(streams, list) else []
    probe_format = document.get("format") if isinstance(document.get("format"), dict) else {}

    video_streams = 0
    audio_streams = 0
    for stream in streams:
        if not isinstance(stream, dict):
            continue
        kind = str(stream.get("codec_type") or "")
        if kind == "video":
            # A cover image is a video stream with a single frame; it cannot
            # carry a lesson.
            if int(stream.get("nb_frames") or 0) == 1:
                continue
            video_streams += 1
        elif kind == "audio":
            audio_streams += 1

    problems: list[str] = []
    if video_streams == 0:
        problems.append("The file has no video stream.")
    if audio_streams == 0:
        problems.append("The file has no audio stream.")
    try:
        duration = float(str(probe_format.get("duration") or "0") or 0)
    except ValueError:
        duration = 0.0
    if duration <= 0:
        problems.append("The file reports no duration.")
    return {
        "problems": problems,
        "duration_seconds": duration,
        "video_streams": video_streams,
        "audio_streams": audio_streams,
        "container": str(probe_format.get("format_name") or ""),
    }


def _scene_filters(asset: SceneAsset, index: int) -> tuple[str, str]:
    """The video and audio filter chains for one scene's input pair.

    Both chains end at exactly ``asset.seconds``. The audio is padded with
    silence and then trimmed, so a narration that is 40 ms short does not shift
    every later scene by 40 ms; the video is trimmed for the same reason.
    """

    seconds = float(asset.seconds)
    video = (
        f"[{index * 2}:v]"
        f"scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={VIDEO_WIDTH}:{VIDEO_HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=0x0F172A,"
        f"setsar=1,fps={VIDEO_FPS},trim=duration={seconds:.3f},"
        "setpts=PTS-STARTPTS,format=yuv420p"
        f"[v{index}]"
    )
    audio = (
        f"[{index * 2 + 1}:a]"
        f"aresample={AUDIO_SAMPLE_RATE},"
        "aformat=sample_fmts=fltp:channel_layouts=stereo,"
        f"apad,atrim=duration={seconds:.3f},asetpts=PTS-STARTPTS"
        f"[a{index}]"
    )
    return video, audio


def build_encode_command(
    *,
    ffmpeg: str,
    scenes: Sequence[SceneAsset],
    plan: CodecPlan,
    output: Path,
) -> list[str]:
    """The exact argv for one encode. Pure, so it can be asserted in a test."""

    argv: list[str] = [
        str(ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
    ]
    for asset in scenes:
        # One looped still per scene, held for exactly the scene's duration, then
        # that scene's narration.
        argv += [
            "-loop",
            "1",
            "-t",
            f"{float(asset.seconds):.3f}",
            "-i",
            str(asset.still),
            "-i",
            str(asset.narration),
        ]
    chains: list[str] = []
    for index, asset in enumerate(scenes):
        chains.extend(_scene_filters(asset, index))
    joined_inputs = "".join(f"[v{index}][a{index}]" for index in range(len(scenes)))
    chains.append(f"{joined_inputs}concat=n={len(scenes)}:v=1:a=1[vout][aout]")
    argv += [
        "-filter_complex",
        ";".join(chains),
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        plan.video_encoder,
        *plan.video_args,
        "-c:a",
        plan.audio_encoder,
        *plan.audio_args,
        "-f",
        plan.muxer,
        str(output),
    ]
    return argv


async def assemble(
    scenes: Sequence[SceneAsset],
    *,
    target: Path,
    tools: MediaTools | None = None,
) -> dict[str, Any]:
    """Encode scenes into one licence-compatible container and validate it.

    Sequence: check every scene is prepared → choose a permitted codec plan →
    encode all scenes in one pass → validate the container and its streams →
    publish atomically. Nothing is written to the target name until validation
    has passed, so a failed render cannot be mistaken for a finished video by a
    concurrent reader.

    The output container follows the codec plan, so a WebM plan publishes
    ``<name>.webm`` even when the caller passed ``<name>.mp4``. The returned
    facts carry the real filename so the job record and the playback endpoint
    agree with the bytes on disk.
    """

    resolved = tools or probe_tools()
    _require_tools(resolved)
    if not scenes:
        raise MediaAssemblyError("There are no scenes to assemble.")
    for asset in scenes:
        if asset.still is None or not Path(asset.still).is_file():
            raise MediaAssemblyError(f"Scene {asset.scene_id} has no prepared image.")
        if asset.narration is None or not Path(asset.narration).is_file():
            raise MediaAssemblyError(f"Scene {asset.scene_id} has no prepared narration audio.")
        if not 0 < float(asset.seconds) <= MAX_SCENE_SECONDS:
            raise MediaAssemblyError(f"Scene {asset.scene_id} has no usable duration.")

    # Raises CodecUnavailable (a MediaError) before any encoding starts, so a
    # GPL build never even runs.
    plan = resolved.codec_plan()

    assert resolved.ffmpeg is not None  # narrowed by _require_tools
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() != f".{plan.extension}":
        target = target.with_suffix(f".{plan.extension}")
    expected_total = sum(float(asset.seconds) for asset in scenes)

    # The encode target is created beside the final file, not in the system temp
    # directory: a rename across filesystems is a copy, and a copy is not
    # atomic. The staging name starts with a dot so a directory listing never
    # shows a half-written lesson.
    handle, staging_name = tempfile.mkstemp(
        prefix=f".{target.stem}-", suffix=f".part.{plan.extension}", dir=str(target.parent)
    )
    os.close(handle)
    encoded = Path(staging_name)
    try:
        argv = build_encode_command(
            ffmpeg=str(resolved.ffmpeg), scenes=scenes, plan=plan, output=encoded
        )
        code, stderr = await _run(argv, timeout=RENDER_TIMEOUT_SECONDS)
        if code or not encoded.is_file() or encoded.stat().st_size == 0:
            raise MediaAssemblyError(
                f"The scenes could not be encoded: {stderr or 'ffmpeg failed'}"
            )

        facts = validate_artifact(encoded, expected_seconds=expected_total, tools=resolved)
        # Publish only after validation: same-directory rename, so a reader
        # either sees the old state or the finished file.
        encoded.replace(target)
    finally:
        # A failed render leaves no partial file behind for the next attempt or
        # for a reader to mistake for an artifact.
        if encoded.exists():
            try:
                encoded.unlink()
            except OSError:
                pass
    return {
        **facts,
        "path": str(target),
        "filename": target.name,
        "size_bytes": target.stat().st_size,
        "validation_level": "ffprobe",
        "streams_verified": True,
        "video_codec": plan.video_encoder,
        "audio_codec": plan.audio_encoder,
        "container_name": plan.container,
        "codec_license_note": plan.license_note,
    }


#: A short, deliberate pause placed at every language switch in a segmented
#: narration. Long enough to be heard as a boundary, short enough not to sound like
#: a dropped connection — which is the trade-off the segmented variant is judged on.
AUDIO_GAP_SECONDS = 0.25
#: One joined narration may not run longer than this; a runaway list of segments
#: must not hold a render open.
MAX_JOINED_SECONDS = 900


@dataclass(frozen=True, slots=True)
class AudioClip:
    """One already-synthesised narration span, ready to be joined.

    ``seconds`` is the caller's measured duration for this clip. It is optional:
    when it is absent the join still runs and the duration check is skipped, but
    nothing is invented to fill the gap.
    """

    path: Path
    label: str = ""
    seconds: float | None = None


@dataclass(frozen=True, slots=True)
class AudioPlan:
    """One permitted audio-only encode for a joined narration.

    Separate from :class:`~deeptutor.services.media.codec_policy.CodecPlan` because
    a narration has no video stream: requiring a VP9 encoder to concatenate two MP3
    spans would refuse a build that can do the job perfectly well.
    """

    container: str
    extension: str
    muxer: str
    encoder: str
    args: tuple[str, ...]
    license_note: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "container": self.container,
            "extension": self.extension,
            "encoder": self.encoder,
            "license_note": self.license_note,
        }


#: Audio-only encode candidates, in preference order. Opus first: it is the codec a
#: modern LGPL FFmpeg build always has, every current browser plays it, and it is
#: BSD-licensed. Uncompressed PCM is the last resort and needs no codec licence at
#: all, which is why a build with practically nothing still works.
_AUDIO_CANDIDATES: tuple[AudioPlan, ...] = (
    AudioPlan(
        container="ogg",
        extension="ogg",
        muxer="ogg",
        encoder="libopus",
        args=("-b:a", "96k", "-ar", "48000", "-ac", "1"),
        license_note="Opus (BSD); no GPL or nonfree component.",
    ),
    AudioPlan(
        container="ogg",
        extension="ogg",
        muxer="ogg",
        encoder="libvorbis",
        args=("-b:a", "96k", "-ar", "48000", "-ac", "1"),
        license_note="Vorbis (BSD); no GPL or nonfree component.",
    ),
    AudioPlan(
        container="wav",
        extension="wav",
        muxer="wav",
        encoder="pcm_s16le",
        args=("-ar", "48000", "-ac", "1"),
        license_note="Uncompressed PCM; no encoder licence involved.",
    ),
)


def choose_audio_plan(build: FFmpegBuild) -> AudioPlan:
    """The audio plan this build can run, or the reason none can."""

    for plan in _AUDIO_CANDIDATES:
        if build.has_encoder(plan.encoder):
            return plan
    raise MediaAssemblyError(
        "This FFmpeg build has neither libopus, libvorbis nor pcm_s16le, so no audio "
        "was joined."
    )


def build_audio_join_command(
    *,
    ffmpeg: str,
    clips: Sequence[AudioClip],
    plan: AudioPlan,
    gap_seconds: float,
    output: Path,
    normalize_loudness: bool = True,
) -> list[str]:
    """The exact argv that joins spans into one narration. Pure, so it is testable.

    One filter graph: every span is resampled to a single rate, format and channel
    layout (``concat`` refuses inputs that disagree), rewound to PTS 0 (``concat``
    also refuses a segment that does not start at zero), separated by a generated
    silence, and — when asked — levelled so the switch between two voices is a
    change of speaker rather than a change of volume.
    """

    argv: list[str] = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y"]
    for clip in clips:
        argv += ["-i", str(clip.path)]

    chains: list[str] = []
    for index in range(len(clips)):
        chains.append(
            f"[{index}:a]aresample={AUDIO_SAMPLE_RATE},"
            "aformat=sample_fmts=fltp:channel_layouts=mono,"
            "asetpts=PTS-STARTPTS"
            f"[c{index}]"
        )
        # A gap after every span except the last: trailing silence would extend the
        # file for no reason and make the duration check meaningless.
        if index < len(clips) - 1:
            chains.append(
                f"anullsrc=r={AUDIO_SAMPLE_RATE}:cl=mono,"
                f"atrim=duration={float(gap_seconds):.3f},"
                "asetpts=PTS-STARTPTS"
                f"[g{index}]"
            )

    sequence = "".join(
        f"[c{index}]" + (f"[g{index}]" if index < len(clips) - 1 else "")
        for index in range(len(clips))
    )
    joined_count = len(clips) + max(0, len(clips) - 1)
    label = "joined"
    chains.append(f"{sequence}concat=n={joined_count}:v=0:a=1[joined]")
    if normalize_loudness:
        chains.append("[joined]loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
        label = "aout"
    argv += [
        "-filter_complex",
        ";".join(chains),
        "-map",
        f"[{label}]",
        "-c:a",
        plan.encoder,
        *plan.args,
        "-f",
        plan.muxer,
        str(output),
    ]
    return argv


def parse_audio_probe_output(raw: str) -> dict[str, Any]:
    """Interpret one ``ffprobe -print_format json`` document for an audio file.

    Split out from the subprocess call so the judgement — "is this a decodable
    audio stream with a real duration?" — is testable without FFmpeg.
    """

    try:
        document = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise MediaValidationError(["The audio metadata could not be parsed."]) from exc
    if not isinstance(document, dict):
        raise MediaValidationError(["The audio metadata could not be parsed."])
    streams = document.get("streams")
    streams = streams if isinstance(streams, list) else []
    probe_format = document.get("format") if isinstance(document.get("format"), dict) else {}

    audio: list[dict[str, Any]] = []
    for stream in streams:
        if not isinstance(stream, dict):
            continue
        if str(stream.get("codec_type") or "") != "audio":
            continue
        audio.append(
            {
                "codec": str(stream.get("codec_name") or ""),
                "sample_rate": str(stream.get("sample_rate") or ""),
                "channels": int(stream.get("channels") or 0),
            }
        )
    try:
        duration = float(str(probe_format.get("duration") or "0") or 0)
    except ValueError:
        duration = 0.0

    problems: list[str] = []
    if not audio:
        problems.append("The file has no audio stream.")
    if duration <= 0:
        problems.append("The file reports no duration.")
    return {
        "problems": problems,
        "duration_seconds": duration,
        "audio_streams": len(audio),
        "streams": audio,
        "container": str(probe_format.get("format_name") or ""),
    }


def validate_audio_artifact(
    path: Path,
    *,
    expected_seconds: float | None = None,
    tools: MediaTools | None = None,
    duration_tolerance_seconds: float = 1.0,
    duration_tolerance: float = 0.1,
) -> dict[str, Any]:
    """Read an audio file back with ``ffprobe`` and check it is playable.

    This is the check that says "the provider gave us a file a learner could hear"
    as opposed to "a byte string was written to disk". It proves the container
    decodes and has a plausible length; it does **not** prove the speech is correct
    or even present, which is what the listening step is for.
    """

    resolved = tools or probe_tools()
    _require_tools(resolved)
    path = Path(path)
    if not path.is_file():
        raise MediaValidationError(["The audio file does not exist."])
    size = path.stat().st_size
    if size <= 0:
        raise MediaValidationError(["The audio file is empty."])

    argv = [
        str(resolved.ffprobe),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    import subprocess  # nosec B404 - fixed argv, no shell; a short synchronous read

    try:
        completed = subprocess.run(  # nosec B603 - fixed argv list, no shell
            argv, capture_output=True, timeout=PROBE_TIMEOUT_SECONDS, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaValidationError([f"The audio file could not be inspected: {exc}"]) from exc
    if completed.returncode:
        raise MediaValidationError(
            ["The audio file could not be read: " + completed.stderr.decode(errors="replace")[:200]]
        )
    described = parse_audio_probe_output(completed.stdout.decode(errors="replace"))
    if described["problems"]:
        raise MediaValidationError(list(described["problems"]))

    duration = float(described["duration_seconds"])
    if expected_seconds and expected_seconds > 0:
        allowed = max(
            float(expected_seconds) * float(duration_tolerance),
            float(duration_tolerance_seconds),
        )
        if abs(duration - float(expected_seconds)) > allowed:
            raise MediaValidationError(
                [
                    "The joined narration duration does not match its parts "
                    f"({duration:.2f}s measured, {float(expected_seconds):.2f}s expected)."
                ]
            )
    return {
        "path": str(path),
        "size_bytes": size,
        "duration_seconds": duration,
        "audio_streams": described["audio_streams"],
        "streams": described["streams"],
        "container": described["container"],
        "validation_level": "ffprobe",
    }


async def join_audio_segments(
    *,
    clips: Sequence[AudioClip],
    target: Path,
    gap_seconds: float = AUDIO_GAP_SECONDS,
    tools: MediaTools | None = None,
    normalize_loudness: bool = True,
    local_rehearsal: bool = False,
) -> dict[str, Any]:
    """Join synthesised spans into one narration and validate the result.

    Sequence: check the tools and the build's licence → choose an audio-only encode
    → concatenate with a short gap between spans → validate the container → publish
    atomically. Nothing appears at the target name until validation has passed, so
    a failed join can never be mistaken for a finished clip.

    ``local_rehearsal`` exists for exactly one situation: the machine has only a
    GPL FFmpeg build (as this development checkout does), and the join is being
    exercised or used for a *private, never-distributed* listening artifact. The
    default refuses such a build, the same way video encoding does; passing the flag
    records ``redistributable: false`` in the returned facts so the artifact can
    never be presented as having come from the shipped path.
    """

    resolved = tools or probe_tools()
    _require_tools(resolved)
    if len(clips) < 1:
        raise MediaAssemblyError("There are no audio spans to join.")
    build = resolved.build
    if build is None:
        raise MediaAssemblyError(
            "The installed FFmpeg build could not be identified, so its licence and "
            "encoders are unknown; no audio was joined."
        )
    if not build.redistributable and not local_rehearsal:
        raise MediaAssemblyError(
            "This FFmpeg build is "
            + build.license_key
            + ", so it is not the LGPL-compatible build this deployment joins audio "
            "with; no audio was joined."
        )
    for clip in clips:
        if not Path(clip.path).is_file():
            raise MediaAssemblyError(f"A narration span is missing: {clip.label or clip.path}")
    if not 0 <= float(gap_seconds) <= 5.0:
        raise MediaAssemblyError("The gap between spans must be between 0 and 5 seconds.")

    plan = choose_audio_plan(build)
    expected_total = 0.0
    if all(clip.seconds for clip in clips):
        expected_total = sum(float(clip.seconds or 0.0) for clip in clips) + float(
            gap_seconds
        ) * (len(clips) - 1)
        if expected_total > MAX_JOINED_SECONDS:
            raise MediaAssemblyError(
                "The joined narration would be longer than "
                f"{MAX_JOINED_SECONDS}s, which is a planning bug, not a join."
            )

    assert resolved.ffmpeg is not None  # narrowed by _require_tools
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() != f".{plan.extension}":
        target = target.with_suffix(f".{plan.extension}")

    handle, staging_name = tempfile.mkstemp(
        prefix=f".{target.stem}-", suffix=f".part.{plan.extension}", dir=str(target.parent)
    )
    os.close(handle)
    encoded = Path(staging_name)
    try:
        argv = build_audio_join_command(
            ffmpeg=str(resolved.ffmpeg),
            clips=clips,
            plan=plan,
            gap_seconds=gap_seconds,
            output=encoded,
            normalize_loudness=normalize_loudness,
        )
        code, stderr = await _run(argv, timeout=RENDER_TIMEOUT_SECONDS)
        if code or not encoded.is_file() or encoded.stat().st_size == 0:
            raise MediaAssemblyError(
                f"The narration spans could not be joined: {stderr or 'ffmpeg failed'}"
            )
        # Each span's duration comes from the in-process MPEG parser, which counts
        # frames and therefore includes the encoder's delay and padding — roughly
        # 70 ms per clip that the joined file does not actually contain. The
        # tolerance is widened per segment so a five-span join is not failed by
        # accumulated padding, while a whole missing span still is.
        facts = validate_audio_artifact(
            encoded,
            expected_seconds=expected_total or None,
            tools=resolved,
            duration_tolerance_seconds=max(1.0, 0.15 * len(clips)),
        )
        encoded.replace(target)
    finally:
        # A failed join leaves no partial file behind for the next attempt, or for a
        # listener, to mistake for a finished narration.
        if encoded.exists():
            try:
                encoded.unlink()
            except OSError:
                pass
    return {
        **facts,
        "path": str(target),
        "filename": target.name,
        "size_bytes": target.stat().st_size,
        "segments": len(clips),
        "gap_seconds": float(gap_seconds),
        "expected_seconds": round(expected_total, 3),
        "audio_encoder": plan.encoder,
        "container_name": plan.container,
        "codec_license_note": plan.license_note,
        "normalized_loudness": bool(normalize_loudness),
        # Provenance for the listener and the report: which build actually did this,
        # and whether it is the one the product is allowed to ship with.
        "ffmpeg_license_key": build.license_key,
        "ffmpeg_redistributable": build.redistributable,
        "local_rehearsal": bool(local_rehearsal and not build.redistributable),
    }


__all__ = [
    "AUDIO_GAP_SECONDS",
    "AUDIO_SAMPLE_RATE",
    "AudioClip",
    "AudioPlan",
    "MAX_JOINED_SECONDS",
    "MAX_SCENE_SECONDS",
    "MediaAssemblyError",
    "MediaError",
    "MediaToolUnavailable",
    "MediaTools",
    "MediaValidationError",
    "SceneAsset",
    "VIDEO_FPS",
    "VIDEO_HEIGHT",
    "VIDEO_WIDTH",
    "assemble",
    "build_audio_join_command",
    "build_encode_command",
    "choose_audio_plan",
    "join_audio_segments",
    "parse_audio_probe_output",
    "parse_probe_output",
    "probe_tools",
    "validate_artifact",
    "validate_audio_artifact",
]
