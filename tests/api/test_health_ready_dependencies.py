"""/health/ready dependency semantics for the configured PostgreSQL service.

Readiness must reflect a required database failure (503), must not mark the
application unhealthy merely because an optional database is degraded, and must
keep responses free of connection URLs or credentials.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.api.main import health_ready
from deeptutor.services.persistence import postgres as postgres_module


class _Coordinator:
    def __init__(self, healthy: bool = True) -> None:
        self.healthy = healthy

    async def health(self) -> bool:
        return self.healthy


def _request(postgres_state: dict) -> SimpleNamespace:
    state = SimpleNamespace(ready=True)
    state.application_container = SimpleNamespace(coordinator=_Coordinator())
    return SimpleNamespace(app=SimpleNamespace(state=state))


def _configure(monkeypatch: pytest.MonkeyPatch, settings: dict, probe: dict | None) -> None:
    monkeypatch.setattr(
        postgres_module, "postgres_enabled", lambda settings_arg=None: bool(settings.get("url"))
    )
    if probe is not None:
        monkeypatch.setattr(postgres_module, "probe_readiness", lambda settings_arg=None: probe)


@pytest.mark.asyncio
async def test_unconfigured_postgres_keeps_plain_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(monkeypatch, {"url": "", "required": False}, None)
    response = await health_ready(_request({}))
    assert response == {"status": "ready"}


@pytest.mark.asyncio
async def test_required_postgres_unavailable_is_not_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(
        monkeypatch,
        {"url": "postgresql://postgres:secret@127.0.0.1:5432/app", "required": True},
        {
            "configured": True,
            "required": True,
            "available": False,
            "schema_ready": False,
            "error": "unavailable",
        },
    )
    response = await health_ready(_request({}))
    assert response.status_code == 503
    assert response.body and b"database_unavailable" in response.body
    # Never leak the connection URL or credentials in readiness output.
    assert b"secret" not in response.body
    assert b"127.0.0.1" not in response.body


@pytest.mark.asyncio
async def test_required_postgres_with_missing_schema_is_not_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(
        monkeypatch,
        {"url": "postgresql://postgres@127.0.0.1:5432/app", "required": True},
        {
            "configured": True,
            "required": True,
            "available": True,
            "schema_ready": False,
            "error": "schema_missing",
        },
    )
    response = await health_ready(_request({}))
    assert response.status_code == 503
    assert b"database_schema_missing" in response.body


@pytest.mark.asyncio
async def test_optional_postgres_degradation_is_reported_but_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(
        monkeypatch,
        {"url": "postgresql://postgres@127.0.0.1:5432/app", "required": False},
        {
            "configured": True,
            "required": False,
            "available": False,
            "schema_ready": False,
            "error": "unavailable",
        },
    )
    response = await health_ready(_request({}))
    assert response == {"status": "ready", "dependencies": {"database": "unavailable"}}


@pytest.mark.asyncio
async def test_required_postgres_healthy_is_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(
        monkeypatch,
        {"url": "postgresql://postgres@127.0.0.1:5432/app", "required": True},
        {
            "configured": True,
            "required": True,
            "available": True,
            "schema_ready": True,
            "error": None,
        },
    )
    response = await health_ready(_request({}))
    assert response == {"status": "ready"}
