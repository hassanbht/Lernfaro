"""Which codec pair this build may encode with, and why.

The product ships a video encoder, so the codec choice is a licensing decision
as much as a compatibility one. The rule this module enforces:

* **GPL/nonfree builds are never used for the default path.** ``libx264`` and
  ``libx265`` are GPL-only in FFmpeg, so a build that enables them (and the
  ``--enable-gpl`` flag that always accompanies them) cannot be the encoder of a
  distributed product. A GPL build may exist on the machine for unrelated tools;
  it is simply not what this pipeline encodes with.
* **The plan is derived from the binary, not from a wish.** Every candidate
  names the encoders it needs, and the build must advertise all of them.
* **No plan, no video.** When no permitted combination is available the caller
  gets :class:`CodecUnavailable` and the job is blocked. There is no silent
  fallback to an encoder the licence forbids.

WebM (VP9 + Opus) is the first candidate because it is the combination a modern
LGPL FFmpeg build always has, every current browser plays it, and neither codec
carries a per-stream royalty model comparable to AVC/HEVC.

The plan carries the encoder arguments too, so the assembly module does not
scatter codec knowledge through its argv construction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from deeptutor.services.media.ffmpeg_build import (
    FORBIDDEN_VIDEO_ENCODERS,
    FFmpegBuild,
    forbidden_encoders_present,
)


class CodecPolicyError(RuntimeError):
    """The deployment's codec situation cannot be resolved."""


class CodecUnavailable(CodecPolicyError):
    """No permitted encoder combination exists for this build."""

    def __init__(self, reason_key: str, detail: str = "") -> None:
        self.reason_key = reason_key
        self.detail = detail
        super().__init__(detail or reason_key)


@dataclass(frozen=True, slots=True)
class CodecPlan:
    """One permitted container/encoder combination."""

    container: str
    extension: str
    muxer: str
    video_encoder: str
    audio_encoder: str
    video_args: tuple[str, ...]
    audio_args: tuple[str, ...]
    #: Why this combination is acceptable, quoted into the artifact record so a
    #: later reader does not have to re-derive the licence reasoning.
    license_note: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "container": self.container,
            "extension": self.extension,
            "video_encoder": self.video_encoder,
            "audio_encoder": self.audio_encoder,
            "license_note": self.license_note,
        }


#: Candidates in preference order. Every entry must be encodable from libraries
#: whose licences permit redistribution inside a commercial product.
_CANDIDATES: tuple[CodecPlan, ...] = (
    CodecPlan(
        container="webm",
        extension="webm",
        muxer="webm",
        video_encoder="libvpx-vp9",
        audio_encoder="libopus",
        # ``-deadline realtime`` keeps a still-image scene from taking minutes;
        # ``-row-mt`` uses several cores for the same reason. Quality is set by
        # CRF with a zero bitrate target, which is libvpx's constant-quality mode.
        video_args=(
            "-b:v",
            "0",
            "-crf",
            "34",
            "-deadline",
            "realtime",
            "-cpu-used",
            "5",
            "-row-mt",
            "1",
            "-pix_fmt",
            "yuv420p",
        ),
        audio_args=("-b:a", "96k", "-ar", "48000", "-ac", "2"),
        license_note="VP9 (libvpx, BSD) + Opus (BSD); no GPL or nonfree component.",
    ),
    CodecPlan(
        container="webm",
        extension="webm",
        muxer="webm",
        video_encoder="libsvtav1",
        audio_encoder="libopus",
        video_args=("-crf", "40", "-preset", "10", "-pix_fmt", "yuv420p"),
        audio_args=("-b:a", "96k", "-ar", "48000", "-ac", "2"),
        license_note="AV1 (SVT-AV1, BSD) + Opus (BSD); no GPL or nonfree component.",
    ),
    CodecPlan(
        container="webm",
        extension="webm",
        muxer="webm",
        video_encoder="libaom-av1",
        audio_encoder="libopus",
        video_args=("-crf", "40", "-cpu-used", "8", "-pix_fmt", "yuv420p"),
        audio_args=("-b:a", "96k", "-ar", "48000", "-ac", "2"),
        license_note="AV1 (libaom, BSD) + Opus (BSD); no GPL or nonfree component.",
    ),
)


def available_plans(build: FFmpegBuild) -> list[CodecPlan]:
    """Every candidate this build can actually run, in preference order."""

    if not build.redistributable:
        return []
    return [
        plan
        for plan in _CANDIDATES
        if build.has_encoder(plan.video_encoder) and build.has_encoder(plan.audio_encoder)
    ]


def choose_codec_plan(build: FFmpegBuild) -> CodecPlan:
    """The plan to encode with, or :class:`CodecUnavailable`.

    The refusal messages name the *situation* (GPL build, missing encoders)
    rather than a package to install, because the fix differs per deployment.
    """

    if build.nonfree:
        raise CodecUnavailable(
            "nonfreeBuild",
            "This FFmpeg build enables --enable-nonfree, so its output cannot be "
            "redistributed; no video was encoded.",
        )
    if build.gpl:
        raise CodecUnavailable(
            "gplBuild",
            "This FFmpeg build enables --enable-gpl, so it is not the LGPL-compatible "
            "encoder this deployment requires; no video was encoded.",
        )
    forbidden = forbidden_encoders_present(build.encoders)
    if forbidden:
        raise CodecUnavailable(
            "gplEncoder",
            "This FFmpeg build offers "
            + ", ".join(forbidden)
            + ", which cannot be used as the default encoder; no video was encoded.",
        )
    plans = available_plans(build)
    if not plans:
        raise CodecUnavailable(
            "noCompatibleEncoder",
            "This FFmpeg build has none of the permitted encoder pairs "
            "(VP9/Opus, SVT-AV1/Opus, libaom-AV1/Opus); no video was encoded.",
        )
    return plans[0]


def plan_supported_by(plan: CodecPlan, encoders: set[str] | frozenset[str]) -> bool:
    """Whether a set of encoder names covers both halves of a plan."""

    return plan.video_encoder in encoders and plan.audio_encoder in encoders


__all__ = [
    "CodecPlan",
    "CodecPolicyError",
    "CodecUnavailable",
    "FORBIDDEN_VIDEO_ENCODERS",
    "available_plans",
    "choose_codec_plan",
    "plan_supported_by",
]
