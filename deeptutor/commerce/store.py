"""Persistence for entitlement records.

One JSON document per account, written atomically under a cross-process lock —
the same durability model the account record itself uses
(``deeptutor.multi_user.identity``) and the same lock discipline grants use
(``deeptutor.multi_user.grants``). The record is keyed by the account's stable
id, so renaming an account or changing an e-mail address cannot detach it.

Reads never guess: a file that exists but cannot be parsed raises
:class:`EntitlementStorageError`. Callers that gate a paid feature must fail
closed on that error rather than treating it as "no entitlement".
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import sys
import threading
from typing import Callable, Iterable, Iterator

from deeptutor.services.file_io import atomic_write_text

from .models import Entitlement, EntitlementStorageError
from .paths import USER_ID_RE, entitlements_dir, ensure_dirs, entitlement_path

DOCUMENT_VERSION = 1
#: A sanity bound, not a business rule: an account cannot accumulate an
#: unbounded entitlement history through repeated admin/provider writes.
MAX_ENTITLEMENTS_PER_ACCOUNT = 200

_THREAD_LOCKS: dict[Path, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


@contextmanager
def _write_lock(path: Path) -> Iterator[None]:
    """Serialize cooperative writers within and across processes.

    Mirrors ``multi_user.grants._grant_write_lock``: an OS file lock covers a
    second worker process, the thread lock covers this one.
    """
    with _THREAD_LOCKS_GUARD:
        thread_lock = _THREAD_LOCKS.setdefault(path, threading.Lock())
    with thread_lock:
        lock_path = path.with_name(f".{path.name}.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+b") as handle:
            handle.seek(0, 2)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            if sys.platform == "win32":  # pragma: no cover - platform specific
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:  # pragma: no cover - platform specific
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:  # pragma: no cover - platform specific
                handle.seek(0)
                if sys.platform == "win32":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _decode(user_id: str, text: str) -> list[Entitlement]:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise EntitlementStorageError(
            f"Entitlement records for account {user_id} are not valid JSON"
        ) from exc
    if not isinstance(document, dict):
        raise EntitlementStorageError(
            f"Entitlement records for account {user_id} must be a JSON object"
        )
    stored_user = str(document.get("user_id") or "")
    if stored_user and stored_user != user_id:
        raise EntitlementStorageError(
            f"Entitlement records for account {user_id} are stored under another account"
        )
    raw_records = document.get("entitlements")
    if raw_records is None:
        return []
    if not isinstance(raw_records, list):
        raise EntitlementStorageError(
            f"Entitlement records for account {user_id} must be a list"
        )
    return [Entitlement.from_record(record, expected_user_id=user_id) for record in raw_records]


def _encode(user_id: str, entitlements: Iterable[Entitlement]) -> str:
    document = {
        "version": DOCUMENT_VERSION,
        "user_id": user_id,
        "entitlements": [entitlement.to_record() for entitlement in entitlements],
    }
    return json.dumps(document, indent=2, ensure_ascii=False)


def read_entitlements(user_id: str) -> list[Entitlement]:
    if not USER_ID_RE.match(str(user_id or "")):
        raise EntitlementStorageError(f"Unsafe account id: {user_id!r}")
    path = entitlement_path(user_id)
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise EntitlementStorageError(
            f"Entitlement records for account {user_id} cannot be read"
        ) from exc
    return _decode(user_id, text)


def write_entitlements(user_id: str, entitlements: list[Entitlement]) -> list[Entitlement]:
    if len(entitlements) > MAX_ENTITLEMENTS_PER_ACCOUNT:
        raise EntitlementStorageError(
            f"Account {user_id} already has the maximum {MAX_ENTITLEMENTS_PER_ACCOUNT} records"
        )
    ensure_dirs()
    path = entitlement_path(user_id)
    text = _encode(user_id, entitlements)
    with _write_lock(path):
        atomic_write_text(path, text)
    return entitlements


def mutate_entitlements(
    user_id: str,
    mutate: Callable[[list[Entitlement]], list[Entitlement]],
) -> list[Entitlement]:
    """Read-modify-write one account's records atomically.

    The callback runs inside the cross-process lock, so two concurrent admin or
    provider writers cannot both read the same "before" state and drop each
    other's record. A callback that raises writes nothing.
    """
    if not USER_ID_RE.match(str(user_id or "")):
        raise EntitlementStorageError(f"Unsafe account id: {user_id!r}")
    ensure_dirs()
    path = entitlement_path(user_id)
    with _write_lock(path):
        current = _decode(user_id, path.read_text(encoding="utf-8")) if path.exists() else []
        updated = mutate(list(current))
        if len(updated) > MAX_ENTITLEMENTS_PER_ACCOUNT:
            raise EntitlementStorageError(
                f"Account {user_id} would exceed {MAX_ENTITLEMENTS_PER_ACCOUNT} records"
            )
        atomic_write_text(path, _encode(user_id, updated))
    return updated


def stored_account_ids() -> list[str]:
    """Account ids that have an entitlement document, newest directory entry last."""
    directory = entitlements_dir()
    if not directory.exists():
        return []
    ids: list[str] = []
    for entry in sorted(directory.glob("*.json")):
        account_id = entry.stem
        if USER_ID_RE.match(account_id):
            ids.append(account_id)
    return ids
