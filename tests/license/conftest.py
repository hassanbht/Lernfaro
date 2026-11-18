"""Isolated runtime home for Lernfaro license tests.

Redirects ``deeptutor.license`` file state (license artifact, trusted public
keys, installation id, config) into a temporary directory so no test reads or
writes the developer's real ``data/system`` tree.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from deeptutor.license import clock, config, crypto, installation, paths


@pytest.fixture
def license_isolated_root(tmp_path, monkeypatch):
    """An isolated ``data/system`` tree for license state."""
    system_root = tmp_path / "data" / "system"
    system_root.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(paths, "SYSTEM_ROOT", system_root)

    # Reset per-process caches so each test starts clean.
    monkeypatch.setattr(config, "_CONFIG_CACHE", None)
    monkeypatch.setattr(installation, "_INSTALLATION_ID", None)
    crypto._TRUSTED_KEYS.clear()
    monkeypatch.setattr(crypto, "_KEYS_LOADED", False)

    # Remove any leftover license files under the isolated root.
    for name in ("license.json", "public_keys.json", "config.json", "installation.json"):
        (system_root / "license" / name).unlink(missing_ok=True)

    return system_root


@pytest.fixture(autouse=True)
def _isolate_license_files(license_isolated_root):
    """Isolate every test in this package, whether or not it asks for it.

    Several provisioning/security tests call ``reset_installation_id()``
    directly. Without autouse isolation those calls deleted the developer's real
    installation identity while their stored license stayed bound to the old id,
    which then made unrelated suites report ``installation_mismatch``.
    """
    return license_isolated_root


@pytest.fixture
def fixed_clock():
    """A clock pinned to 2026-11-08T12:00:00Z."""
    return clock.FixedClock(datetime(2026, 11, 8, 12, 0, 0, tzinfo=timezone.utc))


@pytest.fixture
def test_keypair():
    """An Ed25519 test key pair (never for production)."""
    return crypto.generate_test_keypair()


@pytest.fixture
def trusted_key(test_keypair, license_isolated_root, monkeypatch):
    """Trust the test key's public half in the isolated store."""
    _, public_key = test_keypair
    crypto.add_trusted_key("test-key", crypto.public_key_to_pem(public_key))
    return "test-key"


@pytest.fixture
def license_service(fixed_clock, license_isolated_root, monkeypatch):
    """A LicenseService using the fixed clock and isolated file state.

    ``count_seats`` reads the multi-user identity store, which is not isolated
    by ``license_isolated_root``. Mock it here so license tests never depend on
    the number of real users in the persistent development store (seat limit
    is 10; a dev store with >= 10 users would otherwise fail every test that
    activates or verifies a license).
    """
    from deeptutor.license.service import LicenseService

    service = LicenseService(clock=fixed_clock)
    monkeypatch.setattr(service, "count_seats", lambda: 0)
    return service


@pytest.fixture
def make_artifact(test_keypair, trusted_key):
    """Build a signed license artifact with the test key."""

    def _build(*, license_id="ST-ORG-0001", organization_id="org-0001",
               organization_name="Example Org", installation_id=None,
               plan="organization", issued_at=None, not_before=None,
               expires_at=None, max_users=10, deployment="self_hosted",
               features=("course_factory", "practice_draft"),
               grace_period_days=14, kid="test-key"):
        from deeptutor.license.clock import utc_now
        from deeptutor.license.models import build_claims

        if installation_id is None:
            installation_id = installation.get_installation_id()
        issued_at = issued_at or utc_now()
        claims = build_claims(
            license_id=license_id,
            organization_id=organization_id,
            organization_name=organization_name,
            installation_id=installation_id,
            plan=plan,
            issued_at=issued_at,
            not_before=not_before,
            expires_at=expires_at,
            max_users=max_users,
            deployment=deployment,
            features=features,
            grace_period_days=grace_period_days,
            kid=kid,
        )
        private_key, _ = test_keypair
        return crypto.sign_claims(claims, private_key, kid)

    return _build
