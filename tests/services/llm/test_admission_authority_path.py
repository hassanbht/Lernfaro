"""The admission authority's path guard, on both platforms.

The guard exists so a test-only authority database can never be written inside
``data/users/<owner>/user`` — the per-owner consumption ledger. It used to reject
any path containing a ``users`` component, which on Windows is every path under
``C:\\Users\\<name>``: the guard fired on the profile directory, not on a ledger.
These tests pin the security invariant (ledger trees are refused, including
through a symlink or a ``..`` hop) and the ordinary case it must allow.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from deeptutor.services.llm import admission_authority


def test_a_windows_profile_temporary_directory_is_allowed(tmp_path: Path) -> None:
    """``C:\\Users\\<name>\\AppData\\Local\\Temp\\…`` is a temp dir, not a ledger."""

    candidate = Path("C:/Users/analyst/AppData/Local/Temp/pytest-of-analyst/pytest-1/admission.sqlite3")
    assert admission_authority._validated_path(candidate) == candidate


def test_an_ordinary_posix_temporary_directory_is_allowed(tmp_path: Path) -> None:
    candidate = tmp_path / "admission.sqlite3"
    assert admission_authority._validated_path(candidate) == candidate


@pytest.mark.parametrize(
    "path",
    [
        "D:/home/data/users/u_abc123/user/admission.sqlite3",
        "D:/home/data/USERS/u_abc123/USER/admission.sqlite3",
        "data/users/u_abc123/user/.runtime/admission.sqlite3",
        "data/users/u_abc123/user/../../u_abc123/user/admission.sqlite3",
    ],
)
def test_an_owner_ledger_tree_is_refused(path: str) -> None:
    with pytest.raises(ValueError, match="owner ledger tree"):
        admission_authority._validated_path(path)


def test_the_product_owner_tree_is_refused() -> None:
    repo = Path(__file__).resolve().parents[3]
    candidate = repo / "data" / "users" / "u_example" / "user" / "admission.sqlite3"
    with pytest.raises(ValueError, match="owner ledger tree"):
        admission_authority._validated_path(candidate)
    assert not candidate.exists(), "a refused path must not be created"


def test_a_symlink_into_a_ledger_tree_is_refused(tmp_path: Path) -> None:
    ledger = tmp_path / "data" / "users" / "u_abc" / "user"
    ledger.mkdir(parents=True)
    link = tmp_path / "link"
    try:
        link.symlink_to(ledger, target_is_directory=True)
    except (OSError, NotImplementedError):  # pragma: no cover - Windows without privilege
        if sys.platform == "win32":
            pytest.skip("creating a directory symlink needs Developer Mode on this machine")
        raise
    with pytest.raises(ValueError, match="owner ledger tree"):
        admission_authority._validated_path(link / "admission.sqlite3")


def test_a_word_that_only_resembles_a_ledger_is_allowed(tmp_path: Path) -> None:
    """``users`` and ``user`` on their own are ordinary names, not the tree."""

    for name in ("users", "user", "users-cache", "user-data"):
        candidate = tmp_path / name / "admission.sqlite3"
        assert admission_authority._validated_path(candidate) == candidate


def test_the_suffix_is_still_enforced(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="\\.sqlite3"):
        admission_authority._validated_path(tmp_path / "admission.db")
