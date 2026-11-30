"""Fail-closed test-home isolation.

The C17 incident had a simple cause: ``DEEPTUTOR_HOME`` was unset, so
``deeptutor.runtime.home.get_runtime_home`` fell back to ``Path.cwd()`` — the
repository root — and the test run used the developer's real ``data/`` tree.
That fallback is correct for an end user launching from their install; under a
test runner it is a data-loss hazard.

This module is the test-side policy. It is fail-closed on purpose:

* an unset, empty, relative or inherited home is **refused**, not defaulted;
* a home outside the approved test root is refused;
* the Product's own data directory is refused from either side (inside it, or
  containing it), which is what a junction or an over-broad root would do.

The supported way to run the suite is ``scripts/run_isolated_tests.py``, which
creates an isolated home under the approved root and then invokes pytest. A
plain ``pytest`` invocation is refused with a message pointing at it, so
forgetting the variable cannot write into the Product's data home.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Final

HOME_ENV: Final = "DEEPTUTOR_HOME"
ROOT_ENV: Final = "DEEPTUTOR_TEST_ROOT"
REPO_ROOT: Final = Path(__file__).resolve().parents[1]
PRODUCT_DATA: Final = (REPO_ROOT / "data").resolve()
DEFAULT_TEST_ROOT: Final = REPO_ROOT / ".pytest-homes"
EXIT_REFUSED: Final = 4


class HomeIsolationError(RuntimeError):
    """An unsafe or missing test home. Raised before any fixture can write."""


def _canonical(path: str | Path) -> Path:
    """Resolve symlinks and junctions, then normalise, without requiring existence."""

    try:
        return Path(path).expanduser().resolve()
    except OSError:  # unreadable component: keep an absolute form for the checks
        return Path(os.path.abspath(os.path.expanduser(str(path))))


def _within(child: Path, parent: Path) -> bool:
    if child == parent:
        return False
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def test_root() -> Path:
    """The approved root every test home must live inside."""

    raw = (os.getenv(ROOT_ENV) or "").strip()
    return _canonical(raw) if raw else DEFAULT_TEST_ROOT


def validate_test_home(home: str | Path, root: str | Path) -> Path:
    """Return the canonical *home*, or raise if it is not a safe test home."""

    raw = str(home).strip()
    if not raw:
        raise HomeIsolationError(
            f"{HOME_ENV} is empty. A test run must declare an isolated home inside "
            f"{_canonical(root)}; use scripts/run_isolated_tests.py."
        )
    given = Path(raw)
    if not given.is_absolute():
        raise HomeIsolationError(
            f"{HOME_ENV}={raw!r} is relative. A relative home resolves against the "
            "process working directory, which is how a test run silently lands in the "
            "Product checkout. Pass an absolute path under "
            f"{_canonical(root)}."
        )
    canonical = _canonical(given)
    approved = _canonical(root)

    # The Product's own store, from either direction, and before the root checks:
    # these are the failures that destroy data, so they must be named as such
    # even when the root happens to be broad enough to look acceptable.
    if canonical == PRODUCT_DATA or _within(canonical, PRODUCT_DATA):
        raise HomeIsolationError(
            f"{HOME_ENV}={canonical} is inside the Product data directory "
            f"{PRODUCT_DATA}. Tests must never read or write it."
        )
    if _within(PRODUCT_DATA, canonical) or canonical == REPO_ROOT:
        raise HomeIsolationError(
            f"{HOME_ENV}={canonical} contains the Product checkout "
            f"({REPO_ROOT}) and would therefore write into {PRODUCT_DATA}."
        )

    # A junction inside the root that points out of it resolves outside, so the
    # canonical containment check below is what rejects it.
    if canonical != approved and not _within(canonical, approved):
        raise HomeIsolationError(
            f"{HOME_ENV}={canonical} is outside the isolated test root {approved}."
        )
    if not _within(canonical, approved):
        # canonical == approved: the root itself is a container, not a home.
        raise HomeIsolationError(
            f"{HOME_ENV}={canonical} is the test root itself. Point {HOME_ENV} at a "
            "suite directory inside it."
        )
    return canonical


def enforce_test_home(*, create: bool = True) -> Path:
    """Validate (and pin) the effective home for this process and its children.

    Called from ``pytest_configure`` before collection, so a refusal happens
    before any test or fixture can touch a database.
    """

    raw = os.getenv(HOME_ENV)
    if raw is None:
        raise HomeIsolationError(
            f"{HOME_ENV} is not set, so DeepTutor would fall back to the current "
            f"working directory ({Path.cwd()}) and use its data/ tree. Pass an "
            f"isolated home inside {test_root()}, or run "
            "scripts/run_isolated_tests.py."
        )
    home = validate_test_home(raw, test_root())
    if create:
        home.mkdir(parents=True, exist_ok=True)
        marker = home / ".deeptutor-test-home"
        if not marker.exists():
            marker.write_text(
                "Isolated DeepTutor test home. Safe to delete; never the Product store.\n",
                encoding="utf-8",
            )
    # Absolute, canonical, inherited by every subprocess a test spawns.
    os.environ[HOME_ENV] = str(home)
    os.environ[ROOT_ENV] = str(test_root())
    return home


def new_session_home(root: str | Path | None = None, suite: str = "session") -> Path:
    """Create a fresh home under the approved root (used by the runner)."""

    approved = _canonical(root) if root is not None else test_root()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    home = approved / f"{suite}-{stamp}-{os.getpid()}"
    home.mkdir(parents=True, exist_ok=True)
    return home


def main(argv: list[str]) -> int:
    """``python -m tests._home_guard --check`` for child-process verification."""

    try:
        home = enforce_test_home(create=False)
    except HomeIsolationError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    print(home)
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main(sys.argv[1:]))
