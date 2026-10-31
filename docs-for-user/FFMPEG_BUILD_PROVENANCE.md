# FFmpeg build provenance (media assembly)

The lesson video pipeline encodes on the server. The licence of that encoder is
therefore a product decision, not an implementation detail: a build compiled with
`--enable-gpl` links libx264/libx265 under GPL terms, which cannot be shipped
inside this product. This document records exactly which binary this development
environment uses, what it was built with, how that was verified, and what the
distribution obligations are.

Everything below was read back from the installed binary on **2026-10-26**. It was
not inferred from a file name, package name or distributor.

## 1. What is installed

Two FFmpeg installations exist on this machine. Only one is usable.

| Location | Version | Licence | Usable |
| --- | --- | --- | --- |
| `D:\AI\ffmpeg\bin` (on `PATH`) | `2026-10-22-git-bf0e831606-essentials_build-www.gyan.dev` | **GPL v3** | **No** — refused by the codec gate |
| `D:\AI\ffmpeg-lgpl\ffmpeg-n9.0-latest-win64-lgpl-shared-9.0\bin` | `n9.0.2-36-g6882969ce9-20261025` | **LGPL v3** | Yes |

The `PATH` build is a gyan.dev *essentials* build whose configuration line
includes `--enable-gpl --enable-version3 --enable-libx264 --enable-libx265
--enable-libxvid`. It is left installed because other tools on the machine may
use it. The product does not encode with it: `deeptutor/services/media/ffmpeg_build.py`
reads the configuration line and the `-L` banner, and
`deeptutor/services/media/codec_policy.py` refuses to produce an encode plan for
a GPL or nonfree build. With only the `PATH` build present the assembly stage
reports `codec_blocked: "gplBuild"` and no video is encoded.

## 2. How the product selects a build

Resolution order in `resolve_binaries()`:

1. `DEEPTUTOR_FFMPEG_DIR` — a directory containing `ffmpeg` and `ffprobe`
   (`ffmpeg.exe` / `ffprobe.exe` on Windows).
2. Otherwise `PATH`.

A directory that is configured but incomplete (missing either binary) is reported
as **missing** rather than silently falling back to `PATH`. A deployment that
asked for one specific build must not encode with another.

This environment is pointed at the LGPL build with:

```bash
DEEPTUTOR_FFMPEG_DIR=D:\AI\ffmpeg-lgpl\ffmpeg-n9.0-latest-win64-lgpl-shared-9.0\bin
```

The variable is not persisted anywhere in the repository. It is an operator
setting, per deployment, and the binaries live outside the source tree.

## 3. Artifact identity

The binaries are not committed (see §6). These hashes identify what was tested.

| File | SHA-256 |
| --- | --- |
| `ffmpeg.exe` | `1e9717987c7438b907fbb7d78bbc64a526913f51bdb97e615c7e1c344b75ae54` |
| `ffprobe.exe` | `71ba2bf73d748df4a6563da2cd033b1beb3dba8bb7457b3ecb9393868bac1b82` |

Extracted tree: 224 files, 183 MB, including `bin/`, `lib/`, `include/`,
`doc/`, `presets/` and `LICENSE.txt`.

### Source and archive identity — resolved

An earlier revision of this document recorded the archive hash
`a87174b0…645781b` and listed the download URL as unknown. Two corrections:

- that archive **no longer exists on disk**, so the hash could not be
  re-verified and has been withdrawn rather than repeated;
- the source **has been identified and proven** (below).

The installed binaries come from the BtbN FFmpeg-Builds **dated** release tag
`autobuild-2026-10-25-13-00`:

```
https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-25-13-00/ffmpeg-n9.0.2-36-g6882969ce9-win64-lgpl-shared-9.0.zip
```

| Archive property | Value |
| --- | --- |
| SHA-256 | `72e3fbaf17f8d5162c3010f9e58872fcb93ba2b03731fd0fff1ca9aabb616ea6` |
| Size | 77,231,366 bytes |
| Release tag | `autobuild-2026-10-25-13-00` (immutable, datable) |
| Repository | `github.com/BtbN/FFmpeg-Builds` |

**Evidence, in three independent links:**

1. The asset name embeds `n9.0.2-36-g6882969ce9`, which is exactly the version
   string the installed binary reports (§4).
2. Downloading that asset and hashing the two executables inside it reproduces
   the installed `ffmpeg.exe` and `ffprobe.exe` SHA-256 values **byte for byte**.
3. The assets in that release are all dated `2026-10-25`, matching the
   `-20261025` build stamp in the version string.

A matching binary pair alone would not have been sufficient: the adjacent
`autobuild-2026-10-24-*` tag points at the same source commit, so a deterministic
rebuild could produce identical bytes from a different tag. The `-20261025`
build stamp inside the binary is what pins it to the 25th, and there is exactly
one tagged build for that date.

**Pin the dated tag, never `latest`.** The `latest` tag is a *rolling* release:
on 2026-10-26 it already served a different archive than the one installed here.
A provenance record pointing at `latest` would silently describe a different
binary the following day.

## 4. Verified configuration

`ffmpeg -version` reports:

```
ffmpeg version n9.0.2-36-g6882969ce9-20261025
built with gcc 16.2.0 (crosstool-NG 1.29.0.7_b1a94f6)
```

Licence-relevant flags, read from the configuration line:

| Check | Result |
| --- | --- |
| `--enable-gpl` | **absent** |
| `--enable-nonfree` | **absent** |
| `--enable-version3` | present (LGPL v3 rather than v2.1) |
| `--enable-libx264` | `--disable-libx264` |
| `--enable-libx265` | `--disable-libx265` |
| `--enable-libxvid` | `--disable-libxvid` |
| `-L` banner | "GNU Lesser General Public License … version 3" |

Codec support needed by the pipeline:

| Encoder | Present |
| --- | --- |
| `libvpx-vp9` | yes |
| `libopus` | yes |
| `libsvtav1` (fallback) | yes |
| `libaom-av1` (fallback) | yes |
| `libfreetype`, `libfribidi`, `libharfbuzz` | yes (Persian/RTL text shaping, if ever rendered by FFmpeg) |

`forbidden_encoders_present()` returns an empty tuple for this build and
`("libx264", "libx265", "libxvid")` for the `PATH` build, which is what the
readiness probe reports.

## 5. Output format

The chosen pair is **WebM (VP9 + Opus)**:

- VP9 is BSD-licensed (libvpx), Opus is BSD-licensed. Neither carries the
  GPL obligation that x264/x265 would.
- Every current browser plays WebM/VP9/Opus, which matters because the artifact
  is served to a `<video>` element.
- Encoder settings (constant-quality CRF 34, `-deadline realtime`, `-cpu-used 5`,
  `-row-mt 1`, `yuv420p`, Opus at 96 kb/s / 48 kHz / stereo) are chosen so a
  still-image scene does not take minutes to encode.

AV1 (`libsvtav1`, `libaom-av1`) is a configured fallback for a build lacking
libvpx. x264/x265 are never selected, whatever the build offers.

## 6. Distribution model and LGPL obligations

This is a **development / server-side test installation on Windows**. It is not
inside the repository, not bundled into the application, and not part of any
container image yet.

Because it is a *shared* build (7 runtime DLLs: `avcodec-63`, `avdevice-63`,
`avfilter-12`, `avformat-63`, `avutil-61`, `swresample-7`, `swscale-10`), the
LGPL dynamic-linking route is the one in use. For whoever later distributes a
product containing this build, the obligations that apply to that distribution
model include:

- ship the LGPL v3 text (`LICENSE.txt`) and state that the binary uses FFmpeg
  under LGPL v3;
- make the **corresponding source** of this exact build available, including the
  build scripts and configuration used;
- permit relinking/replacement of the FFmpeg libraries (a dynamic, shared build
  makes this possible; a static build makes it harder);
- do not add GPL-only components (`--enable-gpl`) or nonfree components into the
  distributed build.

This is a summary of technical obligations, **not legal review**. The owner
should have counsel confirm the distribution model before shipping.

Verifying a Docker/container build is *out of scope for this phase* and has not
been done: nothing here establishes container readiness. The local Windows
installation is not evidence for a Linux image.

## 7. Owner actions

1. ~~Record the exact download URL~~ — done in §3. Retain a copy of the archive
   (`72e3fbaf…616ea6`) if reproducible builds from a dated tag are later
   undesirable, since the local archive has been deleted.
2. Confirm the distribution model, and with counsel confirm the LGPL v3
   obligations in §6 for whichever model is chosen.
3. Decide how the container image will obtain an equivalent LGPL build; verify
   its `--disable-libx264 --disable-libx265` and `-L` banner the same way.
4. Set `DEEPTUTOR_FFMPEG_DIR` (or ensure `PATH` resolves to an LGPL build) in
   every deployment. A deployment that leaves the GPL build on `PATH` will
   report `codec_blocked: gplBuild` and refuse to encode — by design.

## 8. How to re-verify

```bash
# The licence and configuration, from the binary itself:
"$DEEPTUTOR_FFMPEG_DIR/ffmpeg" -hide_banner -version
"$DEEPTUTOR_FFMPEG_DIR/ffmpeg" -hide_banner -L
"$DEEPTUTOR_FFMPEG_DIR/ffmpeg" -hide_banner -encoders

# What the product concluded:
python -c "
from deeptutor.services.media import ffmpeg_build as fb
f, p, src = fb.resolve_binaries()
b = fb.inspect_build(f, p, source=src)
print(b.as_dict()); print('forbidden:', fb.forbidden_encoders_present(b.encoders))"
```

Re-deriving the archive provenance (network access required). The dated tag is
immutable, so this reproduces the same bytes:

```bash
curl -sL -o build.zip \
  "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-25-13-00/ffmpeg-n9.0.2-36-g6882969ce9-win64-lgpl-shared-9.0.zip"
sha256sum build.zip   # 72e3fbaf17f8d5162c3010f9e58872fcb93ba2b03731fd0fff1ca9aabb616ea6

# The two executables inside must hash to the values in §3.
python -c "
import hashlib, zipfile
z = zipfile.ZipFile('build.zip')
for n in z.namelist():
    if n.endswith(('ffmpeg.exe', 'ffprobe.exe')):
        print(n.split('/')[-1], hashlib.sha256(z.read(n)).hexdigest())"
```

Covered by `tests/services/test_ffmpeg_build.py` (licence parsing, GPL and
nonfree detection, encoder filtering, configured-directory precedence, and the
no-fallback rule).
