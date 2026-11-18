"""Regression tests for the isolated test-home resolver.

The defect this protects against: a relative ``DEEPTUTOR_HOME`` resolved against
the caller's working directory, so running the same fixture from another
directory created a second, unseeded home.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e_fixtures import paths


def test_relative_home_resolves_inside_the_test_root_not_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(paths.TEST_ROOT_ENV, str(tmp_path / "root"))
    resolved = paths.resolve_home("relative-home", suite="demo")
    assert resolved.is_absolute()
    assert resolved == (tmp_path / "root" / "relative-home").resolve()
    assert resolved.is_dir()


def test_relative_home_is_identical_from_any_working_directory(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.TEST_ROOT_ENV, str(tmp_path / "root"))
    monkeypatch.chdir(tmp_path)
    first = paths.resolve_home("same", suite="demo")
    monkeypatch.chdir(paths.repo_root())
    second = paths.resolve_home("same", suite="demo")
    assert first == second


def test_home_for_creates_under_the_test_root(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.TEST_ROOT_ENV, str(tmp_path / "root"))
    home = paths.home_for("practice")
    assert home == (tmp_path / "root" / "practice").resolve()
    assert home.is_dir()


def test_empty_home_value_yields_a_per_suite_home(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.TEST_ROOT_ENV, str(tmp_path / "root"))
    monkeypatch.setenv("DEEPTUTOR_HOME", "")
    assert paths.resolve_home(suite="journey") == (tmp_path / "root" / "journey").resolve()


def test_home_outside_the_test_root_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.TEST_ROOT_ENV, str(tmp_path / "root"))
    monkeypatch.delenv(paths.ALLOW_EXTERNAL_ENV, raising=False)
    with pytest.raises(ValueError, match="outside the isolated test root"):
        paths.resolve_home(str(tmp_path / "elsewhere" / "home"), suite="demo")


def test_external_home_needs_the_explicit_escape_hatch(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.TEST_ROOT_ENV, str(tmp_path / "root"))
    monkeypatch.setenv(paths.ALLOW_EXTERNAL_ENV, "1")
    external = (tmp_path / "elsewhere" / "home").resolve()
    assert paths.resolve_home(str(external), suite="demo") == external


def test_relative_test_root_is_refused(monkeypatch):
    monkeypatch.setenv(paths.TEST_ROOT_ENV, "relative/root")
    with pytest.raises(ValueError, match="must be an absolute path"):
        paths.test_root()


def test_unsafe_suite_name_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.TEST_ROOT_ENV, str(tmp_path / "root"))
    with pytest.raises(ValueError, match="unsafe suite name"):
        paths.home_for("../escape")


def test_repo_root_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert paths.repo_root() == Path(__file__).resolve().parents[2]
