"""Lernfaro deployment profiles.

A deployment profile describes how strictly a newly provisioned Lernfaro
installation enforces its license. The profile is chosen once, during first-run
provisioning, and is then persisted in the license deployment configuration.

Profiles:

* ``development`` — local development. Permissive enforcement, no license
  required for generation. Not for customer use.
* ``legacy_compatibility`` — existing installations upgraded to this phase.
  Preserves today's permissive behavior so no current customer is silently
  changed. The operator may opt in to enforced mode later.
* ``production_self_hosted`` — customer self-hosted commercial installation.
  Enforced license policy by default: premium features require a valid,
  activated license with the requested feature entitlement.
* ``production_dedicated`` — Lernfaro-managed dedicated installation for one
  customer organization. Same enforced policy as self-hosted.

Existing installations keep whatever profile/enforcement mode they already
have; nothing here silently flips them from permissive to enforced. A fresh
install selects a profile during first-run provisioning and the config file is
created with the matching defaults.
"""

from __future__ import annotations

from dataclasses import dataclass

ENFORCEMENT_PERMISSIVE = "permissive"
ENFORCEMENT_ENFORCED = "enforced"

Development = "development"
LegacyCompatibility = "legacy_compatibility"
ProductionSelfHosted = "production_self_hosted"
ProductionDedicated = "production_dedicated"

DEPLOYMENT_PROFILES: frozenset[str] = frozenset(
    {Development, LegacyCompatibility, ProductionSelfHosted, ProductionDedicated}
)

#: Profiles whose default enforcement mode is ``enforced`` (new commercial
#: installations). Development and legacy default to ``permissive``.
ENFORCED_PROFILES: frozenset[str] = frozenset(
    {ProductionSelfHosted, ProductionDedicated}
)

#: Default enforcement mode per profile. Development and legacy preserve the
## backward-compatible permissive default; production profiles start enforced.
DEFAULT_ENFORCEMENT_MODE: dict[str, str] = {
    Development: ENFORCEMENT_PERMISSIVE,
    LegacyCompatibility: ENFORCEMENT_PERMISSIVE,
    ProductionSelfHosted: ENFORCEMENT_ENFORCED,
    ProductionDedicated: ENFORCEMENT_ENFORCED,
}


@dataclass(frozen=True)
class DeploymentProfile:
    """A deployment profile with its default enforcement behavior."""

    id: str
    label: str
    default_enforcement_mode: str
    commercial: bool

    def is_enforced_by_default(self) -> bool:
        return self.id in ENFORCED_PROFILES


_PROFILES: dict[str, DeploymentProfile] = {
    Development: DeploymentProfile(
        id=Development,
        label="Development",
        default_enforcement_mode=ENFORCEMENT_PERMISSIVE,
        commercial=False,
    ),
    LegacyCompatibility: DeploymentProfile(
        id=LegacyCompatibility,
        label="Legacy compatibility",
        default_enforcement_mode=ENFORCEMENT_PERMISSIVE,
        commercial=False,
    ),
    ProductionSelfHosted: DeploymentProfile(
        id=ProductionSelfHosted,
        label="Customer self-hosted",
        default_enforcement_mode=ENFORCEMENT_ENFORCED,
        commercial=True,
    ),
    ProductionDedicated: DeploymentProfile(
        id=ProductionDedicated,
        label="Lernfaro-managed dedicated",
        default_enforcement_mode=ENFORCEMENT_ENFORCED,
        commercial=True,
    ),
}


def profile_for(profile_id: str | None) -> DeploymentProfile:
    """Return the profile for *id*, defaulting to legacy compatibility."""
    if profile_id and profile_id in _PROFILES:
        return _PROFILES[profile_id]
    return _PROFILES[LegacyCompatibility]


def all_profiles() -> list[DeploymentProfile]:
    return [_PROFILES[p] for p in DEPLOYMENT_PROFILES]


__all__ = [
    "Development",
    "LegacyCompatibility",
    "ProductionSelfHosted",
    "ProductionDedicated",
    "DEPLOYMENT_PROFILES",
    "ENFORCED_PROFILES",
    "DEFAULT_ENFORCEMENT_MODE",
    "DeploymentProfile",
    "profile_for",
    "all_profiles",
]
