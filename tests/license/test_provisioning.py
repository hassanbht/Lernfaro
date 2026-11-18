"""First-run provisioning workflow tests.

Uses an isolated runtime home so no test touches the developer's real
``data/system`` tree. Step readiness is server-authoritative: derived steps
reflect genuine backend state, so tests monkeypatch the derivation helpers
to simulate a fresh or partially-provisioned installation.
"""

from __future__ import annotations

import pytest

from deeptutor.license import config as license_config
from deeptutor.license import provisioning
from deeptutor.license.profiles import (
    Development,
    LegacyCompatibility,
    ProductionDedicated,
    ProductionSelfHosted,
)

#: Steps whose completion is derived from backend state (not stored).
_DERIVED_NAMES = (
    "installation_initialized",
    "administrator_created",
    "license_activated",
    "features_entitled",
    "first_learner_provisioned",
)

_FN_NAMES = {
    "installation_initialized": "_installation_initialized",
    "administrator_created": "_administrator_created",
    "license_activated": "_license_activated",
    "features_entitled": "_features_entitled",
    "first_learner_provisioned": "_first_learner_provisioned",
}


def _isolate_derived(monkeypatch, **overrides: bool) -> None:
    """Monkeypatch only the derived-step helpers explicitly passed.

    Steps not passed are left to derive from real backend state, so tests can
    verify that bootstrap and other operations genuinely change derived state.
    """
    for step, fn_name in _FN_NAMES.items():
        if step in overrides:
            monkeypatch.setattr(
                provisioning,
                fn_name,
                (lambda _v=overrides[step]: lambda: _v)(),
            )


def test_unprovisioned_by_default(license_isolated_root, monkeypatch):
    """A fresh installation is unprovisioned with no steps completed."""
    _isolate_derived(
        monkeypatch,
        installation_initialized=False,
        administrator_created=False,
        license_activated=False,
        features_entitled=False,
        first_learner_provisioned=False,
    )
    state = provisioning.get_provisioning_state()
    assert state.provisioning_completed is False
    assert provisioning.is_provisioned() is False
    for step in provisioning.SETUP_STEPS:
        assert state.step_completed(step) is False


def test_bootstrap_marks_installation_initialized(
    license_isolated_root, monkeypatch
):
    """Bootstrap creates the installation id; the step is then derived."""
    # Let installation_initialized derive from real state; override the rest.
    _isolate_derived(
        monkeypatch,
        administrator_created=False,
        license_activated=False,
        features_entitled=False,
        first_learner_provisioned=False,
    )
    state = provisioning.bootstrap_state()
    # After bootstrap, the installation ID exists, so the step derives as True.
    assert state.step_completed("installation_initialized") is True
    # Idempotent: running again keeps the same state.
    state2 = provisioning.bootstrap_state()
    assert state2.step_completed("installation_initialized") is True


def test_acknowledgement_steps_can_be_marked(license_isolated_root):
    """Acknowledgement steps may be set by an admin; derived steps cannot."""
    state = provisioning.mark_step("provider_configured", True)
    assert state.step_completed("provider_configured") is True
    state = provisioning.mark_step("provider_connectivity_tested", True)
    assert state.step_completed("provider_connectivity_tested") is True
    state = provisioning.mark_step("model_permissions_assigned", True)
    assert state.step_completed("model_permissions_assigned") is True


def test_derived_steps_cannot_be_marked_directly(license_isolated_root):
    """Derived steps reflect backend state; setting them directly is refused."""
    for step in _DERIVED_NAMES:
        with pytest.raises(ValueError):
            provisioning.mark_step(step, True)


def test_unknown_step_rejected():
    with pytest.raises(ValueError):
        provisioning.mark_step("not_a_real_step", True)


def test_complete_provisioning_requires_all_steps(license_isolated_root, monkeypatch):
    """complete_provisioning refuses when any required step is not genuinely met."""
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=True,
        license_activated=True,
        features_entitled=True,
        first_learner_provisioned=True,
    )
    # Acknowledgement steps not yet set.
    state = provisioning.get_provisioning_state()
    assert not state.step_completed("provider_configured")

    with pytest.raises(ValueError):
        provisioning.complete_provisioning(deployment_profile=ProductionSelfHosted)


def test_complete_provisioning_records_profile(
    license_isolated_root, monkeypatch
):
    """complete_provisioning records the deployment profile when all steps met."""
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=True,
        license_activated=True,
        features_entitled=True,
        first_learner_provisioned=True,
    )
    for step in provisioning._ACK_STEPS:
        provisioning.mark_step(step, True)

    state = provisioning.complete_provisioning(
        deployment_profile=ProductionSelfHosted
    )
    assert state.provisioning_completed is True
    assert state.deployment_profile == ProductionSelfHosted
    config = license_config.load_license_config()
    assert config.deployment_profile == ProductionSelfHosted


def test_production_profile_defaults_to_enforced(
    license_isolated_root, monkeypatch
):
    """A new production installation defaults to enforced enforcement mode."""
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=True,
        license_activated=True,
        features_entitled=True,
        first_learner_provisioned=True,
    )
    for step in provisioning._ACK_STEPS:
        provisioning.mark_step(step, True)

    provisioning.complete_provisioning(deployment_profile=ProductionDedicated)
    config = license_config.load_license_config()
    assert config.deployment_profile == ProductionDedicated
    assert config.is_enforced() is True


def test_legacy_profile_stays_permissive(license_isolated_root, monkeypatch):
    """Legacy compatibility defaults to permissive (backward compatible)."""
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=True,
        license_activated=True,
        features_entitled=True,
        first_learner_provisioned=True,
    )
    for step in provisioning._ACK_STEPS:
        provisioning.mark_step(step, True)

    provisioning.complete_provisioning(deployment_profile=LegacyCompatibility)
    config = license_config.load_license_config()
    assert config.deployment_profile == LegacyCompatibility
    assert config.is_enforced() is False


def test_development_profile_stays_permissive(license_isolated_root, monkeypatch):
    """Development defaults to permissive."""
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=True,
        license_activated=True,
        features_entitled=True,
        first_learner_provisioned=True,
    )
    for step in provisioning._ACK_STEPS:
        provisioning.mark_step(step, True)

    provisioning.complete_provisioning(deployment_profile=Development)
    config = license_config.load_license_config()
    assert config.deployment_profile == Development
    assert config.is_enforced() is False


def test_profile_for_unknown_defaults_to_legacy():
    from deeptutor.license.profiles import profile_for

    assert profile_for(None).id == LegacyCompatibility
    assert profile_for("bogus").id == LegacyCompatibility


def test_all_profiles_returned():
    from deeptutor.license.profiles import all_profiles

    ids = {p.id for p in all_profiles()}
    assert ids == {
        Development,
        LegacyCompatibility,
        ProductionSelfHosted,
        ProductionDedicated,
    }


def test_enforced_profiles_set():
    from deeptutor.license.profiles import ENFORCED_PROFILES

    assert ProductionSelfHosted in ENFORCED_PROFILES
    assert ProductionDedicated in ENFORCED_PROFILES
    assert Development not in ENFORCED_PROFILES
    assert LegacyCompatibility not in ENFORCED_PROFILES


def test_create_first_admin_refused_at_seat_ceiling(
    license_isolated_root, monkeypatch
):
    """When a valid license ceiling is full, first-admin creation is refused."""
    from deeptutor.license.models import build_claims, utc_now
    from deeptutor.license import crypto
    from deeptutor.license.crypto import generate_test_keypair, add_trusted_key
    from deeptutor.license.installation import get_installation_id

    # No administrator exists yet.
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=False,
        license_activated=False,
        features_entitled=False,
        first_learner_provisioned=False,
    )

    installation_id = get_installation_id()

    # Install a 1-seat license bound to this installation.
    private_key, public_key = generate_test_keypair()
    add_trusted_key("test-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-SEAT-1",
        organization_id="org-seat",
        organization_name="Seat Org",
        installation_id=installation_id,
        plan="organization",
        issued_at=utc_now(),
        not_before=None,
        expires_at=None,
        max_users=1,
        deployment="self_hosted",
        features=("course_factory",),
        grace_period_days=14,
        kid="test-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "test-key")
    provisioning.license_service_mod.license_service.activate(artifact)

    # One seat used → creation refused.
    monkeypatch.setattr(
        provisioning.license_service_mod.license_service,
        "count_seats",
        lambda: 1,
    )
    with pytest.raises(Exception):
        provisioning.create_first_administrator(
            "admin", "password123", admin_session_confirmed=True
        )


def test_create_first_admin_consumes_bootstrap_token(
    license_isolated_root, monkeypatch
):
    """A valid one-time bootstrap token authorizes first-admin creation."""
    from deeptutor.license import bootstrap as bootstrap_mod

    # No administrator exists yet.
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=False,
        license_activated=False,
        features_entitled=False,
        first_learner_provisioned=False,
    )

    # Generate and consume a bootstrap token.
    token, _ = bootstrap_mod.generate_bootstrap_token()
    assert bootstrap_mod.has_valid_bootstrap_token() is True

    record = provisioning.create_first_administrator(
        "bootstrap-admin", "BootstrapPass123!", bootstrap_token=token
    )
    assert record["role"] == "admin"

    # Token is consumed: cannot be used again.
    assert bootstrap_mod.has_valid_bootstrap_token() is False
    with pytest.raises(ValueError):
        provisioning.create_first_administrator(
            "bootstrap-admin-2", "BootstrapPass123!", bootstrap_token=token
        )


def test_create_first_admin_refused_without_authorization(
    license_isolated_root, monkeypatch
):
    """No bootstrap token and no existing admin means creation is refused."""
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=False,
        license_activated=False,
        features_entitled=False,
        first_learner_provisioned=False,
    )
    with pytest.raises(ValueError):
        provisioning.create_first_administrator("admin", "password123")


def test_create_first_admin_refused_when_admin_exists(
    license_isolated_root, monkeypatch
):
    """A second bootstrap attempt is refused once an administrator exists."""
    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=True,  # admin already exists
        license_activated=False,
        features_entitled=False,
        first_learner_provisioned=False,
    )
    with pytest.raises(ValueError):
        provisioning.create_first_administrator("admin", "password123")


def test_invalid_bootstrap_token_rejected(license_isolated_root, monkeypatch):
    """Malformed, expired, or wrong bootstrap tokens are refused."""
    from deeptutor.license import bootstrap as bootstrap_mod

    _isolate_derived(
        monkeypatch,
        installation_initialized=True,
        administrator_created=False,
        license_activated=False,
        features_entitled=False,
        first_learner_provisioned=False,
    )
    # Wrong token.
    with pytest.raises(ValueError):
        provisioning.create_first_administrator(
            "admin", "password123", bootstrap_token="st-bootstrap-wrongtoken"
        )
    # Already-consumed token.
    token, _ = bootstrap_mod.generate_bootstrap_token()
    bootstrap_mod.verify_and_consume_bootstrap_token(token)
    with pytest.raises(ValueError):
        provisioning.create_first_administrator(
            "admin", "password123", bootstrap_token=token
        )
