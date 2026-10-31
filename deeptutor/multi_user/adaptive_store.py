"""Durable adaptive-study recommendations for one learner account.

One JSON document per learner under ``<system>/adaptive`` — the same
lock-and-atomic-replace pattern as the guardian feedback inbox. A document
holds at most one *active* recommendation plus the history that explains it,
and the keys the learner dismissed. Nothing else is copied here: a record keeps
numeric evidence and identifiers, never an answer, a message or a document.

The service layer lives in :func:`refresh` because proposing the next activity
needs both the learning store and this record to be read consistently: an
active recommendation whose objective has since been mastered has to close
*before* the next one is written, or the learner sees two "next steps".

Records fail closed. An unreadable document raises instead of reading as empty,
so a persistence fault cannot be mistaken for "nothing recommended yet", and an
unknown status makes the record inert rather than active.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import threading
import time
from typing import Any, Callable
from uuid import uuid4

from deeptutor.services.file_io import atomic_write_text

from . import paths

ADAPTIVE_DIRNAME = "adaptive"

#: The only statuses that carry authority to be shown as the current advice.
ACTIVE_STATUSES: tuple[str, ...] = ("proposed", "presented", "accepted")
STATUSES: tuple[str, ...] = (
    "proposed",
    "presented",
    "accepted",
    "dismissed",
    "completed",
    "superseded",
    "expired",
)

#: How much evidence stands behind a record. The engine states this per
#: candidate and the learner interface reports it, so it is part of the stored
#: record rather than a transient detail: a reload must not silently upgrade a
#: tentative suggestion to a measured one. Anything else reads as the weaker
#: claim, because an unrecognised value has no evidence behind it.
CONFIDENCES: tuple[str, ...] = ("supported", "limited")

#: A dismissed activity stays dismissed for this long. The cooldown is what
#: stops the engine re-proposing the same thing on every page load, and it ends
#: on its own so a learner who dismissed because the timing was wrong is not
#: permanently locked out of their own evidence.
DISMISS_COOLDOWN_SECONDS = 48 * 3600
#: Advice nobody responded to is stale after a week; the learner's evidence has
#: usually moved by then, and a week-old "next step" is not the next step.
UNANSWERED_TTL_SECONDS = 7 * 24 * 3600

MAX_RECOMMENDATIONS = 50
MAX_DISMISSALS = 100

#: Numeric evidence a record may keep. A whitelist rather than a copy of the
#: candidate, so a future field cannot leak private content into storage.
_EVIDENCE_FIELDS: tuple[str, ...] = (
    "mastery",
    "threshold",
    "attempts",
    "incorrect_attempts",
    "learning_evidence",
    "open_errors",
    "due_reviews",
    "path_mastered",
    "path_objectives",
    "forgetting_risk",
)

_ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "presented": ("proposed",),
    "accepted": ("proposed", "presented"),
    "dismissed": ("proposed", "presented", "accepted"),
    "completed": ("proposed", "presented", "accepted"),
    "superseded": ("proposed", "presented", "accepted"),
    "expired": ("proposed", "presented", "accepted"),
}

_LOCK = threading.Lock()


class AdaptiveStorageError(RuntimeError):
    """The recommendation store could not be read or written safely."""


class TransitionError(ValueError):
    """A recommendation was asked to make a transition it cannot make."""


def adaptive_dir():
    # Resolved per call so a redirected system root (tests, re-homed runtime)
    # is honoured without a module reload.
    return paths.SYSTEM_ROOT / ADAPTIVE_DIRNAME


def adaptive_file(learner_user_id: str):
    safe = "".join(
        character for character in learner_user_id if character.isalnum() or character in "_-"
    )
    if not safe:
        raise ValueError("A learner account id is required")
    return adaptive_dir() / f"{safe}.json"


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, tz=timezone.utc).isoformat()


def _canonical_confidence(value: Any) -> str:
    text = str(value or "").strip()
    return text if text in CONFIDENCES else "limited"


def _canonical_params(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    cleaned: dict[str, Any] = {}
    for key, item in list(value.items())[:8]:
        if not isinstance(key, str) or len(key) > 40:
            continue
        if isinstance(item, bool):
            cleaned[key] = item
        elif isinstance(item, (int, float)):
            cleaned[key] = item
        elif isinstance(item, str):
            cleaned[key] = item[:120]
    return cleaned


def _canonical_evidence(value: Any) -> dict[str, float | int]:
    if not isinstance(value, dict):
        return {}
    cleaned: dict[str, float | int] = {}
    for key in _EVIDENCE_FIELDS:
        item = value.get(key)
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            continue
        cleaned[key] = item
    return cleaned


def _canonical_record(value: Any, learner_user_id: str) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    record_id = str(value.get("id") or "").strip()
    record_type = str(value.get("type") or "").strip()
    status = str(value.get("status") or "").strip()
    # An unreadable or unknown status is inert: never treat it as active advice.
    if not record_id or not record_type or status not in STATUSES:
        return None
    if str(value.get("learner_user_id") or "") != learner_user_id:
        # A record filed under someone else's document is corruption, not data.
        return None
    sources = value.get("sources")
    return {
        "id": record_id,
        "learner_user_id": learner_user_id,
        "policy_version": str(value.get("policy_version") or ""),
        "confidence": _canonical_confidence(value.get("confidence")),
        "status": status,
        "type": record_type,
        "action": str(value.get("action") or ""),
        "route_mode": str(value.get("route_mode") or ""),
        "path_id": str(value.get("path_id") or ""),
        "path_name": str(value.get("path_name") or ""),
        "module_id": str(value.get("module_id") or ""),
        "module_name": str(value.get("module_name") or ""),
        "kp_id": str(value.get("kp_id") or ""),
        "kp_name": str(value.get("kp_name") or ""),
        "reason_key": str(value.get("reason_key") or ""),
        "reason_params": _canonical_params(value.get("reason_params")),
        "sources": [str(item) for item in sources if isinstance(item, str)]
        if isinstance(sources, list)
        else [],
        "evidence": _canonical_evidence(value.get("evidence")),
        "created_at": str(value.get("created_at") or ""),
        "presented_at": str(value.get("presented_at") or "") or None,
        "responded_at": str(value.get("responded_at") or "") or None,
        "closed_at": str(value.get("closed_at") or "") or None,
        "outcome": value.get("outcome") if isinstance(value.get("outcome"), dict) else None,
    }


def _empty_doc(learner_user_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "learner_user_id": learner_user_id,
        "recommendations": [],
        "dismissals": [],
    }


def _load(learner_user_id: str) -> dict[str, Any]:
    path = adaptive_file(learner_user_id)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty_doc(learner_user_id)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AdaptiveStorageError("Study recommendations could not be read.") from exc
    if not isinstance(raw, dict):
        raise AdaptiveStorageError("Study recommendations could not be read.")
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in raw.get("recommendations") or []:
        record = _canonical_record(value, learner_user_id)
        if record is None or record["id"] in seen:
            continue
        seen.add(record["id"])
        records.append(record)
    dismissals: list[dict[str, Any]] = []
    for entry in raw.get("dismissals") or []:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "")
        at = entry.get("at")
        if not key or isinstance(at, bool) or not isinstance(at, (int, float)):
            continue
        dismissals.append({"key": key, "at": float(at)})
    return {
        "schema_version": 1,
        "learner_user_id": learner_user_id,
        "recommendations": records,
        "dismissals": dismissals,
    }


def _write(learner_user_id: str, doc: dict[str, Any]) -> None:
    try:
        adaptive_dir().mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            adaptive_file(learner_user_id), json.dumps(doc, indent=2, ensure_ascii=False)
        )
    except OSError as exc:
        raise AdaptiveStorageError("Study recommendations could not be saved.") from exc


def _transition(
    record: dict[str, Any],
    target: str,
    *,
    moment: float,
    outcome: dict[str, Any] | None = None,
) -> dict[str, Any]:
    allowed = _ALLOWED_TRANSITIONS.get(target)
    if allowed is None:
        raise TransitionError(f"Unknown recommendation status: {target}")
    if record["status"] == target:
        # Idempotent: two tabs presenting the same advice is not an error.
        return record
    if record["status"] not in allowed:
        raise TransitionError(
            f"A recommendation cannot move from {record['status']} to {target}."
        )
    record["status"] = target
    stamp = _iso(moment)
    if target == "presented":
        record["presented_at"] = record["presented_at"] or stamp
    elif target in ("accepted", "dismissed"):
        record["responded_at"] = stamp
    else:
        record["closed_at"] = stamp
    if outcome is not None:
        record["outcome"] = outcome
    return record


def _active_record(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    for record in records:
        if record["status"] in ACTIVE_STATUSES:
            return record
    return None


def _new_record(
    learner_user_id: str,
    candidate: dict[str, Any],
    *,
    moment: float,
) -> dict[str, Any]:
    return {
        "id": f"rec_{uuid4().hex}",
        "learner_user_id": learner_user_id,
        "policy_version": str(candidate.get("policy_version") or ""),
        "confidence": _canonical_confidence(candidate.get("confidence")),
        "status": "proposed",
        "type": str(candidate["type"]),
        "action": str(candidate.get("action") or ""),
        "route_mode": str(candidate.get("route_mode") or ""),
        "path_id": str(candidate.get("path_id") or ""),
        "path_name": str(candidate.get("path_name") or ""),
        "module_id": str(candidate.get("module_id") or ""),
        "module_name": str(candidate.get("module_name") or ""),
        "kp_id": str(candidate.get("kp_id") or ""),
        "kp_name": str(candidate.get("kp_name") or ""),
        "reason_key": str(candidate.get("reason_key") or ""),
        "reason_params": _canonical_params(candidate.get("reason_params")),
        "sources": [str(item) for item in candidate.get("sources") or []],
        "evidence": _canonical_evidence(candidate),
        "created_at": _iso(moment),
        "presented_at": None,
        "responded_at": None,
        "closed_at": None,
        "outcome": None,
    }


def _prune(doc: dict[str, Any], *, moment: float) -> None:
    records = doc["recommendations"]
    if len(records) > MAX_RECOMMENDATIONS:
        # Keep the newest, but never drop the record that is still active.
        active = _active_record(records)
        ordered = sorted(records, key=lambda item: item.get("created_at") or "", reverse=True)
        kept = [item for item in ordered[:MAX_RECOMMENDATIONS]]
        if active is not None and active not in kept:
            kept[-1] = active
        doc["recommendations"] = kept
    cutoff = moment - DISMISS_COOLDOWN_SECONDS
    dismissals = [entry for entry in doc["dismissals"] if entry["at"] >= cutoff]
    doc["dismissals"] = dismissals[-MAX_DISMISSALS:]


def active_recommendation(learner_user_id: str) -> dict[str, Any] | None:
    record = _active_record(_load(learner_user_id)["recommendations"])
    return deepcopy(record) if record is not None else None


def history(learner_user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Newest first, including the active one, for the learner's own history."""

    bounded = max(1, min(int(limit or 20), MAX_RECOMMENDATIONS))
    records = _load(learner_user_id)["recommendations"]
    ordered = sorted(records, key=lambda item: item.get("created_at") or "", reverse=True)
    return deepcopy(ordered[:bounded])


def _apply(
    learner_user_id: str, mutate: Callable[[dict[str, Any]], Any]
) -> Any:
    """Load, mutate and save one document under the store lock."""

    with _LOCK:
        doc = _load(learner_user_id)
        result = mutate(doc)
        _prune(doc, moment=time.time())
        _write(learner_user_id, doc)
        return result


def present(learner_user_id: str, recommendation_id: str) -> dict[str, Any]:
    """Record that the client received this advice. Idempotent."""

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        record = _require(doc, recommendation_id)
        _transition(record, "presented", moment=time.time())
        return record

    return deepcopy(_apply(learner_user_id, mutate))


def respond(learner_user_id: str, recommendation_id: str, action: str) -> dict[str, Any]:
    """Accept or dismiss the active advice. Nothing here touches learning data.

    Dismissal adds a suppression key so the same objective and the same kind of
    advice are not proposed again during the cooldown.
    """

    if action not in ("accepted", "dismissed"):
        raise TransitionError("Unsupported response.")

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        record = _require(doc, recommendation_id)
        moment = time.time()
        _transition(record, action, moment=moment)
        if action == "dismissed":
            key = "|".join(
                (
                    str(record.get("path_id") or ""),
                    str(record.get("kp_id") or ""),
                    str(record.get("type") or ""),
                )
            )
            doc["dismissals"] = [
                entry for entry in doc["dismissals"] if entry["key"] != key
            ] + [{"key": key, "at": moment}]
        return record

    return deepcopy(_apply(learner_user_id, mutate))


def _require(doc: dict[str, Any], recommendation_id: str) -> dict[str, Any]:
    for record in doc["recommendations"]:
        if record["id"] == recommendation_id:
            return record
    raise LookupError("Recommendation not found")


def refresh(learner_user_id: str, *, now: float | None = None) -> dict[str, Any]:
    """The learner's current advice, created or re-evaluated from evidence.

    Called inside the learner's identity context: the learning store must
    already resolve to their workspace. Never writes to the learning store.
    """

    from deeptutor.learning import adaptive as engine

    moment = time.time() if now is None else now
    try:
        collected = engine.collect_paths(now=moment)
    except Exception:
        collected = {"paths": [], "unavailable": ["mastery"], "path_count": 0}

    paths = collected.get("paths") or []
    finished_paths = list(collected.get("finished_paths") or [])
    # A finished path recommends nothing, but it is still the evidence that a
    # previous recommendation was achieved and how far the objective moved.
    state_paths = [*paths, *finished_paths]
    unavailable = list(collected.get("unavailable") or [])
    finished = int(collected.get("finished") or 0)

    with _LOCK:
        doc = _load(learner_user_id)
        active = _active_record(doc["recommendations"])

        if active is not None:
            created_at = _epoch(active.get("created_at"))
            if engine.achieved(active, state_paths):
                _transition(
                    active,
                    "completed",
                    moment=moment,
                    outcome=engine.outcome_for(active, state_paths),
                )
                active = None
            elif created_at is not None and moment - created_at > UNANSWERED_TTL_SECONDS:
                _transition(active, "expired", moment=moment)
                active = None

        suppressed = {
            entry["key"]
            for entry in doc["dismissals"]
            if entry["at"] >= moment - DISMISS_COOLDOWN_SECONDS
        }
        decision = engine.decide(
            paths, unavailable=unavailable, dismissed=suppressed, finished=finished
        )
        candidate = decision.get("candidate")

        if active is not None and candidate is not None and _same_target(active, candidate):
            # Same advice on fresher evidence: keep one record, do not re-prompt.
            _adopt_evidence(active, candidate)
            # Only a fresh proposal becomes "presented". Advice the learner has
            # already accepted keeps that status: re-marking it presented is not
            # a legal transition, and on this path it used to raise on every
            # refresh after the learner pressed Start — a permanent 500 on the
            # study-plan page for the one action the page exists to offer.
            if active["status"] == "proposed":
                _transition(active, "presented", moment=moment)
            _prune(doc, moment=moment)
            _write(learner_user_id, doc)
            return _response(doc, decision, current=active)

        if active is not None:
            _transition(
                active,
                "superseded",
                moment=moment,
                outcome=engine.outcome_for(active, state_paths),
            )

        if decision.get("state") != engine.STATE_ACTIVE or candidate is None:
            _prune(doc, moment=moment)
            _write(learner_user_id, doc)
            return _response(doc, decision, current=None)

        record = _new_record(
            learner_user_id,
            {**candidate, "policy_version": engine.POLICY_VERSION},
            moment=moment,
        )
        doc["recommendations"].append(record)
        _transition(record, "presented", moment=moment)
        _prune(doc, moment=moment)
        _write(learner_user_id, doc)
        recommendation = _response(doc, decision, current=record)
        recommendation["recommendation"] = deepcopy(record)
        return recommendation


def _epoch(value: Any) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _same_target(record: dict[str, Any], candidate: dict[str, Any]) -> bool:
    return (
        record["type"] == str(candidate.get("type") or "")
        and record["path_id"] == str(candidate.get("path_id") or "")
        and record["kp_id"] == str(candidate.get("kp_id") or "")
    )


def _adopt_evidence(record: dict[str, Any], candidate: dict[str, Any]) -> None:
    record["evidence"] = _canonical_evidence(candidate)
    # Fresh evidence can change the strength of the claim in either direction.
    if candidate.get("confidence"):
        record["confidence"] = _canonical_confidence(candidate.get("confidence"))
    record["reason_key"] = str(candidate.get("reason_key") or record["reason_key"])
    record["reason_params"] = _canonical_params(candidate.get("reason_params"))
    record["path_name"] = str(candidate.get("path_name") or record["path_name"])
    record["kp_name"] = str(candidate.get("kp_name") or record["kp_name"])


def _response(
    doc: dict[str, Any], decision: dict[str, Any], *, current: dict[str, Any] | None
) -> dict[str, Any]:
    return {
        "state": decision.get("state"),
        "policy_version": decision.get("policy_version", ""),
        "recommendation": deepcopy(current) if current is not None else None,
        "reason_key": decision.get("reason_key", ""),
        "reason_params": _canonical_params(decision.get("reason_params")),
        "unavailable": list(decision.get("unavailable") or []),
        "suppressed": int(decision.get("suppressed") or 0),
        "generated_at": _iso(time.time()),
    }


def delete_adaptive_for_user(user_id: str) -> None:
    """Remove a deleted account's recommendations; nothing here outlives it."""

    with _LOCK:
        try:
            adaptive_file(user_id).unlink()
        except FileNotFoundError:
            return
        except OSError:
            return


__all__ = [
    "ACTIVE_STATUSES",
    "ADAPTIVE_DIRNAME",
    "AdaptiveStorageError",
    "DISMISS_COOLDOWN_SECONDS",
    "MAX_RECOMMENDATIONS",
    "STATUSES",
    "TransitionError",
    "active_recommendation",
    "adaptive_dir",
    "adaptive_file",
    "delete_adaptive_for_user",
    "history",
    "present",
    "refresh",
    "respond",
]
