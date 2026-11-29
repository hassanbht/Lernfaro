"""One integrated admission attempt in its own process (C11 crash and race evidence).

Runs the *real* reservation lifecycle behind an installation claim, then optionally
dies at a chosen point with ``os._exit`` — a real process death, not an exception,
because the failure being tested is "the process is gone and the two files disagree".

Usage::

    python _integrated_admission_worker.py <authority_db> <ledger> <owner> <key> \
        <dimension> <amount> <limit> [stop_after] [crash]

``stop_after`` is one of claim | reserve | intent | transport | settle | complete.
``crash`` is ``crash`` to exit non-zero at that point, ``ok`` to finish normally.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path


def main(argv: list[str]) -> int:
    (
        authority_db,
        ledger,
        owner,
        key,
        dimension,
        amount,
        limit,
        stop_after,
        mode,
    ) = argv[1:10]

    from deeptutor.services.llm import admission_authority, admission_integration, reservations

    ledger_path = Path(ledger)
    reservations.ensure_schema(ledger_path)
    reservations._ledger_path = lambda: ledger_path  # noqa: SLF001 - test harness
    reservations._owner = lambda: (owner, "install-1")  # noqa: SLF001
    reservations.load_policy = lambda: reservations.AdmissionPolicy()  # noqa: SLF001

    authority = admission_authority.InstallationAdmissionAuthority(Path(authority_db))
    adapter = admission_integration.IntegratedAdmission(
        authority=authority,
        ledger_path=ledger_path,
        owner=owner,
        installation="install-1",
        ticket=admission_integration.HarnessTicket.for_tests(),
    )

    def die() -> None:
        if mode == "crash":
            sys.stdout.flush()
            os._exit(9)

    request = reservations.ReservationRequest(
        capability="chat",
        provider="openai",
        model="gpt-4o-mini",
        bound=reservations.TokenBound(input_tokens=50, output_tokens=50, kind="requested_output_cap"),
        idempotency_key=f"attempt:{key}",
    )

    claim = adapter.reserve(
        claim_key=key,
        dimension=dimension,
        amount=float(amount),
        limit=float(limit),
        request=request,
    )
    if stop_after == "claim":
        die()
        print(json.dumps({"stage": "claim", **claim.as_dict()}), flush=True)
        return 0

    if not claim.admitted:
        print(json.dumps({"stage": "refused", **claim.as_dict()}), flush=True)
        return 0

    if stop_after == "reserve":
        die()
        print(json.dumps({"stage": "reserve", **claim.as_dict()}), flush=True)
        return 0

    linked = adapter.mark_intent(claim)
    if stop_after == "intent":
        die()
        print(json.dumps({"stage": "intent", **linked.as_dict()}), flush=True)
        return 0

    # The "transport" is deliberately a local function that refuses to run unless
    # admission evidence is durable. No provider is contacted in any test.
    if not linked.may_dispatch:
        print(json.dumps({"stage": "refused", "reason": "no durable intent"}), flush=True)
        return 0
    if stop_after == "transport":
        die()

    adapter.settle(
        linked,
        status="completed",
        usage=reservations.UsageEvidence(
            input_tokens=40, output_tokens=30, source="provider_reported"
        ),
        amount=float(amount),
    )
    if stop_after == "settle":
        die()

    sync = adapter.sync_status(key)
    print(
        json.dumps(
            {
                "stage": "complete",
                "claim_key": key,
                "reservation_id": linked.reservation_id,
                "may_dispatch": linked.may_dispatch,
                "sync": sync,
                "trace": uuid.uuid4().hex[:8],
            }
        ),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
