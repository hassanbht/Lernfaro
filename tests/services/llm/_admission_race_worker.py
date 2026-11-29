"""One admission attempt in its own process (C10 race evidence).

The installation-wide claim must be atomic *across processes*, so the test that
proves it cannot use threads: threads share a Python process and would pass even
with an in-memory lock that a second worker would never see. This module is the
whole of one worker: open the authority, try one claim at a fixed instant, print
the outcome as JSON, exit.

Usage::

    python _admission_race_worker.py <db> <dimension> <limit> <claim_key> <amount> <now>
"""

from __future__ import annotations

import json
import sys


def main(argv: list[str]) -> int:
    db, dimension, limit, claim_key, amount, now = argv[1:7]
    from deeptutor.services.llm.admission_authority import InstallationAdmissionAuthority

    authority = InstallationAdmissionAuthority(db)
    claim = authority.admit(
        claim_key=claim_key,
        dimension=dimension,
        amount=float(amount),
        limit=float(limit),
        window="daily",
        now=float(now),
    )
    print(json.dumps(claim.as_dict()), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
