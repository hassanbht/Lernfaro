"""OpenRouter video adapter: the asynchronous lifecycle, bounded and single-shot.

The adapter must speak the provider's video API (``/videos``) and never the chat
completions endpoint, must submit exactly one task per generate call, must bound
its polling, and must download through the authenticated content endpoint. Every
HTTP call is faked here; nothing leaves the machine.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from deeptutor.services.generation_http import GenerationProviderError
from deeptutor.services.videogen.adapters.openrouter import OpenRouterVideogenAdapter
from deeptutor.services.videogen.config import VideogenConfig

BASE = "https://openrouter.ai/api/v1"


def _config(**overrides: Any) -> VideogenConfig:
    settings: dict[str, Any] = {
        "model": "x-ai/grok-imagine-video-1.5-lite",
        "provider_name": "openrouter",
        "adapter": "openrouter_video",
        "api_key": "test-key-not-a-secret",
        "base_url": BASE,
        "aspect_ratio": "16:9",
        "duration": "2",
        "resolution": "480p",
        "request_timeout": 5,
        "poll_interval": 0.01,
        "poll_timeout": 5,
    }
    settings.update(overrides)
    return VideogenConfig(**settings)


class _Transport:
    """Records requests and answers them from a per-path script."""

    def __init__(self, statuses: list[dict[str, Any]], content: bytes = b"video-bytes") -> None:
        self.statuses = statuses
        self.content = content
        self.posts: list[tuple[str, dict[str, Any], dict[str, str]]] = []
        self.gets: list[tuple[str, dict[str, str]]] = []
        self.status_calls = 0

    async def post(self, _client, url: str, **kwargs: Any) -> httpx.Response:
        self.posts.append((url, kwargs.get("json") or {}, kwargs.get("headers") or {}))
        return httpx.Response(
            status_code=200,
            json={"id": "task-1", "status": "pending"},
            request=httpx.Request("POST", url),
        )

    async def get(self, _client, url: str, **kwargs: Any) -> httpx.Response:
        headers = kwargs.get("headers") or {}
        self.gets.append((url, headers))
        request = httpx.Request("GET", url)
        if url.endswith("/content"):
            return httpx.Response(
                status_code=200,
                content=self.content,
                headers={"content-type": "video/mp4"},
                request=request,
            )
        index = min(self.status_calls, len(self.statuses) - 1)
        self.status_calls += 1
        return httpx.Response(status_code=200, json=self.statuses[index], request=request)


def _install(monkeypatch, transport: _Transport) -> None:
    async def fake_post(self, url: str, **kwargs: Any) -> httpx.Response:  # noqa: ANN001
        return await transport.post(self, url, **kwargs)

    async def fake_get(self, url: str, **kwargs: Any) -> httpx.Response:  # noqa: ANN001
        return await transport.get(self, url, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)


def test_submit_posts_structured_fields_to_the_video_endpoint(monkeypatch) -> None:
    transport = _Transport([])
    _install(monkeypatch, transport)
    task_id = asyncio.run(OpenRouterVideogenAdapter().submit_task("a plant cell", _config()))
    assert task_id == "task-1"
    url, payload, headers = transport.posts[0]
    assert url == f"{BASE}/videos"
    assert payload == {
        "model": "x-ai/grok-imagine-video-1.5-lite",
        "prompt": "a plant cell",
        "duration": 2,
        "resolution": "480p",
        "aspect_ratio": "16:9",
    }
    assert headers["Authorization"] == "Bearer test-key-not-a-secret"


def test_generate_polls_to_completion_and_downloads_with_auth(monkeypatch) -> None:
    transport = _Transport([{"status": "in_progress"}, {"status": "completed"}])
    _install(monkeypatch, transport)
    content, content_type = asyncio.run(
        OpenRouterVideogenAdapter().generate("a plant cell", _config())
    )
    assert content == b"video-bytes"
    assert content_type == "video/mp4"
    assert len(transport.posts) == 1, "one submission per generate call"
    content_urls = [url for url, _headers in transport.gets if url.endswith("/content")]
    assert content_urls == [f"{BASE}/videos/task-1/content"]
    auth = dict(transport.gets)  # url -> headers
    assert auth[content_urls[0]]["Authorization"] == "Bearer test-key-not-a-secret"


def test_failed_task_raises_the_provider_message(monkeypatch) -> None:
    transport = _Transport([{"status": "failed", "error": {"message": "prompt rejected"}}])
    _install(monkeypatch, transport)
    try:
        asyncio.run(OpenRouterVideogenAdapter().generate("x", _config()))
    except GenerationProviderError as exc:
        assert "failed" in str(exc) and "prompt rejected" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a failed task must not return bytes")
    assert not [url for url, _ in transport.gets if url.endswith("/content")], "no download"


def test_cancelled_and_expired_are_terminal(monkeypatch) -> None:
    for state in ("cancelled", "expired"):
        transport = _Transport([{"status": state}])
        _install(monkeypatch, transport)
        try:
            asyncio.run(OpenRouterVideogenAdapter().generate("x", _config()))
        except GenerationProviderError as exc:
            assert state in str(exc)
        else:  # pragma: no cover
            raise AssertionError(f"{state} must end the poll loop")


def test_polling_is_bounded_by_the_configured_timeout(monkeypatch) -> None:
    transport = _Transport([{"status": "in_progress"}])
    _install(monkeypatch, transport)
    started = time.monotonic()
    try:
        asyncio.run(
            OpenRouterVideogenAdapter().generate("x", _config(poll_interval=0.02, poll_timeout=0.2))
        )
    except GenerationProviderError as exc:
        assert "timed out" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("an unfinished task must time out")
    assert time.monotonic() - started < 5, "the loop must stop at the deadline"
    assert len(transport.posts) == 1, "a timeout must not resubmit the task"


def test_submit_http_error_is_reported_with_status(monkeypatch) -> None:
    async def fake_post(self, url: str, **kwargs: Any) -> httpx.Response:  # noqa: ANN001
        return httpx.Response(
            status_code=402,
            text='{"error":{"message":"insufficient credits"}}',
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    try:
        asyncio.run(OpenRouterVideogenAdapter().submit_task("x", _config()))
    except GenerationProviderError as exc:
        assert "402" in str(exc) and "insufficient credits" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a 402 must not look like a submitted task")


def test_adapter_never_targets_the_chat_completions_endpoint(monkeypatch) -> None:
    transport = _Transport([{"status": "completed"}])
    _install(monkeypatch, transport)
    asyncio.run(OpenRouterVideogenAdapter().generate("x", _config()))
    urls = [url for url, _payload, _headers in transport.posts] + [
        url for url, _h in transport.gets
    ]
    assert all("/chat/completions" not in url for url in urls)
