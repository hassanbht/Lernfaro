"""Production security mode: one switch and the checks it enforces.

The single authoritative switch is the process environment variable
``ENVIRONMENT`` (``production`` or ``prod``), the convention the LLM HTTP
client already used for ``DISABLE_SSL_VERIFY``. It is deliberately not a
persisted runtime setting, so nothing an administrator saves through the API
can turn production mode off.

In production mode the application refuses to start while a security
requirement is unmet (:func:`enforce_production_security`, called first in the
FastAPI lifespan), host command execution is unavailable without an isolated
runner (``services.sandbox``), local subagent CLIs are disabled
(``services.subagent``) and every external provider is denied unless the
deployment approves it (:mod:`deeptutor.services.security.egress`). A production
process must also declare the adult-only audience
(:mod:`deeptutor.multi_user.audience`); development keeps an undeclared audience.

Messages name settings, never their values: they are logged and may reach an
operator console.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

PRODUCTION_ENV = "ENVIRONMENT"
_PRODUCTION_VALUES = frozenset({"prod", "production"})

#: Explicit server bind address. Production requires it to be set; the Docker
#: start script and ``run_server``/``deeptutor start`` honour it.
BIND_HOST_ENV = "BACKEND_HOST"
DEFAULT_DEVELOPMENT_BIND_HOST = "0.0.0.0"


def production_mode() -> bool:
    """Whether the process runs under the production security policy."""
    return os.getenv(PRODUCTION_ENV, "").strip().lower() in _PRODUCTION_VALUES


def bind_host() -> str:
    """Address the backend binds to: ``BACKEND_HOST`` or the development default."""
    return os.getenv(BIND_HOST_ENV, "").strip() or DEFAULT_DEVELOPMENT_BIND_HOST


@dataclass(frozen=True)
class Violation:
    """One unmet production requirement; ``message`` never contains a value."""

    code: str
    message: str


class ProductionSecurityError(RuntimeError):
    """Raised at startup when production requirements are not met."""

    def __init__(self, violations: list[Violation]) -> None:
        self.violations = list(violations)
        codes = ", ".join(violation.code for violation in self.violations)
        super().__init__(
            "Production security requirements are not met; refusing to start "
            f"({codes}). See docs-for-user/PRODUCTION_SECURITY_AND_EGRESS.md."
        )


def production_origins() -> list[str]:
    """The explicit browser origins production accepts (CORS and WebSocket)."""
    from deeptutor.services.config import load_system_settings
    from deeptutor.services.config.origins import normalize_origins

    system = load_system_settings()
    return normalize_origins([system["cors_origin"], system["cors_origins"]])


def _origin_problem(origin: str) -> str | None:
    if "*" in origin:
        return "contains a wildcard"
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.netloc:
        return "is not an https:// origin"
    return None


def collect_violations() -> list[Violation]:
    """Every unmet production requirement, in a stable order."""
    from deeptutor.services import auth as auth_service
    from deeptutor.services.config import load_auth_settings, load_system_settings
    from deeptutor.services.security.egress import (
        approved_providers_problems,
        provider_allowed,
    )

    violations: list[Violation] = []
    system = load_system_settings()
    auth_settings = load_auth_settings()

    if not auth_service.AUTH_ENABLED:
        violations.append(
            Violation(
                "auth_disabled",
                "Authentication is disabled. Set auth.json `enabled: true` (or AUTH_ENABLED=true); "
                "production never serves requests as the local administrator.",
            )
        )
    elif not auth_service.POCKETBASE_ENABLED and not auth_service.AUTH_SECRET:
        violations.append(
            Violation(
                "auth_secret_missing", "No token-signing secret is available for authentication."
            )
        )

    if not bool(auth_settings.get("cookie_secure")):
        violations.append(
            Violation(
                "cookie_not_secure",
                "auth.json `cookie_secure` must be true: production serves the session cookie "
                "only over HTTPS (SameSite=Lax).",
            )
        )

    origins = production_origins()
    if not origins:
        violations.append(
            Violation(
                "cors_origins_missing",
                "No browser origin is allowed. Set system.json `cors_origins` (or CORS_ORIGINS) to the "
                "exact https:// origin(s) that serve the web app.",
            )
        )
    for index, origin in enumerate(origins):
        problem = _origin_problem(origin)
        if problem:
            violations.append(
                Violation(
                    "cors_origin_invalid",
                    f"Configured CORS origin #{index + 1} {problem}; production accepts explicit "
                    "https:// origins only.",
                )
            )

    if not os.getenv(BIND_HOST_ENV, "").strip():
        violations.append(
            Violation(
                "bind_host_implicit",
                f"{BIND_HOST_ENV} is not set. Production requires an explicit bind address "
                "(for example 127.0.0.1 behind a reverse proxy, or 0.0.0.0 inside a container "
                "whose published ports are restricted by the deployment).",
            )
        )

    # The product serves adults only, and the runtime gate only asks for the age
    # declaration once the audience is declared. A production deployment that
    # forgot the setting (or misspelled it) would otherwise start ungated.
    from deeptutor.multi_user.audience import AUDIENCE_ENV, MODE_ADULTS_ONLY
    from deeptutor.multi_user.audience import resolve as resolve_audience

    audience = resolve_audience()
    if not audience.adults_only:
        if audience.raw:
            violations.append(
                Violation(
                    "audience_invalid",
                    f"{AUDIENCE_ENV} is not a recognised audience. Production requires "
                    f"{AUDIENCE_ENV}={MODE_ADULTS_ONLY}.",
                )
            )
        else:
            violations.append(
                Violation(
                    "audience_undeclared",
                    f"{AUDIENCE_ENV} is not set. Production requires {AUDIENCE_ENV}="
                    f"{MODE_ADULTS_ONLY} so every account must accept the age declaration.",
                )
            )

    if bool(system.get("disable_ssl_verify")):
        violations.append(
            Violation("ssl_verify_disabled", "system.json `disable_ssl_verify` must be false.")
        )

    # The experimental upstream "typescript-native" chat engine sends provider
    # requests from a Node process, outside the egress allowlist and the answer
    # guard enforced here. The "python" and "typescript" schedulers keep every
    # provider/tool effect in this process and stay allowed.
    if os.environ.get("DEEPTUTOR_CHAT_ENGINE", "").strip().lower() == "typescript-native":
        violations.append(
            Violation(
                "chat_engine_unreviewed",
                "DEEPTUTOR_CHAT_ENGINE=typescript-native is not approved for production: its "
                "provider calls bypass the egress allowlist. Use python or typescript.",
            )
        )

    # AI question drafting (mastery module) is off unless an operator approves a
    # generator. Its deterministic test generator must never run in production.
    # Checked here from the environment so this core module needs no feature import.
    drafting = os.environ.get("DEEPTUTOR_QUESTION_DRAFTING_PROVIDER", "").strip().lower()
    if drafting and drafting != "configured-llm":
        violations.append(
            Violation(
                "question_drafting_provider_invalid",
                "DEEPTUTOR_QUESTION_DRAFTING_PROVIDER must be unset or `configured-llm` in "
                "production; the test generator and unknown generators are refused.",
            )
        )

    # The AI Course Factory follows the same rule as question drafting: its
    # deterministic test generator is test data, so production refuses to
    # start with it selected. Checked from the environment so this core
    # module needs no feature import.
    course_provider = os.environ.get(
        "DEEPTUTOR_COURSE_FACTORY_PROVIDER", ""
    ).strip().lower()
    if course_provider and course_provider != "configured-llm":
        violations.append(
            Violation(
                "course_factory_provider_invalid",
                "DEEPTUTOR_COURSE_FACTORY_PROVIDER must be unset or `configured-llm` "
                "in production; the test generator and unknown generators are refused.",
            )
        )

    from deeptutor.services.app_update import upstream_updates_allowed

    if upstream_updates_allowed():
        violations.append(
            Violation(
                "upstream_updates_enabled",
                "DEEPTUTOR_ALLOW_UPSTREAM_UPDATES must not be set in production.",
            )
        )

    for problem in approved_providers_problems():
        violations.append(Violation("approved_providers_invalid", problem))

    pocketbase_url = auth_service.POCKETBASE_BASE_URL
    if pocketbase_url and not provider_allowed(
        "storage:pocketbase", endpoint=pocketbase_url, local_capable=True
    ):
        violations.append(
            Violation(
                "pocketbase_not_approved",
                "PocketBase is configured on a non-loopback host and `storage:pocketbase` is not "
                "an approved external provider.",
            )
        )

    return violations


def enforce_production_security() -> None:
    """Raise :class:`ProductionSecurityError` in production when anything is unmet.

    Outside production this only returns; development keeps its defaults.
    """
    if not production_mode():
        return
    violations = collect_violations()
    if not violations:
        logger.info("Production security checks passed.")
        return
    for violation in violations:
        logger.error(
            "Production security requirement unmet [%s]: %s", violation.code, violation.message
        )
    raise ProductionSecurityError(violations)


__all__ = [
    "BIND_HOST_ENV",
    "DEFAULT_DEVELOPMENT_BIND_HOST",
    "PRODUCTION_ENV",
    "ProductionSecurityError",
    "Violation",
    "bind_host",
    "collect_violations",
    "enforce_production_security",
    "production_mode",
    "production_origins",
]
