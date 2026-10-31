"""Durable lesson-video jobs for one learner account.

One JSON document per account under ``<system>/video_jobs`` — the same
lock-and-atomic-replace pattern as the adaptive recommendation store and the
guardian inbox — plus a private artifact directory inside that account's own
workspace.

The record is what an interface is allowed to describe, so it is written to be
unable to lie:

* ``status`` reaches ``ready`` only through :func:`mark_ready`, which demands a
  validated artifact; a plan, a storyboard or a blocked provider can never be
  recorded as a finished video.
* Every transition is checked against
  :data:`~deeptutor.learning.video_policy.ALLOWED_TRANSITIONS`, so a cancelled job
  cannot quietly become ready and a rejected draft cannot be resurrected.
* A document that cannot be read raises instead of reading as "no jobs": a
  storage fault must not be mistaken for "nothing was ever generated".
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from deeptutor.learning import video_policy as policy
from deeptutor.services.file_io import atomic_write_text

from . import paths

VIDEO_DIRNAME = "video_jobs"
#: Directory inside the owning account's workspace. Kept out of the shared
#: outputs tree so a private lesson video is never a public path.
ARTIFACT_DIRNAME = "lesson-video"
ARTIFACT_FILENAME = "video.mp4"
#: A lesson assembled from stills and narration is encoded with the
#: licence-compatible WebM plan; a provider clip stays MP4. Both names are
#: fixed here so the path can never come from a request.
ARTIFACT_WEBM_FILENAME = "video.webm"
ALLOWED_ARTIFACT_FILENAMES: tuple[str, ...] = (ARTIFACT_FILENAME, ARTIFACT_WEBM_FILENAME)
ARTIFACT_MEDIA_TYPES: dict[str, str] = {
    ARTIFACT_FILENAME: "video/mp4",
    ARTIFACT_WEBM_FILENAME: "video/webm",
}

#: Scene records kept on an artifact. The plan ceiling is eight scenes; a longer
#: list means a corrupt or hand-edited record and is truncated, not trusted.
MAX_ARTIFACT_SCENES = 8
#: Jobs kept per account. Older, closed records are pruned; an active one never is.
MAX_JOBS = 50
#: Raw provider error text is not a place to store a prompt. Truncated hard.
MAX_ERROR_CHARS = 300

REVIEW_PENDING = "pending"
REVIEW_APPROVED = "approved"
REVIEW_REJECTED = "rejected"

_LOCK = threading.Lock()


class VideoStoreError(RuntimeError):
    """The job store could not be read or written safely."""


class VideoNotFound(LookupError):
    """No such job for this account. Another account's job looks identical."""


class VideoTransitionError(ValueError):
    """A job was asked to make a transition it cannot make."""


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, tz=timezone.utc).isoformat()


def video_dir() -> Path:
    # Resolved per call so a redirected system root (tests, re-homed runtime)
    # is honoured without a module reload.
    return paths.SYSTEM_ROOT / VIDEO_DIRNAME


def _safe_id(value: str) -> str:
    safe = "".join(character for character in value if character.isalnum() or character in "_-")
    if not safe:
        raise ValueError("An account id is required")
    return safe


def video_file(owner_user_id: str) -> Path:
    return video_dir() / f"{_safe_id(owner_user_id)}.json"


def _workspace_for(user_id: str) -> Path:
    """The owning account's workspace root, usable outside a request.

    Account deletion runs as the operator, with no learner identity bound, so the
    artifact directory is addressed from the account's own scope rather than from
    whoever happens to be current.
    """

    from deeptutor.multi_user.models import LOCAL_ADMIN_ID

    scope = paths.scope_for_user(user_id, is_admin=user_id == LOCAL_ADMIN_ID)
    return scope.root / "user" / "workspace"


def artifact_dir(owner_user_id: str, job_id: str) -> Path:
    return _workspace_for(owner_user_id) / ARTIFACT_DIRNAME / _safe_id(job_id)


def artifact_path(
    owner_user_id: str, job_id: str, *, filename: str = ARTIFACT_FILENAME
) -> Path:
    """Where one job's video lives. Only a known filename is honoured.

    An unknown name is not an error the caller can exploit: it falls back to the
    default rather than resolving a path from a record that was edited by hand.
    """

    safe_name = filename if filename in ALLOWED_ARTIFACT_FILENAMES else ARTIFACT_FILENAME
    return artifact_dir(owner_user_id, job_id) / safe_name


def artifact_media_type(filename: str | None) -> str:
    """The ``Content-Type`` for a stored artifact name."""

    return ARTIFACT_MEDIA_TYPES.get(str(filename or ""), "video/mp4")


def plan_fingerprint(plan: dict[str, Any]) -> str:
    """Identity of a plan's content, for idempotency and review binding.

    Two requests for the same lesson against the same evidence produce the same
    fingerprint, so a double submit collapses onto one job; an edit to any
    narration, source span or segment changes it, which is what makes an approval
    apply to a specific revision rather than "whatever the plan is now".
    """

    material = {
        "policy_version": plan.get("policy_version"),
        "path_id": plan.get("path_id"),
        "title": plan.get("title"),
        "segments": [
            {
                "segment_id": row.get("segment_id"),
                "kp_id": row.get("kp_id"),
                "narration": row.get("narration"),
                "sources": [
                    (ref.get("source_sid"), ref.get("char_start"), ref.get("char_end"))
                    for ref in row.get("sources") or []
                ],
            }
            for row in plan.get("segments") or []
        ],
    }
    return hashlib.sha256(
        json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _canonical_blockers(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for entry in value[:20]:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("code") or "").strip()
        if not code:
            continue
        params = entry.get("params")
        cleaned.append(
            {
                "stage": str(entry.get("stage") or ""),
                "code": code,
                "params": _canonical_scalars(params),
            }
        )
    return cleaned


def _canonical_scalars(value: Any) -> dict[str, Any]:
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
        elif isinstance(item, list):
            cleaned[key] = [str(entry)[:40] for entry in item[:6]]
    return cleaned


def _canonical_scenes(value: Any) -> list[dict[str, Any]]:
    """Per-scene facts, bounded and typed. Anything unrecognised is dropped."""

    rows: list[dict[str, Any]] = []
    for row in (value or [])[:MAX_ARTIFACT_SCENES] if isinstance(value, list) else []:
        if not isinstance(row, dict):
            continue
        try:
            seconds = float(row.get("seconds") or 0.0)
            planned = float(row.get("planned_seconds") or 0.0)
        except (TypeError, ValueError):
            continue
        measured = row.get("narration_seconds")
        try:
            narration_seconds = None if measured is None else float(measured)
        except (TypeError, ValueError):
            narration_seconds = None
        rows.append(
            {
                "scene_id": str(row.get("scene_id") or "")[:40],
                "seconds": seconds,
                "planned_seconds": planned,
                "narration_seconds": narration_seconds,
                "narration_source": str(row.get("narration_source") or "")[:20],
                "narration_bytes": int(row.get("narration_bytes") or 0),
                "narration_container": str(row.get("narration_container") or "")[:12],
                "still_bytes": int(row.get("still_bytes") or 0),
                "still_format": str(row.get("still_format") or "")[:12],
            }
        )
    return rows


def _canonical_job(value: Any, owner_user_id: str) -> dict[str, Any] | None:
    """One stored job, or ``None`` when it cannot be trusted.

    An unknown status, a missing id or a record filed under another account makes
    the job inert: it is dropped from the document rather than surfaced.
    """

    if not isinstance(value, dict):
        return None
    job_id = str(value.get("id") or "").strip()
    status = str(value.get("status") or "").strip()
    if not job_id or status not in policy.STATUSES:
        return None
    if str(value.get("owner_user_id") or "") != owner_user_id:
        return None
    review = value.get("review") if isinstance(value.get("review"), dict) else {}
    review_status = str(review.get("status") or REVIEW_PENDING)
    if review_status not in {REVIEW_PENDING, REVIEW_APPROVED, REVIEW_REJECTED}:
        review_status = REVIEW_PENDING
    plan = value.get("plan") if isinstance(value.get("plan"), dict) else {}
    artifact = value.get("artifact") if isinstance(value.get("artifact"), dict) else None
    return {
        "id": job_id,
        "owner_user_id": owner_user_id,
        "path_id": str(value.get("path_id") or ""),
        "path_name": str(value.get("path_name") or ""),
        "status": status,
        "status_reason_key": str(value.get("status_reason_key") or ""),
        "plan": plan,
        "plan_policy_version": str(value.get("plan_policy_version") or ""),
        "plan_fingerprint": str(value.get("plan_fingerprint") or ""),
        "policy_version": str(value.get("policy_version") or ""),
        "review": {
            "status": review_status,
            "reviewer_user_id": str(review.get("reviewer_user_id") or ""),
            "reviewed_at": str(review.get("reviewed_at") or "") or None,
            "note": str(review.get("note") or "")[:500],
            "plan_fingerprint": str(review.get("plan_fingerprint") or ""),
        },
        "blockers": _canonical_blockers(value.get("blockers")),
        "readiness": value.get("readiness") if isinstance(value.get("readiness"), dict) else {},
        "estimate": value.get("estimate") if isinstance(value.get("estimate"), dict) else {},
        "stages": [
            {
                "stage": str(row.get("stage") or ""),
                "status": str(row.get("status") or ""),
                "at": str(row.get("at") or ""),
                "detail": str(row.get("detail") or "")[:MAX_ERROR_CHARS],
            }
            for row in value.get("stages") or []
            if isinstance(row, dict)
        ][:20],
        "artifact": (
            {
                "filename": str(artifact.get("filename") or ""),
                "media_type": str(artifact.get("media_type") or ""),
                "size_bytes": int(artifact.get("size_bytes") or 0),
                "duration_seconds": float(artifact.get("duration_seconds") or 0.0),
                "sha256": str(artifact.get("sha256") or ""),
                "validated_at": str(artifact.get("validated_at") or ""),
                # Whether this file is the whole narrated lesson or one provider
                # clip is part of the artifact, not of the UI: a reload must not
                # lose the distinction and let a clip read as a lesson.
                "clip_only": bool(artifact.get("clip_only"))
                or str(value.get("status_reason_key") or "") == "clipOnly",
                "kind": str(artifact.get("kind") or ""),
                "scene_count": int(artifact.get("scene_count") or 0),
                "narration_seconds": float(artifact.get("narration_seconds") or 0.0),
                "validation_level": str(artifact.get("validation_level") or "")[:20],
                "streams_verified": bool(artifact.get("streams_verified")),
                "video_codec": str(artifact.get("video_codec") or "")[:40],
                "audio_codec": str(artifact.get("audio_codec") or "")[:40],
                "narration_provider": str(artifact.get("narration_provider") or "")[:60],
                "narration_voice": str(artifact.get("narration_voice") or "")[:80],
                "scenes": _canonical_scenes(artifact.get("scenes")),
            }
            if artifact
            else None
        ),
        "attempts": int(value.get("attempts") or 0),
        "created_at": str(value.get("created_at") or ""),
        "updated_at": str(value.get("updated_at") or ""),
        "approved_at": str(value.get("approved_at") or "") or None,
        "closed_at": str(value.get("closed_at") or "") or None,
    }


def _empty_doc(owner_user_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "owner_user_id": owner_user_id,
        "jobs": [],
    }


def _load(owner_user_id: str) -> dict[str, Any]:
    path = video_file(owner_user_id)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty_doc(owner_user_id)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise VideoStoreError("Lesson video jobs could not be read.") from exc
    if not isinstance(raw, dict):
        raise VideoStoreError("Lesson video jobs could not be read.")
    jobs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in raw.get("jobs") or []:
        job = _canonical_job(value, owner_user_id)
        if job is None or job["id"] in seen:
            continue
        seen.add(job["id"])
        jobs.append(job)
    return {"schema_version": 1, "owner_user_id": owner_user_id, "jobs": jobs}


def _write(owner_user_id: str, doc: dict[str, Any]) -> None:
    try:
        video_dir().mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            video_file(owner_user_id), json.dumps(doc, indent=2, ensure_ascii=False)
        )
    except OSError as exc:
        raise VideoStoreError("Lesson video jobs could not be saved.") from exc


def _prune(doc: dict[str, Any]) -> None:
    jobs = doc["jobs"]
    if len(jobs) <= MAX_JOBS:
        return
    active = [job for job in jobs if job["status"] in policy.ACTIVE_STATUSES]
    closed = sorted(
        (job for job in jobs if job["status"] not in policy.ACTIVE_STATUSES),
        key=lambda item: item.get("updated_at") or "",
        reverse=True,
    )
    doc["jobs"] = active + closed[: max(0, MAX_JOBS - len(active))]


def _apply(owner_user_id: str, mutate: Callable[[dict[str, Any]], Any]) -> Any:
    with _LOCK:
        doc = _load(owner_user_id)
        result = mutate(doc)
        _prune(doc)
        _write(owner_user_id, doc)
        return result


def _require(doc: dict[str, Any], job_id: str) -> dict[str, Any]:
    for job in doc["jobs"]:
        if job["id"] == job_id:
            return job
    raise VideoNotFound("Lesson video job not found")


def _transition(job: dict[str, Any], target: str, *, moment: float) -> dict[str, Any]:
    current = str(job.get("status") or "")
    if current == target:
        return job
    if not policy.transition_allowed(current, target):
        raise VideoTransitionError(
            f"A lesson video job cannot move from {current} to {target}."
        )
    job["status"] = target
    job["updated_at"] = _iso(moment)
    if target == policy.STATUS_APPROVED:
        job["approved_at"] = job.get("approved_at") or _iso(moment)
    if target in policy.TERMINAL_STATUSES:
        job["closed_at"] = _iso(moment)
    return job


# --- Reads ----------------------------------------------------------------


def get(owner_user_id: str, job_id: str) -> dict[str, Any]:
    return deepcopy(_require(_load(owner_user_id), job_id))


def list_jobs(owner_user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Newest first. The store is already scoped to one account's document."""

    bounded = max(1, min(int(limit or 20), MAX_JOBS))
    jobs = _load(owner_user_id)["jobs"]
    ordered = sorted(jobs, key=lambda item: item.get("created_at") or "", reverse=True)
    return deepcopy(ordered[:bounded])


def counts(owner_user_id: str, *, now: float | None = None) -> dict[str, int]:
    """Active jobs and jobs created in the last 24h, for the account ceiling."""

    moment = time.time() if now is None else now
    jobs = _load(owner_user_id)["jobs"]
    active = sum(1 for job in jobs if job["status"] in policy.ACTIVE_STATUSES)
    recent = 0
    for job in jobs:
        created = _epoch(job.get("created_at"))
        if created is not None and moment - created <= 86400:
            recent += 1
    return {"active": active, "last_24h": recent, "total": len(jobs)}


def find_active_by_fingerprint(owner_user_id: str, fingerprint: str) -> dict[str, Any] | None:
    for job in _load(owner_user_id)["jobs"]:
        if job["status"] in policy.ACTIVE_STATUSES and job.get("plan_fingerprint") == fingerprint:
            return deepcopy(job)
    return None


def _epoch(value: Any) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# --- Lifecycle ------------------------------------------------------------


def create(
    owner_user_id: str,
    *,
    path_id: str,
    path_name: str,
    plan: dict[str, Any],
    readiness: dict[str, Any] | None = None,
    estimate: dict[str, Any] | None = None,
    blockers: list[dict[str, Any]] | None = None,
    moment: float | None = None,
) -> dict[str, Any]:
    """Create a draft job, or return the identical active job already waiting.

    Idempotency is by plan content: a double-submitted request for the same
    lesson on the same evidence collapses onto the existing draft instead of
    producing two jobs that both go on to consume an account's allowance.
    """

    now = time.time() if moment is None else moment
    fingerprint = plan_fingerprint(plan)
    with _LOCK:
        doc = _load(owner_user_id)
        for job in doc["jobs"]:
            if (
                job["status"] in policy.ACTIVE_STATUSES
                and job.get("plan_fingerprint") == fingerprint
                and job.get("path_id") == str(path_id)
            ):
                return deepcopy(job)
        record = {
            "id": f"vid_{uuid4().hex}",
            "owner_user_id": owner_user_id,
            "path_id": str(path_id),
            "path_name": str(path_name),
            "status": policy.STATUS_DRAFT,
            "status_reason_key": "",
            "plan": deepcopy(plan),
            "plan_policy_version": str(plan.get("policy_version") or ""),
            "plan_fingerprint": fingerprint,
            "policy_version": policy.POLICY_VERSION,
            "review": {
                "status": REVIEW_PENDING,
                "reviewer_user_id": "",
                "reviewed_at": None,
                "note": "",
                "plan_fingerprint": "",
            },
            "blockers": _canonical_blockers(blockers or []),
            "readiness": readiness or {},
            "estimate": estimate or {},
            "stages": [
                {"stage": "script", "status": "complete", "at": _iso(now), "detail": ""}
            ],
            "artifact": None,
            "attempts": 0,
            "created_at": _iso(now),
            "updated_at": _iso(now),
            "approved_at": None,
            "closed_at": None,
        }
        doc["jobs"].append(record)
        _prune(doc)
        _write(owner_user_id, doc)
        return deepcopy(record)


def approve(
    owner_user_id: str,
    job_id: str,
    *,
    reviewer_user_id: str,
    note: str = "",
    moment: float | None = None,
) -> dict[str, Any]:
    """Record a reviewer's approval of this exact plan revision.

    Refused when the sources are rights-rejected: an approval is a judgement
    about the script, never a way around a licence decision.
    """

    now = time.time() if moment is None else moment

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        job = _require(doc, job_id)
        rejected = [
            item
            for item in job.get("blockers") or []
            if item.get("code") in {"rights_rejected"}
        ]
        if rejected:
            raise VideoTransitionError(
                "This script draws on material whose rights were rejected, so it "
                "cannot be approved. Remove or replace that source first."
            )
        if job["status"] not in (policy.STATUS_DRAFT, policy.STATUS_BLOCKED):
            raise VideoTransitionError(
                f"A job in state {job['status']} cannot be approved."
            )
        job["review"] = {
            "status": REVIEW_APPROVED,
            "reviewer_user_id": str(reviewer_user_id),
            "reviewed_at": _iso(now),
            "note": str(note or "")[:500],
            "plan_fingerprint": job.get("plan_fingerprint") or "",
        }
        _transition(job, policy.STATUS_APPROVED, moment=now)
        job["status_reason_key"] = ""
        return job

    return deepcopy(_apply(owner_user_id, mutate))


def reject(
    owner_user_id: str,
    job_id: str,
    *,
    reviewer_user_id: str,
    note: str = "",
    moment: float | None = None,
) -> dict[str, Any]:
    """Close an unapproved draft. A rejected script is never generated."""

    now = time.time() if moment is None else moment

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        job = _require(doc, job_id)
        if job["status"] not in (policy.STATUS_DRAFT, policy.STATUS_BLOCKED):
            raise VideoTransitionError(f"A job in state {job['status']} cannot be rejected.")
        job["review"] = {
            "status": REVIEW_REJECTED,
            "reviewer_user_id": str(reviewer_user_id),
            "reviewed_at": _iso(now),
            "note": str(note or "")[:500],
            "plan_fingerprint": job.get("plan_fingerprint") or "",
        }
        _transition(job, policy.STATUS_CANCELLED, moment=now)
        job["status_reason_key"] = "reviewRejected"
        return job

    return deepcopy(_apply(owner_user_id, mutate))


def cancel(
    owner_user_id: str, job_id: str, *, reason_key: str = "", moment: float | None = None
) -> dict[str, Any]:
    """Stop a job that has not finished. Never turns a cancelled job ready."""

    now = time.time() if moment is None else moment

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        job = _require(doc, job_id)
        _transition(job, policy.STATUS_CANCELLED, moment=now)
        if reason_key:
            job["status_reason_key"] = str(reason_key)
        return job

    stored = deepcopy(_apply(owner_user_id, mutate))
    # Partial outputs of an abandoned render are worthless and private; removing
    # them is part of cancelling rather than a later cleanup pass.
    _remove_artifacts(owner_user_id, job_id)
    return stored


def start_running(owner_user_id: str, job_id: str, *, moment: float | None = None) -> dict[str, Any]:
    """Enter the generation stage. Only a reviewed, approved job may."""

    now = time.time() if moment is None else moment

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        job = _require(doc, job_id)
        if job["review"]["status"] != REVIEW_APPROVED:
            raise VideoTransitionError("A job must be reviewed and approved before it can run.")
        _transition(job, policy.STATUS_RUNNING, moment=now)
        job["attempts"] = int(job.get("attempts") or 0) + 1
        job["stages"] = [
            *(job.get("stages") or []),
            {"stage": "generation", "status": "running", "at": _iso(now), "detail": ""},
        ]
        return job

    return deepcopy(_apply(owner_user_id, mutate))


def start_assembling(
    owner_user_id: str, job_id: str, *, moment: float | None = None
) -> dict[str, Any]:
    now = time.time() if moment is None else moment

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        job = _require(doc, job_id)
        _transition(job, policy.STATUS_ASSEMBLING, moment=now)
        job["stages"] = [
            *(job.get("stages") or []),
            {"stage": "assembly", "status": "running", "at": _iso(now), "detail": ""},
        ]
        return job

    return deepcopy(_apply(owner_user_id, mutate))


def record_blocked(
    owner_user_id: str,
    job_id: str,
    *,
    blockers: list[dict[str, Any]],
    readiness: dict[str, Any] | None = None,
    estimate: dict[str, Any] | None = None,
    reason_key: str = "blockedByProvider",
    moment: float | None = None,
) -> dict[str, Any]:
    """Record that a stage cannot proceed, with the reasons that stop it."""

    now = time.time() if moment is None else moment

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        job = _require(doc, job_id)
        _transition(job, policy.STATUS_BLOCKED, moment=now)
        job["blockers"] = _canonical_blockers(blockers)
        job["status_reason_key"] = str(reason_key)
        if readiness is not None:
            job["readiness"] = readiness
        if estimate is not None:
            job["estimate"] = estimate
        job["stages"] = [
            *[
                row
                for row in job.get("stages") or []
                if row.get("status") != "running"
            ],
            {"stage": "blocked", "status": "blocked", "at": _iso(now), "detail": ""},
        ]
        return job

    return deepcopy(_apply(owner_user_id, mutate))


def record_failed(
    owner_user_id: str,
    job_id: str,
    *,
    reason_key: str,
    detail: str = "",
    moment: float | None = None,
) -> dict[str, Any]:
    """A stage failed. The job stops; nothing here can be read as success."""

    now = time.time() if moment is None else moment

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        job = _require(doc, job_id)
        _transition(job, policy.STATUS_FAILED, moment=now)
        job["status_reason_key"] = str(reason_key)
        job["stages"] = [
            *[row for row in job.get("stages") or [] if row.get("status") != "running"],
            {
                "stage": "failed",
                "status": "failed",
                "at": _iso(now),
                "detail": str(detail or "")[:MAX_ERROR_CHARS],
            },
        ]
        return job

    return deepcopy(_apply(owner_user_id, mutate))


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def mark_ready(
    owner_user_id: str,
    job_id: str,
    *,
    artifact: dict[str, Any],
    clip_only: bool = False,
    moment: float | None = None,
) -> dict[str, Any]:
    """Publish a validated artifact. Refuses anything a validation did not confirm.

    The caller must have run
    :func:`deeptutor.services.media.assembly.validate_artifact` first; this
    function re-derives the facts it can check itself rather than trusting the
    caller's report. It requires a real file whose byte length and SHA-256 match
    the validated facts, and a finite positive duration. A record that says
    ``ready`` must describe bytes that were actually there when it was written,
    otherwise the playback path is the only thing standing between a stale or
    swapped file and the learner.
    """

    now = time.time() if moment is None else moment
    try:
        size = int(artifact.get("size_bytes") or 0)
        duration = float(artifact.get("duration_seconds") or 0.0)
    except (TypeError, ValueError) as exc:
        raise VideoTransitionError(
            "A lesson video cannot be marked ready without a validated artifact."
        ) from exc
    digest = str(artifact.get("sha256") or "").strip().lower()
    if (
        size <= 0
        or not math.isfinite(duration)
        or duration <= 0
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise VideoTransitionError(
            "A lesson video cannot be marked ready without a validated artifact."
        )
    filename = str(artifact.get("filename") or ARTIFACT_FILENAME)
    if filename not in ALLOWED_ARTIFACT_FILENAMES:
        raise VideoTransitionError("The artifact name is not one this product publishes.")
    path = artifact_path(owner_user_id, job_id, filename=filename)
    if not path.is_file():
        raise VideoTransitionError("The validated video file is not where the job expects it.")
    actual_size = path.stat().st_size
    if actual_size != size:
        raise VideoTransitionError(
            "The video file's size does not match the artifact that was validated."
        )
    if _sha256_of(path) != digest:
        raise VideoTransitionError(
            "The video file's checksum does not match the artifact that was validated."
        )

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        job = _require(doc, job_id)
        _transition(job, policy.STATUS_READY, moment=now)
        job["artifact"] = {
            "filename": filename,
            "media_type": artifact_media_type(filename),
            "size_bytes": size,
            "duration_seconds": duration,
            "sha256": digest,
            "validated_at": _iso(now),
            # A single provider clip is published so the learner can watch what
            # was made, but the job says so: it is one grounded scene, not the
            # narrated multi-scene lesson the script describes.
            "clip_only": bool(clip_only),
            "kind": str(artifact.get("kind") or ("clip" if clip_only else "lesson")),
            "scene_count": int(artifact.get("scene_count") or 0),
            "narration_seconds": float(artifact.get("narration_seconds") or 0.0),
            "validation_level": str(artifact.get("validation_level") or "")[:20],
            "streams_verified": bool(artifact.get("streams_verified")),
            "video_codec": str(artifact.get("video_codec") or "")[:40],
            "audio_codec": str(artifact.get("audio_codec") or "")[:40],
            "narration_provider": str(artifact.get("narration_provider") or "")[:60],
            "narration_voice": str(artifact.get("narration_voice") or "")[:80],
            "scenes": _canonical_scenes(artifact.get("scenes")),
        }
        job["status_reason_key"] = "clipOnly" if clip_only else ""
        job["stages"] = [
            *[row for row in job.get("stages") or [] if row.get("status") != "running"],
            {"stage": "assembly", "status": "complete", "at": _iso(now), "detail": ""},
        ]
        return job

    return deepcopy(_apply(owner_user_id, mutate))


def delete(
    owner_user_id: str, job_id: str, *, moment: float | None = None
) -> dict[str, Any]:
    """Remove one job and its artifacts. An active job must be cancelled first."""

    with _LOCK:
        doc = _load(owner_user_id)
        job = _require(doc, job_id)
        if job["status"] in policy.ACTIVE_STATUSES:
            raise VideoTransitionError(
                "Cancel this job before deleting it; a running job must not be erased mid-flight."
            )
        doc["jobs"] = [entry for entry in doc["jobs"] if entry["id"] != job_id]
        _write(owner_user_id, doc)
        removed = deepcopy(job)
    # The source material is untouched: deleting a generated video says nothing
    # about the learner's book, notebook or knowledge base.
    _remove_artifacts(owner_user_id, job_id)
    return removed


def _remove_artifacts(owner_user_id: str, job_id: str) -> None:
    import shutil

    directory = artifact_dir(owner_user_id, job_id)
    try:
        shutil.rmtree(directory)
    except FileNotFoundError:
        return
    except OSError:
        # Not an authorization boundary: the record is already gone or closed, so
        # nothing can serve the leftovers. A later sweep may retry.
        return


def delete_video_for_user(user_id: str) -> None:
    """Remove a deleted account's jobs and artifacts; nothing outlives it."""

    import shutil

    with _LOCK:
        try:
            video_file(user_id).unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    try:
        shutil.rmtree(_workspace_for(user_id) / ARTIFACT_DIRNAME)
    except FileNotFoundError:
        return
    except OSError:
        return


__all__ = [
    "ALLOWED_ARTIFACT_FILENAMES",
    "ARTIFACT_DIRNAME",
    "ARTIFACT_FILENAME",
    "ARTIFACT_MEDIA_TYPES",
    "ARTIFACT_WEBM_FILENAME",
    "MAX_JOBS",
    "REVIEW_APPROVED",
    "REVIEW_PENDING",
    "REVIEW_REJECTED",
    "VIDEO_DIRNAME",
    "VideoNotFound",
    "VideoStoreError",
    "VideoTransitionError",
    "approve",
    "artifact_dir",
    "artifact_media_type",
    "artifact_path",
    "cancel",
    "counts",
    "create",
    "delete",
    "delete_video_for_user",
    "find_active_by_fingerprint",
    "get",
    "list_jobs",
    "mark_ready",
    "plan_fingerprint",
    "record_blocked",
    "record_failed",
    "reject",
    "start_assembling",
    "start_running",
    "video_dir",
    "video_file",
]
