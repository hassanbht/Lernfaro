"""Lernfaro software license paths.

License state is deployment state, kept beside the account and entitlement
records under ``<runtime-home>/data/system`` so one deployment backs up one tree:

* ``data/system/license/license.json``   — the active signed license artifact
* ``data/system/license/public_keys.json`` — trusted verification keys (kid → PEM)
* ``data/system/license/installation.json`` — stable installation identifier
"""

from __future__ import annotations

from pathlib import Path

from deeptutor.multi_user.paths import SYSTEM_ROOT

LICENSE_DIRNAME = "license"
LICENSE_FILENAME = "license.json"
PUBLIC_KEYS_FILENAME = "public_keys.json"
INSTALLATION_FILENAME = "installation.json"

#: Maximum size we will ever accept for a signed license artifact (defensive).
MAX_LICENSE_BYTES = 1_048_576  # 1 MiB


def license_dir() -> Path:
    return SYSTEM_ROOT / LICENSE_DIRNAME


def license_path() -> Path:
    return license_dir() / LICENSE_FILENAME


def public_keys_path() -> Path:
    return license_dir() / PUBLIC_KEYS_FILENAME


def installation_path() -> Path:
    return license_dir() / INSTALLATION_FILENAME


def ensure_dirs() -> None:
    license_dir().mkdir(parents=True, exist_ok=True)
