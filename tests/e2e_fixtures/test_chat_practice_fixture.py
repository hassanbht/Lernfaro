"""Safety tests for the Chat Practice fixture's test-only capability grant.

The browser suite unlocks Chat by giving the test learner an inert catalog
profile and grant. That is only acceptable because it cannot reach a real
installation: the fixture fails closed unless ``DEEPTUTOR_HOME`` is set and sits
inside the isolated E2E test root. These tests pin that boundary, and the double
key spelling the attach resolver depends on.
"""

from __future__ import annotations

import pytest

from tests.e2e_fixtures import chat_practice_fixture


def test_refuses_to_seed_without_a_home(monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_HOME", raising=False)
    with pytest.raises(SystemExit, match="DEEPTUTOR_HOME is required"):
        chat_practice_fixture._require_isolated_home()


def test_refuses_a_home_outside_the_test_root(tmp_path, monkeypatch):
    monkeypatch.setenv("E2E_TEST_ROOT", str(tmp_path / "root"))
    monkeypatch.delenv("E2E_ALLOW_EXTERNAL_HOME", raising=False)
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path / "outside"))
    with pytest.raises(ValueError, match="outside the isolated test root"):
        chat_practice_fixture._require_isolated_home()


def test_accepts_a_home_inside_the_test_root(tmp_path, monkeypatch):
    root = tmp_path / "root"
    home = root / "chat-practice"
    home.mkdir(parents=True)
    monkeypatch.setenv("E2E_TEST_ROOT", str(root))
    monkeypatch.setenv("DEEPTUTOR_HOME", str(home))
    chat_practice_fixture._require_isolated_home()  # must not raise


def test_course_context_carries_both_key_spellings():
    """Attach reads the short keys; Course Factory provenance the long ones."""

    context = chat_practice_fixture._course_context("course-x", "Title", "path-x", "kp-x")
    assert context["module_id"] == context["course_module_id"] == chat_practice_fixture.MODULE_ID
    assert context["concept_id"] == context["course_concept_id"] == chat_practice_fixture.CONCEPT
    assert context["path_id"] == "path-x"
    assert context["knowledge_point_id"] == "kp-x"
