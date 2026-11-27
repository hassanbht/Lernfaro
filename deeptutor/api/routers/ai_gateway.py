"""Administrator-only organization AI gateway configuration API.

Ported from the J3C line and adapted to this product: the routes reuse the
product's ``require_admin`` dependency instead of the phase line's implicit
administrator scope, and the settings model is the product's own Pydantic layer.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from deeptutor.api.routers.auth import require_admin
from deeptutor.services.ai_gateway import (
    GatewayConfigurationError,
    GatewaySettings,
    check_gateway_connection,
    load_gateway_settings,
    save_gateway_settings,
)

router = APIRouter()


class GatewaySettingsPayload(BaseModel):
    gateway_type: str = Field(default="direct", max_length=32)
    base_url: str = Field(default="", max_length=2048)
    credential: str = Field(default="", max_length=4096)
    enabled_models: list[str] = Field(default_factory=list, max_length=200)
    model_mapping: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=60, ge=1, le=300)
    connect_timeout_seconds: float = Field(default=10, ge=1, le=60)
    first_response_timeout_seconds: float = Field(default=30, ge=1, le=120)
    stream_idle_timeout_seconds: float = Field(default=60, ge=1, le=300)
    total_request_timeout_seconds: float = Field(default=300, ge=5, le=900)
    verify_tls: bool = True
    ca_bundle_path: str = Field(default="", max_length=2048)


def _error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("")
async def get_gateway_settings(_: Any = Depends(require_admin)) -> dict[str, Any]:
    """Return the installation gateway policy with the credential redacted."""
    return load_gateway_settings().public_dict()


@router.put("")
async def update_gateway_settings(
    payload: GatewaySettingsPayload, _: Any = Depends(require_admin)
) -> dict[str, Any]:
    try:
        before = load_gateway_settings()
        saved = save_gateway_settings(payload.model_dump())
    except GatewayConfigurationError as exc:
        raise _error(exc) from None
    if saved != before:
        # The resolved provider client caches both the endpoint and the runtime
        # deadlines. Without this, a shortened deadline would keep enforcing the
        # previous value -- a limit that silently does not apply is worse than
        # no limit. Same invalidation the catalog apply performs.
        from deeptutor.services.llm.client import reset_llm_client
        from deeptutor.services.llm.config import clear_llm_config_cache

        clear_llm_config_cache()
        reset_llm_client()
    return saved.public_dict()


@router.post("/test")
async def test_gateway_connection(
    payload: GatewaySettingsPayload, _: Any = Depends(require_admin)
) -> dict[str, Any]:
    """Probe the gateway's OpenAI-models endpoint without saving the policy."""
    try:
        prior = load_gateway_settings()
        candidate = {**prior.__dict__, **payload.model_dump()}
        if payload.credential == "********":
            candidate["credential"] = prior.credential
        settings = GatewaySettings.from_dict(candidate)
        return await check_gateway_connection(settings)
    except GatewayConfigurationError as exc:
        raise _error(exc) from None
