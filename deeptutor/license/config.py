"""License deployment configuration.

Stored under ``<runtime-home>/data/system/license/config.json``. These are
operator-controlled deployment settings, not license claims: they decide *how
strictly* the license is enforced, never *what* the license entitles.

Defaults preserve today's behavior so an existing installation is not silently
changed:

* ``enforcement_mode="permissive"`` — the license is tracked and shown, but
  generation is still governed by the existing environment-variable gate.
* ``enforcement_mode="enforced"`` — generation additionally requires a valid,
  installed license with the requested feature entitlement.
* ``emergency_kill_switch=false`` — when true, generation is forced OFF for
  every feature, regardless of license or provider state (emergency brake).
* ``generation_admin_enabled=true`` — the organization administrator's
  generation enablement (admin UI toggle). Kept true by default for backward
  compatibility with the legacy environment-variable gate.
* ``deployment_profile`` — describes how strictly a newly provisioned
  installation enforces its license (development / legacy compatibility /
  production self-hosted / production dedicated). Existing installs keep
  whatever profile they already have; nothing here silently flips them.
* ``provisioning_completed`` — whether first-run provisioning has been
  completed. A fresh installation is unprovisioned until an administrator has
  run through the setup flow (org identity, first admin, license activation).

The deployment profile governs the *default* enforcement mode at provisioning
time. Production profiles (self-hosted / dedicated) default to ``enforced``;
development and legacy default to ``permissive``. The operator may change the
mode later through the settings API; nothing here is applied retroactively to
an existing config file.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import threading
from pathlib import Path
from typing import Any

from deeptutor.license.paths import license_dir, ensure_dirs
from deeptutor.license.profiles import (
    LegacyCompatibility,
    DEPLOYMENT_PROFILES,
    profile_for,
)

ENFORCEMENT_PERMISSIVE = "permissive"
ENFORCEMENT_ENFORCED = "enforced"
ENFORCEMENT_MODES: frozenset[str] = frozenset({ENFORCEMENT_PERMISSIVE, ENFORCEMENT_ENFORCED})


@dataclass(frozen=True)
class LicenseConfig:
    enforcement_mode: str = ENFORCEMENT_PERMISSIVE
    emergency_kill_switch: bool = False
    generation_admin_enabled: bool = True
    deployment_profile: str = LegacyCompatibility
    provisioning_completed: bool = False

    def is_enforced(self) -> bool:
        return self.enforcement_mode == ENFORCEMENT_ENFORCED

    def is_provisioned(self) -> bool:
        return bool(self.provisioning_completed)

    def default_enforcement_for_profile(self, profile_id: str | None = None) -> str:
        """Return the enforcement mode a fresh config should use for *profile_id*.

        Production profiles default to ``enforced``; development and legacy to
        ``permissive``. Never used to change an existing config.
        """
        profile = profile_for(profile_id)
        return profile.default_enforcement_mode

    def to_record(self) -> dict[str, Any]:
        return {
            "enforcement_mode": self.enforcement_mode,
            "emergency_kill_switch": bool(self.emergency_kill_switch),
            "generation_admin_enabled": bool(self.generation_admin_enabled),
            "deployment_profile": self.deployment_profile,
            "provisioning_completed": bool(self.provisioning_completed),
        }

    @classmethod
    def from_record(cls, data: Any) -> "LicenseConfig":
        if not isinstance(data, dict):
            return cls()
        mode = str(data.get("enforcement_mode") or ENFORCEMENT_PERMISSIVE)
        if mode not in ENFORCEMENT_MODES:
            mode = ENFORCEMENT_PERMISSIVE
        profile = str(data.get("deployment_profile") or LegacyCompatibility)
        if profile not in DEPLOYMENT_PROFILES:
            profile = LegacyCompatibility
        return cls(
            enforcement_mode=mode,
            emergency_kill_switch=bool(data.get("emergency_kill_switch", False)),
            generation_admin_enabled=bool(data.get("generation_admin_enabled", True)),
            deployment_profile=profile,
            provisioning_completed=bool(data.get("provisioning_completed", False)),
        )


_CONFIG_LOCK = threading.RLock()
_CONFIG_CACHE: LicenseConfig | None = None


def config_path() -> Path:
    return license_dir() / "config.json"


def _read_config() -> LicenseConfig:
    path = config_path()
    if not path.exists():
        return LicenseConfig()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeError):
        return LicenseConfig()
    return LicenseConfig.from_record(document)


def _write_config(config: LicenseConfig) -> None:
    ensure_dirs()
    path = config_path()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(config.to_record(), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    os.replace(tmp, path)


def load_license_config() -> LicenseConfig:
    """Load the license deployment configuration (cached per process)."""
    global _CONFIG_CACHE
    with _CONFIG_LOCK:
        if _CONFIG_CACHE is not None:
            return _CONFIG_CACHE
        config = _read_config()
        _CONFIG_CACHE = config
        return config


def save_license_config(config: LicenseConfig) -> LicenseConfig:
    """Persist the license deployment configuration and clear the cache."""
    global _CONFIG_CACHE
    with _CONFIG_LOCK:
        _write_config(config)
        _CONFIG_CACHE = config
        return config


def reset_license_config() -> None:
    """Test-only: clear the cached configuration."""
    global _CONFIG_CACHE
    with _CONFIG_LOCK:
        _CONFIG_CACHE = None


__all__ = [
    "ENFORCEMENT_PERMISSIVE",
    "ENFORCEMENT_ENFORCED",
    "ENFORCEMENT_MODES",
    "LicenseConfig",
    "load_license_config",
    "save_license_config",
    "reset_license_config",
    "config_path",
]

