"""Policy boundary for personalized lesson videos: lifecycle, limits, rights, cost.

Everything that decides *whether* a video may be generated lives here, in one
place, away from the HTTP handler and away from any provider client. The module
is deliberately pure: it takes already-probed facts (what the plan contains, what
the deployment has configured, what the provider gates answered) and returns a
list of blockers. It reads one settings file — ``video_generation.json`` — and
never contacts a network service.

Three rules shape it:

* **Fail closed on uncertainty.** A limit that cannot be parsed falls back to the
  documented default; a rights policy that cannot be parsed demands verified
  rights; a pricing table that is absent blocks every potentially billable call
  instead of guessing a price. None of these degrade into "allow".
* **Unknown is not zero.** Rights are three states — ``verified``, ``unchecked``
  and ``rejected`` — because "nobody checked the licence" and "the licence is
  invalid" are different facts and only one of them is fixable by a reviewer.
* **Cost is only known when it is known.** This module never invents a price.
  Without an operator-supplied price table the estimate is ``None`` with a
  reason, and any paid stage is refused before it is attempted.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
from typing import Any, Iterable

logger = logging.getLogger(__name__)

#: Bumped when a limit, a rights rule or a cost rule changes meaning. Stored on
#: every job so an old record can be read against the policy that produced it.
POLICY_VERSION = "video_policy.v1"

SETTINGS_FILENAME = "video_generation.json"

# --- Job lifecycle --------------------------------------------------------

#: A grounded script and storyboard exist; nobody has approved them yet.
STATUS_DRAFT = "draft"
#: An authorized reviewer approved this exact revision.
STATUS_APPROVED = "approved"
#: A generation stage is executing.
STATUS_RUNNING = "running"
#: Scenes and narration are being assembled into a container.
STATUS_ASSEMBLING = "assembling"
#: A stage cannot proceed. Carries the blockers that prevent it; never success.
STATUS_BLOCKED = "blocked"
#: A real, validated artifact exists.
STATUS_READY = "ready"
#: A stage failed and the job will not continue without a new attempt.
STATUS_FAILED = "failed"
#: The requester stopped the job.
STATUS_CANCELLED = "cancelled"

STATUSES: tuple[str, ...] = (
    STATUS_DRAFT,
    STATUS_APPROVED,
    STATUS_RUNNING,
    STATUS_ASSEMBLING,
    STATUS_BLOCKED,
    STATUS_READY,
    STATUS_FAILED,
    STATUS_CANCELLED,
)

#: Statuses that consume an account's active-job allowance.
ACTIVE_STATUSES: tuple[str, ...] = (
    STATUS_DRAFT,
    STATUS_APPROVED,
    STATUS_RUNNING,
    STATUS_ASSEMBLING,
    STATUS_BLOCKED,
)

#: Statuses a job can never leave.
TERMINAL_STATUSES: tuple[str, ...] = (STATUS_READY, STATUS_FAILED, STATUS_CANCELLED)

#: Permitted transitions. A target's tuple is the set of statuses it may be
#: entered from; there is no wildcard, so an unlisted move is refused rather
#: than guessed at. ``blocked -> approved`` is the reviewed re-arm after an
#: operator fixed a provider, a licence or a budget.
ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    STATUS_APPROVED: (STATUS_DRAFT, STATUS_BLOCKED),
    STATUS_RUNNING: (STATUS_APPROVED,),
    STATUS_ASSEMBLING: (STATUS_RUNNING,),
    STATUS_BLOCKED: (STATUS_APPROVED, STATUS_RUNNING, STATUS_ASSEMBLING),
    STATUS_READY: (STATUS_ASSEMBLING,),
    STATUS_FAILED: (STATUS_APPROVED, STATUS_RUNNING, STATUS_ASSEMBLING),
    STATUS_CANCELLED: (
        STATUS_DRAFT,
        STATUS_APPROVED,
        STATUS_RUNNING,
        STATUS_ASSEMBLING,
        STATUS_BLOCKED,
    ),
}

# --- Rights ---------------------------------------------------------------

#: Documented basis for using this material exists (an explicit clearance mark
#: written by whoever owns or uploaded it).
RIGHTS_VERIFIED = "verified"
#: Nobody has recorded a licence decision for this material.
RIGHTS_UNCHECKED = "unchecked"
#: The material is explicitly not usable for this purpose, or is unavailable.
RIGHTS_REJECTED = "rejected"

RIGHTS_STATES: tuple[str, ...] = (RIGHTS_VERIFIED, RIGHTS_UNCHECKED, RIGHTS_REJECTED)

#: Metadata markers an uploader or operator may set on a topic source. Anything
#: else (including a bare boolean) leaves the material ``unchecked``: a claim we
#: cannot read is not a clearance.
_RIGHTS_CLEARED_MARKERS = frozenset({"cleared", "verified", "licensed", "owned"})
_RIGHTS_REJECTED_MARKERS = frozenset({"rejected", "restricted", "denied", "prohibited"})

# --- Limits ---------------------------------------------------------------

#: A lesson video that needs more than this many scenes is not one video; the
#: learner should split the topic. Bounded so a 200-objective goal cannot turn
#: one request into hours of rendering.
DEFAULT_MAX_SCENES = 8
#: Total narration characters across all segments.
DEFAULT_MAX_NARRATION_CHARS = 4000
#: Total planned duration, in seconds.
DEFAULT_MAX_DURATION_SECONDS = 480
#: Jobs an account may hold in an active status at once.
DEFAULT_MAX_ACTIVE_JOBS = 2
#: Jobs an account may create per rolling 24 hours.
DEFAULT_MAX_JOBS_PER_DAY = 6

_UNIT_NARRATION_SECOND = "narration_second"
_UNIT_NARRATION_CHARACTER = "narration_character"
_UNIT_VISUAL_SCENE = "visual_scene"
#: Narration may be priced per second (a duration-billed provider) or per
#: character (a synthesis-billed one, which is how Azure Speech works). Either
#: is accepted; neither is invented.
_NARRATION_UNITS: tuple[str, ...] = (_UNIT_NARRATION_CHARACTER, _UNIT_NARRATION_SECOND)
_COST_UNITS: tuple[str, ...] = (*_NARRATION_UNITS, _UNIT_VISUAL_SCENE)


@dataclass(frozen=True, slots=True)
class VideoLimits:
    """Resolved, validated limits for one generation request."""

    max_scenes: int = DEFAULT_MAX_SCENES
    max_narration_chars: int = DEFAULT_MAX_NARRATION_CHARS
    max_duration_seconds: int = DEFAULT_MAX_DURATION_SECONDS
    max_active_jobs: int = DEFAULT_MAX_ACTIVE_JOBS
    max_jobs_per_day: int = DEFAULT_MAX_JOBS_PER_DAY

    def as_dict(self) -> dict[str, int]:
        return {
            "max_scenes": self.max_scenes,
            "max_narration_chars": self.max_narration_chars,
            "max_duration_seconds": self.max_duration_seconds,
            "max_active_jobs": self.max_active_jobs,
            "max_jobs_per_day": self.max_jobs_per_day,
        }


@dataclass(frozen=True, slots=True)
class VideoPolicy:
    """The deployment's resolved video policy."""

    limits: VideoLimits
    require_verified_rights: bool
    currency: str
    per_job_max: float | None
    pricing: dict[str, float]
    #: Human-readable notes about settings that were ignored or defaulted. They
    #: are surfaced to the operator, never to the learner.
    problems: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "policy_version": POLICY_VERSION,
            "limits": self.limits.as_dict(),
            "rights": {"require_verified": self.require_verified_rights},
            "budget": {
                "currency": self.currency,
                "per_job_max": self.per_job_max,
                "priced_units": sorted(self.pricing),
            },
            "problems": list(self.problems),
        }


def _settings_file() -> Path:
    # Resolved per call, like the other settings readers, so a deployment whose
    # paths are re-homed (or a test that redirects them) is honoured.
    from deeptutor.services.path_service import get_path_service

    return get_path_service().get_settings_file(SETTINGS_FILENAME)


def _coerce_int(value: Any, default: int, *, minimum: int, problems: list[str], name: str) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        problems.append(f"limits.{name} is not an integer; using {default}.")
        return default
    if parsed < minimum:
        problems.append(f"limits.{name} is below {minimum}; using {default}.")
        return default
    return parsed


def _coerce_price(value: Any, *, problems: list[str], name: str) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        problems.append(f"budget.pricing.{name} is not a number; ignored.")
        return None
    if parsed < 0 or parsed != parsed:  # NaN guard
        problems.append(f"budget.pricing.{name} is not a usable price; ignored.")
        return None
    return parsed


def resolve_policy(raw: Any = None) -> VideoPolicy:
    """Normalize a settings document into a :class:`VideoPolicy`.

    Unknown and malformed values are reported in ``problems`` and replaced by
    the conservative default — never by a permissive one.
    """

    problems: list[str] = []
    document = raw if isinstance(raw, dict) else {}

    limits_raw = document.get("limits")
    limits_raw = limits_raw if isinstance(limits_raw, dict) else {}
    limits = VideoLimits(
        max_scenes=_coerce_int(
            limits_raw.get("max_scenes"),
            DEFAULT_MAX_SCENES,
            minimum=1,
            problems=problems,
            name="max_scenes",
        ),
        max_narration_chars=_coerce_int(
            limits_raw.get("max_narration_chars"),
            DEFAULT_MAX_NARRATION_CHARS,
            minimum=200,
            problems=problems,
            name="max_narration_chars",
        ),
        max_duration_seconds=_coerce_int(
            limits_raw.get("max_duration_seconds"),
            DEFAULT_MAX_DURATION_SECONDS,
            minimum=30,
            problems=problems,
            name="max_duration_seconds",
        ),
        max_active_jobs=_coerce_int(
            limits_raw.get("max_active_jobs"),
            DEFAULT_MAX_ACTIVE_JOBS,
            minimum=1,
            problems=problems,
            name="max_active_jobs",
        ),
        max_jobs_per_day=_coerce_int(
            limits_raw.get("max_jobs_per_day"),
            DEFAULT_MAX_JOBS_PER_DAY,
            minimum=1,
            problems=problems,
            name="max_jobs_per_day",
        ),
    )

    rights_raw = document.get("rights")
    rights_raw = rights_raw if isinstance(rights_raw, dict) else {}
    require_verified_raw = rights_raw.get("require_verified", False)
    if not isinstance(require_verified_raw, bool):
        # An unreadable rights policy must not quietly relax the requirement.
        problems.append("rights.require_verified is not a boolean; requiring verified rights.")
        require_verified = True
    else:
        require_verified = require_verified_raw

    budget_raw = document.get("budget")
    budget_raw = budget_raw if isinstance(budget_raw, dict) else {}
    currency = str(budget_raw.get("currency") or "").strip().upper()
    per_job_max = _coerce_price(
        budget_raw.get("per_job_max"), problems=problems, name="per_job_max"
    )
    pricing_raw = budget_raw.get("pricing")
    pricing: dict[str, float] = {}
    if isinstance(pricing_raw, dict):
        for unit, value in pricing_raw.items():
            if unit not in _COST_UNITS:
                # An unrecognized unit is not a price for anything we bill.
                problems.append(f"budget.pricing.{unit} is not a known cost unit; ignored.")
                continue
            price = _coerce_price(value, problems=problems, name=unit)
            if price is not None:
                pricing[unit] = price
    if pricing and not currency:
        problems.append("budget.pricing is set without budget.currency; prices will not be used.")
        pricing = {}

    return VideoPolicy(
        limits=limits,
        require_verified_rights=require_verified,
        currency=currency,
        per_job_max=per_job_max,
        pricing=pricing,
        problems=tuple(problems),
    )


def load_policy() -> VideoPolicy:
    """Read ``video_generation.json``; a missing or broken file means defaults.

    A broken document resolves to the conservative defaults with a recorded
    problem rather than raising: a page must be able to explain that nothing is
    configured, and the defaults already block every paid stage.
    """

    path = _settings_file()
    if not path.exists():
        return resolve_policy({})
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        logger.warning("Could not read %s: %s", path.name, exc)
        return resolve_policy({})
    policy = resolve_policy(raw)
    if policy.problems:
        logger.warning("Video policy problems: %s", "; ".join(policy.problems))
    return policy


# --- Rights ---------------------------------------------------------------


def source_rights(source: Any) -> tuple[str, str]:
    """The rights state of one topic source and the basis for that state.

    Returns ``(state, basis_code)``. ``basis_code`` is a stable identifier the
    client translates; it never contains source text.
    """

    metadata = getattr(source, "metadata", None)
    metadata = metadata if isinstance(metadata, dict) else {}
    if not bool(getattr(source, "available", True)):
        return RIGHTS_REJECTED, "source_unavailable"

    marker = str(metadata.get("rights") or metadata.get("license") or "").strip().lower()
    if marker in _RIGHTS_REJECTED_MARKERS:
        return RIGHTS_REJECTED, "explicitly_restricted"
    if marker in _RIGHTS_CLEARED_MARKERS:
        return RIGHTS_VERIFIED, "source_metadata"
    # Absent, free-text or unknown markers leave the material unchecked. A
    # licence string nobody validated is not a clearance.
    return RIGHTS_UNCHECKED, "not_recorded"


def rights_blockers(plan: dict[str, Any], policy: VideoPolicy) -> list[dict[str, Any]]:
    """Blockers implied by the rights states attached to a plan's sources."""

    blockers: list[dict[str, Any]] = []
    rejected: list[str] = []
    unchecked: list[str] = []
    for row in plan.get("source_summary") or []:
        if not isinstance(row, dict):
            continue
        state = str(row.get("rights") or RIGHTS_UNCHECKED)
        name = str(row.get("name") or "")
        if state == RIGHTS_REJECTED:
            rejected.append(name)
        elif state == RIGHTS_UNCHECKED and bool(row.get("used")):
            # Only a material the script actually draws on can taint the video.
            unchecked.append(name)
    if rejected:
        blockers.append(
            {
                "stage": "sources",
                "code": "rights_rejected",
                "params": {"count": len(rejected)},
            }
        )
    if unchecked and policy.require_verified_rights:
        blockers.append(
            {
                "stage": "sources",
                "code": "rights_unverified",
                "params": {"count": len(unchecked)},
            }
        )
    return blockers


# --- Limits ---------------------------------------------------------------


def plan_usage(plan: dict[str, Any]) -> dict[str, int]:
    """Measured size of a plan, computed from the plan itself."""

    segments = [row for row in plan.get("segments") or [] if isinstance(row, dict)]
    narration_chars = sum(len(str(row.get("narration") or "")) for row in segments)
    duration = sum(int(row.get("estimated_seconds") or 0) for row in segments)
    return {
        "scenes": len(segments),
        "narration_chars": narration_chars,
        "duration_seconds": duration,
    }


def limit_blockers(plan: dict[str, Any], limits: VideoLimits) -> list[dict[str, Any]]:
    """Blockers for a plan that exceeds the configured size ceiling."""

    usage = plan_usage(plan)
    blockers: list[dict[str, Any]] = []
    if usage["scenes"] > limits.max_scenes:
        blockers.append(
            {
                "stage": "script",
                "code": "scene_limit_exceeded",
                "params": {"actual": usage["scenes"], "limit": limits.max_scenes},
            }
        )
    if usage["narration_chars"] > limits.max_narration_chars:
        blockers.append(
            {
                "stage": "script",
                "code": "narration_limit_exceeded",
                "params": {"actual": usage["narration_chars"], "limit": limits.max_narration_chars},
            }
        )
    if usage["duration_seconds"] > limits.max_duration_seconds:
        blockers.append(
            {
                "stage": "script",
                "code": "duration_limit_exceeded",
                "params": {
                    "actual": usage["duration_seconds"],
                    "limit": limits.max_duration_seconds,
                },
            }
        )
    return blockers


def account_blockers(
    active_jobs: int, jobs_last_day: int, limits: VideoLimits
) -> list[dict[str, Any]]:
    """Blockers for an account that is already at its own generation ceiling."""

    blockers: list[dict[str, Any]] = []
    if active_jobs >= limits.max_active_jobs:
        blockers.append(
            {
                "stage": "account",
                "code": "active_job_limit",
                "params": {"active": active_jobs, "limit": limits.max_active_jobs},
            }
        )
    if jobs_last_day >= limits.max_jobs_per_day:
        blockers.append(
            {
                "stage": "account",
                "code": "daily_job_limit",
                "params": {"created": jobs_last_day, "limit": limits.max_jobs_per_day},
            }
        )
    return blockers


# --- Cost -----------------------------------------------------------------


def estimate_cost(plan: dict[str, Any], policy: VideoPolicy) -> dict[str, Any]:
    """What this job would cost, or an explicit statement that it is unknown.

    The estimate is produced only from an operator-supplied price table. With no
    table the answer is ``estimated_total=None`` and ``priced=False``; a caller
    must not treat that as zero.

    Narration is priced by character when a character price is configured and by
    second otherwise, because that is how the two kinds of provider bill. Only
    the units actually used appear in ``units``, so an estimate never implies a
    unit it did not charge for.
    """

    usage = plan_usage(plan)
    narration_unit = next((unit for unit in _NARRATION_UNITS if unit in policy.pricing), None)
    units: dict[str, int] = {}
    if narration_unit is not None:
        units[narration_unit] = (
            usage["narration_chars"]
            if narration_unit == _UNIT_NARRATION_CHARACTER
            else usage["duration_seconds"]
        )
    if _UNIT_VISUAL_SCENE in policy.pricing:
        units[_UNIT_VISUAL_SCENE] = usage["scenes"]

    missing = [unit for unit in (_UNIT_VISUAL_SCENE,) if unit not in policy.pricing]
    if narration_unit is None:
        missing.insert(0, _UNIT_NARRATION_CHARACTER)
    if missing or not policy.currency:
        return {
            "priced": False,
            "currency": policy.currency,
            "estimated_total": None,
            "units": units,
            "missing_units": missing,
            "reason_key": "pricingUnavailable",
        }
    total = sum(units[unit] * policy.pricing[unit] for unit in units)
    return {
        "priced": True,
        "currency": policy.currency,
        "estimated_total": round(total, 4),
        "units": units,
        "missing_units": [],
        "reason_key": "",
    }


def budget_blockers(estimate: dict[str, Any], policy: VideoPolicy) -> list[dict[str, Any]]:
    """Blockers that stop a paid stage before any provider is contacted."""

    if not estimate.get("priced"):
        return [
            {
                "stage": "cost",
                "code": "pricing_unverified",
                "params": {"currency": policy.currency},
            }
        ]
    if policy.per_job_max is None:
        return [{"stage": "cost", "code": "budget_unconfigured", "params": {}}]
    total = float(estimate.get("estimated_total") or 0.0)
    if total > policy.per_job_max:
        return [
            {
                "stage": "cost",
                "code": "budget_exceeded",
                "params": {"estimated": round(total, 4), "limit": policy.per_job_max},
            }
        ]
    return []


# --- Combined validation --------------------------------------------------


def validate_generation(
    *,
    plan: dict[str, Any],
    policy: VideoPolicy,
    readiness: dict[str, Any],
    include_cost: bool = True,
) -> dict[str, Any]:
    """Everything that stands between an approved plan and a real video.

    ``readiness`` is the probed capability report (see
    :mod:`deeptutor.services.media.readiness`). ``include_cost`` is false only
    when no provider call is imminent — a purely local assembly still needs the
    tool and the rights, but not a price.
    """

    blockers: list[dict[str, Any]] = []
    blockers.extend(rights_blockers(plan, policy))
    blockers.extend(limit_blockers(plan, policy.limits))

    unsupported = [
        row
        for row in plan.get("segments") or []
        if isinstance(row, dict) and str(row.get("support") or "") == "unsupported"
    ]
    if unsupported:
        blockers.append(
            {
                "stage": "script",
                "code": "evidence_insufficient",
                "params": {"segments": len(unsupported), "total": len(plan.get("segments") or [])},
            }
        )

    for stage, missing_code, unapproved_code in (
        ("narration", "narration_provider_missing", "narration_provider_unapproved"),
        ("visuals", "visual_provider_missing", "visual_provider_unapproved"),
    ):
        stage_state = readiness.get(stage)
        stage_state = stage_state if isinstance(stage_state, dict) else {}
        if not stage_state.get("configured"):
            blockers.append({"stage": stage, "code": missing_code, "params": {}})
        elif not stage_state.get("approved"):
            blockers.append(
                {
                    "stage": stage,
                    "code": unapproved_code,
                    "params": {"provider": str(stage_state.get("provider") or "")},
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
        # The binaries exist but this build may not encode: a GPL/nonfree build,
        # or no permitted encoder pair. Distinct from "not installed" because the
        # fix is a different build, not an install.
        blockers.append(
            {
                "stage": "assembly",
                "code": "assembly_codec_unavailable",
                "params": {"reason": str(assembly.get("codec_blocked") or "")},
            }
        )

    estimate = estimate_cost(plan, policy)
    paid_stage_configured = any(
        bool((readiness.get(stage) or {}).get("configured")) for stage in ("narration", "visuals")
    )
    if include_cost and paid_stage_configured:
        # A provider is configured, so a real request is one step away: the
        # budget has to be knowable before that step is taken.
        blockers.extend(budget_blockers(estimate, policy))

    return {
        "policy_version": POLICY_VERSION,
        "blockers": blockers,
        "blocked": bool(blockers),
        "estimate": estimate,
        "usage": plan_usage(plan),
        "limits": policy.limits.as_dict(),
    }


def transition_allowed(current: str, target: str) -> bool:
    """Whether *current* may move to *target*. Unknown statuses never move."""

    if current == target:
        # Idempotent: re-approving an approved job is not an error and creates
        # no second job.
        return current in STATUSES
    allowed = ALLOWED_TRANSITIONS.get(target)
    return bool(allowed and current in allowed)


def blocker_codes(blockers: Iterable[dict[str, Any]]) -> tuple[str, ...]:
    """Stable ordered codes, for asserting on a blocker set in tests and logs."""

    return tuple(str(item.get("code") or "") for item in blockers if isinstance(item, dict))


__all__ = [
    "ACTIVE_STATUSES",
    "ALLOWED_TRANSITIONS",
    "DEFAULT_MAX_ACTIVE_JOBS",
    "DEFAULT_MAX_DURATION_SECONDS",
    "DEFAULT_MAX_JOBS_PER_DAY",
    "DEFAULT_MAX_NARRATION_CHARS",
    "DEFAULT_MAX_SCENES",
    "POLICY_VERSION",
    "RIGHTS_REJECTED",
    "RIGHTS_STATES",
    "RIGHTS_UNCHECKED",
    "RIGHTS_VERIFIED",
    "SETTINGS_FILENAME",
    "STATUSES",
    "STATUS_APPROVED",
    "STATUS_ASSEMBLING",
    "STATUS_BLOCKED",
    "STATUS_CANCELLED",
    "STATUS_DRAFT",
    "STATUS_FAILED",
    "STATUS_READY",
    "STATUS_RUNNING",
    "TERMINAL_STATUSES",
    "VideoLimits",
    "VideoPolicy",
    "account_blockers",
    "blocker_codes",
    "budget_blockers",
    "estimate_cost",
    "limit_blockers",
    "load_policy",
    "plan_usage",
    "resolve_policy",
    "rights_blockers",
    "source_rights",
    "transition_allowed",
    "validate_generation",
]
