"""Per-account cache for narration that was genuinely produced.

Narration is the expensive, slow half of a lesson and the same scene is spoken
again whenever a job is retried, re-approved or re-rendered. Caching it is worth
doing; doing it carelessly leaks more than it saves.

The rules this module enforces:

* **The key is the request, hashed.** :meth:`NarrationRequest.cache_key` is a
  SHA-256 over the canonical text, voice, locale, provider, model version,
  output format and prosody. Change any of them and the key changes, so a
  provider upgrade or a different voice can never be served stale audio.
* **The cache is account-scoped.** Entries live under the owning account's
  workspace. There is deliberately no shared pool: a global cache would let one
  account learn, by timing a hit, whether another account had submitted a
  particular passage.
* **A record is not the audio.** Every hit re-checks that the file exists, has
  the recorded length and still hashes to the recorded digest. A truncated or
  swapped file is treated as a miss and removed, so a corrupted entry degrades
  to a new request instead of a broken video.
* **Nothing logs the text.** A cache hit is traced by key prefix and character
  count only.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import time
from typing import Any

logger = logging.getLogger(__name__)

#: Directory inside the account workspace.
CACHE_DIRNAME = "narration-cache"
#: Bumped when the on-disk record shape changes; older records are ignored.
RECORD_VERSION = 1
#: A record older than this is not reused: the provider's model may have moved on.
DEFAULT_MAX_AGE_SECONDS = 90 * 24 * 60 * 60


class NarrationCacheError(RuntimeError):
    """The cache could not be read or written."""


def account_cache_root(user_id: str) -> Path:
    """The cache root for one account, inside that account's own workspace.

    Resolved the same way the video store resolves its artifact directory, so a
    re-homed runtime and a test-redirected system root are both honoured.
    """

    from deeptutor.multi_user import paths
    from deeptutor.multi_user.models import LOCAL_ADMIN_ID

    scope = paths.scope_for_user(user_id, is_admin=user_id == LOCAL_ADMIN_ID)
    return scope.root / "user" / "workspace" / CACHE_DIRNAME


@dataclass(frozen=True, slots=True)
class CachedNarration:
    """One validated cache entry."""

    key: str
    audio: bytes
    record: dict[str, Any]

    @property
    def duration_seconds(self) -> float | None:
        value = self.record.get("duration_seconds")
        return None if value is None else float(value)

    @property
    def sha256(self) -> str:
        return str(self.record.get("sha256") or "")


class NarrationCache:
    """A filesystem cache addressed by ``sha256(request)``."""

    def __init__(self, root: Path, *, max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS) -> None:
        self.root = Path(root)
        self.max_age_seconds = int(max_age_seconds)

    # -- paths ------------------------------------------------------------

    def _entry_dir(self, key: str) -> Path:
        # Two levels of fan-out keeps a long-lived account's directory small
        # enough to list, without turning the key into a nested path.
        return self.root / key[:2] / key

    def path_for(self, key: str) -> Path:
        return self._entry_dir(key) / "audio.bin"

    # -- reads ------------------------------------------------------------

    def lookup(self, key: str, *, now: float | None = None) -> CachedNarration | None:
        """A validated entry, or ``None``. Never raises on a bad entry."""

        directory = self._entry_dir(key)
        record_path = directory / "record.json"
        audio_path = directory / "audio.bin"
        try:
            raw = json.loads(record_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
            return None
        if not isinstance(raw, dict) or raw.get("version") != RECORD_VERSION:
            return None
        if str(raw.get("key") or "") != key:
            return None
        moment = time.time() if now is None else float(now)
        created = float(raw.get("created_at") or 0.0)
        if created <= 0 or moment - created > self.max_age_seconds:
            self._discard(directory)
            return None
        try:
            audio = audio_path.read_bytes()
        except OSError:
            self._discard(directory)
            return None
        if not audio or len(audio) != int(raw.get("size_bytes") or -1):
            self._discard(directory)
            return None
        digest = hashlib.sha256(audio).hexdigest()
        if digest != str(raw.get("sha256") or ""):
            # The bytes are not the bytes that were recorded: a partial write or
            # an outside edit. Removing it is the only safe response.
            self._discard(directory)
            return None
        return CachedNarration(key=key, audio=audio, record=raw)

    # -- writes -----------------------------------------------------------

    def store(
        self,
        key: str,
        *,
        audio: bytes,
        metadata: dict[str, Any],
        now: float | None = None,
    ) -> CachedNarration:
        """Persist one entry atomically and return it."""

        if not audio:
            raise NarrationCacheError("Refusing to cache an empty audio file.")
        directory = self._entry_dir(key)
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise NarrationCacheError("The narration cache could not be created.") from exc
        record = {
            "version": RECORD_VERSION,
            "key": key,
            "sha256": hashlib.sha256(audio).hexdigest(),
            "size_bytes": len(audio),
            "created_at": time.time() if now is None else float(now),
            **{name: value for name, value in metadata.items() if _is_scalar(value)},
        }
        audio_tmp = directory / ".audio.tmp"
        record_tmp = directory / ".record.tmp"
        try:
            audio_tmp.write_bytes(audio)
            record_tmp.write_text(
                json.dumps(record, ensure_ascii=False, sort_keys=True), encoding="utf-8"
            )
            os.replace(audio_tmp, directory / "audio.bin")
            os.replace(record_tmp, directory / "record.json")
        except OSError as exc:
            for leftover in (audio_tmp, record_tmp):
                try:
                    leftover.unlink()
                except OSError:
                    pass
            raise NarrationCacheError("The narration cache could not be written.") from exc
        return CachedNarration(key=key, audio=audio, record=record)

    # -- maintenance ------------------------------------------------------

    def _discard(self, directory: Path) -> None:
        try:
            shutil.rmtree(directory)
        except OSError:
            pass

    def invalidate(self, key: str) -> bool:
        """Drop one entry. Returns whether something was removed."""

        directory = self._entry_dir(key)
        existed = directory.exists()
        self._discard(directory)
        return existed

    def purge(self) -> int:
        """Remove every entry for this account. Returns the entry count."""

        if not self.root.exists():
            return 0
        count = sum(1 for _ in self.root.glob("*/*/record.json"))
        self._discard(self.root)
        return count

    def stats(self) -> dict[str, Any]:
        """Counts and bytes, for an operator page. Never includes text."""

        entries = 0
        total = 0
        if self.root.exists():
            for record in self.root.glob("*/*/record.json"):
                entries += 1
                try:
                    total += int(
                        json.loads(record.read_text(encoding="utf-8")).get("size_bytes") or 0
                    )
                except (OSError, ValueError):
                    continue
        return {"entries": entries, "bytes": total, "root_scoped": True}


def _is_scalar(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool)) or value is None


__all__ = [
    "CACHE_DIRNAME",
    "DEFAULT_MAX_AGE_SECONDS",
    "RECORD_VERSION",
    "CachedNarration",
    "NarrationCache",
    "NarrationCacheError",
    "account_cache_root",
]
