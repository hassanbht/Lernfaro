"""Deterministic, absolute, isolated homes for the live E2E fixtures.

Every live suite runs against a real backend whose data lives under one
``DEEPTUTOR_HOME``. A relative value used to resolve against whatever working
directory the caller happened to have — the fixture's own ``cwd`` for a
subprocess — which silently created a second home and made a suite fail with
data it had never seeded.

This module is the single place that decides where a test home lives:

* the repository and test roots come from this file's location, never from
  ``cwd``;
* a relative value is interpreted inside the test root;
* every resolved home must sit inside the test root, so a suite cannot wander
  into the developer's real application home by accident.

The escape hatch (``E2E_ALLOW_EXTERNAL_HOME=1``) exists for a developer pointing
a suite at an already-prepared home on purpose. It is never used by CI.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Mapping

#: All live-suite homes live under this directory at the repository root.
TEST_HOME_ROOT_NAME = ".tmp-e2e-homes"

#: Opt-out for a deliberate external home (developer investigation only).
ALLOW_EXTERNAL_ENV = "E2E_ALLOW_EXTERNAL_HOME"

#: Optional override for the test root; must itself be absolute.
TEST_ROOT_ENV = "E2E_TEST_ROOT"

_SAFE_SUITE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def repo_root() -> Path:
    """The checkout this fixture belongs to, derived from the module path."""

    return Path(__file__).resolve().parents[2]


def _environ(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


def test_root(environ: Mapping[str, str] | None = None) -> Path:
    """The directory every isolated test home must live under."""

    source = _environ(environ)
    override = str(source.get(TEST_ROOT_ENV, "") or "").strip()
    if override:
        candidate = Path(override).expanduser()
        if not candidate.is_absolute():
            raise ValueError(
                f"{TEST_ROOT_ENV} must be an absolute path; got {override!r}. "
                "Relative test roots are not accepted because they resolve "
                "against an unpredictable working directory."
            )
        return candidate.resolve()
    return (repo_root() / TEST_HOME_ROOT_NAME).resolve()


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _require_isolated(path: Path, root: Path, environ: Mapping[str, str] | None) -> Path:
    if _inside(path, root):
        return path
    source = _environ(environ)
    if str(source.get(ALLOW_EXTERNAL_ENV, "") or "").strip() in {"1", "true", "True"}:
        return path
    raise ValueError(
        f"test home {str(path)!r} is outside the isolated test root {str(root)!r}. "
        f"Unset DEEPTUTOR_HOME to get a per-suite home, or set {ALLOW_EXTERNAL_ENV}=1 "
        "if you really mean to reuse an external home."
    )


def home_for(suite: str, environ: Mapping[str, str] | None = None) -> Path:
    """The isolated home for ``suite``, created under the test root."""

    name = str(suite or "").strip()
    if not _SAFE_SUITE.match(name):
        raise ValueError(f"unsafe suite name for a test home: {suite!r}")
    root = test_root(environ)
    home = (root / name).resolve()
    _require_isolated(home, root, environ)
    home.mkdir(parents=True, exist_ok=True)
    return home


def resolve_home(
    value: str | None = None,
    *,
    suite: str = "default",
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Resolve the home for a suite from an explicit value or ``DEEPTUTOR_HOME``.

    An empty value yields the per-suite home. A relative value is interpreted
    inside the test root (never against ``cwd``) so the same invocation behaves
    identically from any working directory. The result is always absolute and
    always inside the test root unless the external-home escape hatch is set.
    """

    source = _environ(environ)
    raw = str(
        value if value is not None else source.get("DEEPTUTOR_HOME", "") or ""
    ).strip()
    if not raw:
        return home_for(suite, environ)
    path = Path(raw).expanduser()
    root = test_root(environ)
    if not path.is_absolute():
        # Relative means "inside this run's isolated root". Resolving it against
        # the working directory is exactly the defect this module removes.
        path = root / path
    path = path.resolve()
    _require_isolated(path, root, environ)
    path.mkdir(parents=True, exist_ok=True)
    return path


__all__ = [
    "ALLOW_EXTERNAL_ENV",
    "TEST_HOME_ROOT_NAME",
    "TEST_ROOT_ENV",
    "home_for",
    "repo_root",
    "resolve_home",
    "test_root",
]
