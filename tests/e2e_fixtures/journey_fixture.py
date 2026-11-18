"""Fresh identities for the source-to-course journey (Phase 4.41).

The journey must start from a learner who owns nothing: the adaptive and SRS
assertions are only meaningful when the path being graded is the learner's only
path. A fixed username achieved that with a hand-prepared home and then broke
the moment the suite ran against a fresh one — the account did not exist at all.

This fixture provisions unique accounts per run (a random suffix keeps repeated
runs in the same home from sharing state) and records the adults-only
declaration through the product call.
"""

from __future__ import annotations

import argparse
import json
import uuid
from typing import Any

from tests.e2e_fixtures.accounts import audience_mode, provision_account
from tests.e2e_fixtures.auth_fixture import enable_auth


def provision() -> dict[str, Any]:
    enable_auth()
    suffix = uuid.uuid4().hex[:8]
    learner = f"e2e_journey_{suffix}"
    learner_b = f"e2e_journey_b_{suffix}"
    password = f"E2e-Journey-{uuid.uuid4().hex[:10]}!"
    # The product promotes the first account in an empty store to admin, so a
    # dedicated admin is created first; the journey's learners must be role=user
    # or the journey would be running as an administrator.
    #
    # They are ``standard`` accounts, not ``learner``-preset ones: Lernfaro is
    # adults-only, and the learner preset is the managed-learner identity
    # (age_band "9-12", capability allowlist), which the product correctly
    # refuses to give KB creation and course authoring. Standard adult accounts
    # are the product's ordinary user, which is who walks this journey.
    provision_account(f"e2e_journey_admin_{suffix}", password, role="admin", preset="standard")
    record_a = provision_account(learner, password, role="user")
    record_b = provision_account(learner_b, password, role="user")
    return {
        "audience": audience_mode(),
        "password": password,
        "learner": {"username": learner, "id": str(record_a.get("id") or "")},
        "learner_b": {"username": learner_b, "id": str(record_b.get("id") or "")},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["provision"])
    parser.parse_args()
    print(json.dumps(provision(), sort_keys=True))


if __name__ == "__main__":
    main()
