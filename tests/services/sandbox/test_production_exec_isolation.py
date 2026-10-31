"""Production never executes commands on the host.

Only an explicitly configured runner sidecar (SYSTEM isolation) inside an
authenticated request may execute; nothing falls back to the host. No test
here runs a real command: every backend is a fake that records or refuses.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from deeptutor.multi_user.context import (
    reset_current_user,
    set_current_user,
    user_from_token_payload,
)
from deeptutor.services.sandbox import backends as sandbox_backends
from deeptutor.services.sandbox import service as sandbox_service
from deeptutor.services.sandbox.backends import RestrictedSubprocessBackend, RunnerSidecarBackend
from deeptutor.services.sandbox.config import SandboxSettings, build_backend
from deeptutor.services.sandbox.spec import ExecRequest, ExecResult, IsolationLevel


class Reached(AssertionError):
    """Host execution was reached."""


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    sandbox_service.reset_sandbox_service()
    yield
    sandbox_service.reset_sandbox_service()


@pytest.fixture
def no_host_exec(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def _host_exec(self, request):
        calls.append(request.command)
        raise Reached("host subprocess backend executed")

    monkeypatch.setattr(RestrictedSubprocessBackend, "exec", _host_exec)
    return calls


@pytest.fixture
def signed_in() -> None:
    token = set_current_user(
        user_from_token_payload(SimpleNamespace(user_id="u1", username="alice", role="user"))
    )
    yield
    reset_current_user(token)


def _request() -> ExecRequest:
    return ExecRequest(command="echo private")


def _runner(
    monkeypatch: pytest.MonkeyPatch, *, healthy: bool = True, result: ExecResult | None = None
):
    service = sandbox_service.SandboxService(SandboxSettings(runner_url="http://runner:8900"))
    calls: list[str] = []

    async def _health():
        return healthy, "ok" if healthy else "runner down"

    async def _exec(request):
        calls.append(request.command)
        return result or ExecResult(stdout="done")

    monkeypatch.setattr(service._backend, "health", _health)
    monkeypatch.setattr(service._backend, "exec", _exec)
    return service, calls


def test_settings_never_allow_the_subprocess_backend(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPTUTOR_SANDBOX_ALLOW_SUBPROCESS", "1")
    assert SandboxSettings.from_env().allow_subprocess is False


def test_no_backend_without_an_explicit_runner(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    # Even where bwrap exists and the subprocess backend is allowed.
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/bwrap")
    monkeypatch.setattr("sys.platform", "linux")
    assert build_backend(SandboxSettings(allow_subprocess=True)) is None
    runner = build_backend(SandboxSettings(runner_url="http://runner:8900"))
    assert isinstance(runner, RunnerSidecarBackend)


def test_runner_absence_disables_execution(
    production: None, no_host_exec: list[str], signed_in: None
) -> None:
    service = sandbox_service.SandboxService(SandboxSettings(allow_subprocess=True))
    result = asyncio.run(service.run(_request(), user_id="u1"))
    assert result.error
    assert no_host_exec == []
    assert sandbox_service.exec_capability_available() is False


def test_unhealthy_runner_never_falls_back_to_the_host(
    production: None, no_host_exec: list[str], signed_in: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, calls = _runner(monkeypatch, healthy=False)
    result = asyncio.run(service.run(_request(), user_id="u1"))
    assert result.error
    assert calls == [] and no_host_exec == []
    assert isinstance(service._backend, RunnerSidecarBackend)


def test_bwrap_failure_has_no_subprocess_fallback_in_production(
    production: None, no_host_exec: list[str], signed_in: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = sandbox_service.SandboxService(SandboxSettings(allow_subprocess=True))
    bwrap = sandbox_backends.BwrapBackend()

    async def _down():
        return False, "no user namespaces"

    monkeypatch.setattr(bwrap, "health", _down)
    service._backend = bwrap
    result = asyncio.run(service.run(_request(), user_id="u1"))
    assert result.error
    assert service._backend is bwrap
    assert no_host_exec == []


@pytest.mark.parametrize(
    "failure",
    [
        ExecResult(error="runner timeout", timed_out=True),
        ExecResult(error="security policy violation"),
    ],
)
def test_runner_errors_are_returned_without_retry_or_fallback(
    production: None,
    no_host_exec: list[str],
    signed_in: None,
    monkeypatch: pytest.MonkeyPatch,
    failure: ExecResult,
) -> None:
    service, calls = _runner(monkeypatch, result=failure)
    result = asyncio.run(service.run(_request(), user_id="u1"))
    assert result.error == failure.error
    assert calls == ["echo private"]
    assert no_host_exec == []


def test_injected_host_backend_is_refused(
    production: None, no_host_exec: list[str], signed_in: None
) -> None:
    service = sandbox_service.SandboxService(SandboxSettings())
    service._backend = RestrictedSubprocessBackend()
    service._healthy = True
    result = asyncio.run(service.run(_request(), user_id="u1"))
    assert result.error == sandbox_service.PRODUCTION_EXEC_UNAVAILABLE
    assert no_host_exec == []


def test_missing_user_context_cannot_execute(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, calls = _runner(monkeypatch)
    result = asyncio.run(service.run(_request(), user_id="anonymous"))
    assert result.error == sandbox_service.PRODUCTION_EXEC_UNAVAILABLE
    assert calls == []


def test_failed_user_lookup_cannot_execute(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    import deeptutor.multi_user.context as context

    service, calls = _runner(monkeypatch)

    def _broken():
        raise RuntimeError("context store unavailable")

    monkeypatch.setattr(context, "get_current_user_or_none", _broken)
    result = asyncio.run(service.run(_request(), user_id="u1"))
    assert result.error == sandbox_service.PRODUCTION_EXEC_UNAVAILABLE
    assert calls == []


def test_runner_executes_for_an_authenticated_user(
    production: None, signed_in: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, calls = _runner(monkeypatch)
    result = asyncio.run(service.run(_request(), user_id="u1"))
    assert result.error == "" and result.stdout == "done"
    assert calls == ["echo private"]


@pytest.mark.parametrize("environment", ["production", "development"])
def test_failed_exec_grant_check_denies(
    environment: str, signed_in: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    import deeptutor.multi_user.tool_access as tool_access

    monkeypatch.setenv("ENVIRONMENT", environment)
    service, calls = _runner(monkeypatch)

    def _broken():
        raise RuntimeError("grant store unavailable")

    monkeypatch.setattr(tool_access, "exec_override", _broken)
    result = asyncio.run(service.run(_request(), user_id="u1"))
    assert result.error
    assert calls == []


def test_exec_tool_refuses_when_execution_is_unavailable(
    production: None, no_host_exec: list[str], signed_in: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.tools.exec_tool import ExecTool

    monkeypatch.setattr(
        sandbox_service,
        "get_sandbox_service",
        lambda: sandbox_service.SandboxService(SandboxSettings(allow_subprocess=True)),
    )
    monkeypatch.setattr(
        "deeptutor.services.sandbox.get_sandbox_service", sandbox_service.get_sandbox_service
    )
    result = asyncio.run(ExecTool().execute(code="ls", language="shell"))
    assert result.success is False
    assert no_host_exec == []


# --- Agent-loop exec gate ---------------------------------------------------


class _FakeSandbox:
    def __init__(self, level: IsolationLevel) -> None:
        self.level = level

    async def isolation_level(self) -> IsolationLevel:
        return self.level


def _exec_allowed(monkeypatch: pytest.MonkeyPatch, level: IsolationLevel, *, partner: bool) -> bool:
    from deeptutor.agents.loop.pipeline import AgenticLoopPipeline

    monkeypatch.setattr(
        "deeptutor.services.sandbox.get_sandbox_service", lambda: _FakeSandbox(level)
    )
    monkeypatch.setattr(AgenticLoopPipeline, "_is_partner_turn", staticmethod(lambda ctx: partner))
    pipeline = object.__new__(AgenticLoopPipeline)
    return asyncio.run(pipeline._exec_allowed(SimpleNamespace()))


@pytest.mark.parametrize("partner", [False, True])
def test_production_loop_never_offers_application_isolation(
    production: None, monkeypatch: pytest.MonkeyPatch, partner: bool
) -> None:
    admin = user_from_token_payload(SimpleNamespace(user_id="a1", username="root", role="admin"))
    token = set_current_user(admin)
    try:
        assert _exec_allowed(monkeypatch, IsolationLevel.APPLICATION, partner=partner) is False
    finally:
        reset_current_user(token)


def test_production_loop_requires_a_user_context(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _exec_allowed(monkeypatch, IsolationLevel.SYSTEM, partner=False) is False


def test_production_loop_allows_the_runner_for_a_signed_in_user(
    production: None, signed_in: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("deeptutor.multi_user.tool_access.exec_override", lambda: None)
    assert _exec_allowed(monkeypatch, IsolationLevel.SYSTEM, partner=False) is True


def test_development_user_lookup_failure_disables_exec(monkeypatch: pytest.MonkeyPatch) -> None:
    import deeptutor.multi_user.context as context

    monkeypatch.delenv("ENVIRONMENT", raising=False)

    def _broken():
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(context, "get_current_user", _broken)
    assert _exec_allowed(monkeypatch, IsolationLevel.APPLICATION, partner=False) is False


# --- Subagent policy ----------------------------------------------------------


def _backend(kind: str, *, local_cli: bool) -> SimpleNamespace:
    return SimpleNamespace(kind=kind, local_cli=local_cli, consult=None)


@pytest.mark.parametrize("kind", ["claude_code", "codex", "grok", "kimi", "opencode"])
def test_local_cli_subagents_are_unavailable_in_production(production: None, kind: str) -> None:
    from deeptutor.services.subagent.policy import subagent_refusal

    config = SimpleNamespace(permission_mode="default", auto_approve=False, sandbox="read-only")
    assert "unavailable in production" in subagent_refusal(_backend(kind, local_cli=True), config)


@pytest.mark.parametrize(
    "config",
    [
        SimpleNamespace(permission_mode="bypassPermissions", auto_approve=False, sandbox=""),
        SimpleNamespace(permission_mode="acceptEdits", auto_approve=False, sandbox=""),
        SimpleNamespace(permission_mode="default", auto_approve=True, sandbox=""),
        SimpleNamespace(
            permission_mode="default", auto_approve=False, sandbox="danger-full-access"
        ),
    ],
)
def test_bypass_permission_modes_are_refused_for_remote_subagents(
    production: None, monkeypatch: pytest.MonkeyPatch, config: SimpleNamespace
) -> None:
    from deeptutor.services.subagent.policy import subagent_refusal

    monkeypatch.setenv("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", "subagent:hermes_remote")
    refusal = subagent_refusal(_backend("hermes_remote", local_cli=False), config)
    assert "bypass permission prompts" in refusal


def test_remote_subagent_needs_approval(production: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.services.subagent.policy import subagent_refusal

    monkeypatch.delenv("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", raising=False)
    safe = SimpleNamespace(permission_mode="default", auto_approve=False, sandbox="")
    remote = _backend("hermes_remote", local_cli=False)
    assert "subagent:hermes_remote" in subagent_refusal(remote, safe)
    monkeypatch.setenv("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", "subagent:hermes_remote")
    assert subagent_refusal(remote, safe) == ""


def test_in_process_partner_backends_stay_available(production: None) -> None:
    from deeptutor.services.subagent.partner import PartnerBackend
    from deeptutor.services.subagent.partner_group import PartnerGroupBackend
    from deeptutor.services.subagent.policy import subagent_refusal

    assert subagent_refusal(PartnerBackend(), None) == ""
    assert subagent_refusal(PartnerGroupBackend(), None) == ""


def test_development_subagents_are_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.services.subagent.policy import subagent_refusal

    monkeypatch.delenv("ENVIRONMENT", raising=False)
    config = SimpleNamespace(permission_mode="bypassPermissions", auto_approve=True, sandbox="")
    assert subagent_refusal(_backend("claude_code", local_cli=True), config) == ""


def test_consult_tool_never_launches_a_refused_cli(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.capabilities.subagent.tools import ConsultSubagentTool
    from deeptutor.services.subagent import get_backend

    backend = get_backend("claude_code")

    async def _consult(*args, **kwargs):
        raise Reached("local CLI subagent launched")

    monkeypatch.setattr(backend, "consult", _consult)
    spec = {"kind": "claude_code", "state": {}, "budget": 3, "name": "cc", "original_question": "q"}
    result = asyncio.run(ConsultSubagentTool().execute(_subagent=spec))
    assert result.success is False
    assert "unavailable in production" in result.content
