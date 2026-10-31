"""Production refuses to start without the adult-only audience declaration.

The runtime gate asks each account for the age declaration only when the
deployment declares ``adults_only``. These tests pin the deployment side: a
production process that forgot or misspelled the declaration does not start,
while development keeps its undeclared (ungated) default.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from deeptutor.multi_user import audience
from deeptutor.services.security.production import (
    ProductionSecurityError,
    collect_violations,
    enforce_production_security,
)
from tests.services.security.test_production_mode import secure_settings  # noqa: F401

REPO = Path(__file__).resolve().parents[3]
AUDIENCE_CODES = {"audience_undeclared", "audience_invalid"}


def _audience_codes() -> set[str]:
    return {v.code for v in collect_violations()} & AUDIENCE_CODES


@pytest.mark.parametrize("value", ["adults_only", "Adults-Only", " adults only ", "adults", "18+"])
def test_declared_adult_audience_is_accepted(
    secure_settings: dict,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv(audience.AUDIENCE_ENV, value)
    assert _audience_codes() == set()
    enforce_production_security()  # does not raise


@pytest.mark.parametrize("value", [None, "", "   "])
def test_unset_audience_refuses_production_start(
    secure_settings: dict,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
) -> None:
    if value is None:
        monkeypatch.delenv(audience.AUDIENCE_ENV, raising=False)
    else:
        monkeypatch.setenv(audience.AUDIENCE_ENV, value)
    assert _audience_codes() == {"audience_undeclared"}
    with pytest.raises(ProductionSecurityError, match="audience_undeclared"):
        enforce_production_security()


@pytest.mark.parametrize(
    "value", ["adult", "true", "1", "yes", "minor_supervision", "general", "sk-live-audience-0123"]
)
def test_unrecognised_audience_refuses_production_start(
    secure_settings: dict,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv(audience.AUDIENCE_ENV, value)
    assert _audience_codes() == {"audience_invalid"}
    with pytest.raises(ProductionSecurityError) as raised:
        enforce_production_security()
    rendered = str(raised.value) + " ".join(v.message for v in raised.value.violations)
    assert "audience_invalid" in rendered
    # Messages name the setting, never the value an operator typed.
    if value.startswith("sk-"):
        assert value not in rendered


def test_development_keeps_an_undeclared_audience(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv(audience.AUDIENCE_ENV, raising=False)
    enforce_production_security()  # development: never raises
    policy = audience.resolve()
    assert policy.mode == audience.MODE_UNRESOLVED
    assert policy.adults_only is False
    # Unresolved still grants nothing to providers restricted for minors.
    assert policy.minors_are_in_audience is True


def _service_environment(compose_file: str) -> dict[str, str]:
    data = yaml.safe_load((REPO / compose_file).read_text(encoding="utf-8"))
    entries = data["services"]["deeptutor"]["environment"]
    if isinstance(entries, dict):
        return {str(k): str(v) for k, v in entries.items()}
    return dict(str(item).split("=", 1) for item in entries)


@pytest.mark.parametrize(
    "compose_file", ["docker-compose.yml", "docker-compose.ghcr.yml", "compose.yaml"]
)
def test_production_compose_templates_declare_the_adult_audience(compose_file: str) -> None:
    text = (REPO / compose_file).read_text(encoding="utf-8")
    assert "target: production" in text
    env = _service_environment(compose_file)
    assert audience.AUDIENCE_ENV in env, compose_file
    assert audience.resolve(env).adults_only, compose_file


def test_development_overlay_states_the_adult_audience_itself() -> None:
    """The dev overlay runs ENVIRONMENT=development, so the preflight never checks it.

    It mirrors the adult-only product on purpose, and says so in its own file
    rather than relying on what it happens to inherit from docker-compose.yml.
    The merged result (Compose merges ``environment`` by variable name) must still
    be the development target with the declaration.
    """

    overlay = yaml.safe_load((REPO / "docker-compose.dev.yml").read_text(encoding="utf-8"))
    service = overlay["services"]["deeptutor"]
    assert service["build"]["target"] == "development"
    own = _service_environment("docker-compose.dev.yml")
    assert audience.resolve(own).adults_only

    merged = {**_service_environment("docker-compose.yml"), **own}
    assert audience.resolve(merged).adults_only


def test_image_does_not_bake_in_the_audience_or_strip_it() -> None:
    """The declaration belongs to the deployment, and the entrypoint must pass it through."""
    dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
    assert audience.AUDIENCE_ENV not in dockerfile
