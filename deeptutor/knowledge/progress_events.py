"""Application ports used by knowledge indexing to report live progress.

The knowledge domain owns progress facts but knows nothing about FastAPI,
WebSockets, or the API task-stream implementation.  API adapters install the
two callables for the lifetime of a server process; CLI/SDK use the no-op
defaults.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

ProgressBroadcast = Callable[[str, dict[str, Any]], Awaitable[None]]
TaskEventEmitter = Callable[[str, str, dict[str, Any]], None]

_broadcast: ProgressBroadcast | None = None
_emit_task_event: TaskEventEmitter | None = None


def install_progress_ports(
    *,
    broadcast: ProgressBroadcast | None,
    emit_task_event: TaskEventEmitter | None,
) -> None:
    global _broadcast, _emit_task_event
    _broadcast = broadcast
    _emit_task_event = emit_task_event


def progress_channel(base_dir: str | Path, kb_name: str) -> str:
    """Broadcast channel of one KB inside one account's catalog.

    A bare KB name is not a safe key: two accounts can each own a KB called
    "notes", and a shared name channel would deliver one's progress to the other.
    """
    return f"{Path(base_dir).resolve()}::{kb_name}"


async def broadcast_progress(kb_name: str, progress: dict[str, Any]) -> None:
    if _broadcast is not None:
        await _broadcast(kb_name, progress)


def emit_task_progress(task_id: str, progress: dict[str, Any]) -> None:
    if _emit_task_event is not None:
        _emit_task_event(task_id, "progress", progress)


__all__ = [
    "broadcast_progress",
    "emit_task_progress",
    "install_progress_ports",
    "progress_channel",
]
