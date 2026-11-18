"""Stable installation identifier.

Generated once, persisted safely, never derived from hostname/IP/MAC, and never
regenerated on restart. Bound (optionally) to a license so a license issued for
one installation cannot be copied to another.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from uuid import uuid4

from deeptutor.license.paths import installation_path, ensure_dirs

_INSTALLATION_ID: str | None = None
_LOCK = threading.Lock()


def _read_stored() -> str | None:
    path = installation_path()
    if not path.exists():
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeError):
        return None
    installation_id = str(document.get("installation_id") or "").strip()
    return installation_id or None


def _write_installation_id(installation_id: str) -> None:
    ensure_dirs()
    path = installation_path()
    document = {"installation_id": installation_id}
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def generate_installation_id() -> str:
    """Create a fresh random installation id (not derived from hardware)."""
    return f"inst_{uuid4().hex}"


def get_installation_id() -> str:
    """Return the stable installation id, generating and persisting it once.

    Safe to call repeatedly; the persisted value wins across restarts.
    """
    global _INSTALLATION_ID
    with _LOCK:
        if _INSTALLATION_ID is not None:
            return _INSTALLATION_ID
        stored = _read_stored()
        if stored:
            _INSTALLATION_ID = stored
            return stored
        fresh = generate_installation_id()
        _write_installation_id(fresh)
        _INSTALLATION_ID = fresh
        return fresh


def reset_installation_id() -> None:
    """Test-only: clear the cached and persisted installation id."""
    global _INSTALLATION_ID
    with _LOCK:
        _INSTALLATION_ID = None
        path = installation_path()
        if path.exists():
            path.unlink(missing_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.unlink(missing_ok=True)


__all__ = [
    "generate_installation_id",
    "get_installation_id",
    "reset_installation_id",
]
