"""Deny-by-default policy for sending data to external providers.

Every integration that can transmit user-derived data (prompts, documents,
images, audio, queries, chat content) calls :func:`require_provider` with a
stable provider ID *before* it builds a client or sends anything.

Provider IDs are ``<category>:<name>``, lower case, for example
``llm:openai``, ``embedding:jina``, ``search:duckduckgo``, ``parse:mineru_cloud``,
``rag:pageindex_cloud``, ``partner:telegram``, ``mcp:<server>``,
``subagent:hermes_remote``, ``web:fetch``, ``research:arxiv``.

Policy:

* Outside production mode (:func:`~deeptutor.services.security.production.production_mode`)
  every provider is allowed; development behaviour is unchanged.
* In production a provider is allowed only when its exact ID is listed in the
  process environment variable ``DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS``
  (comma or whitespace separated). The list is empty by default, so nothing is
  approved. Having credentials or an endpoint configured approves nothing, and
  no request parameter or UI toggle is consulted.
* The one exception is a provider whose implementation is known to run locally
  (``local_capable``) *and* whose configured endpoint is a loopback address.
  An OpenAI-compatible or custom URL is never assumed local because of its API
  shape; a non-loopback host (including a container name) needs approval.

A refusal raises :class:`ExternalProviderDenied`; callers must not replace the
denied provider with another remote one.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
from urllib.parse import urlsplit

from deeptutor.services.security.production import production_mode

logger = logging.getLogger(__name__)

APPROVED_PROVIDERS_ENV = "DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS"
_PROVIDER_ID = re.compile(r"^[a-z0-9_]+:[a-z0-9_.\-]+$")
_SEPARATORS = re.compile(r"[\s,]+")


class ExternalProviderDenied(PermissionError):
    """An external provider is not approved for this deployment."""

    def __init__(self, provider_id: str) -> None:
        self.provider_id = provider_id
        super().__init__(
            f"External provider '{provider_id}' is not approved for this production "
            f"deployment; no data was sent. An operator must add it to "
            f"{APPROVED_PROVIDERS_ENV} after approving its data-processing terms."
        )


def provider_id(category: str, name: str) -> str:
    """Canonical ``category:name`` ID for a provider."""
    cleaned = re.sub(r"[^a-z0-9_.\-]+", "_", str(name or "").strip().lower()) or "unknown"
    return f"{category.strip().lower()}:{cleaned}"


def _raw_entries() -> list[str]:
    raw = os.getenv(APPROVED_PROVIDERS_ENV, "")
    return [entry for entry in _SEPARATORS.split(raw.strip().lower()) if entry]


def approved_providers() -> frozenset[str]:
    """Approved provider IDs; malformed entries approve nothing."""
    return frozenset(entry for entry in _raw_entries() if _PROVIDER_ID.match(entry))


def approved_providers_problems() -> list[str]:
    """Human-readable problems in the approval list (no values of other settings)."""
    return [
        f"{APPROVED_PROVIDERS_ENV} entry #{index + 1} is not a valid 'category:name' provider ID."
        for index, entry in enumerate(_raw_entries())
        if not _PROVIDER_ID.match(entry)
    ]


def is_loopback_endpoint(endpoint: str | None) -> bool:
    """True only for an explicit loopback host (``localhost``, 127/8, ``::1``)."""
    if not endpoint:
        return False
    text = str(endpoint).strip()
    host = urlsplit(text if "://" in text else f"//{text}").hostname or ""
    host = host.strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def provider_allowed(
    provider: str,
    *,
    endpoint: str | None = None,
    local_capable: bool = False,
) -> bool:
    """Whether *provider* may receive data under the current policy."""
    if not production_mode():
        return True
    if provider in approved_providers():
        return True
    return bool(local_capable and is_loopback_endpoint(endpoint))


def require_provider(
    provider: str,
    *,
    endpoint: str | None = None,
    local_capable: bool = False,
) -> None:
    """Raise :class:`ExternalProviderDenied` unless *provider* is allowed."""
    if provider_allowed(provider, endpoint=endpoint, local_capable=local_capable):
        return
    logger.warning("Refused external provider %s: not approved for production.", provider)
    raise ExternalProviderDenied(provider)


def vision_egress_refusal(llm_client: object, embedding_client: object | None = None) -> str:
    """Why image bytes must not be prepared for these clients ("" when allowed).

    An early check for captioning paths, made before any image file is read.
    The provider gates themselves still apply when a request is built. Outside
    production nothing is refused; in production a client whose provider
    cannot be identified is refused (fail closed).
    """
    if not production_mode():
        return ""
    config = getattr(llm_client, "config", None)
    if config is None:
        return "The image-description client has no identifiable provider; refused in production."
    try:
        require_model_provider(
            "llm",
            getattr(config, "provider_name", None) or getattr(config, "binding", None),
            getattr(config, "effective_url", None) or getattr(config, "base_url", None),
        )
        if embedding_client is not None:
            check = getattr(embedding_client, "require_approved", None)
            if check is None:
                return "The embedding client has no identifiable provider; refused in production."
            check()
    except ExternalProviderDenied as exc:
        return str(exc)
    return ""


def model_provider_is_local(name: str | None) -> bool:
    """Whether a model-catalog provider (LLM/embedding) is a local server kind."""
    if not name:
        return False
    from deeptutor.services.provider_registry import find_by_name

    spec = find_by_name(str(name))
    return bool(spec is not None and getattr(spec, "is_local", False))


def require_model_provider(category: str, name: str | None, endpoint: str | None) -> None:
    """Gate a model-catalog provider (``llm``/``embedding``/``tts``/...)."""
    require_provider(
        provider_id(category, name or "unknown"),
        endpoint=endpoint,
        local_capable=model_provider_is_local(name),
    )


__all__ = [
    "APPROVED_PROVIDERS_ENV",
    "ExternalProviderDenied",
    "approved_providers",
    "approved_providers_problems",
    "is_loopback_endpoint",
    "model_provider_is_local",
    "provider_allowed",
    "provider_id",
    "require_model_provider",
    "require_provider",
    "vision_egress_refusal",
]
