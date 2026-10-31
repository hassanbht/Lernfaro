"""Embedding recovery: transport, payload and space-compatibility guards.

Phase 4.12.2 recovered a working free embedding route (``nvidia/nemotron-3.5-embed-1b:free``);
the configured ``…-8b:free`` route answers HTTP 504 after the gateway's own
60-second upstream timeout. These tests pin the failure handling that recovery
proved necessary — an unavailable endpoint, a malformed body, inconsistent
vector widths, and a provider the deployment has not approved — so a broken
route fails loudly instead of producing a half-filled index.

They never contact a provider: ``httpx.AsyncClient.post`` is patched.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import httpx

from deeptutor.services.embedding import client as embedding_client_module
from deeptutor.services.embedding.adapters.base import EmbeddingProviderError, EmbeddingRequest
from deeptutor.services.embedding.adapters.openai_compatible import (
    OpenAICompatibleEmbeddingAdapter,
)
from deeptutor.services.embedding.client import EmbeddingClient
from deeptutor.services.embedding.config import EmbeddingConfig
from deeptutor.services.embedding.validation import validate_embedding_batch
from deeptutor.services.security.egress import ExternalProviderDenied

URL = "https://openrouter.ai/api/v1/embeddings"


def _adapter(**overrides: Any) -> OpenAICompatibleEmbeddingAdapter:
    settings: dict[str, Any] = {
        "api_key": "test-key-not-a-secret",
        "base_url": URL,
        "api_version": None,
        "model": "nvidia/nemotron-3.5-embed-1b:free",
        "dimensions": 0,
        "send_dimensions": False,
        "request_timeout": 5,
        "extra_headers": {},
    }
    settings.update(overrides)
    return OpenAICompatibleEmbeddingAdapter(settings)


def _config(**overrides: Any) -> EmbeddingConfig:
    settings: dict[str, Any] = {
        "model": "nvidia/nemotron-3.5-embed-1b:free",
        "api_key": "test-key-not-a-secret",
        "base_url": URL,
        "effective_url": URL,
        "binding": "openrouter",
        "provider_name": "openrouter",
        "dim": 0,
        "send_dimensions": False,
        "batch_size": 2,
        "request_timeout": 5,
    }
    settings.update(overrides)
    return EmbeddingConfig(**settings)


def _reply(monkeypatch, response: httpx.Response) -> None:
    async def fake_post(self, url: str, **kwargs: Any) -> httpx.Response:  # noqa: ANN001
        return response

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)


def _response(status: int, body: Any = None, text: str | None = None) -> httpx.Response:
    request = httpx.Request("POST", URL)
    if text is not None:
        return httpx.Response(status_code=status, text=text, request=request)
    return httpx.Response(status_code=status, json=body, request=request)


def test_gateway_504_is_reported_with_status_not_a_silent_empty_index(monkeypatch) -> None:
    """The configured :free 8b route answers 504; the error must carry the status."""

    _reply(
        monkeypatch,
        _response(
            504,
            text='{"error":{"message":"Worker upstream fetch timed out after 60000ms","code":504}}',
        ),
    )
    error: EmbeddingProviderError | None = None
    try:
        asyncio.run(_adapter().embed(EmbeddingRequest(texts=["سلام"], model="nvidia/x")))
    except EmbeddingProviderError as exc:
        error = exc
    assert error is not None, "a 504 must raise instead of returning no vectors"
    assert error.status == 504
    assert "504" in str(error)
    assert "test-key-not-a-secret" not in str(error), "an error must never echo the API key"


def test_successful_recovered_route_returns_dense_vectors(monkeypatch) -> None:
    """A live 200 from the 1b model is parsed into usable float vectors."""

    _reply(
        monkeypatch,
        _response(
            200,
            body={
                "object": "list",
                "data": [
                    {"object": "embedding", "embedding": [0.1, -0.2, 0.3]},
                    {"object": "embedding", "embedding": [0.4, 0.5, -0.6]},
                ],
                "model": "nvidia/nemotron-3.5-embed-1b:free",
                "usage": {"prompt_tokens": 12, "total_tokens": 12, "cost": 0},
            },
        ),
    )
    response = asyncio.run(
        _adapter().embed(EmbeddingRequest(texts=["یک", "دو"], model="nvidia/x"))
    )
    assert response.dimensions == 3
    assert len(response.embeddings) == 2
    assert response.usage["cost"] == 0


def test_non_json_200_body_is_rejected_with_a_diagnosis(monkeypatch) -> None:
    _reply(monkeypatch, _response(200, text="<html>gateway</html>"))
    error: EmbeddingProviderError | None = None
    try:
        asyncio.run(_adapter().embed(EmbeddingRequest(texts=["سلام"], model="nvidia/x")))
    except EmbeddingProviderError as exc:
        error = exc
    assert error is not None
    assert "non-JSON" in str(error)


def test_200_with_error_payload_is_rejected(monkeypatch) -> None:
    _reply(
        monkeypatch,
        _response(200, body={"error": {"message": "model is not an embedding model"}}),
    )
    try:
        asyncio.run(_adapter().embed(EmbeddingRequest(texts=["سلام"], model="nvidia/x")))
    except ValueError as exc:
        assert "model is not an embedding model" in str(exc)
    else:  # pragma: no cover - the assertion above is the point
        raise AssertionError("an error payload must not be parsed as embeddings")


def test_inconsistent_widths_inside_one_batch_are_rejected() -> None:
    try:
        validate_embedding_batch(
            [[0.1, 0.2], [0.1, 0.2, 0.3]],
            expected_count=2,
            binding="openrouter",
            model="nvidia/nemotron-3.5-embed-1b:free",
        )
    except ValueError as exc:
        assert "inconsistent vector dimensions" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("mixed-width vectors cannot share an index")


def test_dropped_inputs_are_rejected_before_the_index_is_written() -> None:
    try:
        validate_embedding_batch(
            [[0.1, 0.2]],
            expected_count=2,
            binding="openrouter",
            model="nvidia/nemotron-3.5-embed-1b:free",
        )
    except ValueError as exc:
        assert "unexpected number of vectors" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a dropped input must fail the batch")


class _RecordingAdapter:
    """Adapter double that records calls and returns a fixed width."""

    SUPPORTS_INPUT_TYPE = False
    instances: list["_RecordingAdapter"] = []

    def __init__(self, settings: dict[str, Any]) -> None:
        self.settings = settings
        self.calls: list[EmbeddingRequest] = []
        _RecordingAdapter.instances.append(self)

    async def embed(self, request: EmbeddingRequest):  # noqa: ANN201
        self.calls.append(request)
        width = 3 if "1b" in request.model else 4
        return type(
            "Resp",
            (),
            {"embeddings": [[0.1] * width for _ in request.texts]},
        )()


def test_a_model_change_yields_a_client_bound_to_the_new_space(monkeypatch) -> None:
    """Vectors from two models are never mixed: the client carries one model."""

    _RecordingAdapter.instances = []
    monkeypatch.setattr(
        embedding_client_module, "_resolve_adapter_class", lambda _binding: _RecordingAdapter
    )
    first = EmbeddingClient(_config())
    second = EmbeddingClient(
        _config(model="nvidia/nemotron-3.5-embed-8b:free"),
    )
    one = asyncio.run(first.embed(["متن"]))
    two = asyncio.run(second.embed(["متن"]))
    assert len(one[0]) == 3 and len(two[0]) == 4
    assert first.config.model != second.config.model
    assert len(_RecordingAdapter.instances) == 2, "each model gets its own adapter"


def test_unapproved_provider_is_refused_before_any_request(monkeypatch) -> None:
    """Production egress approval is checked before a single vector is requested."""

    _RecordingAdapter.instances = []
    monkeypatch.setattr(
        embedding_client_module, "_resolve_adapter_class", lambda _binding: _RecordingAdapter
    )
    previous_environment = os.environ.get("ENVIRONMENT")
    previous_approved = os.environ.get("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS")
    os.environ["ENVIRONMENT"] = "production"
    os.environ["DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS"] = ""
    try:
        client = EmbeddingClient(_config())
        try:
            asyncio.run(client.embed(["متن"]))
        except ExternalProviderDenied as exc:
            assert exc.provider_id == "embedding:openrouter"
        else:  # pragma: no cover
            raise AssertionError("an unapproved embedding provider must be refused")
        assert _RecordingAdapter.instances[0].calls == [], "nothing may be sent"
    finally:
        for name, value in (
            ("ENVIRONMENT", previous_environment),
            ("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", previous_approved),
        ):
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
