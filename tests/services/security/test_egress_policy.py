"""The central deny-by-default external-provider policy."""

from __future__ import annotations

import pytest

from deeptutor.services.security.egress import (
    APPROVED_PROVIDERS_ENV,
    ExternalProviderDenied,
    approved_providers,
    approved_providers_problems,
    is_loopback_endpoint,
    model_provider_is_local,
    provider_allowed,
    provider_id,
    require_model_provider,
    require_provider,
)


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv(APPROVED_PROVIDERS_ENV, raising=False)


def test_nothing_is_approved_by_default(production: None) -> None:
    assert approved_providers() == frozenset()
    for provider in ("llm:openai", "embedding:jina", "search:duckduckgo", "parse:mineru_cloud"):
        assert provider_allowed(provider) is False
        with pytest.raises(ExternalProviderDenied, match="no data was sent"):
            require_provider(provider)


def test_only_exact_listed_ids_are_approved(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(APPROVED_PROVIDERS_ENV, "llm:openai, embedding:openai\nsearch:tavily")
    assert approved_providers() == {"llm:openai", "embedding:openai", "search:tavily"}
    assert provider_allowed("llm:openai")
    assert not provider_allowed("llm:anthropic")
    assert not provider_allowed("llm")  # no category wildcards
    assert not provider_allowed("search:duckduckgo")


def test_unknown_and_malformed_ids_are_denied(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(APPROVED_PROVIDERS_ENV, "*, llm:*, everything, LLM:OpenAI")
    # Entries are case-folded; wildcards and bare words approve nothing.
    assert approved_providers() == {"llm:openai"}
    assert len(approved_providers_problems()) == 3
    assert not provider_allowed("llm:mystery")
    assert not provider_allowed("mcp:anything")


def test_configured_credentials_do_not_approve_a_provider(production: None) -> None:
    # The policy never looks at keys or endpoints for approval; a remote
    # endpoint with a key is still denied.
    with pytest.raises(ExternalProviderDenied):
        require_model_provider("llm", "openai", "https://api.openai.com/v1")


def test_loopback_counts_as_local_only_for_local_provider_kinds(production: None) -> None:
    assert provider_allowed("llm:ollama", endpoint="http://127.0.0.1:11434", local_capable=True)
    assert provider_allowed("llm:ollama", endpoint="http://localhost:11434/v1", local_capable=True)
    assert provider_allowed("llm:ollama", endpoint="http://[::1]:11434", local_capable=True)
    # A container name or LAN host is not verifiably local.
    assert not provider_allowed("llm:ollama", endpoint="http://ollama:11434", local_capable=True)
    assert not provider_allowed("llm:ollama", endpoint="http://10.0.0.5:11434", local_capable=True)
    # An OpenAI-compatible/custom URL is not local because of its API shape.
    assert not provider_allowed("llm:custom", endpoint="http://127.0.0.1:8000", local_capable=False)


def test_model_catalog_local_kinds(production: None) -> None:
    assert model_provider_is_local("ollama") is True
    assert model_provider_is_local("openai") is False
    assert model_provider_is_local("custom") is False
    assert model_provider_is_local(None) is False
    require_model_provider("llm", "ollama", "http://127.0.0.1:11434")
    with pytest.raises(ExternalProviderDenied):
        require_model_provider("llm", "openai", "http://127.0.0.1:11434")


@pytest.mark.parametrize(
    ("endpoint", "expected"),
    [
        ("http://127.0.0.1:1", True),
        ("http://127.8.9.10", True),
        ("localhost:8090", True),
        ("http://LOCALHOST", True),
        ("http://[::1]:8000/v1", True),
        ("https://api.example.com", False),
        ("http://host.docker.internal:11434", False),
        ("http://0.0.0.0:11434", False),
        ("", False),
        (None, False),
    ],
)
def test_loopback_detection(endpoint: str | None, expected: bool) -> None:
    assert is_loopback_endpoint(endpoint) is expected


def test_development_mode_allows_every_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv(APPROVED_PROVIDERS_ENV, raising=False)
    assert provider_allowed("llm:openai")
    require_provider("search:duckduckgo")


def test_provider_ids_are_canonical() -> None:
    assert provider_id("LLM", "OpenAI") == "llm:openai"
    assert provider_id("partner", "we com!") == "partner:we_com_"
    assert provider_id("mcp", "") == "mcp:unknown"
