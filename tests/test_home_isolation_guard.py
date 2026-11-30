"""The test-home policy must fail closed (C17-R1)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from tests._home_guard import (
    HOME_ENV,
    PRODUCT_DATA,
    REPO_ROOT,
    HomeIsolationError,
    enforce_test_home,
    validate_test_home,
)


def test_accepts_a_suite_home_inside_the_approved_root(tmp_path: Path) -> None:
    home = tmp_path / "root" / "multi-user"
    home.mkdir(parents=True)
    assert validate_test_home(home, tmp_path / "root") == home.resolve()


def test_refuses_an_empty_home(tmp_path: Path) -> None:
    with pytest.raises(HomeIsolationError, match="is empty"):
        validate_test_home("   ", tmp_path)


def test_refuses_a_relative_home(tmp_path: Path) -> None:
    with pytest.raises(HomeIsolationError, match="is relative"):
        validate_test_home("some/relative/home", tmp_path)


def test_refuses_a_home_outside_the_root(tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    with pytest.raises(HomeIsolationError, match="outside the isolated test root"):
        validate_test_home(outside, tmp_path / "root")


def test_refuses_the_root_itself(tmp_path: Path) -> None:
    with pytest.raises(HomeIsolationError, match="is the test root itself"):
        validate_test_home(tmp_path, tmp_path)


def test_refuses_the_product_data_directory(tmp_path: Path) -> None:
    with pytest.raises(HomeIsolationError, match="Product data directory"):
        validate_test_home(PRODUCT_DATA, REPO_ROOT)
    with pytest.raises(HomeIsolationError, match="Product data directory"):
        validate_test_home(PRODUCT_DATA / "user", REPO_ROOT)


def test_refuses_a_root_that_contains_the_product_checkout(tmp_path: Path) -> None:
    # An over-broad root (e.g. C:\) would accept the checkout as its own home.
    with pytest.raises(HomeIsolationError, match="contains the Product checkout"):
        validate_test_home(REPO_ROOT.parent, REPO_ROOT.parent)


@pytest.mark.skipif(sys.platform != "win32", reason="junction escape is a Windows concern")
def test_refuses_a_junction_that_escapes_the_root(tmp_path: Path) -> None:
    import subprocess

    root = tmp_path / "root"
    root.mkdir()
    target = tmp_path / "outside-home"
    target.mkdir()
    link = root / "escaped"
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:  # pragma: no cover - depends on the runner
        pytest.skip(f"cannot create a junction here: {result.stderr or result.stdout}")
    with pytest.raises(HomeIsolationError, match="outside the isolated test root"):
        validate_test_home(link, root)


def test_enforce_refuses_when_the_home_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(HOME_ENV, raising=False)
    with pytest.raises(HomeIsolationError, match="is not set"):
        enforce_test_home()


def test_enforce_pins_the_canonical_home_for_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    home = root / "suite"
    home.mkdir(parents=True)
    # A path that needs normalising: children must receive the canonical form,
    # because a relative or dotted home would resolve differently in a worker.
    monkeypatch.setenv(HOME_ENV, str(home / ".." / "suite"))
    monkeypatch.setenv("DEEPTUTOR_TEST_ROOT", str(root))
    resolved = enforce_test_home()
    assert resolved == home.resolve()
    assert os.environ[HOME_ENV] == str(home.resolve())
    assert (home / ".deeptutor-test-home").is_file()
