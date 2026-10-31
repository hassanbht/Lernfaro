"""OpenRouter text-to-video adapter.

OpenRouter's video API is asynchronous like the other task-style providers, but
its path shape and status document differ enough that it gets its own adapter
rather than a re-keyed Volcengine one:

    POST {base}/videos                  -> {"id": "...", "status": "pending", ...}
    GET  {base}/videos/{id}             -> {"status": "in_progress"|"completed"|...}
    GET  {base}/videos/{id}/content     -> the video bytes (bearer required)

The download is deliberately *not* taken from the status payload's ``urls``:
those are provider-signed links with their own expiry. Fetching through the
documented content endpoint keeps ownership checks, transport errors and the
request timeout in one place.

Pricing is per model and per second, published by ``GET /videos/models``; this
adapter never estimates it. The caller that decides whether a job may spend
money is :mod:`deeptutor.services.media.video_runner`.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from deeptutor.services.generation_http import GenerationProviderError, raise_for_provider
from deeptutor.services.videogen.adapters.async_task import AsyncTaskVideogenAdapter
from deeptutor.services.videogen.config import VideogenConfig

logger = logging.getLogger(__name__)


class OpenRouterVideogenAdapter(AsyncTaskVideogenAdapter):
    """Submit → poll → download through OpenRouter's video endpoints."""

    SUBMIT_PATH = "videos"
    NEEDS_STATUS_URL = False

    @staticmethod
    def _build_submit_payload(prompt: str, config: VideogenConfig) -> dict[str, Any]:
        """Structured fields, not Volcengine's prompt command suffixes."""
        payload: dict[str, Any] = {"model": config.model, "prompt": prompt}
        if config.duration:
            try:
                payload["duration"] = int(float(config.duration))
            except (TypeError, ValueError) as exc:
                raise GenerationProviderError(
                    f"Video duration {config.duration!r} is not a number of seconds."
                ) from exc
        if config.resolution:
            payload["resolution"] = config.resolution
        if config.aspect_ratio:
            payload["aspect_ratio"] = config.aspect_ratio
        return payload

    @staticmethod
    def _extract_status(resp: httpx.Response) -> tuple[str, str, str]:
        """OpenRouter reports ``status`` at the top level, with no video URL.

        The returned URL is always empty on purpose: the bytes come from the
        content endpoint in :meth:`_fetch_bytes`, so a status document cannot
        redirect the download elsewhere.
        """
        try:
            data = resp.json()
        except ValueError as exc:
            raise GenerationProviderError("Malformed video task status response.") from exc
        if not isinstance(data, dict):
            raise GenerationProviderError("Malformed video task status response.")
        status = str(data.get("status") or "").lower()
        error = data.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "")
        else:
            message = str(error or "")
        return status, "", message

    async def _fetch_bytes(
        self,
        client: httpx.AsyncClient,
        config: VideogenConfig,
        headers: dict[str, str],
        task_id: str,
        video_url: str,
    ) -> tuple[bytes, str]:
        content_url = f"{(config.base_url or '').rstrip('/')}/{self.SUBMIT_PATH}/{task_id}/content"
        response = await client.get(content_url, headers=headers)
        raise_for_provider(response, "Video download")
        content_type = response.headers.get("content-type") or "video/mp4"
        return response.content, content_type


__all__ = ["OpenRouterVideogenAdapter"]
