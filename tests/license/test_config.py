"""License deployment configuration: enforcement mode, kill switch, admin enablement."""

from __future__ import annotations

import pytest

from deeptutor.license import config
from deeptutor.license.config import (
    ENFORCEMENT_ENFORCED,
    ENFORCEMENT_PERMISSIVE,
    ENFORCEMENT_MODES,
    LicenseConfig,
    load_license_config,
    save_license_config,
)


def test_defaults_are_permissive(license_isolated_root):
    config = load_license_config()
    assert config.enforcement_mode == ENFORCEMENT_PERMISSIVE
    assert config.emergency_kill_switch is False
    assert config.generation_admin_enabled is True
    assert config.is_enforced() is False


def test_save_and_load_round_trip(license_isolated_root):
    save_license_config(
        LicenseConfig(
            enforcement_mode=ENFORCEMENT_ENFORCED,
            emergency_kill_switch=True,
            generation_admin_enabled=False,
        )
    )
    loaded = load_license_config()
    assert loaded.enforcement_mode == ENFORCEMENT_ENFORCED
    assert loaded.emergency_kill_switch is True
    assert loaded.generation_admin_enabled is False


def test_invalid_enforcement_mode_falls_back_to_permissive(license_isolated_root, monkeypatch):
    # Persist a bogus mode directly, then confirm loading normalizes it.
    import json

    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"enforcement_mode": "bogus"}), encoding="utf-8")
    config.reset_license_config()
    assert load_license_config().enforcement_mode == ENFORCEMENT_PERMISSIVE


def test_to_record_shape(license_isolated_root):
    config = LicenseConfig(
        enforcement_mode=ENFORCEMENT_ENFORCED,
        emergency_kill_switch=True,
        generation_admin_enabled=False,
        deployment_profile="production_self_hosted",
        provisioning_completed=True,
    )
    record = config.to_record()
    assert set(record) == {
        "enforcement_mode",
        "emergency_kill_switch",
        "generation_admin_enabled",
        "deployment_profile",
        "provisioning_completed",
    }
    assert record["enforcement_mode"] in ENFORCEMENT_MODES
    assert record["deployment_profile"] == "production_self_hosted"
    assert record["provisioning_completed"] is True
