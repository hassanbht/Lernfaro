"""The deterministic test generator is test data, never a provider.

These tests pin the contract that lets the live browser suite
(``web/tests/e2e-live``) generate question drafts without a model: the
generator exists, it is reachable only by its explicit environment switch, it
is marked ``test_only`` (so every response can be labelled as test output) and
production refuses to boot with it configured.
"""

from __future__ import annotations

import pytest

from deeptutor.learning import question_drafting


def _resolve(monkeypatch: pytest.MonkeyPatch, **env: str):
    for key in (
        question_drafting.PROVIDER_ENV,
        question_drafting.APPROVED_MODEL_ENV,
        question_drafting.APPROVED_LANGUAGES_ENV,
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return question_drafting.resolve_generator()


def test_generation_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    generator, reason = _resolve(monkeypatch)
    assert generator is None
    assert reason


def test_the_test_generator_requires_its_explicit_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A configured chat model is not an approved drafting generator."""

    generator, _reason = _resolve(monkeypatch, DEEPTUTOR_QUESTION_DRAFTING_PROVIDER="")
    assert generator is None


def test_the_test_generator_is_marked_test_only(monkeypatch: pytest.MonkeyPatch) -> None:
    generator, _reason = _resolve(
        monkeypatch, DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=question_drafting.TEST_PROVIDER_ID
    )
    assert generator is not None
    assert generator.info.test_only is True
    assert generator.info.provider_id == question_drafting.TEST_PROVIDER_ID


def test_an_unknown_generator_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    generator, reason = _resolve(
        monkeypatch, DEEPTUTOR_QUESTION_DRAFTING_PROVIDER="some-other-fake"
    )
    assert generator is None
    assert reason


def test_status_reports_the_test_provider_truthfully(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The UI must be able to say "test generator" rather than implying a model."""

    _resolve(monkeypatch, DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=question_drafting.TEST_PROVIDER_ID)
    status = question_drafting.drafting_status()
    assert status["enabled"] is True
    assert status["test_provider"] is True
    assert status["provider"] == question_drafting.TEST_PROVIDER_ID


def test_the_test_generator_makes_no_network_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Constructing and describing the generator must not reach any provider."""

    import socket

    def _forbidden(*_args, **_kwargs):  # pragma: no cover - only on regression
        raise AssertionError("the test generator attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", _forbidden, raising=False)
    monkeypatch.setattr(socket, "create_connection", _forbidden, raising=False)
    generator, _reason = _resolve(
        monkeypatch, DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=question_drafting.TEST_PROVIDER_ID
    )
    assert generator is not None
    assert generator.info.model_id
