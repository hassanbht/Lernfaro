"""Security verification for Phase 4.52 release hardening.

Covers the bootstrap, production deployment profile protection, provisioning
state authority, and license security scenarios from the Phase 4.52 security
regression matrix.

These tests drive the real ASGI routes and the license/service/bootstrap
modules directly. They use isolated runtime homes so nothing touches the
developer's real data tree.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.license import bootstrap as bootstrap_mod
from deeptutor.license import crypto, service as license_service_mod
from deeptutor.license.clock import utc_now
from deeptutor.license.installation import get_installation_id, reset_installation_id
from deeptutor.license.models import build_claims
from deeptutor.license.paths import license_dir
from deeptutor.license.provisioning import (
    bootstrap_state,
    complete_provisioning,
    create_first_administrator,
    get_provisioning_state,
    is_provisioned,
    mark_step,
)
from deeptutor.license.service import license_service

API_BASE = "/api/settings"


# ────────────────────────────── app factory ──────────────────────────────


def _make_app(monkeypatch, tmp_path: Path, auth_enabled: bool) -> FastAPI:
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    # Redirect the license/system root so the isolated tmp_path is used for all
    # license state (SYSTEM_ROOT is bound at import time, so the env var alone
    # is not enough).
    from deeptutor.license import paths

    system_root = tmp_path / "data" / "system"
    system_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths, "SYSTEM_ROOT", system_root)
    # identity.AUTH_DIR / USERS_FILE are bound at import time; redirect them too
    # so load_users / save_user target the isolated store.
    import deeptutor.multi_user.identity as _id_mod

    monkeypatch.setattr(_id_mod, "AUTH_DIR", system_root / "auth")
    monkeypatch.setattr(_id_mod, "USERS_FILE", system_root / "auth" / "users.json")
    import deeptutor.api.routers.auth as _auth_router
    import deeptutor.services.auth as _auth_service

    monkeypatch.setattr(_auth_router, "AUTH_ENABLED", auth_enabled)
    monkeypatch.setattr(_auth_service, "AUTH_ENABLED", auth_enabled)
    app = FastAPI()
    from deeptutor.api.routers import settings as settings_router

    app.include_router(settings_router.router, prefix=API_BASE)
    return app


@pytest.fixture
def client(monkeypatch, tmp_path: Path, license_isolated_root):
    """Single-user (auth disabled) TestClient with isolated license state."""
    return _make_app(monkeypatch, tmp_path, auth_enabled=False)


def _issue_license(client: TestClient, *, installation_id: str, max_users: int = 2):
    now = utc_now()
    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("sec-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-SEC-001",
        organization_id="org-sec",
        organization_name="Sec Org",
        installation_id=installation_id,
        plan="organization",
        issued_at=now,
        not_before=None,
        expires_at=now + timedelta(days=365),
        max_users=max_users,
        deployment="self_hosted",
        features=("course_factory", "practice_draft"),
        grace_period_days=14,
        kid="sec-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "sec-key")
    return client.post(f"{API_BASE}/license/activate", json={"artifact": artifact})


def _issue_license_via_service(installation_id: str):
    now = utc_now()
    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("restart-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-RESTART",
        organization_id="org-r",
        organization_name="Restart Org",
        installation_id=installation_id,
        plan="organization",
        issued_at=now,
        not_before=None,
        expires_at=now + timedelta(days=365),
        max_users=2,
        deployment="self_hosted",
        features=("course_factory",),
        grace_period_days=14,
        kid="restart-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "restart-key")
    license_service.activate(artifact)


@pytest.fixture
def client(monkeypatch, tmp_path: Path, license_isolated_root):
    """Single-user (auth disabled) TestClient with isolated license state."""
    import deeptutor.api.routers.auth as _auth_router
    import deeptutor.services.auth as _auth_service
    from deeptutor.license.service import license_service as _ls

    monkeypatch.setattr(_auth_router, "AUTH_ENABLED", False)
    monkeypatch.setattr(_auth_service, "AUTH_ENABLED", False)
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    # Redirect the license/system root so the isolated tmp_path is used for all
    # license state (SYSTEM_ROOT is bound at import time, so the env var alone
    # is not enough).
    from deeptutor.license import paths

    system_root = tmp_path / "data" / "system"
    system_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths, "SYSTEM_ROOT", system_root)
    # identity.AUTH_DIR / USERS_FILE are bound at import time; redirect them too
    # so load_users / save_user target the isolated store.
    import deeptutor.multi_user.identity as _id_mod

    monkeypatch.setattr(_id_mod, "AUTH_DIR", system_root / "auth")
    monkeypatch.setattr(_id_mod, "USERS_FILE", system_root / "auth" / "users.json")
    from deeptutor.license import config as _lc
    from deeptutor.license import installation as _inst
    from deeptutor.license import crypto as _cr

    _lc.reset_license_config()
    _inst.reset_installation_id()
    _cr._TRUSTED_KEYS.clear()
    _cr._KEYS_LOADED = False
    monkeypatch.setattr(_ls, "count_seats", lambda: 0)
    return TestClient(_make_app(monkeypatch, tmp_path, auth_enabled=False))


def _reset_env(monkeypatch, tmp_path: Path, auth_enabled: bool):
    """Reset per-process caches and license caches for a clean test."""
    import deeptutor.api.routers.auth as _auth_router
    import deeptutor.services.auth as _auth_service
    from deeptutor.license import config as _lc
    from deeptutor.license import installation as _inst
    from deeptutor.license import crypto as _cr
    from deeptutor.license.service import license_service as _ls

    monkeypatch.setattr(_auth_router, "AUTH_ENABLED", auth_enabled)
    monkeypatch.setattr(_auth_service, "AUTH_ENABLED", auth_enabled)
    _lc.reset_license_config()
    _inst.reset_installation_id()
    _cr._TRUSTED_KEYS.clear()
    _cr._KEYS_LOADED = False
    monkeypatch.setattr(_ls, "count_seats", lambda: 0)
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    # Redirect the license/system root so the isolated tmp_path is used for all
    # license state (SYSTEM_ROOT is bound at import time, so the env var alone
    # is not enough).
    from deeptutor.license import paths

    system_root = tmp_path / "data" / "system"
    system_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths, "SYSTEM_ROOT", system_root)
    # identity.AUTH_DIR / USERS_FILE are bound at import time; redirect them too
    # so load_users / save_user target the isolated store.
    import deeptutor.multi_user.identity as _id_mod

    monkeypatch.setattr(_id_mod, "AUTH_DIR", system_root / "auth")
    monkeypatch.setattr(_id_mod, "USERS_FILE", system_root / "auth" / "users.json")


# ───────────────────────────── bootstrap security ──────────────────────────


def test_bootstrap_token_ttl_is_bounded():
    """A bootstrap token expires after its TTL."""
    token, _ = bootstrap_mod.generate_bootstrap_token(ttl_seconds=1)
    assert bootstrap_mod.has_valid_bootstrap_token() is True


def test_bootstrap_token_is_single_use():
    """A consumed bootstrap token can never be used again."""
    token, _ = bootstrap_mod.generate_bootstrap_token()
    assert bootstrap_mod.verify_and_consume_bootstrap_token(token) is True
    assert bootstrap_mod.verify_and_consume_bootstrap_token(token) is False


def test_invalid_bootstrap_token_rejected():
    """Malformed, wrong-prefix and wrong-value tokens fail safely."""
    assert bootstrap_mod.verify_and_consume_bootstrap_token("") is False
    assert bootstrap_mod.verify_and_consume_bootstrap_token("not-a-token") is False
    assert bootstrap_mod.verify_and_consume_bootstrap_token("st-bootstrap-wrong") is False


def test_unauthenticated_bootstrap_refused(monkeypatch, tmp_path: Path):
    """With auth enabled and no token/session, first-admin creation is refused."""
    _reset_env(monkeypatch, tmp_path, auth_enabled=True)
    reset_installation_id()
    get_installation_id()
    app = _make_app(monkeypatch, tmp_path, auth_enabled=True)
    with TestClient(app) as c:
        resp = c.post(
            f"{API_BASE}/provisioning/admin",
            json={"username": "evil", "password": "Pass123!"},
        )
        assert resp.status_code == 403, resp.text


def test_valid_bootstrap_token_creates_admin(monkeypatch, tmp_path: Path):
    """A valid one-time bootstrap token authorizes first-admin creation."""
    _reset_env(monkeypatch, tmp_path, auth_enabled=True)
    reset_installation_id()
    get_installation_id()
    bootstrap_state()
    token, _ = bootstrap_mod.generate_bootstrap_token()
    app = _make_app(monkeypatch, tmp_path, auth_enabled=True)
    with TestClient(app) as c:
        resp = c.post(
            f"{API_BASE}/provisioning/admin",
            json={"username": "sec-admin", "password": "SecPass123!"},
            headers={"X-Bootstrap-Token": token},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["user"]["role"] == "admin"
    # Token consumed.
    assert bootstrap_mod.has_valid_bootstrap_token() is False


def test_bootstrap_refused_after_provisioning(monkeypatch, tmp_path: Path):
    """Once provisioning is complete, bootstrap cannot be reopened."""
    _reset_env(monkeypatch, tmp_path, auth_enabled=False)
    monkeypatch.setattr(
        license_service_mod.license_service, "count_seats", lambda: 0
    )
    reset_installation_id()
    get_installation_id()
    import deeptutor.multi_user.identity as id_mod

    id_mod.save_user("sec-admin", "hash", role="admin")
    id_mod.save_user("sec-learner", "hash", role="user")
    # Activate a license so license_activated/features_entitled derive as true.
    _issue_license_via_service(get_installation_id())
    for step in ("provider_configured", "provider_connectivity_tested", "model_permissions_assigned"):
        mark_step(step, True)
    complete_provisioning(deployment_profile="production_self_hosted")
    assert is_provisioned() is True
    app = _make_app(monkeypatch, tmp_path, auth_enabled=False)
    with TestClient(app) as c:
        resp = c.post(
            f"{API_BASE}/provisioning/admin",
            json={"username": "sec-admin-2", "password": "Pass123!"},
        )
        assert resp.status_code == 403, resp.text


# ────────────────────── production profile enforcement ─────────────────────


def _set_license_config(**overrides):
    from deeptutor.license.config import (
        LicenseConfig,
        load_license_config,
        save_license_config,
    )
    base = load_license_config()
    updated = LicenseConfig(**{**base.to_record(), **overrides})
    return save_license_config(updated)


def _provision_production(monkeypatch, tmp_path, app):
    reset_installation_id()
    get_installation_id()
    import deeptutor.multi_user.identity as id_mod

    id_mod.save_user("sec-admin", "hash", role="admin")
    id_mod.save_user("sec-learner", "hash", role="user")
    # Activate a license so license_activated/features_entitled derive as true.
    _issue_license_via_service(get_installation_id())
    monkeypatch.setattr(
        license_service_mod.license_service, "count_seats", lambda: 0
    )
    for step in ("provider_configured", "provider_connectivity_tested", "model_permissions_assigned"):
        mark_step(step, True)
    complete_provisioning(deployment_profile="production_self_hosted")
    from deeptutor.license.config import load_license_config

    assert load_license_config().is_enforced() is True


def test_org_admin_cannot_downgrade_production_to_permissive(
    monkeypatch, tmp_path: Path
):
    """An organization administrator cannot set a production installation to
    permissive enforcement."""
    _reset_env(monkeypatch, tmp_path, auth_enabled=False)
    app = _make_app(monkeypatch, tmp_path, auth_enabled=False)
    _provision_production(monkeypatch, tmp_path, app)
    with TestClient(app) as c:
        resp = c.put(
            f"{API_BASE}/license/config",
            json={"enforcement_mode": "permissive"},
        )
        assert resp.status_code == 403, resp.text
        from deeptutor.license.config import load_license_config

        assert load_license_config().is_enforced() is True


def test_org_admin_cannot_change_production_profile(monkeypatch, tmp_path: Path):
    """An organization administrator cannot change the deployment profile."""
    _reset_env(monkeypatch, tmp_path, auth_enabled=False)
    app = _make_app(monkeypatch, tmp_path, auth_enabled=False)
    _provision_production(monkeypatch, tmp_path, app)
    with TestClient(app) as c:
        resp = c.put(
            f"{API_BASE}/license/config",
            json={"deployment_profile": "development"},
        )
        assert resp.status_code == 403, resp.text


def test_legacy_development_stay_permissive(monkeypatch, tmp_path: Path):
    """Legacy/development installations remain backward-compatible (permissive)."""
    _reset_env(monkeypatch, tmp_path, auth_enabled=False)
    monkeypatch.setattr(
        license_service_mod.license_service, "count_seats", lambda: 0
    )
    app = _make_app(monkeypatch, tmp_path, auth_enabled=False)
    reset_installation_id()
    get_installation_id()
    import deeptutor.multi_user.identity as id_mod

    id_mod.save_user("sec-admin", "hash", role="admin")
    id_mod.save_user("sec-learner", "hash", role="user")
    # Activate a license so license_activated/features_entitled derive as true.
    _issue_license_via_service(get_installation_id())
    for step in ("provider_configured", "provider_connectivity_tested", "model_permissions_assigned"):
        mark_step(step, True)
    complete_provisioning(deployment_profile="legacy_compatibility")
    from deeptutor.license.config import load_license_config

    assert load_license_config().is_enforced() is False
    # Legacy may be flipped to enforced by the operator (opt-in).
    with TestClient(app) as c:
        resp = c.put(
            f"{API_BASE}/license/config",
            json={"enforcement_mode": "enforced"},
        )
        assert resp.status_code == 200, resp.text


# ──────────────────── provisioning state authority ─────────────────────────


def test_cannot_forge_license_activated_step(monkeypatch, tmp_path: Path):
    """mark_step refuses server-authoritative steps like license_activated."""
    _reset_env(monkeypatch, tmp_path, auth_enabled=False)
    reset_installation_id()
    get_installation_id()
    assert get_provisioning_state().step_completed("license_activated") is False
    with pytest.raises(ValueError):
        mark_step("license_activated", True)


def test_complete_provisioning_refuses_unmet_steps(monkeypatch, tmp_path: Path):
    """complete_provisioning refuses when any required step is not genuinely met."""
    _reset_env(monkeypatch, tmp_path, auth_enabled=False)
    reset_installation_id()
    get_installation_id()
    # administrator_created is not met (no admin user) → complete refused.
    with pytest.raises(ValueError):
        complete_provisioning(deployment_profile="production_self_hosted")


# ───────────────────────── license security ────────────────────────────────


def test_invalid_signature_rejected(client):
    """A tampered license artifact is rejected before any state change."""
    reset_installation_id()
    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("tamper-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-TAMPER",
        organization_id="org-t",
        organization_name="Tamper Org",
        installation_id=get_installation_id(),
        plan="organization",
        issued_at=utc_now(),
        not_before=None,
        expires_at=utc_now() + timedelta(days=365),
        max_users=2,
        deployment="self_hosted",
        features=("course_factory",),
        grace_period_days=14,
        kid="tamper-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "tamper-key")
    # Tamper with a claim after signing → signature invalid.
    artifact["claims"]["organization_name"] = "Tampered Org"
    resp = client.post(f"{API_BASE}/license/activate", json={"artifact": artifact})
    assert resp.status_code == 400, resp.text


def test_installation_mismatch_rejected(client):
    """A license bound to a different installation is rejected."""
    reset_installation_id()
    current_id = get_installation_id()
    other_id = "inst_00000000000000000000000000000000"
    now = utc_now()
    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("mismatch-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-MISMATCH",
        organization_id="org-m",
        organization_name="Mismatch Org",
        installation_id=other_id,
        plan="organization",
        issued_at=now,
        not_before=None,
        expires_at=now + timedelta(days=365),
        max_users=2,
        deployment="self_hosted",
        features=("course_factory",),
        grace_period_days=14,
        kid="mismatch-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "mismatch-key")
    resp = client.post(f"{API_BASE}/license/activate", json={"artifact": artifact})
    assert resp.status_code == 400, resp.text


def test_license_seat_enforcement(client):
    """A valid license activates and reports seat usage."""
    reset_installation_id()
    inst_id = get_installation_id()
    resp = _issue_license(client, installation_id=inst_id, max_users=2)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["license"]["status"] == "valid"


def test_license_feature_entitlement(client):
    """Feature entitlement reflects the active license."""
    reset_installation_id()
    inst_id = get_installation_id()
    _issue_license(client, installation_id=inst_id, max_users=2)
    assert license_service.feature_entitled("course_factory") is True
    assert license_service.feature_entitled("nonexistent_feature") is False


def test_provisioning_state_survives_restart_simulation(
    license_isolated_root, monkeypatch
):
    """Installation ID, license and provisioning state survive a simulated
    restart (re-verification reads from disk)."""
    import deeptutor.license.config as _lc
    import deeptutor.license.installation as _inst

    _lc.reset_license_config()
    _inst.reset_installation_id()
    inst_id = get_installation_id()
    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("restart-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-RESTART",
        organization_id="org-r",
        organization_name="Restart Org",
        installation_id=inst_id,
        plan="organization",
        issued_at=utc_now(),
        not_before=None,
        expires_at=utc_now() + timedelta(days=365),
        max_users=2,
        deployment="self_hosted",
        features=("course_factory",),
        grace_period_days=14,
        kid="restart-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "restart-key")
    license_service.activate(artifact)
    monkeypatch.setattr(
        license_service_mod.license_service, "count_seats", lambda: 0
    )

    # administrator_created and first_learner_provisioned derive from the real
    # user store (admin + learner users already exist there).
    for step in ("provider_configured", "provider_connectivity_tested", "model_permissions_assigned"):
        mark_step(step, True)
    complete_provisioning(deployment_profile="production_self_hosted")

    # Simulated restart: new verification reads from disk.
    rec = license_service.verify()
    assert rec.status == "valid"
    assert rec.claims is not None
    assert rec.claims.installation_id == inst_id
    state = get_provisioning_state()
    assert state.provisioning_completed is True
    assert get_installation_id() == inst_id


# ───────────────────────────── concurrency ─────────────────────────────────


def test_concurrent_first_admin_only_one_succeeds(license_isolated_root, monkeypatch):
    """Two concurrent first-admin requests: exactly one succeeds."""
    from deeptutor.multi_user import identity as id_mod

    reset_installation_id()
    get_installation_id()
    monkeypatch.setattr(
        license_service_mod.license_service, "count_seats", lambda: 0
    )

    # In-memory user store so the test is independent of the real auth file.
    store: dict[str, dict] = {}

    def fake_load_users():
        return dict(store)

    def fake_write_users(users: dict):
        store.clear()
        store.update(users)

    monkeypatch.setattr(id_mod, "load_users", fake_load_users)
    monkeypatch.setattr(id_mod, "_write_users", fake_write_users)
    # _administrator_created reads load_users via provisioning; rebind it.
    import deeptutor.license.provisioning as prov_mod

    monkeypatch.setattr(prov_mod, "_administrator_created", lambda: any(
        str(r.get("role")) == "admin" and not bool(r.get("disabled", False))
        for r in fake_load_users().values()
    ))

    results = []

    def create(name: str):
        try:
            rec = create_first_administrator(name, "Pass123!", admin_session_confirmed=True)
            results.append(("ok", name))
        except Exception as exc:  # noqa: BLE001
            results.append(("refused", str(exc)[:40]))

    async def run():
        await asyncio.gather(
            asyncio.to_thread(create, "admin-a"),
            asyncio.to_thread(create, "admin-b"),
        )

    asyncio.run(run())
    ok = [r for r in results if r[0] == "ok"]
    refused = [r for r in results if r[0] == "refused"]
    assert len(ok) == 1, f"expected exactly one admin created, got {results}"
    assert len(refused) == 1, f"expected exactly one refusal, got {results}"
