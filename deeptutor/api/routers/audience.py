"""The product-audience endpoint: read the declared audience, accept the age term.

This router is mounted at ``/api/audience`` and is deliberately the *only*
application surface an unacknowledged account may use besides its own session
status and logout. Everything else is refused by the gate in
:mod:`deeptutor.api.routers.auth`, so the account cannot be asked to agree and
then be shown the product before agreeing.

The account id is taken from the verified token and never from the request body.
A client may say *that it accepts*; it cannot say *who accepted*, cannot choose
the version it accepted, and cannot assert that an acceptance exists.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from deeptutor.api.routers.auth import require_auth
from deeptutor.multi_user import audience as audience_policy
from deeptutor.multi_user import audience_acceptance
from deeptutor.services.auth import AUTH_ENABLED, TokenPayload

router = APIRouter()

#: i18n key the interface uses for the guardian refusal. Kept as a stable string
#: here so the backend reason and the translated sentence cannot drift apart.
GUARDIAN_UNAVAILABLE_REASON = "guardianUnavailableAdultsOnly"

_LEARNER_REASON = "learnerAccountsUnavailableAdultsOnly"


def _refuse(feature: str, reason_key: str, message: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "reason_key": reason_key,
            "message": message,
            "feature": feature,
            "audience_mode": audience_policy.resolve().mode,
        },
    )


def require_guardian_audience() -> None:
    """Refuse guardian and child-supervision surfaces in an adult-only deployment.

    A guardian relationship exists so an adult can supervise a *minor's* account:
    it shares progress, materials and restrictions between two accounts on the
    premise that one of them cannot consent for themselves. In a product offered
    only to adults that premise is gone, so the feature is unavailable rather than
    merely hidden from navigation — a direct request is refused here, which is
    what keeps the boundary a server rule instead of a UI omission.

    Existing relationship records are preserved untouched. They become dormant:
    nothing reads them while this mode is active, and choosing a different product
    scope later revives them without a migration.
    """

    if not audience_policy.resolve().adults_only:
        return
    _refuse(
        "guardian",
        GUARDIAN_UNAVAILABLE_REASON,
        (
            "Guardian and child supervision features are not available because "
            "this deployment serves adults only."
        ),
    )


def require_adult_learner_accounts() -> None:
    """Refuse the child-oriented account preset in an adult-only deployment."""

    if not audience_policy.resolve().adults_only:
        return
    _refuse(
        "learnerAccounts",
        _LEARNER_REASON,
        (
            "Child-oriented learning accounts are not available because this "
            "deployment serves adults only."
        ),
    )


class AudienceAcknowledgementRequest(BaseModel):
    """What an account submits to accept the declaration.

    ``policy_version`` is echoed from the text the person actually read. A
    mismatch means they agreed to different words and the server refuses rather
    than recording consent it did not obtain.
    """

    accept: bool = False
    policy_version: str = Field(default="", max_length=64)


def _standing(
    policy: audience_policy.AudiencePolicy, current: TokenPayload | None
) -> dict[str, Any] | None:
    """Whose acceptance counts for this request.

    An authenticated request is always judged as its account, so a deployment
    that merely *has* a local-install record cannot use it to wave an account
    through. A request with no account is only reachable when the deployment runs
    without accounts at all, and is judged as the install.
    """

    if current is not None:
        return audience_acceptance.eligibility(
            current.user_id,
            policy=policy,
            username=current.username,
        )
    if AUTH_ENABLED:
        # No token but accounts are on: `require_auth` already refused, so this is
        # only reachable from an internal call site. Report nothing rather than
        # inventing an install-level standing that does not apply here.
        return None
    return audience_acceptance.local_eligibility(policy=policy)


@router.get("")
async def read_audience(
    current: TokenPayload | None = Depends(require_auth),
) -> dict[str, Any]:
    """The declared audience plus the standing of whoever is asking under it."""

    policy = audience_policy.resolve()
    return {
        "policy": policy.as_dict(),
        "account": _standing(policy, current),
    }


@router.post("/acknowledge")
async def acknowledge_audience(
    payload: AudienceAcknowledgementRequest,
    current: TokenPayload | None = Depends(require_auth),
) -> dict[str, Any]:
    """Record this account's acceptance of the current declaration."""

    policy = audience_policy.resolve()
    if not policy.adults_only:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "reason_key": "audienceDeclarationNotInForce",
                "message": (
                    "This deployment has not declared an adult-only audience, so "
                    "there is no declaration to accept."
                ),
            },
        )
    if not payload.accept:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "reason_key": "audienceDeclarationDeclined",
                "message": "The age declaration must be accepted to continue.",
            },
        )
    if payload.policy_version and payload.policy_version != audience_policy.POLICY_VERSION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "reason_key": "audienceDeclarationVersionMismatch",
                "message": (
                    "The declaration changed while this page was open. Reload and "
                    "read the current version before accepting it."
                ),
            },
        )

    try:
        if current is None:
            if AUTH_ENABLED:  # pragma: no cover - require_auth refuses first
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Not authenticated",
                )
            # A single-user install has no account to attribute this to; the
            # acknowledgement is recorded against the install instead.
            record = audience_acceptance.record_local_acceptance(policy=policy)
        else:
            record = audience_acceptance.record_acceptance(
                current.user_id,
                username=current.username,
                policy=policy,
            )
    except audience_acceptance.AudienceStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "reason_key": "audienceRecordUnavailable",
                "message": str(exc),
            },
        ) from exc

    return {
        "ok": True,
        "accepted_at": record["accepted_at"],
        "policy_version": record["policy_version"],
        "account": _standing(policy, current),
    }
