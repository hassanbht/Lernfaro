"""Learner progress as a guardian may see it.

The boundary this module draws is deliberate and narrow: counts, status and
timestamps of the learner's *own* learning state — never conversation titles or
message text, never journal notes, never uploaded material contents. A guardian
relationship is not a reading window into the learner's schoolwork.

Every section is read independently. A source that cannot be read is reported in
``unavailable`` and its metric is omitted, because a missing record and a zero
are different facts and a dashboard must not turn one into the other.

Callers must run this inside the learner's identity context
(:func:`deeptutor.multi_user.paths.user_context`); every store below resolves
its path from the active scope, which is what keeps one learner's data from
appearing in another's dashboard.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import time
from typing import Any

#: How many recent sessions are examined for the activity metric. The count is
#: reported as a window, not as an exact lifetime total.
SESSION_WINDOW = 200
#: Mastery paths are summarised; a learner with more than this many active
#: topics sees the most recently touched ones plus a truncation flag.
MASTERY_TOPIC_LIMIT = 20


def _as_epoch(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        # Millisecond timestamps appear in imported records.
        return number / 1000.0 if number > 1e11 else number
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _iso(value: float | None) -> str | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


async def _sessions() -> dict[str, Any]:
    from deeptutor.services.session import get_session_store

    store = get_session_store()
    rows = await store.list_sessions(limit=SESSION_WINDOW)
    now = time.time()
    week_ago = now - 7 * 24 * 60 * 60
    stamps = [stamp for stamp in (_as_epoch(row.get("updated_at")) for row in rows) if stamp]
    return {
        "recent_count": len(rows),
        "recent_window": SESSION_WINDOW,
        "truncated": len(rows) >= SESSION_WINDOW,
        "active_last_7_days": sum(1 for stamp in stamps if stamp >= week_ago),
        "last_active_at": _iso(max(stamps)) if stamps else None,
    }


def _mastery() -> dict[str, Any]:
    from deeptutor.learning import policy as learning_policy
    from deeptutor.learning.storage import LearningStore

    store = LearningStore()
    snapshots = store.list_topic_snapshots(status="active")
    topics: list[dict[str, Any]] = []
    for progress, _topic, session_count, _interaction in snapshots[:MASTERY_TOPIC_LIMIT]:
        summary = learning_policy.map_summary(progress)
        counts = summary.get("counts") or {}
        topics.append(
            {
                "path_id": progress.book_id,
                "name": summary.get("name") or "",
                "mastered": int(counts.get("mastered") or 0),
                "learning": int(counts.get("learning") or 0),
                "not_started": int(counts.get("new") or 0),
                "total": int(counts.get("total") or 0),
                "complete": bool(summary.get("complete")),
                "due_reviews": int(summary.get("due_reviews") or 0),
                "session_count": int(session_count or 0),
                "updated_at": _iso(_as_epoch(progress.updated_at)),
            }
        )
    return {
        "topics": topics,
        "topic_count": len(snapshots),
        "truncated": len(snapshots) > MASTERY_TOPIC_LIMIT,
    }


def _journal() -> dict[str, Any]:
    from deeptutor.services.learning_journal import get_learning_journal_store

    journal = get_learning_journal_store().load()
    # Only the mission heading and its level: the learner's stated reason and
    # their saved insights stay private to them.
    return {
        "mission_topic": journal.mission.topic,
        "mission_level": journal.mission.level,
        "has_session_note": not journal.last_session.is_empty(),
        "insight_count": len(journal.records),
        "updated_at": journal.updated_at or None,
    }


async def collect_progress() -> dict[str, Any]:
    """Read the active account's learning state. Never raises for a bad source."""
    result: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "unavailable": [],
    }
    try:
        result["sessions"] = await _sessions()
    except Exception:
        result["unavailable"].append("sessions")
    try:
        result["mastery"] = _mastery()
    except Exception:
        result["unavailable"].append("mastery")
    try:
        result["journal"] = _journal()
    except Exception:
        result["unavailable"].append("journal")
    return result


def activity_period_label(now: datetime | None = None) -> str:
    """The exact window the activity metric covers, for the UI to state."""
    end = now or datetime.now(timezone.utc)
    start = end - timedelta(days=7)
    return f"{start.date().isoformat()}..{end.date().isoformat()}"


__all__ = [
    "MASTERY_TOPIC_LIMIT",
    "SESSION_WINDOW",
    "activity_period_label",
    "collect_progress",
]
