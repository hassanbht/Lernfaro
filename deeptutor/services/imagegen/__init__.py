"""Image-generation service — text-to-image via the active model catalog.

Public facade used by the chat tool, the API router and the config test runner.
Config is resolved from ``services.imagegen`` exactly like llm/embedding/tts, so
image providers are configured through the same Settings catalog UI.
"""

from __future__ import annotations

from typing import Any

from deeptutor.services.generation_http import GenerationProviderError
from deeptutor.services.imagegen.adapters import get_imagegen_adapter
from deeptutor.services.imagegen.config import ImagegenConfig


async def generate_image(
    prompt: str,
    *,
    catalog: dict[str, Any] | None = None,
    size: str | None = None,
    quality: str | None = None,
    style: str | None = None,
    n: int = 1,
) -> list[tuple[bytes, str]]:
    """Generate ``n`` images for ``prompt`` using the active imagegen selection.

    Returns a list of ``(image_bytes, content_type)``. ``size`` / ``quality`` /
    ``style`` override the catalog defaults for this call.
    """
    from deeptutor.services.config.provider_runtime import resolve_imagegen_runtime_config

    prompt = (prompt or "").strip()
    if not prompt:
        raise GenerationProviderError("Cannot generate an image from an empty prompt.")
    config = resolve_imagegen_runtime_config(catalog=catalog)
    from deeptutor.services.security.egress import require_model_provider

    # Production egress policy: no prompt leaves for an unapproved provider.
    require_model_provider("imagegen", config.provider_name, config.base_url)
    if size:
        config.size = size
    if quality:
        config.quality = quality
    if style:
        config.style = style
    adapter = get_imagegen_adapter(config.adapter)

    # Accounting: one reservation per provider dispatch, written before the
    # transport. Images are not tokens, so the reservation carries zero tokens
    # and the native unit lives in ``ai_media_invocations``. The prompt itself
    # never enters the accounting record — only the generation knobs.
    from deeptutor.services.media_accounting import (
        CAPABILITY_IMAGEGEN,
        begin_media_dispatch,
    )

    requested = max(1, n)
    dispatch = begin_media_dispatch(
        capability=CAPABILITY_IMAGEGEN,
        modality="image",
        provider=config.provider_name,
        model=config.model,
        operation="generate",
        unit_name="images",
        units_requested=float(requested),
        detail={
            "requested": requested,
            "size": config.size,
            "quality": config.quality,
            "style": config.style,
        },
    )
    try:
        images = await adapter.generate(prompt, config, n=requested)
    except Exception as exc:
        dispatch.failed(detail=f"{type(exc).__name__}: {exc}")
        raise
    # ``len(images)`` is evidence that media was produced, not evidence of what
    # the provider charged: no adapter in this repository returns a usage
    # document, so the settlement records the count and marks the charge unknown.
    dispatch.settled(units_observed=float(len(images)), extra={"returned": len(images)})
    return images


__all__ = ["GenerationProviderError", "ImagegenConfig", "generate_image"]
