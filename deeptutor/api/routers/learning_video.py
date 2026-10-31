"""Authorized lesson-video pipeline: lessons, drafts, review, jobs, playback.

The engine lives in :mod:`deeptutor.learning.video_plan`, the gate in
:mod:`deeptutor.learning.video_policy`, the durable record in
:mod:`deeptutor.multi_user.video_store`, and this module is the HTTP boundary and
nothing else.

Every handler derives the account from the authenticated session — there is no
account id parameter anywhere — and reads the learning store inside that
learner's identity context. A topic that belongs to another account does not
exist as far as this router is concerned: it answers ``404`` rather than ``403``,
because "somebody else has a goal with this id" is not a fact to confirm.

Jobs are created in ``draft`` and can only be *generated* after an explicit
review. The generation endpoint re-probes the deployment on every call and, when
a stage is impossible, records a blocked job carrying the reasons. It never
records a plan, a storyboard or a missing binary as a finished video.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from deeptutor.api.routers.auth import require_auth
from deeptutor.learning.storage import LearningStore, LearningStoreError
from deeptutor.learning.topic_materials import build_topic_materials
from deeptutor.learning.video_plan import (
    VideoPlanError,
    build_plan,
    collect_personalization,
    revalidate_sources,
)
from deeptutor.learning.video_policy import (
    RIGHTS_STATES,
    account_blockers,
    blocker_codes,
    load_policy,
    rights_blockers,
    validate_generation,
)
from deeptutor.multi_user import video_store
from deeptutor.multi_user.context import user_from_token_payload
from deeptutor.multi_user.paths import user_context
from deeptutor.services.media import probe_readiness
from deeptutor.services.media.lesson_runner import (
    MAX_LESSON_COST_USD,
    LessonOutcome,
    quote_from_policy,
    run_lesson_job,
)
from deeptutor.services.media.local_visuals import LocalSceneIllustrator
from deeptutor.services.media.readiness import stage_summary
from deeptutor.services.media.video_runner import MAX_CLIP_COST_USD, RunnerOutcome, run_clip_job

router = APIRouter()

#: One generation per job may be in flight. The store already refuses a second
#: generate on a non-approved job; this closes the read-then-start race in a
#: single process so a paid task cannot be submitted twice.
_JOBS_IN_FLIGHT: set[str] = set()
_IN_FLIGHT_GUARD = asyncio.Lock()


class CreateJobRequest(BaseModel):
    path_id: str = Field(min_length=1, max_length=200)


class ReviewRequest(BaseModel):
    note: str = Field(default="", max_length=500)


def _identity(payload: object):
    try:
        return user_from_token_payload(payload)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def _validate_path_id(path_id: str) -> str:
    """Reject anything that could address a file rather than a topic."""

    cleaned = (path_id or "").strip()
    if not cleaned or any(token in cleaned for token in ("..", "/", "\\", ":", "\x00")):
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_lesson", "message": "That lesson reference is not valid."},
        )
    return cleaned


def _lesson_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "lesson_not_found", "message": "That lesson was not found."},
    )


def _job_not_found() -> HTTPException:
    # Another account's job is indistinguishable from a missing one.
    return HTTPException(
        status_code=404,
        detail={"code": "job_not_found", "message": "That lesson video was not found."},
    )


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    """A job as the owner may see it: no filesystem path, no hidden state."""

    payload = {
        **job,
        "has_video": bool(job.get("status") == "ready" and job.get("artifact")),
        "video_url": (
            f"/api/learning-video/jobs/{job['id']}/video"
            if job.get("status") == "ready" and job.get("artifact")
            else ""
        ),
    }
    payload.pop("owner_user_id", None)
    return payload


# --- Reads ----------------------------------------------------------------


@router.get("/lessons")
async def list_lessons(current: object = Depends(require_auth)) -> dict[str, Any]:
    """The learner's own topics, with what a video for each would contain.

    Only topics with a designed outline can become a video; the rest are listed
    with ``outline_ready: false`` so the interface can say what to do instead of
    hiding them.
    """

    identity = _identity(current)
    try:
        with user_context(identity):
            store = LearningStore()
            snapshots = await asyncio.to_thread(
                lambda: store.list_topic_snapshots(status="active")
            )
    except LearningStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # pragma: no cover - storage failure paths
        raise HTTPException(status_code=503, detail="Your lessons could not be read.") from exc

    lessons: list[dict[str, Any]] = []
    for progress, topic, _sessions, _interaction in snapshots:
        objectives = sum(len(module.knowledge_points) for module in progress.modules)
        lessons.append(
            {
                "path_id": progress.book_id,
                "name": (
                    topic.metadata.description.strip()
                    or progress.name
                    or (progress.modules[0].name if progress.modules else progress.book_id)
                ),
                "emoji": topic.metadata.emoji,
                "modules": len(progress.modules),
                "objectives": objectives,
                "outline_ready": objectives > 0,
                "sources": len(topic.sources),
                "updated_at": progress.updated_at,
            }
        )
    lessons.sort(key=lambda row: row["updated_at"], reverse=True)
    return {"lessons": lessons, "learner": {"id": identity.id}}


@router.get("/capabilities")
async def capabilities(current: object = Depends(require_auth)) -> dict[str, Any]:
    """What this deployment can do, stage by stage, without contacting a provider."""

    _identity(current)
    policy = await asyncio.to_thread(load_policy)
    report = await asyncio.to_thread(probe_readiness)
    stages = stage_summary(report)
    return {
        "policy_version": policy.as_dict()["policy_version"],
        "checked_at": report.get("checked_at"),
        "stages": stages,
        # Both facts are reported: a provider can be configured and still be
        # refused by the production egress policy. They are not the same thing.
        "narration": report.get("narration"),
        "visuals": report.get("visuals"),
        "assembly": report.get("assembly"),
        "limits": policy.limits.as_dict(),
        "rights": {
            "require_verified": policy.require_verified_rights,
            "states": list(RIGHTS_STATES),
        },
        "cost": {
            "priced": bool(policy.pricing) and bool(policy.currency),
            "currency": policy.currency,
            "per_job_max": policy.per_job_max,
            "reason_key": "" if (policy.pricing and policy.currency) else "pricingUnavailable",
        },
        "text_to_video": report.get("text_to_video"),
        "text_to_video_used": bool(report.get("text_to_video_used")),
        "lesson_ready": bool(report.get("lesson_ready")),
        # ``video_generation_ready`` answers "can this deployment produce the
        # narrated lesson?" — the clip fallback is a separate, lesser question.
        "script_ready": True,
        "video_generation_ready": all(stage["ready"] for stage in stages),
        "clip_fallback_available": _clip_available(report),
    }


@router.get("/jobs")
async def list_jobs(
    limit: int = Query(default=20, ge=1, le=50),
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    identity = _identity(current)
    try:
        jobs = await asyncio.to_thread(video_store.list_jobs, identity.id, limit=limit)
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"jobs": [_public_job(job) for job in jobs], "learner": {"id": identity.id}}


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, current: object = Depends(require_auth)) -> dict[str, Any]:
    identity = _identity(current)
    try:
        job = await asyncio.to_thread(video_store.get, identity.id, job_id)
    except video_store.VideoNotFound as exc:
        raise _job_not_found() from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"job": _public_job(job)}


# --- Creation -------------------------------------------------------------


async def _authorized_plan(
    identity: Any, path_id: str, *, now: float | None = None
) -> dict[str, Any]:
    """Build a plan for a topic the requesting account actually owns."""

    with user_context(identity):
        store = LearningStore()
        progress = await asyncio.to_thread(store.load, path_id)
        if progress is None:
            raise _lesson_not_found()
        topic = await asyncio.to_thread(store.get_topic, path_id, progress=progress)
        if topic is None:  # pragma: no cover - a loaded path synthesizes metadata
            raise _lesson_not_found()
        materials = await asyncio.to_thread(build_topic_materials, topic.sources)
        personalization = await asyncio.to_thread(
            lambda: collect_personalization(progress, now=now)
        )
        try:
            plan = await asyncio.to_thread(
                build_plan, progress, topic, materials, personalization=personalization
            )
        except VideoPlanError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": exc.code, "message": str(exc)},
            ) from exc
    return plan


async def _current_sources(identity: Any, path_id: str) -> tuple[Any, Any, Any]:
    """Reload a lesson's topic and materials inside the learner's own context.

    Used immediately before approval and generation so the decision is made
    against the material as it is now, not against what it was when the script
    was prepared. Returns ``(progress, topic, materials)``; ``progress`` is
    ``None`` when the lesson no longer exists.
    """

    with user_context(identity):
        store = LearningStore()
        progress = await asyncio.to_thread(store.load, path_id)
        if progress is None:
            return None, None, None
        topic = await asyncio.to_thread(store.get_topic, path_id, progress=progress)
        materials = await asyncio.to_thread(
            build_topic_materials, topic.sources if topic is not None else []
        )
    return progress, topic, materials


def _source_refusal(review: dict[str, Any]) -> HTTPException:
    codes = blocker_codes(review["blockers"])
    if "source_changed" in codes:
        message = (
            "The material this script quotes has changed since the script was "
            "prepared. Prepare the script again so every scene points at the "
            "current text."
        )
    else:
        message = (
            "The material this script quotes is no longer available. Reattach it "
            "or prepare the script again."
        )
    return HTTPException(
        status_code=409,
        detail={
            "code": codes[0] if codes else "source_unavailable",
            "message": message,
            "blockers": review["blockers"],
        },
    )


def _videogen_config():
    """The configured text-to-video profile, or ``None`` when there is none."""

    try:
        from deeptutor.services.config.provider_runtime import resolve_videogen_runtime_config

        return resolve_videogen_runtime_config()
    except Exception:  # noqa: BLE001 - unconfigured is the expected default
        return None


def _videogen_approved(config: Any) -> bool:
    """Whether production egress policy allows this provider. Never sends data."""

    from deeptutor.services.security.egress import ExternalProviderDenied, require_model_provider

    try:
        require_model_provider("videogen", config.provider_name, config.base_url)
    except ExternalProviderDenied:
        return False
    return True


def _blocker_payload(outcome: Any) -> dict[str, Any]:
    """One media-stage blocker as the interface describes it: a stable code."""

    return {"stage": "media", "code": outcome.reason_key, "params": {}}


#: Blocker codes that mean "the narrated lesson pipeline cannot run here".
#: They are filtered when the fallback clip path is considered, because that
#: path needs neither narration, nor stills, nor an assembly binary.
_LESSON_GATE_CODES = frozenset(
    {
        "narration_provider_missing",
        "narration_provider_unapproved",
        "visual_provider_missing",
        "visual_provider_unapproved",
        "assembly_tool_missing",
        "assembly_codec_unavailable",
        "pricing_unverified",
        "budget_unconfigured",
        "budget_exceeded",
    }
)


def _lesson_stage_blockers(readiness: dict[str, Any]) -> list[dict[str, Any]]:
    """What stops the per-scene narration and stills pipeline, stage by stage.

    Derived from the readiness report rather than from the policy verdict so the
    two routes can be chosen independently: a job may be renderable as a clip
    while its lesson stages remain unavailable, and it must then say so.
    """

    blockers: list[dict[str, Any]] = []
    for stage, missing_code, unapproved_code in (
        ("narration", "narration_provider_missing", "narration_provider_unapproved"),
        ("visuals", "visual_provider_missing", "visual_provider_unapproved"),
    ):
        state = readiness.get(stage)
        state = state if isinstance(state, dict) else {}
        if not state.get("configured"):
            blockers.append({"stage": stage, "code": missing_code, "params": {}})
        elif not state.get("approved"):
            blockers.append(
                {
                    "stage": stage,
                    "code": unapproved_code,
                    "params": {"provider": str(state.get("provider") or "")},
                }
            )
    assembly = readiness.get("assembly")
    assembly = assembly if isinstance(assembly, dict) else {}
    if not assembly.get("available"):
        blockers.append(
            {
                "stage": "assembly",
                "code": "assembly_tool_missing",
                "params": {"tools": list(assembly.get("missing") or [])},
            }
        )
    elif assembly.get("codec_blocked"):
        blockers.append(
            {
                "stage": "assembly",
                "code": "assembly_codec_unavailable",
                "params": {"reason": str(assembly.get("codec_blocked") or "")},
            }
        )
    return blockers


def _clip_available(readiness: dict[str, Any]) -> bool:
    """Whether a text-to-video provider exists *and* is approved for egress."""

    state = readiness.get("text_to_video")
    state = state if isinstance(state, dict) else {}
    return bool(state.get("configured") and state.get("approved"))


def _lesson_route(state: dict[str, Any]):
    """Rebuild the resolved route from the readiness payload, re-validated.

    Built from the report rather than re-read from the settings store: the report
    is the resolution this job is about to be gated on, so re-reading could pick up
    a route that changed between the two calls and narrate something the gate never
    approved. ``validate_route`` still runs, so a payload that is not a usable
    route yields ``None`` rather than a provider guess.
    """

    from deeptutor.services.narration import routing

    try:
        return routing.validate_route(
            routing.LocaleRoute(
                locale=str(state.get("locale") or ""),
                provider=str(state.get("provider") or ""),
                model=str(state.get("model") or ""),
                voice=str(state.get("selected_voice") or ""),
                style=str(state.get("style") or ""),
                enabled=True,
            )
        )
    except routing.RouteError:
        return None


def _lesson_narrator(
    user_id: str,
    readiness: dict[str, Any],
    policy: Any,
    *,
    environ: dict[str, str] | None = None,
):
    """The narrator for this lesson, or ``None`` when no route may speak.

    The route decides the provider as well as the voice, so a lesson narrated in
    Persian uses whatever an administrator selected — Gemini today — while a German
    or English lesson keeps its Azure voice. There is no fallback to another
    provider: a different provider is a different voice, and switching vendors
    mid-failure would change how a lesson sounds without anyone deciding to.

    ``environ`` exists so a test can drive the readiness report and the narrator
    from one map; a real job passes ``None`` and reads the process environment.
    """

    state = readiness.get("narration")
    state = state if isinstance(state, dict) else {}
    if not state.get("approved"):
        return None
    route = _lesson_route(state)
    if route is None:
        return None
    from deeptutor.services.narration import narrator_for_route

    return narrator_for_route(
        route,
        user_id=user_id,
        # A lesson may never spend more than the policy's per-job ceiling; when
        # none is configured the gate above has already blocked the job. The
        # Gemini production budget clamps this same figure to its absolute
        # per-job maximum, so a generous policy cannot exceed it.
        budget_usd=float(policy.per_job_max) if policy.per_job_max is not None else 0.0,
        environ=environ,
    )


def _blocked_reason_key(blockers: list[dict[str, Any]]) -> str:
    codes = set(blocker_codes(blockers))
    for code, key in (
        ("source_changed", "sourceChanged"),
        ("source_unavailable", "sourceUnavailable"),
        ("rights_rejected", "rightsRejected"),
        ("rights_unverified", "rightsUnverified"),
    ):
        if code in codes:
            return key
    return "blockedByCapability"


@router.post("/jobs", status_code=201)
async def create_job(
    payload: CreateJobRequest, current: object = Depends(require_auth)
) -> dict[str, Any]:
    """Prepare a grounded script and storyboard for one authorized lesson.

    Nothing is generated: the draft is the reviewed artifact, and the account
    ceiling is checked before a new job is recorded so repeated submission cannot
    pile up work.
    """

    identity = _identity(current)
    path_id = _validate_path_id(payload.path_id)
    plan = await _authorized_plan(identity, path_id)

    try:
        existing = await asyncio.to_thread(
            video_store.find_active_by_fingerprint, identity.id, video_store.plan_fingerprint(plan)
        )
        if existing is not None:
            return {
                "job": _public_job(existing),
                "deduplicated": True,
                "blockers": existing.get("blockers") or [],
            }

        policy = await asyncio.to_thread(load_policy)
        report = await asyncio.to_thread(probe_readiness)
        verdict = validate_generation(plan=plan, policy=policy, readiness=report)
        usage = await asyncio.to_thread(video_store.counts, identity.id)
        blockers = [
            *verdict["blockers"],
            *account_blockers(usage["active"], usage["last_24h"], policy.limits),
        ]
        if any(
            code in {"active_job_limit", "daily_job_limit"} for code in blocker_codes(blockers)
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "account_generation_limit",
                    "message": (
                        "You already have the maximum number of lesson videos in progress. "
                        "Finish or cancel one before starting another."
                    ),
                    "blockers": blockers,
                },
            )
        # Account blockers are refused above; the rest describe why this draft
        # cannot become a video yet and are stored so the review screen can say so.
        generation_blockers = [item for item in blockers if item["stage"] != "account"]
        job = await asyncio.to_thread(
            video_store.create,
            identity.id,
            path_id=plan["path_id"],
            path_name=plan["path_name"],
            plan=plan,
            readiness=report,
            estimate=verdict["estimate"],
            blockers=generation_blockers,
        )
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "job": _public_job(job),
        "deduplicated": False,
        "blockers": generation_blockers,
        "estimate": verdict["estimate"],
        "limits": verdict["limits"],
    }


# --- Review ---------------------------------------------------------------


@router.post("/jobs/{job_id}/approve")
async def approve_job(
    job_id: str,
    payload: ReviewRequest | None = None,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """Approve this exact script revision. Records who approved it and when.

    The note is optional and the body may be omitted entirely: approval is a
    decision, and requiring a comment to record one would invite a meaningless
    character to get past a validator.
    """

    identity = _identity(current)
    try:
        stored = await asyncio.to_thread(video_store.get, identity.id, job_id)
    except video_store.VideoNotFound as exc:
        raise _job_not_found() from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if stored["status"] in ("draft", "blocked"):
        try:
            progress, topic, materials = await _current_sources(identity, stored["path_id"])
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Your lesson could not be read.") from exc
        if progress is None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "review_not_allowed",
                    "message": (
                        "The lesson this script was prepared from no longer exists, so "
                        "there is nothing to approve."
                    ),
                },
            )
        review = await asyncio.to_thread(revalidate_sources, stored["plan"], topic, materials)
        if review["blockers"]:
            raise _source_refusal(review)
        current_policy = await asyncio.to_thread(load_policy)
        effective_plan = {**stored["plan"], "source_summary": review["source_summary"]}
        rights = rights_blockers(effective_plan, current_policy)
        if rights:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "review_not_allowed",
                    "message": (
                        "This script draws on material whose rights are not usable, so "
                        "it cannot be approved. Remove or replace that source first."
                    ),
                    "blockers": rights,
                },
            )

    try:
        job = await asyncio.to_thread(
            video_store.approve,
            identity.id,
            job_id,
            reviewer_user_id=identity.id,
            note=payload.note if payload is not None else "",
        )
    except video_store.VideoNotFound as exc:
        raise _job_not_found() from exc
    except video_store.VideoTransitionError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "review_not_allowed", "message": str(exc)}
        ) from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"job": _public_job(job)}


@router.post("/jobs/{job_id}/reject")
async def reject_job(
    job_id: str,
    payload: ReviewRequest | None = None,
    current: object = Depends(require_auth),
) -> dict[str, Any]:
    """Close a draft that must not be generated."""

    identity = _identity(current)
    try:
        job = await asyncio.to_thread(
            video_store.reject,
            identity.id,
            job_id,
            reviewer_user_id=identity.id,
            note=payload.note if payload is not None else "",
        )
    except video_store.VideoNotFound as exc:
        raise _job_not_found() from exc
    except video_store.VideoTransitionError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "review_not_allowed", "message": str(exc)}
        ) from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"job": _public_job(job)}


# --- Generation -----------------------------------------------------------


@router.post("/jobs/{job_id}/generate")
async def generate_job(job_id: str, current: object = Depends(require_auth)) -> dict[str, Any]:
    """Try to turn an approved plan into a video, and say exactly what stopped it.

    Permission and capability are both re-checked here rather than trusted from
    the approval: the lesson may have been deleted between review and generation,
    an operator may have withdrawn a provider, and the price table may have gone
    away. A job that cannot proceed is recorded as ``blocked`` with the reasons —
    never as ``ready``, and never with an invented artifact.
    """

    identity = _identity(current)
    try:
        job = await asyncio.to_thread(video_store.get, identity.id, job_id)
    except video_store.VideoNotFound as exc:
        raise _job_not_found() from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if job["status"] == "ready":
        return {"job": _public_job(job), "blocked": False, "started": False}
    if job["status"] not in ("approved", "blocked"):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "job_not_generatable",
                "message": "Approve the script before generating the video.",
            },
        )
    if job["review"]["status"] != video_store.REVIEW_APPROVED:
        raise HTTPException(
            status_code=409,
            detail={"code": "review_required", "message": "This script has not been approved."},
        )

    # Re-authorize the lesson and re-read the material: the plan's provenance is
    # useless if the learner can no longer read what it quotes, or if the text
    # has changed since the script was reviewed.
    try:
        progress, topic, materials = await _current_sources(identity, job["path_id"])
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Your lesson could not be read.") from exc
    if progress is None:
        try:
            failed = await asyncio.to_thread(
                video_store.record_failed,
                identity.id,
                job_id,
                reason_key="lessonUnavailable",
                detail="The lesson this video was planned from no longer exists.",
            )
        except video_store.VideoTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"job": _public_job(failed), "blocked": True, "started": False}

    review = await asyncio.to_thread(revalidate_sources, job["plan"], topic, materials)
    effective_plan = {**job["plan"], "source_summary": review["source_summary"]}
    policy = await asyncio.to_thread(load_policy)
    report = await asyncio.to_thread(probe_readiness)
    verdict = validate_generation(plan=effective_plan, policy=policy, readiness=report)
    blockers = [*review["blockers"], *verdict["blockers"]]

    # Two routes to a video, and the honest one is tried first.
    #
    # * The lesson route renders every approved scene: its own narration, its own
    #   illustration, encoded in order. It needs a TTS provider, an image
    #   provider and FFmpeg, and it is what "the lesson's video" means.
    # * The fallback route renders ONE grounded scene with a text-to-video model.
    #   It is chosen only when the lesson route cannot run at all, and its job is
    #   recorded as ``clip_only`` so it can never be read as the whole lesson.
    #
    # Rights, source revalidation and account limits stop both routes; the lesson
    # staging blockers may only divert to the fallback.
    lesson_blockers = _lesson_stage_blockers(report)
    hard_blockers = [item for item in blockers if item["code"] not in _LESSON_GATE_CODES]

    if hard_blockers:
        try:
            blocked = await asyncio.to_thread(
                video_store.record_blocked,
                identity.id,
                job_id,
                blockers=hard_blockers,
                readiness=report,
                estimate=verdict["estimate"],
                reason_key=_blocked_reason_key(hard_blockers),
            )
        except video_store.VideoTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except video_store.VideoStoreError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "job": _public_job(blocked),
            "blocked": True,
            "started": False,
            "blockers": hard_blockers,
            "estimate": verdict["estimate"],
        }

    use_lesson = not lesson_blockers
    if not use_lesson and not _clip_available(report):
        # Nothing can render: no narrated pipeline and no text-to-video provider.
        # Name every missing stage rather than the first one found.
        try:
            blocked = await asyncio.to_thread(
                video_store.record_blocked,
                identity.id,
                job_id,
                blockers=lesson_blockers,
                readiness=report,
                estimate=verdict["estimate"],
                reason_key=_blocked_reason_key(lesson_blockers),
            )
        except video_store.VideoTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except video_store.VideoStoreError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "job": _public_job(blocked),
            "blocked": True,
            "started": False,
            "blockers": lesson_blockers,
            "estimate": verdict["estimate"],
        }

    async with _IN_FLIGHT_GUARD:
        if job_id in _JOBS_IN_FLIGHT:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "generation_in_progress",
                    "message": "This video is already being generated.",
                },
            )
        _JOBS_IN_FLIGHT.add(job_id)
    outcome: LessonOutcome | RunnerOutcome
    try:
        await asyncio.to_thread(video_store.start_running, identity.id, job_id)
        destination = video_store.artifact_path(identity.id, job_id)
        if use_lesson:
            # The visuals are local diagrams: no external image provider is
            # approved in this phase, and this runner has no fallback to one.
            scene_rows = [
                {
                    "scene_id": str(row.get("segment_id") or ""),
                    "visual_direction": str(row.get("visual_direction") or ""),
                }
                for row in effective_plan.get("segments") or []
                if isinstance(row, dict)
            ]
            illustrator = LocalSceneIllustrator(scene_rows)
            narrator = _lesson_narrator(identity.id, report, policy)
            outcome = await run_lesson_job(
                plan=effective_plan,
                target=destination,
                readiness=report,
                quote=quote_from_policy(policy),
                narration=narrator,
                visuals=illustrator,
                max_cost_usd=(
                    float(policy.per_job_max)
                    if policy.per_job_max is not None
                    else MAX_LESSON_COST_USD
                ),
            )
        else:
            config = _videogen_config()
            if config is None:
                outcome = RunnerOutcome(
                    status="blocked",
                    reason_key="providerNotConfigured",
                    detail="No video-generation model is configured for this deployment.",
                )
            elif not _videogen_approved(config):
                outcome = RunnerOutcome(
                    status="blocked",
                    reason_key="providerNotApproved",
                    detail="This deployment has not approved a video-generation provider.",
                )
            else:
                outcome = await run_clip_job(
                    plan=effective_plan,
                    destination=destination,
                    config=config,
                    max_cost_usd=MAX_CLIP_COST_USD,
                )
    except video_store.VideoTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - a failed render must not look like success
        try:
            failed = await asyncio.to_thread(
                video_store.record_failed,
                identity.id,
                job_id,
                reason_key="mediaRunnerError",
                detail=f"{type(exc).__name__}: {exc}"[:400],
            )
        except (video_store.VideoTransitionError, video_store.VideoStoreError):
            raise HTTPException(status_code=503, detail="The video could not be generated.") from exc
        return {"job": _public_job(failed), "blocked": True, "started": False}
    finally:
        async with _IN_FLIGHT_GUARD:
            _JOBS_IN_FLIGHT.discard(job_id)

    if outcome.status == "blocked":
        blocked = await asyncio.to_thread(
            video_store.record_blocked,
            identity.id,
            job_id,
            blockers=[{"stage": "media", "code": outcome.reason_key}],
            readiness=report,
            estimate=outcome.estimate or verdict["estimate"],
            reason_key=outcome.reason_key or "blockedByCapability",
        )
        return {
            "job": _public_job(blocked),
            "blocked": True,
            "started": False,
            "blockers": [_blocker_payload(outcome)],
            "estimate": outcome.estimate or verdict["estimate"],
            "detail": outcome.detail,
        }

    if outcome.status == "failed":
        failed = await asyncio.to_thread(
            video_store.record_failed,
            identity.id,
            job_id,
            reason_key=outcome.reason_key or "providerFailed",
            detail=outcome.detail,
        )
        return {
            "job": _public_job(failed),
            "blocked": True,
            "started": False,
            "detail": outcome.detail,
            "estimate": outcome.estimate,
        }

    assert outcome.artifact is not None  # a ready outcome always carries facts
    try:
        # ``ready`` is only reachable from ``assembling``: the render is finished
        # and the artifact validated, but it is not published until the job
        # records that the final stage ran.
        await asyncio.to_thread(video_store.start_assembling, identity.id, job_id)
        ready = await asyncio.to_thread(
            video_store.mark_ready,
            identity.id,
            job_id,
            artifact=outcome.artifact,
            clip_only=bool(outcome.clip_only),
        )
    except (video_store.VideoTransitionError, video_store.VideoStoreError):
        # The job was cancelled while the provider was rendering; the bytes on
        # disk belong to no job now, so they are removed rather than left to be
        # picked up by a later request.
        for name in video_store.ALLOWED_ARTIFACT_FILENAMES:
            video_store.artifact_path(identity.id, job_id, filename=name).unlink(missing_ok=True)
        raise HTTPException(
            status_code=409,
            detail={
                "code": "cancel_not_allowed",
                "message": "This job is no longer in a state that can publish a video.",
            },
        )
    return {
        "job": _public_job(ready),
        "blocked": False,
        "started": True,
        "clip_only": bool(outcome.clip_only),
        "kind": "clip" if outcome.clip_only else "lesson",
        "artifact": outcome.artifact,
        "estimate": outcome.estimate,
    }


# --- Cancellation, deletion and playback ----------------------------------


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, current: object = Depends(require_auth)) -> dict[str, Any]:
    identity = _identity(current)
    try:
        job = await asyncio.to_thread(
            video_store.cancel, identity.id, job_id, reason_key="cancelledByOwner"
        )
    except video_store.VideoNotFound as exc:
        raise _job_not_found() from exc
    except video_store.VideoTransitionError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "cancel_not_allowed", "message": str(exc)}
        ) from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"job": _public_job(job)}


@router.delete("/jobs/{job_id}")
async def delete_job(job_id: str, current: object = Depends(require_auth)) -> dict[str, Any]:
    """Delete one job and its media. The lesson and its materials are untouched."""

    identity = _identity(current)
    try:
        await asyncio.to_thread(video_store.delete, identity.id, job_id)
    except video_store.VideoNotFound as exc:
        raise _job_not_found() from exc
    except video_store.VideoTransitionError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "delete_not_allowed", "message": str(exc)}
        ) from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"ok": True, "deleted": job_id}


@router.get("/jobs/{job_id}/video")
async def stream_video(
    job_id: str,
    download: bool = Query(default=False),
    current: object = Depends(require_auth),
) -> FileResponse:
    """Serve a finished video to its owner only.

    Three checks stand between the request and the bytes: the job must belong to
    the authenticated account, it must be ``ready``, and its artifact must still
    exist with the size the validation recorded. The file path is derived from
    the account and job id — it is never read from the request or returned to the
    client.
    """

    identity = _identity(current)
    try:
        job = await asyncio.to_thread(video_store.get, identity.id, job_id)
    except video_store.VideoNotFound as exc:
        raise _job_not_found() from exc
    except video_store.VideoStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if job["status"] != "ready" or not job.get("artifact"):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "video_not_ready",
                "message": "This lesson video has not been generated.",
            },
        )
    filename = str(job["artifact"].get("filename") or video_store.ARTIFACT_FILENAME)
    path = video_store.artifact_path(identity.id, job_id, filename=filename)
    media_type = video_store.artifact_media_type(filename)
    expected = int(job["artifact"].get("size_bytes") or 0)
    if not path.is_file() or expected <= 0 or path.stat().st_size != expected:
        raise HTTPException(
            status_code=410,
            detail={
                "code": "video_missing",
                "message": "The video file is no longer available for this job.",
            },
        )
    stamp = await asyncio.to_thread(_sha256_of, path)
    if stamp and job["artifact"].get("sha256") and stamp != job["artifact"]["sha256"]:
        raise HTTPException(
            status_code=410,
            detail={
                "code": "video_corrupted",
                "message": "The video file no longer matches what was validated.",
            },
        )
    suffix = Path(filename).suffix or ".mp4"
    if download:
        return FileResponse(
            path,
            media_type=media_type,
            filename=f"lesson-video-{job_id}{suffix}",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _sha256_of(path: Any) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = ["router"]
