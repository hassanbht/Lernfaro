"""Durable sandbox workspaces on an Archil disk.

A sandbox execution writes into a workspace directory that belongs to the turn.
Point DeepTutor at an Archil disk and that directory is mirrored there, so a
file one run produced is still present when the next run opens the same
workspace. Nothing else in the sandbox changes: execution still goes through the
configured backend and its isolation policy.

Configuration is process-environment only (never ``data/user/settings``)::

    ARCHIL_API_KEY=key-...                        # required; enables persistence
    ARCHIL_REGION=aws-us-east-1                   # optional; the key's region
    ARCHIL_DISK_ID=dsk-...                        # optional; adopt this disk
    ARCHIL_DISK_NAME=deeptutor-sandbox-workspaces # optional; disk to adopt/create

``ARCHIL_API_KEY`` is an account-level API key and is **not** a disk mount token.
It is read from the environment at call time, kept out of ``repr``, never logged
and never written to a settings file. Without the key — or without the optional
``archil`` package (``pip install deeptutor[archil]``) — persistence is off and
execution is unaffected.

Object keys are ``sandboxes/<user>/<workspace>-<path digest>/<relative path>``,
so two users, or two workspace directories of one user, never share keys. Uploads
are gated by :func:`~deeptutor.services.security.egress.require_provider` because
a workspace holds user-derived files.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import logging
import mimetypes
import os
from pathlib import Path
import re
from typing import Any

from deeptutor.services.sandbox.artifacts import _visible_files

try:  # Optional dependency: `pip install deeptutor[archil]`.
    import archil
except ImportError:  # pragma: no cover - exercised by the absent-extra path
    archil = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

API_KEY_ENV = "ARCHIL_API_KEY"
REGION_ENV = "ARCHIL_REGION"
DISK_ID_ENV = "ARCHIL_DISK_ID"
DISK_NAME_ENV = "ARCHIL_DISK_NAME"

#: Region identifiers Archil accepts. Anything else is a configuration error the
#: SDK rejects loudly, so the value is passed through rather than rewritten.
DEFAULT_REGION = "aws-us-east-1"
DEFAULT_DISK_NAME = "deeptutor-sandbox-workspaces"
KEY_PREFIX = "sandboxes"

#: Keep a single sync bounded: a workspace is a turn's scratch area, not a data
#: store. Larger files stay run-local instead of being pushed to the disk.
MAX_FILES = 200
MAX_FILE_BYTES = 16 * 1024 * 1024

_SAFE_SEGMENT = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class ArchilDiskSettings:
    """Environment-derived Archil configuration; ``api_key`` is never printed."""

    api_key: str = field(default="", repr=False)
    region: str = DEFAULT_REGION
    disk_id: str = ""
    disk_name: str = DEFAULT_DISK_NAME

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "ArchilDiskSettings":
        source = os.environ if environ is None else environ
        return cls(
            api_key=str(source.get(API_KEY_ENV, "") or "").strip(),
            region=str(source.get(REGION_ENV, "") or "").strip() or DEFAULT_REGION,
            disk_id=str(source.get(DISK_ID_ENV, "") or "").strip(),
            disk_name=str(source.get(DISK_NAME_ENV, "") or "").strip() or DEFAULT_DISK_NAME,
        )


def _key_segment(value: str) -> str:
    """A safe object-key segment for *value* (never empty, ``.``/``..`` free)."""

    raw = str(value or "").strip()
    cleaned = _SAFE_SEGMENT.sub("-", raw).strip("-.")
    if cleaned and cleaned == raw and len(cleaned) <= 64:
        return cleaned
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"{cleaned[:48]}-{digest}" if cleaned else f"w-{digest}"


def workspace_prefix(workdir: str | Path, user_id: str = "") -> str:
    """Object-key prefix that mirrors *workdir* for *user_id*.

    The workspace segment carries a digest of the resolved directory path, so two
    workspaces that happen to share a name (two sessions called ``run``) keep
    separate keys, while the same workspace keeps the same prefix on every run.
    """

    path = Path(workdir).expanduser()
    try:
        resolved = str(path.resolve())
    except OSError:
        resolved = str(path.absolute())
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:8]
    name = _key_segment(path.name or "workspace")
    return f"{KEY_PREFIX}/{_key_segment(user_id or 'anonymous')}/{name}-{digest}"


def _relative_target(root: Path, relative: str) -> Path | None:
    """Where a disk key lands under *root*, or ``None`` if it escapes it."""

    base = root.resolve()
    candidate = (base / relative).resolve()
    if candidate == base or base not in candidate.parents:
        return None
    return candidate


class ArchilWorkspaceDisk:
    """Mirror sandbox workspace directories on one Archil disk."""

    def __init__(self, settings: ArchilDiskSettings) -> None:
        self._settings = settings
        self._client: Any = None
        self._disk: Any = None
        self._lock = asyncio.Lock()

    @property
    def settings(self) -> ArchilDiskSettings:
        return self._settings

    def _build_client(self) -> Any:
        if archil is None:
            raise RuntimeError(
                "The archil package is not installed; run `pip install deeptutor[archil]`."
            )
        return archil.Archil(api_key=self._settings.api_key, region=self._settings.region)

    async def _open_disk(self) -> Any:
        """The configured disk, adopted by name or created on first use."""

        if self._disk is not None:
            return self._disk
        async with self._lock:
            if self._disk is None:
                client = self._client or self._build_client()
                self._client = client
                if self._settings.disk_id:
                    disk = await client.disks.get.aio(self._settings.disk_id)
                else:
                    found = await client.disks.list.aio(name=self._settings.disk_name)
                    if found:
                        disk = found[0]
                    else:
                        created = await client.disks.create.aio(name=self._settings.disk_name)
                        disk = created.disk
                self._disk = disk
                # The disk token returned on creation is a mount credential; it is
                # deliberately never logged or retained here.
                logger.info("Sandbox workspaces persist on Archil disk %s", disk.id)
        return self._disk

    async def restore(self, workdir: str | Path, *, user_id: str = "") -> int:
        """Write disk files missing from *workdir*; ``0`` when disabled or failed.

        Local files always win: restore only fills gaps, so it can run before
        every execution without reverting what a previous run wrote.
        """

        root = Path(workdir).expanduser()
        prefix = workspace_prefix(root, user_id)
        try:
            _require_egress()
            disk = await self._open_disk()
            listing = await disk.list_objects.aio(prefix + "/", recursive=True, limit=MAX_FILES)
            restored = 0
            for item in listing.objects:
                relative = str(item.key)[len(prefix) + 1 :]
                if not relative or relative.endswith("/"):
                    continue
                target = _relative_target(root, relative)
                if target is None or target.exists() or int(item.size) > MAX_FILE_BYTES:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(await disk.get_object.aio(item.key))
                restored += 1
            if restored:
                logger.info("Restored %d file(s) from Archil disk %s", restored, disk.id)
            return restored
        except Exception as exc:
            logger.warning("Archil workspace restore skipped: %s", exc)
            return 0

    async def save(self, workdir: str | Path, *, user_id: str = "") -> int:
        """Upload visible files of *workdir* to the disk; count of uploads.

        A file whose recorded size already matches its object is not re-uploaded,
        which keeps a run that only reads the workspace cheap.
        """

        root = Path(workdir).expanduser()
        if not root.is_dir():
            return 0
        files = list(_visible_files(root))[:MAX_FILES]
        if not files:
            return 0
        prefix = workspace_prefix(root, user_id)
        try:
            _require_egress()
            disk = await self._open_disk()
            listing = await disk.list_objects.aio(prefix + "/", recursive=True, limit=MAX_FILES)
            sizes = {str(item.key): int(item.size) for item in listing.objects}
            saved = 0
            for path in files:
                try:
                    size = path.stat().st_size
                    relative = path.relative_to(root).as_posix()
                except (OSError, ValueError):
                    continue
                if size > MAX_FILE_BYTES or sizes.get(f"{prefix}/{relative}") == size:
                    continue
                data = path.read_bytes()
                await disk.put_object.aio(
                    f"{prefix}/{relative}",
                    data,
                    mimetypes.guess_type(path.name)[0],
                )
                saved += 1
            if saved:
                logger.info("Saved %d file(s) to Archil disk %s", saved, disk.id)
            return saved
        except Exception as exc:
            logger.warning("Archil workspace save skipped: %s", exc)
            return 0


def _require_egress() -> None:
    """A workspace holds user-derived files, so the disk is a gated provider."""

    from deeptutor.services.security.egress import provider_id, require_provider

    require_provider(provider_id("sandbox", "archil"))


_workspace_disk: ArchilWorkspaceDisk | None = None


def get_archil_workspace_disk() -> ArchilWorkspaceDisk | None:
    """The configured disk mirror, or ``None`` when Archil is not configured.

    ``None`` is the normal case: no API key, or the optional package missing.
    """

    global _workspace_disk
    if _workspace_disk is not None:
        return _workspace_disk
    settings = ArchilDiskSettings.from_env()
    if not settings.enabled:
        return None
    if archil is None:
        logger.warning(
            "ARCHIL_API_KEY is set but the archil package is missing; "
            "sandbox workspaces stay run-local. Run `pip install deeptutor[archil]`."
        )
        return None
    _workspace_disk = ArchilWorkspaceDisk(settings)
    return _workspace_disk


def reset_archil_workspace_disk() -> None:
    """Drop the cached mirror (tests / configuration reloads)."""

    global _workspace_disk
    _workspace_disk = None


__all__ = [
    "API_KEY_ENV",
    "ArchilDiskSettings",
    "ArchilWorkspaceDisk",
    "DISK_ID_ENV",
    "DISK_NAME_ENV",
    "REGION_ENV",
    "get_archil_workspace_disk",
    "reset_archil_workspace_disk",
    "workspace_prefix",
]
