"""Video-generation service — text-to-video via the active model catalog.

Public facade used by the chat tool, the API router and the config test runner.
Config is resolved from ``services.videogen`` exactly like llm/embedding/tts, so
video providers are configured through the same Settings catalog UI.

Generation is an async task (submit → poll → download); pass ``progress`` to
forward render status to the caller (e.g. the chat stream).
"""

from __future__ import annotations

from typing import Any

from deeptutor.services.generation_http import GenerationProviderError
from deeptutor.services.videogen.adapters import get_videogen_adapter
from deeptutor.services.videogen.base import ProgressFn
from deeptutor.services.videogen.config import VideogenConfig


async def generate_video(
    prompt: str,
    *,
    catalog: dict[str, Any] | None = None,
    aspect_ratio: str | None = None,
    duration: str | None = None,
    resolution: str | None = None,
    progress: ProgressFn | None = None,
) -> tuple[bytes, str]:
    """Generate one video for ``prompt`` using the active videogen selection.

    Returns ``(video_bytes, content_type)``. ``aspect_ratio`` / ``duration`` /
    ``resolution`` override the catalog defaults for this call.
    """
    from deeptutor.services.config.provider_runtime import resolve_videogen_runtime_config

    prompt = (prompt or "").strip()
    if not prompt:
        raise GenerationProviderError("Cannot generate a video from an empty prompt.")
    config = resolve_videogen_runtime_config(catalog=catalog)
    from deeptutor.services.security.egress import require_model_provider

    # Production egress policy: no prompt leaves for an unapproved provider.
    require_model_provider("videogen", config.provider_name, config.base_url)
    if aspect_ratio:
        config.aspect_ratio = aspect_ratio
    if duration:
        config.duration = duration
    if resolution:
        config.resolution = resolution
    adapter = get_videogen_adapter(config.adapter)

    # One reservation per *submission*. Polling inside the adapter is part of the
    # same dispatch and must never create a second generation charge.
    from deeptutor.services.media_accounting import (
        CAPABILITY_VIDEOGEN,
        begin_media_dispatch,
    )

    dispatch = begin_media_dispatch(
        capability=CAPABILITY_VIDEOGEN,
        modality="video",
        provider=config.provider_name,
        model=config.model,
        operation="generate",
        unit_name="video_jobs",
        units_requested=1.0,
        detail={
            "duration": config.duration,
            "resolution": config.resolution,
            "aspect_ratio": config.aspect_ratio,
        },
    )
    try:
        video, content_type = await adapter.generate(prompt, config, progress=progress)
    except Exception as exc:
        # A render that failed after submission may still have been charged: the
        # reservation stays charged and the media row records unknown units.
        dispatch.failed(detail=f"{type(exc).__name__}: {exc}")
        raise
    dispatch.settled(units_observed=1.0, extra={"delivered": True})
    return video, content_type


async def probe_video(prompt: str, *, catalog: dict[str, Any] | None = None) -> str:
    """Submit a video task and return its id without waiting for the render.

    Used by the Settings "Test connection" probe to validate endpoint + auth +
    model cheaply (a full render is slow and billable).
    """
    from deeptutor.services.config.provider_runtime import resolve_videogen_runtime_config

    prompt = (prompt or "").strip() or "A short test clip."
    config = resolve_videogen_runtime_config(catalog=catalog)
    adapter = get_videogen_adapter(config.adapter)

    # A connection probe submits a real task, so it is a real billable dispatch
    # and is accounted as one. Keeping it visible is the point: an unaccounted
    # probe is exactly the kind of charge that disappears.
    from deeptutor.services.media_accounting import (
        CAPABILITY_VIDEOGEN,
        begin_media_dispatch,
    )

    dispatch = begin_media_dispatch(
        capability=CAPABILITY_VIDEOGEN,
        modality="video",
        provider=config.provider_name,
        model=config.model,
        operation="probe",
        unit_name="video_jobs",
        units_requested=1.0,
        detail={
            "duration": config.duration,
            "resolution": config.resolution,
            "probe": True,
        },
    )
    try:
        task_id = await adapter.submit_task(prompt, config)
    except Exception as exc:
        dispatch.failed(status="failed_before_dispatch", detail=f"{type(exc).__name__}: {exc}")
        raise
    # The provider job id is the only durable correlation the adapters expose.
    dispatch.submitted(task_id)
    dispatch.settled(units_observed=1.0, provider_task_id=task_id, extra={"probe": True})
    return task_id


__all__ = ["GenerationProviderError", "VideogenConfig", "generate_video", "probe_video"]
