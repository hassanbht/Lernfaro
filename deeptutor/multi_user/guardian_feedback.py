"""Educational notes one guardian sends to one learner.

Feedback is deliberately a record, not a message thread: it has no attachments,
no delivery channel and no path into the learner's scores, mastery records or
conversation history. Creating one requires an active guardian relationship at
the call site (the router checks the scope), and the stored record carries the
guardian id so one guardian can never edit or delete another's note.

Storage is one JSON document per learner under ``<system>/guardian_feedback``,
written through the same lock-and-atomic-replace pattern as the other account
records. A learner reading their inbox and a guardian writing a note therefore
serialise on the same file: no lost update, no partially written document.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import threading
from typing import Any
import unicodedata
from uuid import uuid4

from deeptutor.services.file_io import atomic_write_text

from . import paths

FEEDBACK_DIRNAME = "guardian_feedback"
MAX_MESSAGE_LENGTH = 2000
#: A structured request names one learning path and nothing else. Free-form
#: text is never parsed into a signal: the adaptive engine may read these two
#: fields, and it cannot read the note's prose as an instruction.
KIND_NOTE = "note"
KIND_PRACTICE_FOCUS = "practice_focus"
MAX_FOCUS_PATH_LENGTH = 128
#: Bounds one learner's inbox so a compromised account cannot grow it without
#: limit. Oldest acknowledged notes are not silently rewritten; creation just
#: stops working once the ceiling is reached, and the caller says so.
MAX_RECORDS_PER_LEARNER = 200

_FEEDBACK_WRITE_LOCK = threading.Lock()


class FeedbackStorageError(RuntimeError):
    """The feedback store could not be read or written safely."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def feedback_dir():
    # Resolved per call so a redirected system root (tests, re-homed runtime)
    # is honoured without a module reload.
    return paths.SYSTEM_ROOT / FEEDBACK_DIRNAME


def feedback_file(learner_user_id: str):
    safe = "".join(
        character for character in learner_user_id if character.isalnum() or character in "_-"
    )
    if not safe:
        raise ValueError("A learner account id is required")
    return feedback_dir() / f"{safe}.json"


def _clean_message(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Feedback must be text.")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError("Feedback cannot be empty.")
    if len(text) > MAX_MESSAGE_LENGTH:
        raise ValueError(f"Feedback must be at most {MAX_MESSAGE_LENGTH} characters.")
    for character in text:
        if character in "\n\t":
            continue
        if unicodedata.category(character).startswith("C"):
            raise ValueError("Feedback contains unsupported characters.")
    return text


def _clean_focus_path(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > MAX_FOCUS_PATH_LENGTH:
        raise ValueError("The selected learning path is not valid.")
    if not all(character.isalnum() or character in "_-" for character in text):
        raise ValueError("The selected learning path is not valid.")
    return text


def _canonical(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    feedback_id = str(value.get("id") or "").strip()
    guardian_user_id = str(value.get("guardian_user_id") or "").strip()
    learner_user_id = str(value.get("learner_user_id") or "").strip()
    message = str(value.get("message") or "").strip()
    if not (feedback_id and guardian_user_id and learner_user_id and message):
        return None
    record = {
        "id": feedback_id,
        "guardian_user_id": guardian_user_id,
        "learner_user_id": learner_user_id,
        "relationship_id": str(value.get("relationship_id") or ""),
        "message": message,
        "created_at": str(value.get("created_at") or ""),
        "acknowledged_at": str(value.get("acknowledged_at") or "") or None,
    }
    # Notes written before structured requests existed keep their exact shape.
    kind = str(value.get("kind") or "")
    if kind == KIND_PRACTICE_FOCUS:
        record["kind"] = KIND_PRACTICE_FOCUS
        record["focus_path_id"] = str(value.get("focus_path_id") or "")
    return record


def _load(learner_user_id: str) -> list[dict[str, Any]]:
    path = feedback_file(learner_user_id)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        # Fail closed: an unreadable inbox must not look like an empty one when
        # a guardian is told their note was delivered.
        raise FeedbackStorageError("Guardian feedback could not be read.") from exc
    if not isinstance(raw, list):
        raise FeedbackStorageError("Guardian feedback could not be read.")
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in raw:
        record = _canonical(value)
        if record is None or record["id"] in seen:
            continue
        seen.add(record["id"])
        records.append(record)
    return records


def _write(learner_user_id: str, records: list[dict[str, Any]]) -> None:
    try:
        feedback_dir().mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            feedback_file(learner_user_id), json.dumps(records, indent=2, ensure_ascii=False)
        )
    except OSError as exc:
        raise FeedbackStorageError("Guardian feedback could not be saved.") from exc


def create_feedback(
    *,
    guardian_user_id: str,
    learner_user_id: str,
    relationship_id: str,
    message: str,
    focus_path_id: str | None = None,
) -> dict[str, Any]:
    """Store one note. The caller has already verified the active relationship.

    ``focus_path_id`` optionally turns the note into a structured request for
    extra practice on one of the learner's own paths. The path is *not*
    validated against the learner's atlas here — the adaptive engine re-checks
    it, and the active relationship, every time it reads it.
    """
    text = _clean_message(message)
    learner = str(learner_user_id or "").strip()
    guardian = str(guardian_user_id or "").strip()
    focus = _clean_focus_path(focus_path_id or "")
    if not learner or not guardian:
        raise ValueError("Both accounts are required.")
    with _FEEDBACK_WRITE_LOCK:
        records = _load(learner)
        if len(records) >= MAX_RECORDS_PER_LEARNER:
            raise ValueError("This learner's feedback inbox is full.")
        record = {
            "id": f"gf_{uuid4().hex}",
            "guardian_user_id": guardian,
            "learner_user_id": learner,
            "relationship_id": str(relationship_id or ""),
            "message": text,
            "created_at": _utc_now(),
            "acknowledged_at": None,
        }
        if focus:
            record["kind"] = KIND_PRACTICE_FOCUS
            record["focus_path_id"] = focus
        records.append(record)
        _write(learner, records)
    return deepcopy(record)


def list_feedback_for_learner(learner_user_id: str) -> list[dict[str, Any]]:
    """Everything sent to this learner, newest first, including after revocation."""
    return sorted(
        deepcopy(_load(learner_user_id)),
        key=lambda entry: str(entry.get("created_at") or ""),
        reverse=True,
    )


def list_feedback_from_guardian(
    learner_user_id: str, guardian_user_id: str
) -> list[dict[str, Any]]:
    """Only the notes this guardian wrote.

    A guardian never sees another guardian's notes, even when both are linked to
    the same learner: the inbox belongs to the learner, not to the guardians.
    """
    return [
        entry
        for entry in list_feedback_for_learner(learner_user_id)
        if entry["guardian_user_id"] == guardian_user_id
    ]


def list_focus_requests(learner_user_id: str) -> list[dict[str, Any]]:
    """Structured practice requests sent to this learner, newest first.

    Only the two machine-readable fields matter to a caller; the accompanying
    note is still addressed to the learner and is never parsed as an
    instruction. The relationship behind each request is re-verified by the
    reader (:func:`deeptutor.learning.adaptive.guardian_focus_path_ids`), so a
    revoked relationship's request silently stops counting.
    """
    return [
        entry
        for entry in list_feedback_for_learner(learner_user_id)
        if entry.get("kind") == KIND_PRACTICE_FOCUS and entry.get("focus_path_id")
    ]


def acknowledge_feedback(learner_user_id: str, feedback_id: str) -> dict[str, Any] | None:
    """Mark one note as seen by the learner. Idempotent."""
    with _FEEDBACK_WRITE_LOCK:
        try:
            records = _load(learner_user_id)
        except FeedbackStorageError:
            raise
        for record in records:
            if record["id"] != feedback_id:
                continue
            if not record["acknowledged_at"]:
                record["acknowledged_at"] = _utc_now()
                _write(learner_user_id, records)
            return deepcopy(record)
    return None


def delete_feedback_for_user(user_id: str) -> None:
    """Drop invitations/notes belonging to a deleted account.

    A deleted learner's inbox is removed with the account. Notes a deleted
    guardian wrote stay with the learner but lose their author view, because the
    author no longer exists.
    """
    with _FEEDBACK_WRITE_LOCK:
        for path in feedback_dir().glob("*.json"):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if not isinstance(raw, list):
                continue
            kept = [
                entry
                for entry in raw
                if isinstance(entry, dict)
                and str(entry.get("learner_user_id") or "") != user_id
                and str(entry.get("guardian_user_id") or "") != user_id
            ]
            if len(kept) == len(raw):
                continue
            try:
                atomic_write_text(path, json.dumps(kept, indent=2, ensure_ascii=False))
            except OSError:
                continue


__all__ = [
    "FEEDBACK_DIRNAME",
    "KIND_NOTE",
    "KIND_PRACTICE_FOCUS",
    "MAX_FOCUS_PATH_LENGTH",
    "MAX_MESSAGE_LENGTH",
    "MAX_RECORDS_PER_LEARNER",
    "FeedbackStorageError",
    "acknowledge_feedback",
    "create_feedback",
    "delete_feedback_for_user",
    "feedback_dir",
    "feedback_file",
    "list_feedback_for_learner",
    "list_feedback_from_guardian",
    "list_focus_requests",
]
