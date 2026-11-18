"""License admin API routes: status, activation, config.

Drives the real ASGI routes through :class:`~fastapi.testclient.TestClient`
with an isolated ``DEEPTUTOR_HOME`` so nothing touches the developer's real
runtime data.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.license import crypto
from deeptutor.license.clock import utc_now
from deeptutor.license.models import build_claims
from deeptutor.license.service import license_service

API_BASE = "/api/settings"


def _make_app(monkeypatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    app = FastAPI()
    from deeptutor.api.routers import settings as settings_router

    app.include_router(settings_router.router, prefix=API_BASE)
    return TestClient(app)


def _issue_license(client: TestClient, *, installation_id: str, **overrides) -> dict:
    now = utc_now()
    private_key, public_key = crypto.generate_test_keypair()
    # Trust the key so verification succeeds.
    crypto.add_trusted_key("test-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-ORG-0001",
        organization_id="org-0001",
        organization_name="Example Org",
        installation_id=installation_id,
        plan="organization",
        issued_at=now,
        not_before=None,
        expires_at=now + timedelta(days=365),
        max_users=5,
        deployment="self_hosted",
        features=("course_factory", "practice_draft"),
        grace_period_days=14,
        kid="test-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "test-key")
    return client.post(f"{API_BASE}/license/activate", json={"artifact": artifact})


@pytest.fixture
def client(monkeypatch, tmp_path: Path, license_isolated_root):
    # Single-user admin: auth disabled so the settings admin endpoints are
    # reachable without a session cookie.
    import deeptutor.api.routers.auth as _auth_router
    import deeptutor.services.auth as _auth_service

    monkeypatch.setattr(_auth_router, "AUTH_ENABLED", False)
    monkeypatch.setattr(_auth_service, "AUTH_ENABLED", False)
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))

    # Reset license caches so each test starts clean.
    from deeptutor.license import config as _lc
    from deeptutor.license import installation as _inst
    from deeptutor.license import crypto as _cr
    from deeptutor.license.service import license_service as _ls

    _lc.reset_license_config()
    _inst.reset_installation_id()
    _cr._TRUSTED_KEYS.clear()
    _cr._KEYS_LOADED = False
    # Seat counting reads the account store; keep it at zero for these tests so
    # the license seat ceiling does not interfere with activation/entitlement.
    monkeypatch.setattr(_ls, "count_seats", lambda: 0)
    with _make_app(monkeypatch, tmp_path) as test_client:
        yield test_client
    _lc.reset_license_config()
    _inst.reset_installation_id()
    _cr._TRUSTED_KEYS.clear()
    _cr._KEYS_LOADED = False


def test_license_status_unlicensed_when_none(client: TestClient):
    response = client.get(f"{API_BASE}/license")
    assert response.status_code == 200
    body = response.json()
    assert body["license"]["status"] == "unlicensed"


def test_license_activation_and_status(client: TestClient):
    # Installation id the license must bind to.
    from deeptutor.license.installation import get_installation_id

    installation_id = get_installation_id()
    response = _issue_license(client, installation_id=installation_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["license"]["status"] == "valid"
    assert body["license"]["organization_name"] == "Example Org"
    assert body["license"]["plan"] == "organization"
    assert "course_factory" in body["license"]["features"]

    # Status endpoint reflects the installed license.
    response = client.get(f"{API_BASE}/license")
    assert response.status_code == 200
    assert response.json()["license"]["status"] == "valid"


def test_license_installation_id(client: TestClient):
    response = client.get(f"{API_BASE}/license/installation-id")
    assert response.status_code == 200
    assert "installation_id" in response.json()
    assert response.json()["installation_id"].startswith("inst_")


def test_activation_rejects_tampered_license(client: TestClient):
    from deeptutor.license.installation import get_installation_id

    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("test-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-BAD",
        organization_id="org",
        organization_name="Org",
        installation_id=get_installation_id(),
        plan="organization",
        issued_at=utc_now(),
        not_before=None,
        expires_at=None,
        max_users=5,
        deployment="self_hosted",
        features=("course_factory",),
        grace_period_days=14,
        kid="test-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "test-key")
    artifact["signature"] = "tampered"
    response = client.post(f"{API_BASE}/license/activate", json={"artifact": artifact})
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "license-activation-refused"


def test_license_config_round_trip(client: TestClient):
    response = client.get(f"{API_BASE}/license/config")
    assert response.status_code == 200
    assert response.json()["config"]["enforcement_mode"] == "permissive"

    response = client.put(
        f"{API_BASE}/license/config",
        json={
            "enforcement_mode": "enforced",
            "emergency_kill_switch": True,
            "generation_admin_enabled": False,
        },
    )
    assert response.status_code == 200
    cfg = response.json()["config"]
    assert cfg["enforcement_mode"] == "enforced"
    assert cfg["emergency_kill_switch"] is True
    assert cfg["generation_admin_enabled"] is False


def test_generation_entitlement_blocked_when_enforced(
    client: TestClient, monkeypatch
):
    from deeptutor.license import license_service as ls

    monkeypatch.setattr(ls, "count_seats", lambda: 0)
    # Enforce license requirement.
    client.put(
        f"{API_BASE}/license/config",
        json={"enforcement_mode": "enforced"},
    )
    # No license installed → generation not entitled.
    assert ls.can_generate("course_factory", provider_capable=True) is False

    # Install a valid license → entitled.
    from deeptutor.license.installation import get_installation_id

    _issue_license(client, installation_id=get_installation_id())
    assert ls.can_generate("course_factory", provider_capable=True) is True
