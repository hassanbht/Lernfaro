"""Gateway settings: URL policy, credential redaction and persistence."""

from __future__ import annotations

import json

import pytest

from deeptutor.services import ai_gateway
from deeptutor.services.ai_gateway import (
    GatewayConfigurationError,
    GatewaySettings,
    load_gateway_settings,
    normalize_usage,
    save_gateway_settings,
    validate_gateway_url,
)

LOOPBACK = "http://127.0.0.1:18080/v1"


@pytest.fixture()
def settings_path(tmp_path, monkeypatch):
    path = tmp_path / "organization_ai_gateway.json"
    monkeypatch.setattr(ai_gateway, "_path", lambda: path)
    return path


def test_https_is_required_outside_loopback():
    assert validate_gateway_url("https://gateway.example.com/v1") == "https://gateway.example.com/v1"
    with pytest.raises(GatewayConfigurationError):
        validate_gateway_url("http://gateway.example.com/v1")


def test_loopback_http_is_allowed_for_local_development():
    assert validate_gateway_url(LOOPBACK) == LOOPBACK


def test_urls_that_smuggle_credentials_or_paths_are_refused():
    for bad in (
        "https://user:pass@gateway.example.com/v1",
        "https://gateway.example.com/v1?x=1",
        "https://gateway.example.com/v1#frag",
        "not-a-url",
        "http://10.0.0.5/v1",
    ):
        with pytest.raises(GatewayConfigurationError):
            validate_gateway_url(bad)


def test_deadlines_must_be_ordered_and_inside_their_range(settings_path):
    with pytest.raises(GatewayConfigurationError, match="must not be shorter"):
        GatewaySettings.from_dict(
            {
                "gateway_type": "tokenrouter",
                "base_url": LOOPBACK,
                "first_response_timeout_seconds": 60,
                "total_request_timeout_seconds": 20,
            }
        )
    with pytest.raises(GatewayConfigurationError):
        GatewaySettings.from_dict(
            {"gateway_type": "tokenrouter", "base_url": LOOPBACK, "stream_idle_timeout_seconds": 9999}
        )


def test_tls_cannot_be_disabled_for_a_shared_gateway():
    with pytest.raises(GatewayConfigurationError):
        GatewaySettings.from_dict(
            {"gateway_type": "sub2api", "base_url": LOOPBACK, "verify_tls": False}
        )


def test_the_public_view_never_returns_the_credential(settings_path):
    save_gateway_settings(
        {"gateway_type": "tokenrouter", "base_url": LOOPBACK, "credential": "sk-synthetic"}
    )
    public = load_gateway_settings().public_dict()
    assert public["credential"] == "********"
    assert "sk-synthetic" not in json.dumps(public)


def test_saving_the_masked_sentinel_keeps_the_stored_credential(settings_path):
    save_gateway_settings(
        {"gateway_type": "tokenrouter", "base_url": LOOPBACK, "credential": "sk-synthetic"}
    )
    save_gateway_settings({"credential": "********", "first_response_timeout_seconds": 12})
    settings = load_gateway_settings()
    assert settings.credential == "sk-synthetic"
    assert settings.first_response_timeout_seconds == 12
    assert settings.gateway_type == "tokenrouter"


def test_direct_mode_is_the_default_with_no_deadlines():
    settings = GatewaySettings.from_dict({})
    assert settings.gateway_type == "direct"
    assert settings.base_url == ""


def test_absent_usage_stays_absent_and_is_never_zero():
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    usage = normalize_usage(
        response={"id": "r1", "model": "m"},
        settings=GatewaySettings.from_dict({"gateway_type": "tokenrouter", "base_url": LOOPBACK}),
        installation_scope="installation",
        user_id=None,
        capability="chat",
        started_at=now,
    )
    assert usage.input_tokens is None
    assert usage.output_tokens is None
    assert usage.usage_source == "absent"
