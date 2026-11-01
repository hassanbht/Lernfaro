"""Async task-based video-generation adapter.

Text-to-video providers don't share a synchronous standard. The common shape —
used by Volcengine Ark (Seedance) and most others — is a task lifecycle::

    POST {base}/contents/generations/tasks        -> {"id": ...}
    GET  {base}/contents/generations/tasks/{id}   -> {"status": ..., "content": {"video_url": ...}}

This adapter submits the task, polls until it reaches a terminal state, then
downloads the resulting video to bytes. Provider-specific request shaping and
result extraction are isolated in ``_build_submit_payload`` / ``_extract_*`` so
other task-style providers can be supported by subclassing and re-keying the
registry — the polling/download machinery is shared.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from deeptutor.services.generation_http import (
    GenerationProviderError,
    build_auth_headers,
    join_api_path,
    raise_for_provider,
)
from deeptutor.services.videogen.base import BaseVideogenAdapter, ProgressFn, video_poll_budget
from deeptutor.services.videogen.config import VideogenConfig

logger = logging.getLogger(__name__)

SUBMIT_PATH = "contents/generations/tasks"
_SUCCESS_STATES = {"succeeded", "success", "completed", "done"}
_FAILURE_STATES = {"failed", "error", "cancelled", "canceled", "expired"}


class AsyncTaskVideogenAdapter(BaseVideogenAdapter):
    """Submit a generation task, poll to completion, download the video bytes.

    Providers with a different path shape or result endpoint subclass this and
    override ``SUBMIT_PATH`` / ``_build_submit_payload`` / ``_extract_status`` /
    ``_fetch_bytes``; the polling, timeout and cancellation behaviour is shared
    so a new provider cannot invent its own (unbounded) loop.
    """

    #: Relative path of the task collection under the configured API base.
    SUBMIT_PATH = SUBMIT_PATH
    #: Whether completion requires a download URL in the status document.
    #: Providers that only expose an authenticated content endpoint set this to
    #: ``False``; otherwise their finished tasks would poll until the timeout.
    NEEDS_STATUS_URL = True

    @staticmethod
    def _headers(config: VideogenConfig) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            **build_auth_headers(config.auth_style, config.api_key),
            **(config.extra_headers or {}),
        }

    async def submit_task(self, prompt: str, config: VideogenConfig) -> str:
        if not config.base_url:
            raise GenerationProviderError("No endpoint URL configured for video generation.")
        submit_url = join_api_path(config.base_url, self._submit_path())
        payload = self._build_submit_payload(prompt, config)
        logger.debug("videogen submit url=%s model=%s", submit_url, config.model)
        try:
            async with httpx.AsyncClient(timeout=config.request_timeout) as client:
                resp = await client.post(submit_url, headers=self._headers(config), json=payload)
                raise_for_provider(resp, "Video task submission")
                return self._extract_task_id(resp)
        except httpx.HTTPError as exc:
            raise GenerationProviderError(f"Video task submission error: {exc}") from exc

    async def generate(
        self,
        prompt: str,
        config: VideogenConfig,
        *,
        progress: ProgressFn | None = None,
    ) -> tuple[bytes, str]:
        task_id = await self.submit_task(prompt, config)
        await self._notify(progress, f"Submitted video task; rendering… (id={task_id})")
        headers = self._headers(config)
        try:
            async with httpx.AsyncClient(timeout=config.request_timeout) as client:
                video_url = await self._poll(client, config, headers, task_id, progress)
                await self._notify(progress, "Downloading rendered video…")
                content, content_type = await self._fetch_bytes(
                    client, config, headers, task_id, video_url
                )
        except httpx.HTTPError as exc:
            raise GenerationProviderError(f"Video generation request error: {exc}") from exc
        if not content:
            raise GenerationProviderError("Video provider returned an empty file.")
        if not content_type.startswith("video/"):
            content_type = "video/mp4"
        return content, content_type

    async def _fetch_bytes(
        self,
        client: httpx.AsyncClient,
        config: VideogenConfig,
        headers: dict[str, str],
        task_id: str,
        video_url: str,
    ) -> tuple[bytes, str]:
        """Download the finished video.

        The default follows the URL the status payload provided (Volcengine and
        most task-style providers). Providers that only expose an authenticated
        content endpoint override this instead of inventing a second downloader.
        """

        if not video_url:
            raise GenerationProviderError(f"Video task {task_id} finished without a download URL.")
        video_resp = await client.get(video_url)
        raise_for_provider(video_resp, "Video download")
        return video_resp.content, video_resp.headers.get("content-type") or "video/mp4"

    async def _poll(
        self,
        client: httpx.AsyncClient,
        config: VideogenConfig,
        headers: dict[str, str],
        task_id: str,
        progress: ProgressFn | None,
    ) -> str:
        async with video_poll_budget(config.poll_timeout, task_id):
            return await self._poll_until_complete(client, config, headers, task_id, progress)

    async def _poll_until_complete(
        self,
        client: httpx.AsyncClient,
        config: VideogenConfig,
        headers: dict[str, str],
        task_id: str,
        progress: ProgressFn | None,
    ) -> str:
        poll_url = self._status_url(config, task_id)
        deadline = time.monotonic() + config.poll_timeout
        polls = 0
        while True:
            resp = await client.get(poll_url, headers=headers)
            raise_for_provider(resp, "Video task status")
            status, video_url, error = self._extract_status(resp)
            if status in _SUCCESS_STATES and (video_url or not self.NEEDS_STATUS_URL):
                return video_url
            if status in _FAILURE_STATES:
                raise GenerationProviderError(
                    f"Video task {task_id} {status}: {error or 'no detail provided'}"
                )
            if time.monotonic() >= deadline:
                raise GenerationProviderError(
                    f"Video task {task_id} timed out after {config.poll_timeout}s "
                    f"(last status: {status or 'unknown'})."
                )
            polls += 1
            if progress and polls % 3 == 0:
                await self._notify(progress, f"Still rendering video… (status: {status or '…'})")
            await asyncio.sleep(config.poll_interval)

    # --- provider-specific shaping -------------------------------------------

    def _submit_path(self) -> str:
        """Relative path used to submit a task. Override for vendors whose
        submit path is not the Seedance ``contents/generations/tasks`` one.

        The product's OpenRouter adapter sets ``SUBMIT_PATH`` on the class, so the
        default reads that attribute rather than the module constant; providers
        such as xAI override this method outright.
        """
        return self.SUBMIT_PATH

    def _status_url(self, config: VideogenConfig, task_id: str) -> str:
        """Where to poll a submitted task. Providers with a separate status
        path (xAI uses ``/videos/{id}``, not ``/videos/generations/{id}``)
        override this without duplicating the polling loop."""
        return join_api_path(config.base_url, f"{self._submit_path()}/{task_id}")

    @staticmethod
    def _build_submit_payload(prompt: str, config: VideogenConfig) -> dict[str, Any]:
        """Build the submit body (Volcengine Seedance convention).

        Seedance reads generation knobs as text commands appended to the prompt
        (``--ratio 16:9 --resolution 720p --duration 5``). Other task-style
        providers that take structured fields can override this.
        """
        commands = []
        if config.aspect_ratio:
            commands.append(f"--ratio {config.aspect_ratio}")
        if config.resolution:
            commands.append(f"--resolution {config.resolution}")
        if config.duration:
            commands.append(f"--duration {config.duration}")
        text = f"{prompt} {' '.join(commands)}".strip() if commands else prompt
        return {"model": config.model, "content": [{"type": "text", "text": text}]}

    @staticmethod
    def _extract_task_id(resp: httpx.Response) -> str:
        data = resp.json()
        if isinstance(data, dict):
            for key in ("id", "task_id"):
                value = data.get(key)
                if isinstance(value, str) and value:
                    return value
            nested = data.get("data")
            if isinstance(nested, dict) and isinstance(nested.get("id"), str):
                return nested["id"]
        raise GenerationProviderError("Video task submission returned no task id.")

    @staticmethod
    def _extract_status(resp: httpx.Response) -> tuple[str, str, str]:
        """Return ``(status, video_url, error_message)`` from a status payload."""
        data = resp.json()
        if not isinstance(data, dict):
            raise GenerationProviderError("Malformed video task status response.")
        status = str(data.get("status") or data.get("state") or "").lower()
        video_url = ""
        for container in (data.get("content"), data.get("data"), data):
            if isinstance(container, dict):
                video_url = str(container.get("video_url") or container.get("url") or "")
                if video_url:
                    break
        err = data.get("error")
        if isinstance(err, dict):
            error = str(err.get("message") or "")
        else:
            error = str(err or "")
        return status, video_url, error

    @staticmethod
    async def _notify(progress: ProgressFn | None, message: str) -> None:
        if progress is not None:
            await progress(message)


__all__ = ["AsyncTaskVideogenAdapter"]
