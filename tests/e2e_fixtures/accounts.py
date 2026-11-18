"""Test-account provisioning shared by every live E2E fixture.

A live suite must provision every account it signs in as. It must also satisfy
the product's adults-only declaration the same way a browser session does, or
the deployment's own gate will (correctly) refuse the learner with
``audienceAgeDeclarationRequired`` — a fixture defect, not a product one.

Nothing here bypasses authentication or the audience gate: the account is
created through ``save_user`` and the declaration is recorded through
``audience_acceptance.record_acceptance``, the same product call the acknowledge
route uses.
"""

from __future__ import annotations

from typing import Any


def provision_account(
    username: str,
    password: str,
    *,
    role: str = "user",
    preset: str = "standard",
) -> dict[str, Any]:
    """Create (or re-save) one account and record the adult declaration if required.

    ``preset`` defaults to ``standard`` on purpose. This is an adults-only
    deployment: the ``learner`` preset installs the managed-learner grant
    (``age_band "9-12"``, capabilities limited to chat and immersive reading),
    which is a child-style identity and is therefore the wrong account for these
    suites. A standard adult account keeps ``role="user"`` — the operator
    surfaces stay closed — while owning the workspace, KB and course routes the
    product grants an ordinary authenticated adult.
    """

    from deeptutor.multi_user import audience, audience_acceptance
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import hash_password

    record = save_user(username, hash_password(password), role=role, preset=preset)
    policy = audience.resolve()
    user_id = str((record or {}).get("id") or "")
    if (
        policy.mode == audience.MODE_ADULTS_ONLY
        and user_id
        and audience_acceptance.acceptance_for(user_id) is None
    ):
        audience_acceptance.record_acceptance(user_id, username=username, policy=policy)
    return record


def audience_mode() -> str:
    """The audience declaration in force for this process, for reporting."""

    from deeptutor.multi_user import audience

    return audience.resolve().mode


__all__ = ["audience_mode", "provision_account"]
