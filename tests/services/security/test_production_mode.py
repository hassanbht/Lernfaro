"""Production mode: the single switch and the fail-closed startup checks."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from deeptutor.services.security import production
from deeptutor.services.security.production import (
    ProductionSecurityError,
    collect_violations,
    enforce_production_security,
    production_mode,
)

SECRET_LIKE = "sk-live-0123456789abcdef"


@pytest.fixture
def secure_settings(monkeypatch: pytest.MonkeyPatch) -> dict:
    """A production configuration that satisfies every check; tests break one."""
    from deeptutor.services import auth as auth_service

    state = {
        "system": {
            "cors_origin": "",
            "cors_origins": ["https://learn.example.org"],
            "disable_ssl_verify": False,
        },
        "auth": {"enabled": True, "cookie_secure": True},
    }
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("BACKEND_HOST", "127.0.0.1")
    monkeypatch.setenv("DEEPTUTOR_PRODUCT_AUDIENCE", "adults_only")
    monkeypatch.delenv("DEEPTUTOR_ALLOW_UPSTREAM_UPDATES", raising=False)
    monkeypatch.delenv("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", raising=False)
    monkeypatch.setattr("deeptutor.services.config.load_system_settings", lambda: state["system"])
    monkeypatch.setattr("deeptutor.services.config.load_auth_settings", lambda: state["auth"])
    monkeypatch.setattr(auth_service, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_service, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(auth_service, "AUTH_SECRET", SECRET_LIKE)
    monkeypatch.setattr(auth_service, "POCKETBASE_BASE_URL", "")
    return state


def _codes() -> list[str]:
    return [violation.code for violation in collect_violations()]


@pytest.mark.parametrize("value", ["production", "prod", " PRODUCTION "])
def test_environment_variable_enables_production_mode(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    assert production_mode() is True


@pytest.mark.parametrize("value", [None, "", "development", "staging", "test"])
def test_anything_else_is_not_production(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("ENVIRONMENT", value)
    assert production_mode() is False


def test_secure_configuration_has_no_violations(secure_settings: dict) -> None:
    assert collect_violations() == []
    enforce_production_security()  # does not raise


def test_production_refuses_disabled_authentication(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services import auth as auth_service

    monkeypatch.setattr(auth_service, "AUTH_ENABLED", False)
    assert "auth_disabled" in _codes()
    with pytest.raises(ProductionSecurityError, match="auth_disabled"):
        enforce_production_security()


def test_production_requires_a_signing_secret(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services import auth as auth_service

    monkeypatch.setattr(auth_service, "AUTH_SECRET", "")
    assert "auth_secret_missing" in _codes()


def test_missing_origin_allowlist_is_refused(secure_settings: dict) -> None:
    secure_settings["system"]["cors_origins"] = []
    assert "cors_origins_missing" in _codes()


@pytest.mark.parametrize(
    "origin", ["*", "https://*.example.org", "http://learn.example.org", "null"]
)
def test_wildcard_or_insecure_origins_are_refused(secure_settings: dict, origin: str) -> None:
    secure_settings["system"]["cors_origins"] = [origin]
    codes = _codes()
    assert "cors_origin_invalid" in codes or "cors_origins_missing" in codes


def test_cookie_must_be_secure(secure_settings: dict) -> None:
    secure_settings["auth"]["cookie_secure"] = False
    assert "cookie_not_secure" in _codes()


def test_bind_address_must_be_explicit(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BACKEND_HOST", raising=False)
    assert "bind_host_implicit" in _codes()
    monkeypatch.setenv("BACKEND_HOST", "0.0.0.0")
    assert "bind_host_implicit" not in _codes()


def test_disabled_tls_verification_and_upstream_updates_are_refused(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    secure_settings["system"]["disable_ssl_verify"] = True
    monkeypatch.setenv("DEEPTUTOR_ALLOW_UPSTREAM_UPDATES", "1")
    codes = _codes()
    assert "ssl_verify_disabled" in codes
    assert "upstream_updates_enabled" in codes


@pytest.mark.parametrize(
    ("engine", "refused"),
    [
        ("typescript-native", True),
        (" TypeScript-Native ", True),
        ("typescript", False),
        ("python", False),
    ],
)
def test_native_typescript_chat_engine_is_refused_in_production(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch, engine: str, refused: bool
) -> None:
    """The native engine calls providers from Node, outside the egress allowlist."""
    monkeypatch.setenv("DEEPTUTOR_CHAT_ENGINE", engine)
    assert ("chat_engine_unreviewed" in _codes()) is refused


@pytest.mark.parametrize(
    ("provider", "refused"),
    [
        ("deterministic-test-fake", True),
        (" Deterministic-Test-Fake ", True),
        ("", False),
        ("configured-llm", False),
    ],
)
def test_test_only_question_drafting_generator_is_refused_in_production(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch, provider: str, refused: bool
) -> None:
    """The deterministic generator the browser E2E suite uses never ships.

    `deeptutor/learning/tests/test_test_only_generators.py` proves the same
    switch at the feature layer; this proves the process refuses to start with
    it configured.
    """

    monkeypatch.setenv("DEEPTUTOR_QUESTION_DRAFTING_PROVIDER", provider)
    assert ("question_drafting_provider_invalid" in _codes()) is refused


def test_malformed_approval_entries_are_refused(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", "llm:openai, everything")
    assert "approved_providers_invalid" in _codes()


def test_remote_pocketbase_needs_approval(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services import auth as auth_service

    monkeypatch.setattr(auth_service, "POCKETBASE_BASE_URL", "https://pb.example.org")
    assert "pocketbase_not_approved" in _codes()
    monkeypatch.setattr(auth_service, "POCKETBASE_BASE_URL", "http://127.0.0.1:8090")
    assert "pocketbase_not_approved" not in _codes()
    monkeypatch.setattr(auth_service, "POCKETBASE_BASE_URL", "https://pb.example.org")
    monkeypatch.setenv("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", "storage:pocketbase")
    assert "pocketbase_not_approved" not in _codes()


def test_errors_are_actionable_and_redacted(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services import auth as auth_service

    monkeypatch.setattr(auth_service, "AUTH_ENABLED", False)
    secure_settings["system"]["cors_origins"] = [f"http://{SECRET_LIKE}.example.org"]
    secure_settings["auth"]["cookie_secure"] = False
    with pytest.raises(ProductionSecurityError) as raised:
        enforce_production_security()
    rendered = str(raised.value) + " ".join(v.message for v in raised.value.violations)
    assert SECRET_LIKE not in rendered
    assert "example.org" not in rendered
    assert "auth_disabled" in str(raised.value)
    assert all(v.message for v in raised.value.violations)


def test_development_mode_keeps_its_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.services import auth as auth_service

    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setattr(auth_service, "AUTH_ENABLED", False)
    enforce_production_security()  # development: never raises
    monkeypatch.delenv("BACKEND_HOST", raising=False)
    assert production.bind_host() == "0.0.0.0"
    monkeypatch.setenv("BACKEND_HOST", "127.0.0.1")
    assert production.bind_host() == "127.0.0.1"


def test_lifespan_refuses_to_start_before_initialising_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import deeptutor.api.main as main

    initialised: list[str] = []

    def _refuse() -> None:
        raise ProductionSecurityError([production.Violation("auth_disabled", "x")])

    monkeypatch.setattr(production, "enforce_production_security", _refuse)
    monkeypatch.setattr(main, "validate_tool_consistency", lambda: initialised.append("tools"))
    app = SimpleNamespace(state=SimpleNamespace())

    async def _enter() -> None:
        async with main.lifespan(app):
            initialised.append("served")

    with pytest.raises(ProductionSecurityError):
        asyncio.run(_enter())
    assert initialised == []
    assert app.state.ready is False


def test_production_cors_uses_only_configured_origins(
    secure_settings: dict,
) -> None:
    import deeptutor.api.main as main

    cors = main._build_cors_settings()
    assert cors["allow_origins"] == ["https://learn.example.org"]
    assert cors["allow_origin_regex"] is None
    assert cors["mode"] == "production"


def test_development_cors_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    import deeptutor.api.main as main

    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setattr(
        main,
        "load_system_settings",
        lambda: {"frontend_port": 3782, "cors_origin": "", "cors_origins": []},
    )
    monkeypatch.setattr(main, "load_auth_settings", lambda: {"enabled": False})
    cors = main._build_cors_settings()
    assert cors["allow_origin_regex"] == r"https?://.*"


@pytest.mark.parametrize(
    ("secure", "production_flag", "expected"),
    [(True, False, "none"), (False, False, "lax"), (True, True, "lax"), (False, True, "lax")],
)
def test_production_never_issues_a_cross_site_cookie(
    secure: bool, production_flag: bool, expected: str
) -> None:
    from deeptutor.api.routers.auth import _cookie_samesite

    assert _cookie_samesite(secure, production=production_flag) == expected


class _FakeSocket:
    def __init__(self, origin: str) -> None:
        self.headers = {"origin": origin} if origin else {}
        self.query_params: dict[str, str] = {}
        self.cookies: dict[str, str] = {}
        self.closed: int | None = None

    async def close(self, code: int) -> None:
        self.closed = code


def test_production_websocket_rejects_foreign_origins(secure_settings: dict) -> None:
    from deeptutor.api.routers import auth as auth_router

    socket = _FakeSocket("https://evil.example.net")
    result = asyncio.run(auth_router.ws_require_auth(socket))
    assert result is auth_router.ws_auth_failed
    assert socket.closed == 4003


def test_production_websocket_allows_the_configured_origin_to_authenticate(
    secure_settings: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.api.routers import auth as auth_router

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    socket = _FakeSocket("https://learn.example.org")
    result = asyncio.run(auth_router.ws_require_auth(socket))
    # Origin accepted; authentication then fails for the missing token (4001).
    assert result is auth_router.ws_auth_failed
    assert socket.closed == 4001
