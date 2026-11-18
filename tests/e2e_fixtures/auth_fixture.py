"""Live authentication E2E fixture: the accounts the suite signs in as.

The authentication suite used to depend on an admin account that existed only
in a previously prepared home, so it failed — or, worse, silently skipped a
journey — from a fresh home. It now provisions every account it needs, with the
adults-only declaration recorded through the product call, and reports the
credentials plus the audience mode in force.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from tests.e2e_fixtures.accounts import audience_mode, provision_account

ADMIN = "e2e_ci_admin"
LEARNER = "e2e_ci_learner"
LEARNER_B = "e2e_ci_learner_b"
PASSWORD = "E2e-Ci-Passw0rd!41"


def enable_auth() -> None:
    from deeptutor.services.config.runtime_settings import (
        get_runtime_settings_service,
        load_auth_settings,
    )

    settings = load_auth_settings()
    settings["enabled"] = True
    get_runtime_settings_service().save_auth(settings)


def provision() -> dict[str, Any]:
    enable_auth()
    # The first account in an empty store is the bootstrap admin; creating the
    # admin first keeps the later learners at role="user".
    admin = provision_account(ADMIN, PASSWORD, role="admin", preset="standard")
    # Standard adult accounts: an adults-only deployment must not sign in as the
    # managed ``learner`` preset, whose grant targets a 9-12 age band.
    learner = provision_account(LEARNER, PASSWORD, role="user")
    learner_b = provision_account(LEARNER_B, PASSWORD, role="user")
    return {
        "audience": audience_mode(),
        "password": PASSWORD,
        "admin": {"username": ADMIN, "id": str(admin.get("id") or ""), "role": "admin"},
        "learner": {
            "username": LEARNER,
            "id": str(learner.get("id") or ""),
            "role": "user",
        },
        "learner_b": {
            "username": LEARNER_B,
            "id": str(learner_b.get("id") or ""),
            "role": "user",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["provision"])
    parser.parse_args()
    print(json.dumps(provision(), sort_keys=True))


if __name__ == "__main__":
    main()
