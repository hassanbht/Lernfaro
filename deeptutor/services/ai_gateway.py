"""Installation-owned AI gateway configuration and OpenAI-compatible transport.

This is deliberately a small boundary: it reuses the existing OpenAI-compatible
provider rather than registering a second provider family.  Gateway credentials
are installation secrets and are never returned by :func:`public_settings`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import ipaddress
import json
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from deeptutor.services.file_io import atomic_write_json, read_text
from deeptutor.services.path_service import get_path_service

GatewayType = Literal["direct", "sub2api", "tokenrouter"]
_TYPES = frozenset({"direct", "sub2api", "tokenrouter"})
_SECRET = "********"


class GatewayConfigurationError(ValueError):
    """A safe-to-show gateway configuration error."""


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_nonpublic_ip(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not address.is_global and not address.is_loopback


def validate_gateway_url(value: str) -> str:
    """Accept HTTPS, with HTTP reserved to explicitly local development.

    Literal RFC1918/link-local addresses are refused. A deployment permitting
    private DNS names must enforce its egress allowlist at the network boundary;
    the application deliberately does not resolve arbitrary names before use.
    """
    raw = value.strip().rstrip("/")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise GatewayConfigurationError("Gateway URL must be an absolute HTTP(S) URL.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise GatewayConfigurationError("Gateway URL must not contain credentials, query, or fragment.")
    if _is_nonpublic_ip(parsed.hostname):
        raise GatewayConfigurationError("Gateway URL must not use a private or link-local IP address.")
    if parsed.scheme != "https" and not _is_loopback(parsed.hostname):
        raise GatewayConfigurationError("HTTPS is required for non-loopback gateway URLs.")
    return raw


@dataclass(frozen=True)
class GatewaySettings:
    gateway_type: GatewayType = "direct"
    base_url: str = ""
    credential: str = ""
    protocol: Literal["openai_chat_completions"] = "openai_chat_completions"
    enabled_models: tuple[str, ...] = ()
    model_mapping: dict[str, str] | None = None
    timeout_seconds: float = 60.0
    # ``timeout_seconds`` predates runtime enforcement and remains the short
    # compatibility-probe deadline.  Native requests use the explicit limits
    # below; keeping the names separate prevents an administrator from
    # accidentally turning a two-second probe into a two-second lesson turn.
    connect_timeout_seconds: float = 10.0
    first_response_timeout_seconds: float = 30.0
    stream_idle_timeout_seconds: float = 60.0
    total_request_timeout_seconds: float = 300.0
    verify_tls: bool = True
    ca_bundle_path: str = ""

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "GatewaySettings":
        gateway_type = str(value.get("gateway_type", "direct")).lower()
        if gateway_type not in _TYPES:
            raise GatewayConfigurationError("Unsupported gateway type.")
        base_url = str(value.get("base_url", "")).strip()
        if gateway_type != "direct":
            base_url = validate_gateway_url(base_url)
        models = value.get("enabled_models") or []
        # ``asdict`` (used by the merge in ``save_gateway_settings``) turns the
        # stored tuple back into a tuple, so a partial update must accept both
        # shapes or every PATCH-style save would be rejected as malformed.
        if isinstance(models, tuple):
            models = list(models)
        if not isinstance(models, list) or not all(isinstance(item, str) and item.strip() for item in models):
            raise GatewayConfigurationError("enabled_models must be a list of model names.")
        mapping = value.get("model_mapping") or {}
        if not isinstance(mapping, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in mapping.items()):
            raise GatewayConfigurationError("model_mapping must map native model names to gateway model names.")
        timeout = float(value.get("timeout_seconds", 60.0))
        if not 1 <= timeout <= 300:
            raise GatewayConfigurationError("timeout_seconds must be between 1 and 300.")
        def _limit(name: str, default: float, lower: float, upper: float) -> float:
            try:
                result = float(value.get(name, default))
            except (TypeError, ValueError) as exc:
                raise GatewayConfigurationError(f"{name} must be a number.") from exc
            if not lower <= result <= upper:
                raise GatewayConfigurationError(f"{name} must be between {lower:g} and {upper:g}.")
            return result

        connect_timeout = _limit("connect_timeout_seconds", 10.0, 1.0, 60.0)
        first_response_timeout = _limit("first_response_timeout_seconds", 30.0, 1.0, 120.0)
        idle_timeout = _limit("stream_idle_timeout_seconds", 60.0, 1.0, 300.0)
        total_timeout = _limit("total_request_timeout_seconds", 300.0, 5.0, 900.0)
        if total_timeout < first_response_timeout:
            raise GatewayConfigurationError(
                "total_request_timeout_seconds must not be shorter than first_response_timeout_seconds."
            )
        verify_tls = bool(value.get("verify_tls", True))
        if not verify_tls and gateway_type != "direct":
            raise GatewayConfigurationError("TLS verification cannot be disabled for an organization gateway.")
        return cls(
            gateway_type,
            base_url,
            str(value.get("credential", "")),
            "openai_chat_completions",
            tuple(dict.fromkeys(item.strip() for item in models)),
            dict(mapping),
            timeout,
            connect_timeout,
            first_response_timeout,
            idle_timeout,
            total_timeout,
            verify_tls,
            str(value.get("ca_bundle_path", "")).strip(),
        )

    def public_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["credential"] = _SECRET if self.credential else ""
        return result


def _path():
    return get_path_service().get_settings_dir() / "organization_ai_gateway.json"


def load_gateway_settings() -> GatewaySettings:
    path = _path()
    if not path.exists():
        return GatewaySettings()
    raw = json.loads(read_text(path))
    return GatewaySettings.from_dict(raw if isinstance(raw, dict) else {})


def save_gateway_settings(payload: dict[str, Any]) -> GatewaySettings:
    prior = load_gateway_settings()
    merged = {**asdict(prior), **payload}
    if payload.get("credential") == _SECRET:
        merged["credential"] = prior.credential
    settings = GatewaySettings.from_dict(merged)
    atomic_write_json(_path(), asdict(settings))
    return settings


@dataclass(frozen=True)
class NormalizedGatewayUsage:
    request_id: str | None
    installation_scope: str
    user_id: str | None
    capability: str | None
    gateway_type: str
    provider: str | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None
    reasoning_tokens: int | None
    total_tokens: int | None
    usage_source: Literal["provider_reported", "absent"]
    usage_confidence: Literal["reported", "absent"]
    started_at: datetime
    completed_at: datetime
    request_status: str


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def normalize_usage(
    *,
    response: dict[str, Any],
    settings: GatewaySettings,
    installation_scope: str,
    user_id: str | None,
    capability: str | None,
    started_at: datetime,
    status: str = "completed",
) -> NormalizedGatewayUsage:
    """Normalize only gateway-reported counts; absent stays ``None``, never 0."""
    usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
    details = usage.get("prompt_tokens_details") if isinstance(usage.get("prompt_tokens_details"), dict) else {}
    completion_details = usage.get("completion_tokens_details") if isinstance(usage.get("completion_tokens_details"), dict) else {}
    now = datetime.now(timezone.utc)
    has_usage = bool(usage)
    return NormalizedGatewayUsage(
        request_id=str(response["id"]) if response.get("id") is not None else None,
        installation_scope=installation_scope, user_id=user_id, capability=capability,
        gateway_type=settings.gateway_type,
        provider=None,
        model=str(response["model"]) if response.get("model") else None,
        input_tokens=_optional_int(usage.get("prompt_tokens")),
        output_tokens=_optional_int(usage.get("completion_tokens")),
        cached_input_tokens=_optional_int(details.get("cached_tokens")),
        reasoning_tokens=_optional_int(completion_details.get("reasoning_tokens")),
        total_tokens=_optional_int(usage.get("total_tokens")),
        usage_source="provider_reported" if has_usage else "absent",
        usage_confidence="reported" if has_usage else "absent",
        started_at=started_at,
        completed_at=now,
        request_status=status,
    )


async def check_gateway_connection(settings: GatewaySettings) -> dict[str, Any]:
    """Perform a narrow authenticated OpenAI-models compatibility probe."""
    if settings.gateway_type == "direct":
        return {"ok": True, "status": "direct_provider_mode", "models": []}
    headers = {"Authorization": f"Bearer {settings.credential}"} if settings.credential else {}
    try:
        async with httpx.AsyncClient(
            timeout=settings.timeout_seconds,
            verify=settings.ca_bundle_path or settings.verify_tls,
        ) as client:
            response = await client.get(f"{settings.base_url}/models", headers=headers)
    except httpx.TimeoutException:
        return {"ok": False, "status": "timeout"}
    except httpx.HTTPError:
        return {"ok": False, "status": "connection_failed"}
    if response.status_code in {401, 403}:
        return {"ok": False, "status": "authentication_failed"}
    if response.status_code >= 400:
        return {"ok": False, "status": "gateway_http_error", "http_status": response.status_code}
    try:
        data = response.json()
        models = [item.get("id") for item in data.get("data", []) if isinstance(item, dict) and isinstance(item.get("id"), str)]
    except ValueError:
        return {"ok": False, "status": "malformed_response"}
    return {"ok": True, "status": "openai_chat_completions_compatible", "models": models}
