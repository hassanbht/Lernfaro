"""Testable clock abstraction for license verification.

License decisions (valid / expired / grace / not-yet-valid) all read time
through :class:`Clock`. Tests inject a :class:`FixedClock` so expiry and
renewal boundaries are deterministic without real waiting.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Clock:
    """A source of the current moment.

    Subclass or instantiate :class:`FixedClock` to freeze time in tests.
    """

    def now(self) -> datetime:
        return utc_now()


class FixedClock(Clock):
    """A clock pinned to one moment."""

    def __init__(self, moment: datetime | Any) -> None:
        if isinstance(moment, datetime):
            self._moment = moment
        else:
            self._moment = utc_now()

    def now(self) -> datetime:
        return self._moment


#: The process-wide clock. Production code reads ``license_clock.now()``; tests
#: may replace it with a :class:`FixedClock`.
license_clock: Clock = Clock()


__all__ = ["Clock", "FixedClock", "utc_now", "license_clock"]
