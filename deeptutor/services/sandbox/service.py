"""
Sandbox service facade.

The single entry point the rest of the app uses. It owns the chosen backend,
caches its liveness probe, enforces per-user quotas, and answers the
capability questions the skill/exec layers ask:

* :func:`exec_capability_available` — does a usable sandbox of this kind
  exist at all? (drives skill ``requires.sandbox`` gating)
* :meth:`SandboxService.isolation_level` — how strong is it? (drives the
  exec policy gate: SYSTEM for everyone, APPLICATION for admins only)
* :meth:`SandboxService.run` — execute, subject to quota, mirroring the
  workspace to an Archil disk when one is configured
  (:mod:`deeptutor.services.sandbox.archil`) so files persist across runs.
"""

from __future__ import annotations

import asyncio
import logging

from deeptutor.services.i18n import t
from deeptutor.services.sandbox.archil import get_archil_workspace_disk
from deeptutor.services.sandbox.backends import (
    BwrapBackend,
    RestrictedSubprocessBackend,
    RunnerSidecarBackend,
    SandboxBackend,
)
from deeptutor.services.sandbox.config import SandboxSettings, build_backend
from deeptutor.services.sandbox.quota import QuotaExceeded, UserExecQuota
from deeptutor.services.sandbox.spec import ExecRequest, ExecResult, IsolationLevel

logger = logging.getLogger(__name__)


class SandboxService:
    def __init__(self, settings: SandboxSettings | None = None) -> None:
        self._settings = settings or SandboxSettings.from_env()
        self._backend: SandboxBackend | None = build_backend(self._settings)
        self._healthy: bool | None = None
        self._health_detail = ""
        self._health_lock = asyncio.Lock()
        self._quota = UserExecQuota(
            max_concurrent=self._settings.max_concurrent_per_user,
            max_per_minute=self._settings.max_runs_per_minute_per_user,
        )

    @property
    def settings(self) -> SandboxSettings:
        return self._settings

    async def _ensure_healthy(self) -> bool:
        if self._backend is None:
            return False
        if self._healthy is not None:
            return self._healthy
        async with self._health_lock:
            if self._healthy is None:
                try:
                    self._healthy, self._health_detail = await self._backend.health()
                except Exception as exc:
                    self._healthy = False
                    self._health_detail = f"health check failed: {exc}"
                if not self._healthy:
                    logger.warning(
                        "sandbox backend %s unhealthy: %s",
                        type(self._backend).__name__,
                        self._health_detail,
                    )
                    await self._try_subprocess_fallback()
        return bool(self._healthy)

    async def _try_subprocess_fallback(self) -> None:
        """Fall back to restricted subprocess when bwrap cannot run.

        Honours ``sandbox_allow_subprocess``. A down runner sidecar is left
        failed — the main process must not start executing untrusted shell.
        """
        from deeptutor.services.security.production import production_mode

        if production_mode() or not self._settings.allow_subprocess:
            return
        if not isinstance(self._backend, BwrapBackend):
            return
        fallback = RestrictedSubprocessBackend()
        try:
            healthy, detail = await fallback.health()
        except Exception as exc:
            logger.warning("subprocess fallback health check failed: %s", exc)
            return
        if not healthy:
            logger.warning("subprocess fallback unhealthy: %s", detail)
            return
        logger.info(
            "sandbox backend %s failed (%s); falling back to %s",
            type(self._backend).__name__,
            self._health_detail,
            type(fallback).__name__,
        )
        self._backend = fallback
        self._healthy = True
        self._health_detail = "fallback subprocess functional"

    async def isolation_level(self) -> IsolationLevel:
        """Effective isolation level (OFF when no healthy backend)."""
        if not await self._ensure_healthy() or self._backend is None:
            return IsolationLevel.OFF
        return self._backend.level

    async def available(self) -> bool:
        return await self.isolation_level() is not IsolationLevel.OFF

    async def run(self, request: ExecRequest, *, user_id: str) -> ExecResult:
        """Run *request* for *user_id*, enforcing quota; never raises for
        command failure — only the sandbox/quota envelope is reported via
        :attr:`ExecResult.error`."""
        if not await self._ensure_healthy() or self._backend is None:
            return ExecResult(error=self._health_detail or t("sandbox.no_backend"))
        refusal = production_exec_refusal(self._backend)
        if refusal:
            return ExecResult(error=refusal)
        # Backstop for the per-user exec grant: pipelines hide the exec tool
        # when the grant denies it, but any path that reaches the sandbox
        # directly still answers to the same policy. A failed check denies.
        try:
            from deeptutor.multi_user.tool_access import exec_override

            if exec_override() is False:
                return ExecResult(error=t("sandbox.disabled_for_account"))
        except Exception:
            logger.warning("per-user exec policy check failed; refusing", exc_info=True)
            return ExecResult(error=t("sandbox.disabled_for_account"))
        try:
            lease = await self._quota.acquire(user_id)
        except QuotaExceeded as exc:
            return ExecResult(error=str(exc))
        async with lease:
            workspace_disk = get_archil_workspace_disk()
            if workspace_disk is not None and request.workdir:
                # Durable files first (existing local files win), then the run,
                # then the mirror. Both halves swallow their own failures: a
                # disk that is down must never turn a working exec into an error.
                await workspace_disk.restore(request.workdir, user_id=user_id)
            result = await self._backend.exec(request)
            if workspace_disk is not None and request.workdir:
                await workspace_disk.save(request.workdir, user_id=user_id)
            return result


PRODUCTION_EXEC_UNAVAILABLE = (
    "Command execution is unavailable: production runs commands only in an "
    "isolated runner (DEEPTUTOR_SANDBOX_RUNNER_URL) for an authenticated user."
)


def production_exec_refusal(backend: SandboxBackend | None) -> str:
    """Why production must not run *backend* now ("" when it may).

    Production accepts only the explicitly configured runner sidecar (SYSTEM
    isolation) and only inside an authenticated request: a missing user
    context never stands in for an administrator here.
    """
    from deeptutor.services.security.production import production_mode

    if not production_mode():
        return ""
    if not isinstance(backend, RunnerSidecarBackend) or backend.level is not IsolationLevel.SYSTEM:
        return PRODUCTION_EXEC_UNAVAILABLE
    try:
        from deeptutor.multi_user.context import get_current_user_or_none

        if get_current_user_or_none() is None:
            return PRODUCTION_EXEC_UNAVAILABLE
    except Exception:
        logger.warning("user context lookup failed; refusing execution", exc_info=True)
        return PRODUCTION_EXEC_UNAVAILABLE
    return ""


_service: SandboxService | None = None


def get_sandbox_service() -> SandboxService:
    global _service
    if _service is None:
        _service = SandboxService()
    return _service


def reset_sandbox_service() -> None:
    """Drop the cached service (tests / config reloads)."""
    global _service
    _service = None


def exec_capability_available(kind: str = "shell") -> bool:
    """Whether a usable sandbox exists — used by skill ``requires.sandbox``.

    Synchronous (skill summary rendering is sync). Returns ``True`` when a
    backend is configured at all; the per-run health probe still gates
    actual execution, so a configured-but-down runner won't silently run
    unsandboxed.
    """
    if kind not in ("", "shell"):
        return False
    backend = get_sandbox_service()._backend
    if backend is None:
        return False
    from deeptutor.services.security.production import production_mode

    return not production_mode() or isinstance(backend, RunnerSidecarBackend)


__all__ = [
    "SandboxService",
    "exec_capability_available",
    "get_sandbox_service",
    "reset_sandbox_service",
]
