"""Sub2API-Standalone as a Lernfaro provider (C19).

The gateway is reached over the Product's existing OpenAI-compatible
transport. Nothing in this file mocks a Product API: the provider, the catalog,
the egress policy and the Course Factory approval gate are the real ones, and
the only double is a Sub2API-shaped HTTP server on loopback that answers the
three routes a real install registers (``GET /v1/models``,
``POST /v1/chat/completions``, ``POST /v1/responses``) plus their failures.

That distinction matters for the acceptance record: a deterministic transport
proves protocol handling, accounting inputs and the approval gate. It says
nothing about a real account's access to a real OpenAI model, which stays
behind a separate authorization.
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from deeptutor.services.config.model_catalog import (
    CATALOG_SECRET_MASK,
    ModelCatalogService,
    redact_catalog_secrets,
)
from deeptutor.services.provider_registry import (
    canonical_provider_name,
    effective_backend,
    find_by_name,
)

#: A synthetic credential for the loopback double. It is not and never was a
#: real Sub2API key; the real key is read from the environment by the operator
#: and is never present in this repository.
GATEWAY_KEY = "sk-sub2api-deterministic-test-only"
GATEWAY_MODEL = "gpt-4o-mini"
UNSUPPORTED_MODEL = "model-the-account-cannot-serve"


# ---------------------------------------------------------------------------
# A deterministic Sub2API-compatible transport
# ---------------------------------------------------------------------------


class _Sub2APIHandler(BaseHTTPRequestHandler):
    """Answers like a Sub2API install whose account serves exactly one model."""

    protocol_version = "HTTP/1.0"

    #: ``(method, path)`` for every request the gateway double received, so a
    #: test can assert which route the Product actually chose.
    paths: list[tuple[str, str]] = []

    def log_message(self, *args: Any) -> None:  # keep pytest output clean
        pass

    # -- helpers ----------------------------------------------------------
    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            parsed = json.loads(raw or b"{}")
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        # Sub2API accepts Bearer, x-api-key and x-goog-api-key; the Product's
        # openai_compat transport sends Bearer, which is what this checks.
        if self.headers.get("Authorization") != f"Bearer {GATEWAY_KEY}":
            self._json(
                401,
                {
                    "code": "API_KEY_REQUIRED",
                    "message": "API key is required in Authorization header (Bearer scheme)",
                },
            )
            return False
        return True

    def _sse(self, payload: dict[str, Any]) -> None:
        self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode("utf-8"))

    # -- routes -----------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        type(self).paths.append(("GET", self.path.rstrip("/")))
        if self.path.rstrip("/") != "/v1/models":
            self._json(404, {"error": {"message": "404 page not found"}})
            return
        if not self._authorized():
            return
        self._json(
            200,
            {
                "object": "list",
                "data": [
                    {"id": GATEWAY_MODEL, "object": "model", "owned_by": "openai"},
                    {"id": "gpt-4o", "object": "model", "owned_by": "openai"},
                ],
            },
        )

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        path = self.path.rstrip("/")
        type(self).paths.append(("POST", path))
        payload = self._body()
        if path not in {"/v1/chat/completions", "/v1/responses"}:
            self._json(404, {"error": {"message": "404 page not found"}})
            return
        if not self._authorized():
            return
        model = str(payload.get("model") or "")
        if model != GATEWAY_MODEL:
            # A model the gateway advertises but this account cannot serve, and
            # one it never advertised, both reach here.
            self._json(
                404,
                {
                    "error": {
                        "message": f"model {model!r} is not available for this key",
                        "type": "invalid_request_error",
                        "code": "model_not_found",
                    }
                },
            )
            return
        if path == "/v1/responses":
            self._json(
                200,
                {
                    "id": "resp-fake",
                    "object": "response",
                    "created_at": 0,
                    "model": GATEWAY_MODEL,
                    "status": "completed",
                    "output": [
                        {
                            "id": "msg-fake",
                            "type": "message",
                            "role": "assistant",
                            "status": "completed",
                            "content": [
                                {
                                    "type": "output_text",
                                    "text": "Deterministic responses answer.",
                                    "annotations": [],
                                }
                            ],
                        }
                    ],
                    "usage": {"input_tokens": 9, "output_tokens": 4, "total_tokens": 13},
                },
            )
            return
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ("Deterministic ", "streamed ", "answer."):
                self._sse(
                    {
                        "id": "chatcmpl-fake",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": GATEWAY_MODEL,
                        "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
                    }
                )
            self._sse(
                {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": GATEWAY_MODEL,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                }
            )
            # ``stream_options.include_usage`` is what the Product sets; the
            # gateway reports the canonical receipt in a trailing chunk.
            self._sse(
                {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": GATEWAY_MODEL,
                    "choices": [],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9},
                }
            )
            self.wfile.write(b"data: [DONE]\n\n")
            return
        self._json(
            200,
            {
                "id": "chatcmpl-fake",
                "object": "chat.completion",
                "created": 0,
                "model": GATEWAY_MODEL,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"title": "Deterministic outline"}),
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
            },
        )


@pytest.fixture()
def gateway() -> Any:
    """A loopback Sub2API double; yields its ``/v1`` base URL."""
    _Sub2APIHandler.paths = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Sub2APIHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[0], server.server_address[1]
        yield f"http://{host}:{port}/v1"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _provider(base_url: str, *, wire_api: str = "auto", key: str = GATEWAY_KEY) -> Any:
    from deeptutor.services.llm.config import LLMConfig
    from deeptutor.services.llm.provider_factory import build_isolated_provider

    config = LLMConfig(
        model=GATEWAY_MODEL,
        api_key=key,
        base_url=base_url,
        binding="sub2api_standalone",
        provider_name="sub2api_standalone",
        wire_api=wire_api,
    )
    return build_isolated_provider(config)


# ---------------------------------------------------------------------------
# Registry, configuration and admin surface
# ---------------------------------------------------------------------------


def test_registry_entry_is_a_gateway_on_the_existing_openai_transport() -> None:
    spec = find_by_name("sub2api_standalone")

    assert spec is not None
    assert spec.display_name == "Sub2API (Standalone)"
    assert spec.backend == "openai_compat"
    assert spec.env_key == "SUB2API_API_KEY"
    # A gateway for routing, but not "local": requests leave the machine.
    assert spec.mode == "gateway"
    assert spec.is_local is False
    assert spec.default_api_base == "http://127.0.0.1:8080/v1"
    # Operately supplied URLs are not rewritten, and both OpenAI wire protocols
    # are offered because the install serves both.
    assert set(spec.api_formats) >= {"openai_chat", "openai_responses"}
    assert effective_backend(spec, "auto") == "openai_compat"
    assert effective_backend(spec, "openai_responses") == "openai_compat"


@pytest.mark.parametrize(
    "alias",
    ["sub2api_standalone", "sub2api", "sub2api-standalone", "Sub2API", "Sub2API-Standalone"],
)
def test_aliases_resolve_to_the_same_provider(alias: str) -> None:
    assert canonical_provider_name(alias) == "sub2api_standalone"
    assert find_by_name(alias) is find_by_name("sub2api_standalone")


def test_admin_provider_list_offers_the_provider_with_its_default_endpoint() -> None:
    from deeptutor.api.routers.settings import _provider_choices

    options = {item["value"]: item for item in _provider_choices()["llm"]}

    assert "sub2api_standalone" in options
    option = options["sub2api_standalone"]
    assert option["base_url"] == "http://127.0.0.1:8080/v1"
    assert option["auth_mode"] == "api_key"
    assert option["supports_wire_api_selection"] is True
    assert option["status"] == "supported"
    assert "openai_chat" in option["api_formats"]


def test_configured_endpoint_is_used_verbatim(gateway: str) -> None:
    from deeptutor.services.llm.provider_core.openai_compat_provider import (
        OpenAICompatProvider,
    )

    provider = _provider(gateway)

    assert isinstance(provider, OpenAICompatProvider)
    # No silent rewrite of the operator's URL, whether it is loopback or not.
    assert provider._effective_base == gateway
    assert provider.default_model == GATEWAY_MODEL


# ---------------------------------------------------------------------------
# Protocol surface against the deterministic transport
# ---------------------------------------------------------------------------


def test_authenticated_model_discovery(gateway: str) -> None:
    from deeptutor.services.settings.provider_probe import probe_provider

    result = asyncio.run(probe_provider("sub2api_standalone", gateway, GATEWAY_KEY))

    assert result["status"] == "connected"
    ids = {item if isinstance(item, str) else item.get("id") for item in result["models"]}
    assert GATEWAY_MODEL in ids


def test_discovery_rejects_a_wrong_credential(gateway: str) -> None:
    from deeptutor.services.settings.provider_probe import probe_provider

    result = asyncio.run(
        probe_provider("sub2api_standalone", gateway, "sk-not-the-gateway-key")
    )

    assert result["status"] == "auth_error"
    # A refused discovery request never claims a discovery result. The settings
    # picker still exposes the owner-reported manual candidates, explicitly
    # marked as unverified, so an administrator can configure them without
    # guessing an identifier.
    assert {item["qualification"] for item in result["models"]} == {"owner_reported"}
    assert {item["discovery"] for item in result["models"]} == {"not_verified"}


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://127.0.0.1/v1", "http://user:secret@127.0.0.1/v1"],
)
def test_unsafe_or_credentialed_endpoints_are_refused(url: str) -> None:
    from deeptutor.services.settings.provider_probe import probe_provider

    result = asyncio.run(probe_provider("sub2api_standalone", url, GATEWAY_KEY))

    assert result["status"] == "invalid_url"


def test_non_streaming_completion_carries_the_provider_receipt(gateway: str) -> None:
    provider = _provider(gateway)

    response = asyncio.run(
        provider.chat(
            [{"role": "user", "content": "Return one JSON object."}],
            model=GATEWAY_MODEL,
            max_tokens=64,
        )
    )

    assert response.content
    assert json.loads(response.content) == {"title": "Deterministic outline"}
    # Token counts are the provider's own report, which is what the reservation
    # pipeline settles against; they are never re-derived here.
    assert response.usage.get("prompt_tokens") == 11
    assert response.usage.get("completion_tokens") == 7


def test_structured_json_output(gateway: str) -> None:
    provider = _provider(gateway)

    response = asyncio.run(
        provider.chat(
            [{"role": "user", "content": "JSON please."}],
            model=GATEWAY_MODEL,
            max_tokens=64,
            response_format={"type": "json_object"},
        )
    )

    assert json.loads(response.content or "{}")["title"] == "Deterministic outline"


def test_streaming_completion_aggregates_content_and_usage(gateway: str) -> None:
    provider = _provider(gateway)

    response = asyncio.run(
        provider.chat_stream(
            [{"role": "user", "content": "Stream."}], model=GATEWAY_MODEL, max_tokens=64
        )
    )

    assert response.content == "Deterministic streamed answer."
    assert response.usage.get("prompt_tokens") == 5
    assert response.usage.get("completion_tokens") == 4


def test_native_responses_endpoint_is_used_when_the_profile_selects_it(gateway: str) -> None:
    provider = _provider(gateway, wire_api="responses")

    asyncio.run(
        provider.chat(
            [{"role": "user", "content": "Answer."}], model=GATEWAY_MODEL, max_tokens=64
        )
    )

    # The Product speaks the native Responses route rather than silently
    # downgrading the request to Chat Completions.
    assert ("POST", "/v1/responses") in _Sub2APIHandler.paths


def test_unknown_model_never_yields_fabricated_content(gateway: str) -> None:
    provider = _provider(gateway)

    response = asyncio.run(
        provider.chat(
            [{"role": "user", "content": "Hi."}], model=UNSUPPORTED_MODEL, max_tokens=16
        )
    )

    # A gateway 404 for a model this account cannot serve surfaces as a failed
    # call with its status, never as an empty-but-successful answer.
    assert not response.content
    assert response.finish_reason == "error"
    assert response.error_status == 404


# ---------------------------------------------------------------------------
# Production data-egress policy
# ---------------------------------------------------------------------------


def test_production_requires_explicit_approval_even_on_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.services.security.egress import (
        APPROVED_PROVIDERS_ENV,
        ExternalProviderDenied,
        require_model_provider,
    )

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv(APPROVED_PROVIDERS_ENV, raising=False)

    # The loopback exemption belongs to providers that answer *here*. This one
    # forwards to an upstream vendor, so its data path is not local.
    with pytest.raises(ExternalProviderDenied):
        require_model_provider("llm", "sub2api_standalone", "http://127.0.0.1:8080/v1")

    monkeypatch.setenv(APPROVED_PROVIDERS_ENV, "llm:sub2api_standalone")
    require_model_provider("llm", "sub2api_standalone", "http://127.0.0.1:8080/v1")


# ---------------------------------------------------------------------------
# Model authorization and the Course Factory purpose gate
# ---------------------------------------------------------------------------


def _llm_config(base_url: str) -> Any:
    from deeptutor.services.llm.config import LLMConfig

    return LLMConfig(
        model=GATEWAY_MODEL,
        api_key=GATEWAY_KEY,
        base_url=base_url,
        binding="sub2api_standalone",
        provider_name="sub2api_standalone",
    )


def test_generation_model_resolves_through_the_gateway_binding(gateway: str) -> None:
    from deeptutor.learning.generation_provider import resolve_generation_model

    config = _llm_config(gateway)
    import deeptutor.services.llm as llm_package

    original = llm_package.get_llm_config
    llm_package.get_llm_config = lambda: config  # type: ignore[assignment]
    try:
        resolved = resolve_generation_model("course_outline")
    finally:
        llm_package.get_llm_config = original  # type: ignore[assignment]

    assert resolved.model == GATEWAY_MODEL
    assert resolved.provider == "sub2api_standalone"
    assert resolved.supports_structured_output is True


def test_course_factory_refuses_an_unapproved_or_mismatched_model(
    gateway: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.learning.course_factory import generator

    config = _llm_config(gateway)
    monkeypatch.setattr(generator, "_configured_model", lambda: GATEWAY_MODEL)
    monkeypatch.setenv(generator.PROVIDER_ENV, generator.CONFIGURED_LLM_PROVIDER_ID)

    # An active model is not an approved one.
    monkeypatch.delenv(generator.APPROVED_MODEL_ENV, raising=False)
    assert generator.resolve_generator() == (None, "approved_model_missing")

    # Approval names one model; a different active model is refused.
    monkeypatch.setenv(generator.APPROVED_MODEL_ENV, "gpt-4o")
    assert generator.resolve_generator() == (None, "approved_model_mismatch")

    # Approving a language set is a second, separate operator statement.
    monkeypatch.setenv(generator.APPROVED_MODEL_ENV, config.model)
    monkeypatch.delenv(generator.APPROVED_LANGUAGES_ENV, raising=False)
    assert generator.resolve_generator() == (None, "approved_languages_missing")

    monkeypatch.setenv(generator.APPROVED_LANGUAGES_ENV, "en")
    approved, reason = generator.resolve_generator()
    assert reason == ""
    assert approved is not None
    assert approved.info.provider_id == "configured-llm"
    assert approved.info.model_id == GATEWAY_MODEL


# ---------------------------------------------------------------------------
# Catalog persistence and credential masking
# ---------------------------------------------------------------------------


def test_catalog_persists_the_gateway_profile_and_masks_its_key(
    tmp_path: Any, gateway: str
) -> None:
    path = tmp_path / "model_catalog.json"
    service = ModelCatalogService(path=path)
    catalog = service.load()
    catalog["services"]["llm"]["profiles"].append(
        {
            "id": "llm-sub2api",
            "name": "Sub2API",
            "binding": "sub2api_standalone",
            "base_url": gateway,
            "api_key": GATEWAY_KEY,
            "models": [
                {
                    "id": "llm-sub2api-model",
                    "name": GATEWAY_MODEL,
                    "model": GATEWAY_MODEL,
                    "capabilities": {"json_output": True},
                }
            ],
        }
    )
    catalog["services"]["llm"]["active_profile_id"] = "llm-sub2api"
    catalog["services"]["llm"]["active_model_id"] = "llm-sub2api-model"
    service.save(catalog)

    # Restart: a fresh instance over the same file keeps the configuration.
    reloaded = ModelCatalogService(path=path).load()
    profile = reloaded["services"]["llm"]["profiles"][0]
    assert profile["binding"] == "sub2api_standalone"
    assert profile["base_url"] == gateway
    assert profile["api_key"] == GATEWAY_KEY
    assert profile["models"][0]["capabilities"] == {"json_output": True}

    # The API boundary returns the placeholder, never the credential.
    redacted = redact_catalog_secrets(reloaded)
    assert redacted["services"]["llm"]["profiles"][0]["api_key"] == CATALOG_SECRET_MASK
    assert GATEWAY_KEY not in json.dumps(redacted)
