"""Which FFmpeg this deployment runs, and what its licence actually permits.

The lesson pipeline encodes video on the server, so the licence of the encoder
binary is a product decision, not an implementation detail. This module answers
three questions from the binary itself — never from its file name, package name
or distributor:

1. **What is it?** Version, build configuration and the licence banner printed
   by ``ffmpeg -L``.
2. **Is it redistributable?** A build compiled with ``--enable-gpl`` or
   ``--enable-nonfree`` cannot be shipped inside this product. The check reads
   the configuration line, so a "lgpl" file name over a GPL build is caught.
3. **Which encoders can this build actually run?** The encode plan is chosen
   from ``ffmpeg -encoders``, so a codec that is named in a plan but absent
   from the binary fails at plan time instead of mid-render.

Binary resolution order:

* ``DEEPTUTOR_FFMPEG_DIR`` — an explicit directory containing ``ffmpeg`` and
  ``ffprobe``. This is how an operator points the product at a verified LGPL
  build without touching the machine's ``PATH`` or replacing system tools.
* Otherwise ``PATH``, which is what a container image or a development machine
  normally provides.

A directory that is configured but does not contain both binaries is reported
as *missing* rather than falling back to ``PATH``: a deployment that asked for
one specific build must not silently encode with another.

Nothing here downloads, installs or executes anything beyond ``-version``,
``-L``, ``-buildconf`` and ``-encoders``, all of which are read-only queries.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Iterable

#: Explicit directory holding the verified build's ``ffmpeg``/``ffprobe``.
FFMPEG_DIR_ENV = "DEEPTUTOR_FFMPEG_DIR"

#: Wall-clock ceiling for one capability query. These are instant in practice;
#: a hung binary must not hang a readiness probe.
INSPECT_TIMEOUT_SECONDS = 20

#: Encoders whose use makes the *output* GPL-obligated in combination with the
#: libraries they wrap, and which this product therefore refuses by default.
#: ``libopenh264`` is absent on purpose: it is BSD-licensed, but its patent
#: terms are a separate decision the owner has not taken.
FORBIDDEN_VIDEO_ENCODERS: frozenset[str] = frozenset(
    {"libx264", "libx265", "libx262", "libxavs", "libxavs2", "libxvid"}
)

_GPL_CONFIGURATION_FLAGS = ("--enable-gpl",)
_NONFREE_CONFIGURATION_FLAGS = ("--enable-nonfree",)


class FFmpegInspectionError(RuntimeError):
    """The binary could not be queried at all."""


@dataclass(frozen=True, slots=True)
class FFmpegBuild:
    """The facts read back from one installed FFmpeg/FFprobe pair."""

    ffmpeg: str
    ffprobe: str
    version: str
    configuration: str
    license_name: str
    #: True when the build was compiled with ``--enable-gpl``. A GPL build can
    #: still be *used* locally, but it cannot be the default encoder for a
    #: distributed product, so the encode plan refuses it.
    gpl: bool
    #: True when compiled with ``--enable-nonfree``: not redistributable at all.
    nonfree: bool
    #: True when compiled with ``--enable-version3`` (LGPLv3 rather than v2.1).
    version3: bool
    encoders: frozenset[str]
    #: Where the binaries were found: ``"configured-directory"`` or ``"path"``.
    source: str = "path"

    @property
    def redistributable(self) -> bool:
        """Whether this build may be shipped with the product."""

        return not self.gpl and not self.nonfree

    @property
    def license_key(self) -> str:
        """A short stable identifier for the licence situation."""

        if self.nonfree:
            return "nonfree"
        if self.gpl:
            return "gpl"
        if "LGPL" in self.license_name.upper() or "LESSER" in self.license_name.upper():
            return "lgpl3" if self.version3 else "lgpl2.1"
        return "unknown"

    def has_encoder(self, name: str) -> bool:
        return name in self.encoders

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "license": self.license_name,
            "license_key": self.license_key,
            "gpl": self.gpl,
            "nonfree": self.nonfree,
            "version3": self.version3,
            "redistributable": self.redistributable,
            "source": self.source,
            "encoders_checked": sorted(
                encoder
                for encoder in self.encoders
                if encoder.startswith("libvpx")
                or encoder.startswith("libaom")
                or encoder.startswith("libsvtav1")
                or encoder in ("libopus", "libvorbis")
            ),
        }


def _run_query(binary: str, *args: str) -> str:
    """Run one read-only capability query and return its combined output."""

    try:
        completed = subprocess.run(  # nosec B603 - fixed argv list, no shell
            [binary, *args],
            capture_output=True,
            timeout=INSPECT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FFmpegInspectionError(
            f"Could not run {Path(binary).name}: {type(exc).__name__}"
        ) from exc
    # ``-version``, ``-L`` and ``-buildconf`` all write to stderr on some builds
    # and stdout on others; joining both keeps the parser independent of that.
    text = (completed.stdout or b"").decode(errors="replace")
    text += (completed.stderr or b"").decode(errors="replace")
    return text


_VERSION_LINE = re.compile(r"^ffmpeg version (\S+)", re.MULTILINE)
_CONFIGURATION = re.compile(r"^\s*configuration:\s*(.+)$", re.MULTILINE)
_ENCODER_ROW = re.compile(r"^\s*[VAS][A-Z.]{5}\s+(\S+)", re.MULTILINE)


def parse_version_output(raw: str) -> tuple[str, str]:
    """``(version, configuration)`` from ``ffmpeg -version`` output."""

    version_match = _VERSION_LINE.search(raw or "")
    configuration_match = _CONFIGURATION.search(raw or "")
    return (
        version_match.group(1) if version_match else "",
        configuration_match.group(1).strip() if configuration_match else "",
    )


def parse_license_output(raw: str) -> str:
    """The licence banner from ``ffmpeg -L``, reduced to one line.

    FFmpeg prints either the GPL or the LGPL paragraph; the presence of
    "Lesser" is the difference between "we may ship this" and "we may not".
    """

    text = raw or ""
    lowered = text.lower()
    if "gnu lesser general public license" in lowered:
        if "version 3" in lowered:
            return "GNU Lesser General Public License version 3"
        if "version 2.1" in lowered:
            return "GNU Lesser General Public License version 2.1"
        return "GNU Lesser General Public License"
    if "gnu general public license" in lowered:
        if "version 3" in lowered:
            return "GNU General Public License version 3"
        if "version 2" in lowered:
            return "GNU General Public License version 2"
        return "GNU General Public License"
    return "unknown"


def parse_encoder_output(raw: str) -> frozenset[str]:
    """Encoder names from ``ffmpeg -encoders``."""

    return frozenset(match.group(1) for match in _ENCODER_ROW.finditer(raw or ""))


def configuration_flags(configuration: str) -> frozenset[str]:
    """The ``--flag`` tokens in a build configuration line."""

    return frozenset(
        token for token in re.split(r"\s+", (configuration or "").strip()) if token.startswith("--")
    )


def build_from_outputs(
    *,
    ffmpeg: str,
    ffprobe: str,
    version_output: str,
    license_output: str,
    encoder_output: str,
    source: str = "path",
) -> FFmpegBuild:
    """Assemble the facts from captured command output.

    Split out from the subprocess calls so the licence judgement — "does this
    configuration include GPL code?" — is testable on recorded output without
    FFmpeg installed.
    """

    version, configuration = parse_version_output(version_output)
    flags = configuration_flags(configuration)
    license_name = parse_license_output(license_output)
    gpl = any(flag in flags for flag in _GPL_CONFIGURATION_FLAGS)
    nonfree = any(flag in flags for flag in _NONFREE_CONFIGURATION_FLAGS)
    # The banner is the second opinion: a build whose configuration line was
    # truncated but whose banner says GPL is still a GPL build.
    if "GNU General Public License" in license_name and "Lesser" not in license_name:
        gpl = True
    return FFmpegBuild(
        ffmpeg=ffmpeg,
        ffprobe=ffprobe,
        version=version,
        configuration=configuration,
        license_name=license_name,
        gpl=gpl,
        nonfree=nonfree,
        version3="--enable-version3" in flags,
        encoders=parse_encoder_output(encoder_output),
        source=source,
    )


_INSPECTION_CACHE: dict[tuple[str, str, float, float], FFmpegBuild] = {}


def _stamp(path: str) -> float:
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return 0.0


def inspect_build(
    ffmpeg: str,
    ffprobe: str,
    *,
    source: str = "path",
    use_cache: bool = True,
) -> FFmpegBuild:
    """Query one installed pair. Raises :class:`FFmpegInspectionError`."""

    key = (ffmpeg, ffprobe, _stamp(ffmpeg), _stamp(ffprobe))
    if use_cache and key in _INSPECTION_CACHE:
        return _INSPECTION_CACHE[key]
    build = build_from_outputs(
        ffmpeg=ffmpeg,
        ffprobe=ffprobe,
        version_output=_run_query(ffmpeg, "-hide_banner", "-version"),
        license_output=_run_query(ffmpeg, "-hide_banner", "-L"),
        encoder_output=_run_query(ffmpeg, "-hide_banner", "-encoders"),
        source=source,
    )
    if use_cache:
        _INSPECTION_CACHE[key] = build
    return build


def _binary_in(directory: str, name: str) -> str | None:
    candidate = Path(directory) / (name + (".exe" if os.name == "nt" else ""))
    if candidate.is_file():
        return str(candidate)
    plain = Path(directory) / name
    return str(plain) if plain.is_file() else None


def resolve_binaries() -> tuple[str | None, str | None, str]:
    """``(ffmpeg, ffprobe, source)`` for this deployment.

    ``source`` is ``"configured-directory"``, ``"path"`` or ``"missing"``.
    A configured directory wins outright: if it is incomplete, the pair is
    reported missing rather than falling back to whatever ``PATH`` provides.
    """

    directory = os.getenv(FFMPEG_DIR_ENV, "").strip()
    if directory:
        ffmpeg = _binary_in(directory, "ffmpeg")
        ffprobe = _binary_in(directory, "ffprobe")
        if ffmpeg and ffprobe:
            return ffmpeg, ffprobe, "configured-directory"
        return None, None, "missing"
    return shutil.which("ffmpeg"), shutil.which("ffprobe"), "path"


def forbidden_encoders_present(encoders: Iterable[str]) -> tuple[str, ...]:
    """The GPL-obligated encoders a build advertises, if any."""

    return tuple(sorted(set(encoders) & FORBIDDEN_VIDEO_ENCODERS))


__all__ = [
    "FFMPEG_DIR_ENV",
    "FORBIDDEN_VIDEO_ENCODERS",
    "FFmpegBuild",
    "FFmpegInspectionError",
    "INSPECT_TIMEOUT_SECONDS",
    "build_from_outputs",
    "configuration_flags",
    "forbidden_encoders_present",
    "inspect_build",
    "parse_encoder_output",
    "parse_license_output",
    "parse_version_output",
    "resolve_binaries",
]
