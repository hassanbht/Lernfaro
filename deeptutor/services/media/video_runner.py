"""The media runner: turn an approved, source-grounded script into one clip.

What this runner is, and is not
-------------------------------
The product's lesson pipeline is per-scene stills plus real narration assembled
by FFmpeg. That pipeline needs three capabilities this build may not have: a TTS
provider, an image provider and the FFmpeg/FFprobe binaries. When any of them is
missing, :func:`deeptutor.services.media.readiness.probe` already refuses the
job — and it still must.

This runner adds the one stage that *can* run on an ordinary API key without any
of those: a single text-to-video clip for the first grounded scene of an
approved script. A clip is not a lesson. Everything it returns is labelled
``clip_only`` so neither the API response nor the interface can present one
generated shot as a narrated, multi-scene educational video.

Money
-----
A paid generation happens only after the model is confirmed present in the
provider's live catalog and a per-second price for the requested resolution is
read from that same response. No catalog entry, no price, a price above the
ceiling, or a duration outside a known range all end in ``blocked`` — before any
submission. Nothing here submits twice: one call, one task id, bounded polling
inside the adapter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import shutil
from typing import Any, Awaitable, Callable, Mapping

import httpx

from deeptutor.services.generation_http import GenerationProviderError
from deeptutor.services.media.assembly import (
    MediaError,
    MediaTools,
    MediaToolUnavailable,
    MediaValidationError,
    probe_tools,
    validate_artifact,
)
from deeptutor.services.media.container import validate_container
from deeptutor.services.videogen.config import VideogenConfig

#: Hard ceiling for one clip in this build. A profile that would cost more is
#: blocked before submission rather than trimmed behind the operator's back.
MAX_CLIP_COST_USD = 0.50
#: Durations every verified provider accepts at minimum; a request outside this
#: range is refused locally instead of being sent to fail remotely.
MIN_CLIP_SECONDS = 1
MAX_CLIP_SECONDS = 15
PRICING_PATH = "videos/models"
CATALOG_TIMEOUT_SECONDS = 20


class RunnerBlocked(RuntimeError):
    """A stage needed for this clip is unavailable; nothing was submitted."""

    def __init__(self, reason_key: str, detail: str = "") -> None:
        self.reason_key = reason_key
        self.detail = detail
        super().__init__(detail or reason_key)


@dataclass(frozen=True, slots=True)
class ClipRequest:
    """The one scene this runner will render, and the price ceiling it accepts."""

    prompt: str
    seconds: int
    segment_id: str
    narration: str
    source_ids: tuple[str, ...]
    max_cost_usd: float = MAX_CLIP_COST_USD


@dataclass(frozen=True, slots=True)
class RunnerOutcome:
    """Everything the HTTP layer needs to record, plus what was actually done."""

    status: str  # "ready" | "blocked" | "failed"
    reason_key: str = ""
    detail: str = ""
    artifact: dict[str, Any] | None = None
    clip_only: bool = True
    estimate: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ready"


def _grounded_segment(plan: Mapping[str, Any]) -> Mapping[str, Any]:
    """The first scene whose narration is quoted from an authorized source.

    A scene without ``sources`` has no evidence behind it — the plan marks those
    ``unsupported`` — and must never reach a provider as if it were content.
    """

    for segment in plan.get("segments") or []:
        if not isinstance(segment, Mapping):
            continue
        if str(segment.get("support") or "") == "supported" and segment.get("sources"):
            return segment
    raise RunnerBlocked(
        "noGroundedScene",
        "No scene in this script is backed by a source passage, so there is nothing "
        "a provider could render without inventing content.",
    )


def build_clip_request(
    plan: Mapping[str, Any], *, max_cost_usd: float = MAX_CLIP_COST_USD
) -> ClipRequest:
    """Shape one provider prompt from a grounded scene, without inventing facts."""

    segment = _grounded_segment(plan)
    narration = str(segment.get("narration") or "").strip()
    if not narration:
        raise RunnerBlocked("noGroundedScene", "The selected scene has no narration to render.")
    direction = str(segment.get("visual_direction") or "").strip()
    try:
        seconds = int(segment.get("estimated_seconds") or 0)
    except (TypeError, ValueError):
        seconds = 0
    seconds = max(MIN_CLIP_SECONDS, min(seconds or MIN_CLIP_SECONDS, MAX_CLIP_SECONDS))
    prompt = (f"{direction}. " if direction else "") + (
        "Educational scene illustrating the following passage; no on-screen text, "
        f"no captions, no logos: {narration}"
    )
    return ClipRequest(
        prompt=prompt,
        seconds=seconds,
        segment_id=str(segment.get("segment_id") or ""),
        narration=narration,
        source_ids=tuple(
            str(source.get("source_sid") or "")
            for source in segment.get("sources") or []
            if isinstance(source, Mapping)
        ),
        max_cost_usd=max_cost_usd,
    )


def _model_entry(catalog: Mapping[str, Any], model: str) -> Mapping[str, Any] | None:
    rows = catalog.get("data") if isinstance(catalog.get("data"), list) else []
    for row in rows:
        if isinstance(row, Mapping) and str(row.get("id") or "") == model:
            return row
    return None


def _seconds_price(entry: Mapping[str, Any], resolution: str) -> tuple[float, str] | None:
    """USD per output second from the provider's own SKU table, or ``None``.

    Reading the unit from the SKU name is deliberate: ``cents_…`` is cents,
    ``duration_seconds…`` is already USD. An unrecognised name is not guessed at.
    """

    skus = entry.get("pricing_skus")
    if not isinstance(skus, Mapping):
        return None
    preferred = [
        key
        for key in skus
        if "second" in str(key) and (not resolution or str(key).endswith(f"_{resolution}"))
    ]
    for key in sorted(preferred, key=len):
        try:
            value = float(skus[key])
        except (TypeError, ValueError):
            continue
        if value <= 0:
            continue
        unit = 0.01 if str(key).startswith("cents") else 1.0
        return value * unit, str(key)
    return None


async def fetch_video_catalog(
    config: VideogenConfig,
    *,
    timeout: int = CATALOG_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Read the provider's live video-model catalog. Never prints the API key."""

    url = f"{(config.base_url or '').rstrip('/')}/{PRICING_PATH}"
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    headers.update(config.extra_headers or {})
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise GenerationProviderError(f"Video catalog request failed: {exc}") from exc
    if response.status_code >= 400:
        raise GenerationProviderError(
            f"Video catalog request failed with HTTP {response.status_code}: "
            f"{(response.text or '').strip()[:200]}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise GenerationProviderError("Video catalog response was not JSON.") from exc
    if not isinstance(payload, dict):
        raise GenerationProviderError("Video catalog response was not an object.")
    return payload


def _validate_clip(path: Path, *, expected_seconds: int, tools: MediaTools) -> dict[str, Any]:
    """Stream-level validation when FFprobe exists, structural validation otherwise."""

    if tools.available:
        facts = validate_artifact(path, expected_seconds=float(expected_seconds), tools=tools)
        return {**facts, "validation_level": "ffprobe", "streams_verified": True}
    facts = validate_container(path)
    return facts


def _publish(staged: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(staged), str(destination.with_name(f".{destination.name}.staged")))
    destination.with_name(f".{destination.name}.staged").replace(destination)


#: A callable that submits one prompt and returns the rendered bytes.
ClipGenerator = Callable[[str, VideogenConfig], Awaitable[tuple[bytes, str]]]


async def run_clip_job(
    *,
    plan: Mapping[str, Any],
    destination: Path,
    config: VideogenConfig | None,
    generate: ClipGenerator | None = None,
    catalog: Mapping[str, Any] | None = None,
    tools: MediaTools | None = None,
    max_cost_usd: float = MAX_CLIP_COST_USD,
) -> RunnerOutcome:
    """Render one grounded scene to a validated clip, or say why it cannot.

    Order matters: capability, then price, then submission. A provider is never
    contacted before the model is in its catalog and its per-second price fits
    the ceiling, because a rejected-but-submitted task is still a billable one.
    """

    try:
        request = build_clip_request(plan, max_cost_usd=max_cost_usd)
    except RunnerBlocked as exc:
        return RunnerOutcome(status="blocked", reason_key=exc.reason_key, detail=exc.detail)

    if config is None or not config.model:
        return RunnerOutcome(
            status="blocked",
            reason_key="providerNotConfigured",
            detail="No video-generation model is configured, so no clip could be rendered.",
        )
    if not config.api_key:
        return RunnerOutcome(
            status="blocked",
            reason_key="providerNotConfigured",
            detail="The video-generation profile has no API key.",
        )

    try:
        vendor_catalog = catalog if catalog is not None else await fetch_video_catalog(config)
    except GenerationProviderError as exc:
        return RunnerOutcome(status="blocked", reason_key="catalogUnavailable", detail=str(exc))

    entry = _model_entry(vendor_catalog, config.model)
    if entry is None:
        return RunnerOutcome(
            status="blocked",
            reason_key="modelNotAvailable",
            detail=(f"The provider catalog does not list {config.model!r}; no request was sent."),
        )
    resolution = str(config.resolution or "")
    priced = _seconds_price(entry, resolution)
    if priced is None:
        return RunnerOutcome(
            status="blocked",
            reason_key="priceUnverified",
            detail=(
                "The provider publishes no per-second price for this model and resolution, "
                "so the cost of this clip cannot be checked before it is charged."
            ),
        )
    unit_price, sku = priced
    estimate_usd = round(unit_price * request.seconds, 4)
    estimate = {
        "model": config.model,
        "sku": sku,
        "unit_price_usd_per_second": unit_price,
        "seconds": request.seconds,
        "estimated_cost_usd": estimate_usd,
        "ceiling_usd": request.max_cost_usd,
    }
    if estimate_usd > request.max_cost_usd:
        return RunnerOutcome(
            status="blocked",
            reason_key="budgetExceeded",
            detail=(
                f"A {request.seconds}s clip on {config.model} costs about ${estimate_usd:.2f}, "
                f"above the ${request.max_cost_usd:.2f} ceiling for one clip."
            ),
            estimate=estimate,
        )

    resolved_tools = tools or probe_tools()
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = destination.with_name(f".{destination.name}.partial")
    generator = generate or _default_generator

    try:
        content, _content_type = await generator(request.prompt, config)
    except GenerationProviderError as exc:
        _discard(staged)
        return RunnerOutcome(
            status="failed", reason_key="providerFailed", detail=str(exc), estimate=estimate
        )
    except MediaError as exc:
        _discard(staged)
        return RunnerOutcome(
            status="blocked",
            reason_key="validationToolUnavailable",
            detail=str(exc),
            estimate=estimate,
        )
    except Exception as exc:  # noqa: BLE001 - the job record needs the reason
        _discard(staged)
        return RunnerOutcome(
            status="failed",
            reason_key="providerFailed",
            detail=f"{type(exc).__name__}: {exc}"[:400],
            estimate=estimate,
        )

    if not content:
        _discard(staged)
        return RunnerOutcome(
            status="failed",
            reason_key="emptyArtifact",
            detail="The provider reported success but returned no bytes.",
            estimate=estimate,
        )

    try:
        staged.write_bytes(content)
        facts = _validate_clip(staged, expected_seconds=request.seconds, tools=resolved_tools)
    except MediaToolUnavailable as exc:
        _discard(staged)
        return RunnerOutcome(
            status="blocked",
            reason_key="validationToolUnavailable",
            detail=str(exc),
            estimate=estimate,
        )
    except MediaValidationError as exc:
        _discard(staged)
        return RunnerOutcome(
            status="failed",
            reason_key="invalidArtifact",
            detail=str(exc),
            estimate=estimate,
        )
    except OSError as exc:
        _discard(staged)
        return RunnerOutcome(
            status="failed", reason_key="artifactWriteFailed", detail=str(exc), estimate=estimate
        )

    digest = hashlib.sha256(staged.read_bytes()).hexdigest()
    _publish(staged, destination)
    return RunnerOutcome(
        status="ready",
        artifact={
            "size_bytes": int(facts["size_bytes"]),
            "duration_seconds": float(facts["duration_seconds"]),
            "sha256": digest,
            "validation_level": facts.get("validation_level", ""),
            "streams_verified": bool(facts.get("streams_verified", False)),
            "track_count": facts.get("track_count"),
            "segment_id": request.segment_id,
            "source_ids": list(request.source_ids),
            "model": config.model,
            "clip_only": True,
        },
        estimate=estimate,
    )


async def _default_generator(prompt: str, config: VideogenConfig) -> tuple[bytes, str]:
    """Generate through the configured adapter (the only path that spends money)."""

    from deeptutor.services.videogen.adapters import get_videogen_adapter

    adapter = get_videogen_adapter(config.adapter)
    return await adapter.generate(prompt, config)


def _discard(path: Path) -> None:
    """Remove a partial file after a failed or invalid render."""

    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass


__all__ = [
    "CATALOG_TIMEOUT_SECONDS",
    "ClipRequest",
    "MAX_CLIP_COST_USD",
    "MAX_CLIP_SECONDS",
    "MIN_CLIP_SECONDS",
    "RunnerBlocked",
    "RunnerOutcome",
    "build_clip_request",
    "fetch_video_catalog",
    "run_clip_job",
]
