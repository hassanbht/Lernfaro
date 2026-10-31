"""Archil workspace persistence: env contract, mirroring, and safe failure."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.services.sandbox import archil as archil_persistence
from deeptutor.services.sandbox.archil import (
    ArchilDiskSettings,
    ArchilWorkspaceDisk,
    get_archil_workspace_disk,
    reset_archil_workspace_disk,
    workspace_prefix,
)
from deeptutor.services.sandbox.backends import RestrictedSubprocessBackend
from deeptutor.services.sandbox.config import SandboxSettings
from deeptutor.services.sandbox.service import SandboxService
from deeptutor.services.sandbox.spec import ExecRequest


class _Call:
    """Stand-in for an SDK method that exposes a blocking and an ``.aio`` form."""

    def __init__(self, fn) -> None:
        self._fn = fn
        self.aio = fn


class FakeDisk:
    def __init__(self) -> None:
        self.id = "dsk-test"
        self.name = "test-disk"
        self.objects: dict[str, bytes] = {}
        self.puts: list[str] = []
        self.list_objects = _Call(self._list_objects)
        self.put_object = _Call(self._put_object)
        self.get_object = _Call(self._get_object)

    async def _list_objects(self, prefix=None, *, recursive=False, limit=None, **_kwargs):
        del recursive, limit
        return SimpleNamespace(
            objects=[
                SimpleNamespace(key=key, size=len(value))
                for key, value in sorted(self.objects.items())
                if key.startswith(prefix or "")
            ]
        )

    async def _put_object(self, key, data, _content_type=None):
        self.objects[key] = bytes(data)
        self.puts.append(key)
        return SimpleNamespace(etag="etag")

    async def _get_object(self, key):
        return self.objects[key]


class FakeClient:
    def __init__(self, disk: FakeDisk) -> None:
        self.disk = disk
        self.created: list[str] = []
        self.disks = SimpleNamespace(
            get=_Call(self._get),
            list=_Call(self._list),
            create=_Call(self._create),
        )

    async def _get(self, disk_id):
        return self.disk

    async def _list(self, name=None):
        del name
        return [self.disk]

    async def _create(self, name):
        self.created.append(name)
        return SimpleNamespace(disk=self.disk, token="one-time-mount-token")


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    client = FakeClient(FakeDisk())
    monkeypatch.setattr(ArchilWorkspaceDisk, "_build_client", lambda self: client, raising=True)
    return client


def test_settings_are_disabled_without_an_api_key() -> None:
    settings = ArchilDiskSettings.from_env({})

    assert settings.enabled is False
    assert settings.region == archil_persistence.DEFAULT_REGION
    assert settings.disk_name == archil_persistence.DEFAULT_DISK_NAME


def test_api_key_never_appears_in_settings_repr() -> None:
    settings = ArchilDiskSettings.from_env(
        {"ARCHIL_API_KEY": "key-very-secret", "ARCHIL_DISK_ID": "dsk-abc"}
    )

    assert settings.enabled is True
    assert settings.disk_id == "dsk-abc"
    assert "key-very-secret" not in repr(settings)


def test_persistence_is_off_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARCHIL_API_KEY", raising=False)
    reset_archil_workspace_disk()

    assert get_archil_workspace_disk() is None


def test_persistence_is_off_when_the_optional_package_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ARCHIL_API_KEY", "key-placeholder")
    monkeypatch.setattr(archil_persistence, "archil", None)
    reset_archil_workspace_disk()
    try:
        # A key with no installed SDK stays inert rather than breaking exec.
        assert get_archil_workspace_disk() is None
    finally:
        reset_archil_workspace_disk()


def test_two_workspaces_with_one_name_keep_separate_key_prefixes(tmp_path) -> None:
    first = tmp_path / "one" / "run"
    second = tmp_path / "two" / "run"

    assert workspace_prefix(first, "u1") != workspace_prefix(second, "u1")
    assert workspace_prefix(first, "u1") == workspace_prefix(first, "u1")
    assert ".." not in workspace_prefix(tmp_path, "..")
    assert workspace_prefix(tmp_path, "..").startswith("sandboxes/")


@pytest.mark.asyncio
async def test_save_uploads_visible_files_only(tmp_path, fake_client: FakeClient) -> None:
    workspace = tmp_path / "run"
    (workspace / "notes").mkdir(parents=True)
    (workspace / "notes" / "a.txt").write_text("hello", encoding="utf-8")
    (workspace / ".deeptutor").mkdir()
    (workspace / ".deeptutor" / "main.py").write_text("runtime", encoding="utf-8")

    disk = ArchilWorkspaceDisk(ArchilDiskSettings(api_key="key-placeholder"))
    saved = await disk.save(workspace, user_id="u1")

    prefix = workspace_prefix(workspace, "u1")
    assert saved == 1
    assert set(fake_client.disk.objects) == {f"{prefix}/notes/a.txt"}
    assert fake_client.disk.objects[f"{prefix}/notes/a.txt"] == b"hello"


@pytest.mark.asyncio
async def test_save_skips_an_unchanged_file_on_the_next_run(
    tmp_path, fake_client: FakeClient
) -> None:
    workspace = tmp_path / "run"
    workspace.mkdir()
    (workspace / "report.md").write_text("v1", encoding="utf-8")
    disk = ArchilWorkspaceDisk(ArchilDiskSettings(api_key="key-placeholder"))

    assert await disk.save(workspace, user_id="u1") == 1
    assert await disk.save(workspace, user_id="u1") == 0

    (workspace / "report.md").write_text("v2!", encoding="utf-8")
    assert await disk.save(workspace, user_id="u1") == 1


@pytest.mark.asyncio
async def test_restore_fills_gaps_and_never_overwrites_local_files(
    tmp_path, fake_client: FakeClient
) -> None:
    workspace = tmp_path / "run"
    workspace.mkdir()
    (workspace / "keep.txt").write_text("local", encoding="utf-8")
    prefix = workspace_prefix(workspace, "u1")
    fake_client.disk.objects = {
        f"{prefix}/keep.txt": b"remote",
        f"{prefix}/nested/new.txt": b"fresh",
    }
    disk = ArchilWorkspaceDisk(ArchilDiskSettings(api_key="key-placeholder"))

    restored = await disk.restore(workspace, user_id="u1")

    assert restored == 1
    assert (workspace / "keep.txt").read_text(encoding="utf-8") == "local"
    assert (workspace / "nested" / "new.txt").read_bytes() == b"fresh"


@pytest.mark.asyncio
async def test_restore_refuses_keys_that_escape_the_workspace(
    tmp_path, fake_client: FakeClient
) -> None:
    workspace = tmp_path / "run"
    workspace.mkdir()
    prefix = workspace_prefix(workspace, "u1")
    fake_client.disk.objects = {f"{prefix}/../../escaped.txt": b"nope"}
    disk = ArchilWorkspaceDisk(ArchilDiskSettings(api_key="key-placeholder"))

    assert await disk.restore(workspace, user_id="u1") == 0
    assert not (tmp_path / "escaped.txt").exists()
    assert not (workspace.parent.parent / "escaped.txt").exists()


@pytest.mark.asyncio
async def test_a_failing_disk_never_raises_into_execution(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "run"
    workspace.mkdir()
    (workspace / "out.txt").write_text("x", encoding="utf-8")
    disk = ArchilWorkspaceDisk(ArchilDiskSettings(api_key="key-placeholder"))

    def _explode(self):
        raise RuntimeError("control plane unreachable")

    monkeypatch.setattr(ArchilWorkspaceDisk, "_build_client", _explode)

    assert await disk.save(workspace, user_id="u1") == 0
    assert await disk.restore(workspace, user_id="u1") == 0


@pytest.mark.asyncio
async def test_production_refuses_the_disk_until_the_provider_is_approved(
    tmp_path, fake_client: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "run"
    workspace.mkdir()
    (workspace / "out.txt").write_text("user content", encoding="utf-8")
    monkeypatch.setattr("deeptutor.services.security.egress.production_mode", lambda: True)
    monkeypatch.delenv("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", raising=False)
    disk = ArchilWorkspaceDisk(ArchilDiskSettings(api_key="key-placeholder"))

    # Deny-by-default: nothing leaves the process, and exec is unaffected.
    assert await disk.save(workspace, user_id="u1") == 0
    assert fake_client.disk.puts == []

    monkeypatch.setenv("DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS", "sandbox:archil")
    assert await disk.save(workspace, user_id="u1") == 1


@pytest.mark.asyncio
async def test_service_mirrors_the_workdir_around_each_execution(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    class RecordingDisk:
        async def restore(self, workdir, *, user_id=""):
            calls.append(("restore", str(workdir)))
            return 0

        async def save(self, workdir, *, user_id=""):
            calls.append(("save", str(workdir)))
            return 0

    monkeypatch.setattr(
        "deeptutor.services.sandbox.service.get_archil_workspace_disk",
        lambda: RecordingDisk(),
    )
    service = SandboxService(SandboxSettings(allow_subprocess=True))
    service._backend = RestrictedSubprocessBackend()
    workspace = tmp_path / "run"
    workspace.mkdir()

    result = await service.run(ExecRequest(command="echo hi", workdir=str(workspace)), user_id="u1")

    assert result.ok
    assert calls == [("restore", str(workspace)), ("save", str(workspace))]
