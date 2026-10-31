from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from deeptutor.services import app_update
from deeptutor.services.app_update import UpdateJobStore, VersionCheckError, VersionCheckService

ALLOW_ENV = app_update.ALLOW_UPSTREAM_UPDATES_ENV


@pytest.fixture(autouse=True)
def _upstream_updates_opted_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the update machinery itself, so they opt in.

    The product default is fail-closed; see the ``*_fail_closed*`` tests below.
    """
    monkeypatch.setenv(ALLOW_ENV, "1")


def _client_factory(payload: dict, *, status_code: int = 200):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=payload)

    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _release(**overrides: object) -> dict:
    payload = {
        "tag_name": "v1.7.0",
        "name": "DeepTutor 1.7",
        "published_at": "2026-08-30T00:00:00Z",
        "html_url": "https://github.com/HKUDS/DeepTutor/releases/tag/v1.7.0",
        "body": "A stable release.",
        "draft": False,
        "prerelease": False,
    }
    payload.update(overrides)
    return payload


@pytest.mark.asyncio
async def test_version_check_caches_success_for_the_ttl(monkeypatch) -> None:
    monkeypatch.setattr(app_update, "__version__", "1.6.15")
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_release())

    service = VersionCheckService(
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        clock=lambda: 100,
    )

    first = await service.check()
    second = await service.check()

    assert calls == 1
    assert first.cached is False
    assert second.cached is True
    assert second.release.version == "1.7.0"
    assert second.update_available is True


@pytest.mark.asyncio
async def test_version_check_falls_back_to_latest_redirect_when_api_is_rate_limited() -> None:
    requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url)))
        if request.url.host == "api.github.com":
            return httpx.Response(403, json={"message": "API rate limit exceeded"})
        return httpx.Response(
            302,
            headers={"location": "https://github.com/HKUDS/DeepTutor/releases/tag/v1.6.1"},
        )

    service = VersionCheckService(
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    result = await service.check()

    assert requests == [
        ("GET", app_update.GITHUB_LATEST_RELEASE_URL),
        ("HEAD", app_update.GITHUB_LATEST_RELEASE_WEB_URL),
    ]
    assert result.release.version == "1.6.1"
    assert result.release.url == "https://github.com/HKUDS/DeepTutor/releases/tag/v1.6.1"
    assert result.update_available is False


@pytest.mark.asyncio
async def test_version_check_rejects_untrusted_latest_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(403, json={"message": "API rate limit exceeded"})
        return httpx.Response(302, headers={"location": "https://example.com/tag/v9.9.9"})

    service = VersionCheckService(
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(VersionCheckError, match="invalid URL"):
        await service.check()


@pytest.mark.asyncio
async def test_version_check_rejects_prereleases_and_untrusted_urls() -> None:
    prerelease = VersionCheckService(
        client_factory=_client_factory(_release(prerelease=True)),
    )
    bad_url = VersionCheckService(
        client_factory=_client_factory(_release(html_url="https://example.com/v1.7.0")),
    )

    with pytest.raises(VersionCheckError):
        await prerelease.check()
    with pytest.raises(VersionCheckError):
        await bad_url.check()


@pytest.mark.asyncio
async def test_release_marks_migration_notes() -> None:
    service = VersionCheckService(
        client_factory=_client_factory(_release(body="Breaking changes: run migration first.")),
    )

    result = await service.check()

    assert result.release.migration_warning is True


@pytest.mark.asyncio
async def test_release_excerpt_is_clean_plain_text() -> None:
    service = VersionCheckService(
        client_factory=_client_factory(
            _release(
                body=(
                    "# DeepTutor release notes\n\n"
                    "**Release Date:** 2026.08.30\n\n"
                    "Use the [new updater](https://example.com) with **one confirmation**."
                )
            )
        ),
    )

    result = await service.check()

    assert result.release.excerpt == "Use the new updater with one confirmation."


def test_detect_installation_keeps_source_and_docker_host_managed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Classification is still the upstream contract; the product block is
    # layered on top by ``detect_installation`` (asserted at the end).
    monkeypatch.setattr(app_update, "_running_in_container", lambda: True)
    assert app_update._classify_installation().mode == "docker"

    monkeypatch.setattr(app_update, "_running_in_container", lambda: False)
    monkeypatch.setattr(app_update, "_running_from_source_checkout", lambda: False)
    monkeypatch.setattr(
        app_update,
        "_distribution_direct_url",
        lambda: {"dir_info": {"editable": True}},
    )
    assert app_update._classify_installation().mode == "source"

    monkeypatch.setattr(app_update, "_distribution_direct_url", lambda: {})
    monkeypatch.setattr(app_update, "running_under_systemd_service", lambda: False)
    monkeypatch.setattr(app_update.sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(app_update.sys, "base_prefix", str(tmp_path / "base"))
    installation = app_update._classify_installation()
    assert installation.mode == "pypi"
    assert installation.automatic_update is True

    # Even the one layout upstream would update in place is blocked here.
    exposed = app_update.detect_installation()
    assert exposed.mode == "pypi"
    assert exposed.automatic_update is False
    assert exposed.reason == app_update.UPSTREAM_UPDATES_DISABLED_REASON


def test_systemd_service_cgroup_disables_in_app_update(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert (
        app_update._systemd_service_unit("0::/system.slice/deeptutor.service\n")
        == "deeptutor.service"
    )
    assert (
        app_update._systemd_service_unit(
            "1:name=systemd:/user.slice/user@1000.service/app.slice/deeptutor.service\n"
        )
        == "deeptutor.service"
    )
    assert app_update._systemd_service_unit("0::/user.slice/session-2.scope\n") is None
    assert (
        app_update._systemd_service_unit(
            "0::/user.slice/user@1000.service/app.slice/app-gnome-terminal-123.scope\n"
        )
        is None
    )
    assert app_update._systemd_service_unit("0::/user.slice/user@1000.service/app.slice\n") is None
    assert (
        app_update._systemd_service_unit("0::/system.slice/deeptutor.service/worker\n")
        == "deeptutor.service"
    )

    monkeypatch.setattr(app_update, "_running_in_container", lambda: False)
    monkeypatch.setattr(app_update, "_running_from_source_checkout", lambda: False)
    monkeypatch.setattr(app_update, "_distribution_direct_url", lambda: {})
    monkeypatch.setattr(app_update, "running_under_systemd_service", lambda: True)
    monkeypatch.setattr(app_update.sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(app_update.sys, "base_prefix", str(tmp_path / "base"))

    installation = app_update._classify_installation()
    assert installation.mode == "pypi"
    assert installation.automatic_update is False
    assert "systemctl" in installation.reason
    # The product reason replaces the systemd guidance in what callers see.
    assert app_update.detect_installation().reason == app_update.UPSTREAM_UPDATES_DISABLED_REASON


def test_desktop_scope_is_not_mistaken_for_systemd_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app_update.sys, "platform", "linux")
    monkeypatch.setenv("INVOCATION_ID", "desktop-app-unit")
    monkeypatch.setattr(
        app_update.Path,
        "read_text",
        lambda self, **kwargs: (
            "0::/user.slice/user@1000.service/app.slice/app-gnome-terminal-123.scope\n"
        ),
    )
    assert app_update.running_under_systemd_service() is False

    monkeypatch.setattr(app_update.Path, "read_text", lambda self, **kwargs: "0::/\n")
    assert app_update.running_under_systemd_service() is True


def test_detect_installation_prefers_source_checkout_when_metadata_is_shadowed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    checkout_root = tmp_path / "DeepTutor"
    module_path = checkout_root / "deeptutor" / "services" / "app_update.py"
    module_path.parent.mkdir(parents=True)
    module_path.touch()
    (checkout_root / ".git").mkdir()
    (checkout_root / "pyproject.toml").write_text(
        '[project]\nname = "deeptutor"\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(app_update, "__file__", str(module_path))
    monkeypatch.setattr(app_update, "_running_in_container", lambda: False)
    monkeypatch.setattr(app_update, "_distribution_direct_url", lambda: {})
    monkeypatch.setattr(app_update.sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(app_update.sys, "base_prefix", str(tmp_path / "base"))

    installation = app_update._classify_installation()

    assert installation.mode == "source"
    assert installation.automatic_update is False
    assert installation.command == "git pull && pip install -e ."
    # Callers never receive the upstream ``git pull`` instruction.
    exposed = app_update.detect_installation()
    assert exposed.mode == "source"
    assert exposed.command == app_update.UPSTREAM_UPDATES_DISABLED_COMMAND


def test_update_job_store_persists_trusted_lifecycle(tmp_path: Path) -> None:
    store = UpdateJobStore(tmp_path / "update")
    job = store.create(current_version="1.6.1", target_version="1.7.0")
    home = tmp_path / "home"

    handoff = store.prepare_handoff(
        job.id,
        home=home,
        restart_argv=["start", "--home", str(home.resolve())],
    )
    running = store.mark_running(job.id)
    restarting = store.mark_restarting(job.id)
    succeeded = store.mark_succeeded(job.id)

    assert handoff.status == "handoff"
    assert running.started_at
    assert restarting.restart_count == 1
    assert succeeded.status == "succeeded"
    assert not store.active_path.exists()


def test_update_job_rejects_tampered_restart_arguments(tmp_path: Path) -> None:
    store = UpdateJobStore(tmp_path / "update")
    job = store.create(current_version="1.6.1", target_version="1.7.0")
    home = tmp_path / "home"

    with pytest.raises(ValueError, match="Invalid restart arguments"):
        store.prepare_handoff(
            job.id,
            home=home,
            restart_argv=["start", "--home", str(home.resolve()), "--port", "9999"],
        )


def test_launcher_available_uses_the_read_only_process_probe(monkeypatch) -> None:
    probed: list[int] = []
    monkeypatch.setenv(app_update.LAUNCHER_PID_ENV, "4242")
    monkeypatch.setattr(
        app_update,
        "is_process_alive",
        lambda pid: probed.append(pid) or True,
    )

    assert app_update.launcher_available() is True
    assert probed == [4242]


def _recording_client_factory(calls: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json=_release())

    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("value", [None, "", "0", "false", "no", "off", "  "])
def test_upstream_updates_fail_closed_by_default(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(ALLOW_ENV, raising=False)
    else:
        monkeypatch.setenv(ALLOW_ENV, value)

    assert app_update.upstream_updates_allowed() is False


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on", " 1 "])
def test_upstream_updates_require_an_explicit_operator_opt_in(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(ALLOW_ENV, value)

    assert app_update.upstream_updates_allowed() is True


@pytest.mark.asyncio
async def test_version_check_makes_no_request_when_upstream_updates_are_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(ALLOW_ENV, raising=False)
    calls: list[str] = []
    service = VersionCheckService(client_factory=_recording_client_factory(calls))

    with pytest.raises(VersionCheckError, match="disabled for this product build"):
        await service.check()
    with pytest.raises(VersionCheckError):
        await service.check(force=True)

    assert calls == []


@pytest.mark.asyncio
async def test_blocked_gate_is_checked_before_a_warm_cache_is_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    service = VersionCheckService(
        client_factory=_recording_client_factory(calls), clock=lambda: 100
    )
    await service.check()
    assert len(calls) == 1

    monkeypatch.delenv(ALLOW_ENV, raising=False)

    with pytest.raises(VersionCheckError):
        await service.check()
    assert len(calls) == 1


@pytest.mark.parametrize("mode", ["docker", "source", "pypi", "unknown"])
def test_blocked_installation_never_advertises_an_upstream_update(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    monkeypatch.setattr(app_update, "running_under_systemd_service", lambda: False)
    monkeypatch.setattr(app_update, "_running_in_container", lambda: mode == "docker")
    monkeypatch.setattr(app_update, "_running_from_source_checkout", lambda: mode == "source")
    monkeypatch.setattr(
        app_update, "_distribution_direct_url", lambda: None if mode == "unknown" else {}
    )
    monkeypatch.setattr(app_update.sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(app_update.sys, "base_prefix", str(tmp_path / "base"))

    # The product never self-updates from the upstream package, even with the
    # diagnostic opt-in present (the autouse fixture sets it).
    assert app_update.upstream_updates_allowed() is True
    classified = app_update._classify_installation()
    blocked = app_update.detect_installation()

    assert blocked.mode == classified.mode
    assert blocked.current_version == classified.current_version
    assert blocked.automatic_update is False
    assert blocked.reason == app_update.UPSTREAM_UPDATES_DISABLED_REASON
    assert blocked.command == app_update.UPSTREAM_UPDATES_DISABLED_COMMAND
    assert "pip install" not in blocked.command
    assert "ghcr.io" not in blocked.command


@pytest.mark.asyncio
async def test_cached_upstream_metadata_is_hidden_when_gate_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cache warmed while diagnostics were enabled must not leak after disable."""
    monkeypatch.setenv(ALLOW_ENV, "1")
    calls: list[str] = []
    service = VersionCheckService(client_factory=_recording_client_factory(calls))
    await service.check()
    assert service.cached() is not None

    monkeypatch.delenv(ALLOW_ENV, raising=False)
    assert service.cached() is None

    # Re-enabling diagnostics restores read access to the still-fresh cache.
    monkeypatch.setenv(ALLOW_ENV, "1")
    assert service.cached() is not None
