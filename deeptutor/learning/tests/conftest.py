"""Shared fixtures for ``deeptutor/learning/tests/``.

Re-exports the isolated multi-user root and user-scoping fixtures from
``tests/multi_user/conftest.py`` so learning-layer tests can bind an
authenticated identity where production code requires one (without weakening
that requirement).
"""

from __future__ import annotations

import pytest

from tests.multi_user.conftest import (  # noqa: F401
    as_user,
    auth_world,
    make_user,
    mu_isolated_root,
    seed_user,
)


def pytest_configure(config: pytest.Config) -> None:
    """Refuse to run without an isolated runtime home.

    This suite is collected on its own by CI and by developers, so it needs the
    same policy as ``tests/``: no home means the checkout's real ``data/`` tree.
    """

    from tests._home_guard import EXIT_REFUSED, HomeIsolationError, enforce_test_home

    try:
        enforce_test_home()
    except HomeIsolationError as exc:
        pytest.exit(f"Refusing to run tests: {exc}", returncode=EXIT_REFUSED)

@pytest.fixture(autouse=True)
def isolated_license_state(tmp_path, monkeypatch):
    """Keep every learning test independent of the developer's license state.

    The license store is a real directory under ``data/system/license``. A
    development checkout that once provisioned an installation and activated a
    license therefore made course/practice drafting tests fail with
    ``installation_mismatch`` (or enforce entitlements) depending on whose
    machine they ran on, even though those tests are not about licensing.

    Pointing the store at an empty temporary tree means: no license installed,
    no trusted keys, permissive default enforcement — the pre-licensing behavior
    these tests assume. A test that exercises licensing installs its own
    artifact and config.
    """
    from deeptutor.license import config as license_config
    from deeptutor.license import crypto, installation
    from deeptutor.license import paths as license_paths

    system_root = tmp_path / "license-state" / "data" / "system"
    system_root.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(license_paths, "SYSTEM_ROOT", system_root)
    monkeypatch.setattr(license_config, "_CONFIG_CACHE", None)
    monkeypatch.setattr(installation, "_INSTALLATION_ID", None)
    crypto._TRUSTED_KEYS.clear()
    monkeypatch.setattr(crypto, "_KEYS_LOADED", False)
    yield


__all__ = ["as_user", "auth_world", "make_user", "mu_isolated_root", "seed_user"]
