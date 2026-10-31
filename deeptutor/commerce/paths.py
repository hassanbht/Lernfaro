"""Filesystem layout for commercial state.

Entitlement records live beside the account records they belong to: both are
deployment state under ``<runtime-home>/data/system`` (see
``deeptutor.multi_user.paths``). Keeping them there means an entitlement is
only ever addressed by the stable account id from the same store, never by a
mutable username or e-mail address, and a deployment backs up one tree.

``SYSTEM_ROOT`` is read at call time so tests can redirect the tree by
monkeypatching :data:`deeptutor.commerce.paths.SYSTEM_ROOT`.
"""

from __future__ import annotations

from pathlib import Path
import re

from deeptutor.multi_user.paths import SYSTEM_ROOT

COMMERCE_DIRNAME = "commerce"
USER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def commerce_root() -> Path:
    return SYSTEM_ROOT / COMMERCE_DIRNAME


def catalog_path() -> Path:
    """Operator-supplied plan catalog. Absent means "not configured"."""
    return commerce_root() / "plans.json"


def entitlements_dir() -> Path:
    return commerce_root() / "entitlements"


def entitlement_path(user_id: str) -> Path:
    if not USER_ID_RE.match(str(user_id or "")):
        raise ValueError(f"Unsafe account id for an entitlement path: {user_id!r}")
    return entitlements_dir() / f"{user_id}.json"


def ensure_dirs() -> None:
    entitlements_dir().mkdir(parents=True, exist_ok=True)
