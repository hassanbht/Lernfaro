"""The gate between an approved script and a paid provider call.

These tests are about refusal. Every one of them asserts that something is
*blocked* for a stated reason, because the failure that matters is a pipeline
that proceeds when it should not: unapproved provider, unknown price, rejected
licence, or a status transition that lets a cancelled job look finished.
"""

from __future__ import annotations

from deeptutor.learning import video_policy as policy


def _readiness(*, narration=False, visuals=False, assembly=False) -> dict:
    return {
        "narration": {
            "configured": narration,
            "approved": narration,
            "provider": "dashscope" if narration else "",
        },
        "visuals": {
            "configured": visuals,
            "approved": visuals,
            "provider": "openai" if visuals else "",
        },
        "assembly": {"available": assembly, "missing": [] if assembly else ["ffmpeg", "ffprobe"]},
    }


def _plan(*, support="supported", rights="unchecked", narration="A linear equation is one term."):
    return {
        "policy_version": "video_script.v1",
        "path_id": "p1",
        "title": "Algebra",
        "segments": [
            {
                "segment_id": "seg_01",
                "kp_id": "kp1",
                "narration": narration,
                "support": support,
                "estimated_seconds": 12,
            }
        ],
        "source_summary": [
            {
                "sid": "s1",
                "name": "Textbook",
                "kind": "book",
                "used": True,
                "rights": rights,
                "rights_basis": "not_recorded",
            }
        ],
    }


# --- lifecycle ------------------------------------------------------------


def test_a_cancelled_job_can_never_become_ready():
    assert not policy.transition_allowed(policy.STATUS_CANCELLED, policy.STATUS_READY)
    assert not policy.transition_allowed(policy.STATUS_DRAFT, policy.STATUS_READY)
    assert not policy.transition_allowed(policy.STATUS_APPROVED, policy.STATUS_READY)
    assert policy.transition_allowed(policy.STATUS_ASSEMBLING, policy.STATUS_READY)


def test_only_a_reviewed_plan_may_start_generating():
    assert policy.transition_allowed(policy.STATUS_APPROVED, policy.STATUS_RUNNING)
    assert not policy.transition_allowed(policy.STATUS_DRAFT, policy.STATUS_RUNNING)
    assert not policy.transition_allowed(policy.STATUS_BLOCKED, policy.STATUS_RUNNING)


def test_states_are_idempotent_and_unknown_states_are_inert():
    for status in policy.STATUSES:
        assert policy.transition_allowed(status, status)
    assert not policy.transition_allowed("invented", "invented")
    assert not policy.transition_allowed(policy.STATUS_DRAFT, "invented")


# --- settings -------------------------------------------------------------


def test_defaults_block_every_paid_stage():
    resolved = policy.resolve_policy({})

    assert resolved.require_verified_rights is False
    assert resolved.pricing == {}
    assert resolved.currency == ""
    assert resolved.per_job_max is None
    assert resolved.limits.max_scenes == policy.DEFAULT_MAX_SCENES


def test_an_unreadable_rights_flag_fails_closed():
    resolved = policy.resolve_policy({"rights": {"require_verified": "yes"}})

    assert resolved.require_verified_rights is True
    assert any("require_verified" in problem for problem in resolved.problems)


def test_prices_without_a_currency_are_not_used():
    resolved = policy.resolve_policy(
        {"budget": {"pricing": {"narration_second": 0.002}}}
    )

    assert resolved.pricing == {}
    assert resolved.currency == ""


def test_malformed_limits_fall_back_to_the_documented_default():
    resolved = policy.resolve_policy(
        {"limits": {"max_scenes": "many", "max_duration_seconds": -5}}
    )

    assert resolved.limits.max_scenes == policy.DEFAULT_MAX_SCENES
    assert resolved.limits.max_duration_seconds == policy.DEFAULT_MAX_DURATION_SECONDS
    assert len(resolved.problems) == 2


# --- rights ---------------------------------------------------------------


def test_rights_are_three_states_and_rejected_always_blocks():
    assert policy.blocker_codes(policy.rights_blockers(_plan(rights="rejected"), policy.resolve_policy({}))) == (
        "rights_rejected",
    )


def test_unchecked_rights_are_allowed_unless_the_deployment_requires_verified():
    permissive = policy.resolve_policy({})
    assert policy.rights_blockers(_plan(rights="unchecked"), permissive) == []

    strict = policy.resolve_policy({"rights": {"require_verified": True}})
    assert policy.blocker_codes(policy.rights_blockers(_plan(rights="unchecked"), strict)) == (
        "rights_unverified",
    )
    assert policy.rights_blockers(_plan(rights="verified"), strict) == []


def test_material_the_script_did_not_use_cannot_block_it():
    plan = _plan(rights="verified")
    plan["source_summary"].append(
        {
            "sid": "s2",
            "name": "Unused notes",
            "kind": "notebook",
            "used": False,
            "rights": "unchecked",
        }
    )

    assert policy.rights_blockers(plan, policy.resolve_policy({"rights": {"require_verified": True}})) == []


def test_source_rights_reads_markers_and_availability():
    class Source:
        def __init__(self, metadata, available=True):
            self.metadata = metadata
            self.available = available

    assert policy.source_rights(Source({"rights": "cleared"})) == ("verified", "source_metadata")
    assert policy.source_rights(Source({"rights": "restricted"})) == (
        "rejected",
        "explicitly_restricted",
    )
    assert policy.source_rights(Source({})) == ("unchecked", "not_recorded")
    assert policy.source_rights(Source({"rights": "cleared"}, available=False)) == (
        "rejected",
        "source_unavailable",
    )


# --- limits ---------------------------------------------------------------


def test_a_plan_over_the_scene_limit_is_refused():
    plan = _plan()
    plan["segments"] = plan["segments"] * 4
    limits = policy.VideoLimits(max_scenes=2)

    assert policy.blocker_codes(policy.limit_blockers(plan, limits)) == ("scene_limit_exceeded",)


def test_account_ceilings_are_reported_separately():
    limits = policy.VideoLimits(max_active_jobs=2, max_jobs_per_day=3)

    assert policy.blocker_codes(policy.account_blockers(2, 3, limits)) == (
        "active_job_limit",
        "daily_job_limit",
    )
    assert policy.account_blockers(1, 1, limits) == []


# --- cost -----------------------------------------------------------------


def test_an_unpriced_plan_reports_no_estimate_instead_of_zero():
    estimate = policy.estimate_cost(_plan(), policy.resolve_policy({}))

    assert estimate["priced"] is False
    assert estimate["estimated_total"] is None
    assert estimate["reason_key"] == "pricingUnavailable"
    # ``units`` names only the units that were actually priced. With no price
    # table nothing is charged, and the operator is told which prices are
    # missing instead of being shown a quantity that implies a cost.
    assert estimate["units"] == {}
    assert estimate["missing_units"] == ["narration_character", "visual_scene"]
    # The quantities themselves are still measured from the plan, so an
    # operator-supplied price multiplies real numbers rather than zero.
    assert policy.plan_usage(_plan()) == {
        "scenes": 1,
        "narration_chars": len("A linear equation is one term."),
        "duration_seconds": 12,
    }


def test_a_configured_price_produces_an_estimate_and_a_ceiling_check():
    priced = policy.resolve_policy(
        {
            "budget": {
                "currency": "usd",
                "per_job_max": 1.0,
                "pricing": {"narration_second": 0.01, "visual_scene": 0.05},
            }
        }
    )

    estimate = policy.estimate_cost(_plan(), priced)
    assert estimate["priced"] is True
    assert estimate["currency"] == "USD"
    assert estimate["estimated_total"] == 0.17
    assert policy.budget_blockers(estimate, priced) == []

    without_ceiling = policy.resolve_policy(
        {
            "budget": {
                "currency": "usd",
                "pricing": {"narration_second": 0.01, "visual_scene": 0.05},
            }
        }
    )
    assert policy.blocker_codes(policy.budget_blockers(estimate, without_ceiling)) == (
        "budget_unconfigured",
    )

    tiny = policy.resolve_policy(
        {
            "budget": {
                "currency": "usd",
                "per_job_max": 0.01,
                "pricing": {"narration_second": 0.01, "visual_scene": 0.05},
            }
        }
    )
    assert policy.blocker_codes(policy.budget_blockers(estimate, tiny)) == ("budget_exceeded",)


# --- combined -------------------------------------------------------------


def test_this_deployment_blocks_every_later_stage_and_says_which():
    verdict = policy.validate_generation(
        plan=_plan(), policy=policy.resolve_policy({}), readiness=_readiness()
    )

    assert verdict["blocked"] is True
    assert policy.blocker_codes(verdict["blockers"]) == (
        "narration_provider_missing",
        "visual_provider_missing",
        "assembly_tool_missing",
    )
    # No provider is configured, so no billable call is imminent and pricing is
    # not yet the thing standing in the way.
    assert "pricing_unverified" not in policy.blocker_codes(verdict["blockers"])


def test_a_configured_but_unapproved_provider_is_reported_as_unapproved():
    readiness = _readiness(assembly=True)
    readiness["narration"] = {"configured": True, "approved": False, "provider": "vendored"}

    verdict = policy.validate_generation(
        plan=_plan(), policy=policy.resolve_policy({}), readiness=readiness
    )

    assert "narration_provider_unapproved" in policy.blocker_codes(verdict["blockers"])


def test_a_fully_capable_deployment_still_needs_a_verified_price():
    verdict = policy.validate_generation(
        plan=_plan(),
        policy=policy.resolve_policy({}),
        readiness=_readiness(narration=True, visuals=True, assembly=True),
    )

    assert policy.blocker_codes(verdict["blockers"]) == ("pricing_unverified",)


def test_insufficient_evidence_blocks_generation_even_with_every_capability():
    verdict = policy.validate_generation(
        plan=_plan(support="unsupported"),
        policy=policy.resolve_policy(
            {
                "budget": {
                    "currency": "usd",
                    "per_job_max": 5,
                    "pricing": {"narration_second": 0.01, "visual_scene": 0.05},
                }
            }
        ),
        readiness=_readiness(narration=True, visuals=True, assembly=True),
    )

    assert policy.blocker_codes(verdict["blockers"]) == ("evidence_insufficient",)
