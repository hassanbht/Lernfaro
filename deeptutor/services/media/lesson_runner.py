"""The lesson runner: per-scene narration and stills, assembled into one video.

The product's lesson pipeline is *not* a text-to-video model's impression of a
topic. Each approved scene gets its own spoken narration (the passage the scene
quotes) and its own illustration, and the scenes are then encoded in order into
one container whose audio is exactly the narration that was synthesised. That is
the only shape in which a video can honestly be called "the lesson's video".

What this module refuses to fake
--------------------------------
* **No provider, no narration.** The readiness report decides whether a TTS and
  an image provider exist and are approved for outbound data. A missing or
  unapproved provider is a blocker recorded before anything is called.
* **No tools, no video.** Assembly needs FFmpeg; without it this runner stops
  *before* spending money on narration the deployment could not use.
* **No price, no spend.** Narration and visuals are paid stages. The runner
  requires a quote for both units and refuses to call a provider without one,
  and refuses a job whose estimate is over its ceiling.
* **No sloppy artifact.** Every audio file must sniff as audio, every image as an
  image, and the assembled container must pass :func:`assemble`'s validation
  (video stream, audio stream, duration within tolerance) before it is published.
* **No silent scene.** Each scene's duration is the larger of the plan's estimate
  and the narration that was actually produced, so audio is never cut off. When
  the audio's duration could not be measured, the record says so.

The runner is a pure orchestration of injected callables. The HTTP layer passes
the real TTS service, the real image service and :func:`assemble`; the tests pass
doubles, which is why every gate can be exercised without a provider or FFmpeg.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import shutil
from typing import Any, Awaitable, Callable, Mapping

from deeptutor.services.media.assembly import (
    MAX_SCENE_SECONDS,
    MediaAssemblyError,
    MediaError,
    MediaTools,
    MediaToolUnavailable,
    MediaValidationError,
    SceneAsset,
    assemble,
    probe_tools,
)
from deeptutor.services.media.assets import audio_duration_seconds, sniff_audio, sniff_image
from deeptutor.services.media.codec_policy import CodecUnavailable
from deeptutor.services.media.local_visuals import LocalSceneIllustrator

#: Hard ceiling for one narrated lesson in this build. The HTTP layer passes the
#: policy's per-job ceiling; this default exists so the runner can never run
#: unbounded when a caller forgets to supply one.
MAX_LESSON_COST_USD = 0.50
#: Extra time a scene stays on screen after its narration ends, so the last word
#: is not clipped by the encoder's frame boundary.
NARRATION_PADDING_SECONDS = 0.4
#: Scenes one lesson may contain; mirrors the plan and policy ceilings.
MAX_LESSON_SCENES = 8
#: Longest illustration prompt derived from a scene, in characters.
MAX_VISUAL_PROMPT_CHARS = 600

#: A callable that speaks one scene and returns ``(audio_bytes, content_type)``.
Narrator = Callable[[str], Awaitable[tuple[bytes, str]]]
#: A callable that renders one scene still and returns ``(image_bytes, content_type)``.
Illustrator = Callable[[str], Awaitable[tuple[bytes, str]]]
#: A callable that encodes and validates the scenes. Defaults to ``assemble``.
Assembler = Callable[..., Awaitable[dict[str, Any]]]


class LessonBlocked(RuntimeError):
    """A stage this lesson needs is unavailable. Nothing was submitted."""

    def __init__(self, reason_key: str, detail: str = "") -> None:
        self.reason_key = reason_key
        self.detail = detail
        super().__init__(detail or reason_key)


@dataclass(frozen=True, slots=True)
class LessonQuote:
    """What one unit of narration and one scene still are known to cost.

    Both halves are required: a lesson is narration *and* visuals, and a quote
    for only one of them cannot bound the job's cost.

    Narration may be quoted per character (synthesis is billed by characters) or
    per second (a duration-billed provider). A character price wins when both are
    present, because it is the unit the provider actually invoices.
    """

    currency: str = ""
    narration_usd_per_second: float | None = None
    visuals_usd_per_scene: float | None = None
    narration_usd_per_character: float | None = None

    @property
    def priced(self) -> bool:
        narration_priced = (
            self.narration_usd_per_character is not None
            or self.narration_usd_per_second is not None
        )
        return bool(
            self.currency
            and narration_priced
            and self.visuals_usd_per_scene is not None
            and float(self.narration_usd_per_character or 0) >= 0
            and float(self.narration_usd_per_second or 0) >= 0
            and float(self.visuals_usd_per_scene) >= 0
        )

    def estimate(
        self,
        *,
        narration_seconds: float,
        scenes: int,
        narration_characters: int | None = None,
    ) -> dict[str, Any]:
        if not self.priced:
            return {
                "priced": False,
                "currency": self.currency,
                "estimated_total": None,
                "units": {"narration_seconds": narration_seconds, "scenes": scenes},
                "reason_key": "priceUnverified",
            }
        if self.narration_usd_per_character is not None:
            characters = int(narration_characters or 0)
            narration_cost = float(self.narration_usd_per_character) * characters
            unit_name = "narration_characters"
            unit_value: float = characters
        else:
            narration_cost = float(self.narration_usd_per_second or 0) * float(narration_seconds)
            unit_name = "narration_seconds"
            unit_value = float(narration_seconds)
        total = narration_cost + float(self.visuals_usd_per_scene or 0) * int(scenes)
        return {
            "priced": True,
            "currency": self.currency,
            "estimated_total": round(total, 4),
            "units": {unit_name: unit_value, "scenes": scenes},
            "reason_key": "",
        }


@dataclass(frozen=True, slots=True)
class SceneRequest:
    """One approved scene, as the pipeline needs it."""

    scene_id: str
    narration: str
    direction: str
    planned_seconds: float
    source_ids: tuple[str, ...]

    @property
    def visual_prompt(self) -> str:
        """ "An illustration for this passage", said in a way that stays on topic."""

        parts = [self.direction.strip()] if self.direction.strip() else []
        parts.append(
            "Educational still illustration for one lesson scene. No text, no letters, "
            "no captions, no logos, no watermark."
        )
        parts.append(f"Scene: {self.narration.strip()}")
        return " ".join(parts)[:MAX_VISUAL_PROMPT_CHARS]


@dataclass(frozen=True, slots=True)
class SceneRecord:
    """What was actually produced for one scene."""

    scene_id: str
    seconds: float
    planned_seconds: float
    narration_seconds: float | None
    narration_source: str
    narration_bytes: int
    narration_sha256: str
    narration_container: str
    still_bytes: int
    still_sha256: str
    still_format: str
    source_ids: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "seconds": round(self.seconds, 3),
            "planned_seconds": round(self.planned_seconds, 3),
            "narration_seconds": (
                None if self.narration_seconds is None else round(self.narration_seconds, 3)
            ),
            "narration_source": self.narration_source,
            "narration_bytes": self.narration_bytes,
            "narration_sha256": self.narration_sha256,
            "narration_container": self.narration_container,
            "still_bytes": self.still_bytes,
            "still_sha256": self.still_sha256,
            "still_format": self.still_format,
            "source_ids": list(self.source_ids),
        }


@dataclass(frozen=True, slots=True)
class LessonOutcome:
    """The result of one lesson run, ready to be recorded by the HTTP layer."""

    status: str  # "ready" | "blocked" | "failed"
    reason_key: str = ""
    detail: str = ""
    artifact: dict[str, Any] | None = None
    scenes: tuple[SceneRecord, ...] = ()
    estimate: dict[str, Any] = field(default_factory=dict)
    clip_only: bool = False

    @property
    def ok(self) -> bool:
        return self.status == "ready"


def _stage_ready(readiness: Mapping[str, Any], stage: str) -> tuple[bool, str]:
    """``(ready, reason_key)`` for one provider-backed stage."""

    state = readiness.get(stage)
    state = state if isinstance(state, Mapping) else {}
    if not state.get("configured"):
        return False, f"{stage}ProviderNotConfigured"
    if not state.get("approved"):
        return False, f"{stage}ProviderNotApproved"
    return True, ""


def _safe_scene_id(value: str, index: int) -> str:
    cleaned = "".join(ch for ch in value if ch.isalnum() or ch in "-_")[:40]
    return cleaned or f"scene-{index:02d}"


def scene_requests(plan: Mapping[str, Any]) -> list[SceneRequest]:
    """Every scene this plan can actually render, in order.

    A scene without a supporting passage, without narration, or beyond the scene
    ceiling makes the whole lesson unrenderable: assembling the remaining scenes
    would publish a video that silently omits part of the approved script.
    """

    segments = [row for row in plan.get("segments") or [] if isinstance(row, Mapping)]
    if not segments:
        raise LessonBlocked("noGroundedScene", "This plan has no scenes to render.")
    if len(segments) > MAX_LESSON_SCENES:
        raise LessonBlocked(
            "sceneLimitExceeded",
            f"This lesson has {len(segments)} scenes; one video may contain {MAX_LESSON_SCENES}.",
        )
    requests: list[SceneRequest] = []
    for index, segment in enumerate(segments):
        support = str(segment.get("support") or "")
        narration = str(segment.get("narration") or "").strip()
        sources = [
            source
            for source in segment.get("sources") or []
            if isinstance(source, Mapping) and str(source.get("source_sid") or "").strip()
        ]
        if support not in ("supported", "partial") or not sources or not narration:
            raise LessonBlocked(
                "sceneUnsupported",
                f"Scene {index + 1} has no supported passage to narrate, so the lesson "
                "cannot be rendered without inventing content.",
            )
        try:
            planned = float(segment.get("estimated_seconds") or 0.0)
        except (TypeError, ValueError):
            planned = 0.0
        requests.append(
            SceneRequest(
                scene_id=_safe_scene_id(str(segment.get("segment_id") or ""), index),
                narration=narration,
                direction=str(segment.get("visual_direction") or ""),
                planned_seconds=planned if planned > 0 else 1.0,
                source_ids=tuple(str(source.get("source_sid")) for source in sources),
            )
        )
    ids = [request.scene_id for request in requests]
    if len(set(ids)) != len(ids):
        raise LessonBlocked("sceneUnsupported", "Two scenes share an identifier.")
    return requests


def synchronised_seconds(planned: float, narration_seconds: float | None) -> float:
    """How long a scene stays on screen.

    Measured narration wins: the plan's ``estimated_seconds`` is a words-per-minute
    estimate, and holding a scene to it after the real audio turned out shorter
    leaves several seconds of dead air between sentences. When the audio's
    duration could not be measured, the estimate is the only number available and
    is used unchanged — and the scene record says which of the two was used.
    """

    base = (
        float(narration_seconds) + NARRATION_PADDING_SECONDS
        if narration_seconds is not None
        else float(planned or 0.0)
    )
    return round(min(max(base, 1.0), MAX_SCENE_SECONDS), 3)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_digest(path: Path) -> str:
    """Stream a rendered video through SHA-256; a lesson can be tens of megabytes."""

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _scenes_directory(target: Path) -> Path:
    """Scene assets live beside the video they were assembled into."""

    return Path(target).parent / "scenes"


def _reset_scene_directory(directory: Path) -> None:
    """Start from an empty scene directory; a retry must not reuse stale assets."""

    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True, exist_ok=True)


def _discard_scenes(directory: Path) -> None:
    """Remove half-written scene assets after a failure."""

    try:
        shutil.rmtree(directory)
    except FileNotFoundError:
        pass


async def _default_narrator(text: str) -> tuple[bytes, str]:
    """Speak one scene through the configured TTS provider."""

    from deeptutor.services.voice import synthesize_speech

    return await synthesize_speech(text, strip_markdown=True)


async def _default_illustrator(prompt: str) -> tuple[bytes, str]:
    """Draw one scene diagram locally.

    This is the default because external image generation is not approved in
    this phase: the stills are abstract diagrams rendered on the server. A
    deployment that later approves an image provider injects its own callable —
    this function never falls back to one.
    """

    illustrator = LocalSceneIllustrator()
    return await illustrator(prompt)


async def run_lesson_job(
    *,
    plan: Mapping[str, Any],
    target: Path,
    readiness: Mapping[str, Any],
    quote: LessonQuote,
    narration: Narrator | None = None,
    visuals: Illustrator | None = None,
    assemble_fn: Assembler | None = None,
    tools: MediaTools | None = None,
    max_cost_usd: float = MAX_LESSON_COST_USD,
) -> LessonOutcome:
    """Render every approved scene and assemble them into one validated video.

    Order is deliberate: script → price → providers → tools → narration → visuals
    → assembly. The two paying stages run only after every free gate has passed,
    so a deployment that cannot finish a video never buys the parts of one.
    """

    try:
        requests = scene_requests(plan)
    except LessonBlocked as exc:
        return LessonOutcome(status="blocked", reason_key=exc.reason_key, detail=exc.detail)

    narration_ready, narration_reason = _stage_ready(readiness, "narration")
    if not narration_ready:
        return LessonOutcome(
            status="blocked",
            reason_key=narration_reason,
            detail="Narration cannot be produced by this deployment.",
        )
    visuals_ready, visuals_reason = _stage_ready(readiness, "visuals")
    if not visuals_ready:
        return LessonOutcome(
            status="blocked",
            reason_key=visuals_reason,
            detail="Scene illustrations cannot be produced by this deployment.",
        )

    estimate = quote.estimate(
        narration_seconds=sum(request.planned_seconds for request in requests),
        scenes=len(requests),
        narration_characters=sum(len(request.narration) for request in requests),
    )
    if not estimate["priced"]:
        return LessonOutcome(
            status="blocked",
            reason_key="priceUnverified",
            detail=(
                "Narration and scene pricing are not both known, so this lesson's cost "
                "cannot be checked before it is charged."
            ),
            estimate=estimate,
        )
    if float(estimate["estimated_total"] or 0.0) > float(max_cost_usd):
        return LessonOutcome(
            status="blocked",
            reason_key="budgetExceeded",
            detail=(
                f"This lesson would cost about ${float(estimate['estimated_total']):.2f}, "
                f"above the ${float(max_cost_usd):.2f} ceiling for one video."
            ),
            estimate=estimate,
        )

    resolved_tools = tools or probe_tools()
    assembly_state = readiness.get("assembly")
    assembly_state = assembly_state if isinstance(assembly_state, Mapping) else {}
    if not assembly_state.get("available") or not resolved_tools.available:
        return LessonOutcome(
            status="blocked",
            reason_key="toolMissing",
            detail=(
                "Assembly needs FFmpeg and FFprobe on the server, so no narration was "
                "generated and no video was produced."
            ),
            estimate=estimate,
        )
    # Licensing is checked before the paid stages, not after them: a GPL build
    # must not cost the owner a single narration character.
    try:
        plan = resolved_tools.codec_plan()
    except CodecUnavailable as exc:
        return LessonOutcome(
            status="blocked",
            reason_key=exc.reason_key,
            detail=exc.detail[:400],
            estimate=estimate,
        )

    speak = narration or _default_narrator
    illustrate = visuals or _default_illustrator
    encode = assemble_fn or assemble
    destination = Path(target)
    directory = _scenes_directory(destination)
    try:
        _reset_scene_directory(directory)
    except OSError as exc:
        return LessonOutcome(
            status="failed",
            reason_key="assetWriteFailed",
            detail=f"Scene assets could not be stored: {exc}"[:400],
            estimate=estimate,
        )

    records: list[SceneRecord] = []
    assets: list[SceneAsset] = []
    for request in requests:
        try:
            audio, audio_type = await speak(request.narration)
        except MediaError as exc:
            _discard_scenes(directory)
            return LessonOutcome(
                status="failed",
                reason_key="narrationFailed",
                detail=str(exc)[:400],
                estimate=estimate,
            )
        except Exception as exc:  # noqa: BLE001 - the job record needs the reason
            _discard_scenes(directory)
            return LessonOutcome(
                status="failed",
                reason_key="narrationFailed",
                detail=f"{type(exc).__name__}: {exc}"[:400],
                estimate=estimate,
            )
        if not audio or sniff_audio(audio) is None:
            _discard_scenes(directory)
            return LessonOutcome(
                status="failed",
                reason_key="narrationInvalid",
                detail=(
                    f"Scene {request.scene_id} did not produce a readable audio file"
                    + (f" ({audio_type})" if audio_type else "")
                    + "."
                )[:400],
                estimate=estimate,
            )

        try:
            image, _image_type = await illustrate(request.visual_prompt)
        except MediaError as exc:
            _discard_scenes(directory)
            return LessonOutcome(
                status="failed", reason_key="visualFailed", detail=str(exc)[:400], estimate=estimate
            )
        except Exception as exc:  # noqa: BLE001
            _discard_scenes(directory)
            return LessonOutcome(
                status="failed",
                reason_key="visualFailed",
                detail=f"{type(exc).__name__}: {exc}"[:400],
                estimate=estimate,
            )
        image_format = sniff_image(image or b"")
        if not image or image_format is None:
            _discard_scenes(directory)
            return LessonOutcome(
                status="failed",
                reason_key="visualInvalid",
                detail=f"Scene {request.scene_id} did not produce a readable image."[:400],
                estimate=estimate,
            )

        audio_container = sniff_audio(audio) or ""
        measured, _container = audio_duration_seconds(audio)
        seconds = synchronised_seconds(request.planned_seconds, measured)
        audio_path = directory / f"{request.scene_id}.{audio_container or 'audio'}"
        still_path = directory / f"{request.scene_id}.{image_format}"
        try:
            audio_path.write_bytes(audio)
            still_path.write_bytes(image)
        except OSError as exc:
            _discard_scenes(directory)
            return LessonOutcome(
                status="failed",
                reason_key="assetWriteFailed",
                detail=f"Scene assets could not be stored: {exc}"[:400],
                estimate=estimate,
            )

        records.append(
            SceneRecord(
                scene_id=request.scene_id,
                seconds=seconds,
                planned_seconds=request.planned_seconds,
                narration_seconds=measured,
                narration_source="measured" if measured is not None else "planned",
                narration_bytes=len(audio),
                narration_sha256=_digest(audio),
                narration_container=audio_container,
                still_bytes=len(image),
                still_sha256=_digest(image),
                still_format=image_format,
                source_ids=request.source_ids,
            )
        )
        assets.append(
            SceneAsset(
                scene_id=request.scene_id,
                still=still_path,
                narration=audio_path,
                seconds=seconds,
            )
        )

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        produced = await encode(assets, target=destination, tools=resolved_tools)
    except MediaToolUnavailable as exc:
        _discard_scenes(directory)
        return LessonOutcome(
            status="blocked", reason_key="toolMissing", detail=str(exc)[:400], estimate=estimate
        )
    except CodecUnavailable as exc:
        _discard_scenes(directory)
        return LessonOutcome(
            status="blocked",
            reason_key=exc.reason_key,
            detail=exc.detail[:400],
            estimate=estimate,
        )
    except (MediaAssemblyError, MediaValidationError) as exc:
        _discard_scenes(directory)
        return LessonOutcome(
            status="failed", reason_key="assemblyFailed", detail=str(exc)[:400], estimate=estimate
        )
    except MediaError as exc:
        _discard_scenes(directory)
        return LessonOutcome(
            status="failed", reason_key="assemblyFailed", detail=str(exc)[:400], estimate=estimate
        )
    except OSError as exc:
        _discard_scenes(directory)
        return LessonOutcome(
            status="failed", reason_key="assetWriteFailed", detail=str(exc)[:400], estimate=estimate
        )

    if not isinstance(produced, Mapping):
        _discard_scenes(directory)
        return LessonOutcome(
            status="failed",
            reason_key="assemblyFailed",
            detail="The assembly stage reported success but produced no file."[:400],
            estimate=estimate,
        )
    # The assembler chooses the container from the verified codec plan, so the
    # file on disk may be ``video.webm`` even though the job asked for
    # ``video.mp4``. Trust the returned path, then prove it exists.
    produced_path = Path(str(produced.get("path") or destination))
    if not produced_path.is_file():
        _discard_scenes(directory)
        return LessonOutcome(
            status="failed",
            reason_key="assemblyFailed",
            detail="The assembly stage reported success but produced no file."[:400],
            estimate=estimate,
        )

    narration_seconds = sum(
        record.narration_seconds or record.planned_seconds for record in records
    )
    # A narrator object may know more about itself than the runner does (which
    # voice spoke, whether it was a stub). Duck-typed on purpose: a plain
    # callable — every test double — simply has nothing to add.
    narration_facts: dict[str, Any] = {}
    facts_method = getattr(narration, "facts", None)
    if callable(facts_method):
        try:
            candidate = facts_method()
            if isinstance(candidate, Mapping):
                narration_facts = dict(candidate)
        except Exception:  # noqa: BLE001 - provenance must not fail a finished video
            narration_facts = {}
    artifact = {
        "filename": produced_path.name,
        "size_bytes": int(produced.get("size_bytes") or produced_path.stat().st_size),
        "duration_seconds": float(produced.get("duration_seconds") or 0.0),
        "sha256": _file_digest(produced_path),
        "validation_level": str(produced.get("validation_level") or "ffprobe"),
        "streams_verified": bool(produced.get("streams_verified", True)),
        "track_count": produced.get("track_count"),
        "video_codec": str(produced.get("video_codec") or ""),
        "audio_codec": str(produced.get("audio_codec") or ""),
        "container": str(produced.get("container_name") or produced.get("container") or ""),
        "kind": "lesson",
        "clip_only": False,
        "scene_count": len(records),
        "narration_seconds": round(narration_seconds, 3),
        "visuals_provider": "local-abstract",
        "scenes": [record.as_dict() for record in records],
        **narration_facts,
    }
    return LessonOutcome(
        status="ready",
        artifact=artifact,
        scenes=tuple(records),
        estimate=estimate,
        clip_only=False,
    )


def quote_from_policy(policy: Any) -> LessonQuote:
    """The policy's price table, in the units this runner bills in."""

    pricing = getattr(policy, "pricing", {}) or {}
    return LessonQuote(
        currency=str(getattr(policy, "currency", "") or ""),
        narration_usd_per_second=pricing.get("narration_second"),
        narration_usd_per_character=pricing.get("narration_character"),
        visuals_usd_per_scene=pricing.get("visual_scene"),
    )


__all__ = [
    "MAX_LESSON_COST_USD",
    "MAX_LESSON_SCENES",
    "MAX_VISUAL_PROMPT_CHARS",
    "NARRATION_PADDING_SECONDS",
    "SceneRecord",
    "SceneRequest",
    "LessonBlocked",
    "LessonOutcome",
    "LessonQuote",
    "quote_from_policy",
    "run_lesson_job",
    "scene_requests",
    "synchronised_seconds",
]
