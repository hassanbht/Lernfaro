"""Test-only wiring between the installation admission authority and a real reservation.

C10 built the authority and left it unwired on purpose. C11 has to know whether it
*can* be wired — whether a claim and an owner reservation can be kept honest across
two SQLite files that no transaction spans, and what happens at each crash point.
This module is that wiring, and only that wiring.

It is not a feature. Three properties keep it out of production:

1. **Constructor gate.** :class:`IntegratedAdmission` refuses to exist without a
   :class:`HarnessTicket`, and the only issuer is a test. That is a guard against
   accidents, not a security boundary — Python has no such thing.
2. **No selection path.** Nothing here reads an environment variable, a settings
   file, a request field or a feature flag. There is no way to switch it on.
3. **No import.** No production module imports this one; a test asserts that by
   scanning the tree, which is the only claim that can actually hold.

What the sequence guarantees, and what it does not
--------------------------------------------------
The authority claim and the owner reservation are two writes in two files. There is
no distributed transaction here and none is claimed: after the claim commits, the
owner write can fail, and after the owner write commits, the process can die before
the linkage is recorded. What makes that survivable is that every step leaves
durable evidence of how far it got:

``claimed``            capacity held, owner ledger untouched -> safe to release
``owner_write_failed`` capacity held, nothing reserved         -> safe to release
``linked``             both records exist and are correlated   -> recoverable
``intent``             the dispatch may have left the process  -> NEVER auto-release
``settled``            consumption measured and reconciled     -> final

So the two rules that matter are structural: **nothing may be dispatched before the
``intent`` mark exists**, and **a claim at ``intent`` is held, not released**, even
if no settlement ever arrives. A crash cannot silently erase admitted capacity
because capacity is only released by an explicit, annotated proof of non-dispatch.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import reservations
from .admission_authority import (
    STATE_HELD,
    STATE_RELEASED,
    STATE_RESERVED,
    STATE_SETTLED,
    Claim,
    InstallationAdmissionAuthority,
)

logger = logging.getLogger(__name__)

#: The marker only the test harness issues. Kept as a value so a copy of this
#: module in some future patch is obvious in review rather than subtle.
HARNESS_MARKER = "c11-isolated-admission-harness"

#: Link states, mirrored onto the authority claim's ``stage`` annotation.
STAGE_CLAIMED = "claimed"
STAGE_OWNER_WRITE_FAILED = "owner_write_failed"
STAGE_LINKED = "linked"
STAGE_INTENT = "intent"
STAGE_SETTLED = "settled"
STAGE_RELEASED = "released"

#: Stages that prove no provider transport could have started.
SAFE_TO_RELEASE = (STAGE_CLAIMED, STAGE_OWNER_WRITE_FAILED)

_LINK_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS ai_admission_links (
        claim_key TEXT PRIMARY KEY,
        reservation_id TEXT NOT NULL,
        dimension TEXT NOT NULL,
        amount REAL NOT NULL,
        owner_id TEXT NOT NULL,
        state TEXT NOT NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        detail_json TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_admission_links_reservation "
    "ON ai_admission_links(reservation_id)",
)


class ProductionActivationRefused(RuntimeError):
    """Raised when anything but the isolated harness tries to construct the adapter."""


class DispatchRefused(RuntimeError):
    """Raised when a caller tries to send before admission evidence is durable."""


@dataclass(frozen=True)
class HarnessTicket:
    """Proof that the caller is the test harness. Deliberately hard to fake by accident."""

    marker: str

    def __post_init__(self) -> None:
        if self.marker != HARNESS_MARKER:
            raise ProductionActivationRefused(
                "the integrated admission adapter is test-only and was constructed "
                "without a harness ticket"
            )

    @classmethod
    def for_tests(cls) -> "HarnessTicket":
        return cls(marker=HARNESS_MARKER)


@dataclass(frozen=True)
class LinkedAdmission:
    """One admission attempt, and exactly how far it got."""

    claim_key: str
    dimension: str
    amount: float
    admitted: bool
    stage: str
    reservation_id: str = ""
    reason: str = ""
    claim_state: str = STATE_RELEASED
    owner_state: str = ""
    duplicate: bool = False

    @property
    def may_dispatch(self) -> bool:
        """Only a linked reservation with a durable intent mark may leave the process."""

        return bool(self.admitted and self.stage == STAGE_INTENT and self.reservation_id)

    def as_dict(self) -> dict[str, Any]:
        return {
            "claim_key": self.claim_key,
            "dimension": self.dimension,
            "amount": self.amount,
            "admitted": self.admitted,
            "stage": self.stage,
            "reservation_id": self.reservation_id,
            "reason": self.reason,
            "claim_state": self.claim_state,
            "owner_state": self.owner_state,
            "duplicate": self.duplicate,
            "may_dispatch": self.may_dispatch,
        }


def _now() -> float:
    return datetime.now(timezone.utc).timestamp()


class IntegratedAdmission:
    """The real reservation lifecycle, with an installation claim in front of it."""

    def __init__(
        self,
        *,
        authority: InstallationAdmissionAuthority,
        ledger_path: Path | str,
        owner: str,
        installation: str,
        ticket: HarnessTicket,
        window: str = "daily",
    ):
        if not isinstance(ticket, HarnessTicket):
            raise ProductionActivationRefused(
                "the integrated admission adapter requires a test harness ticket"
            )
        self.authority = authority
        self.ledger_path = Path(ledger_path)
        self.owner = owner
        self.installation = installation
        self.window = window
        self._ensure_links()

    # -- plumbing ---------------------------------------------------------

    def _connect(self):
        from deeptutor.utils.secret_files import ensure_private_directory, ensure_private_file

        ensure_private_directory(self.ledger_path.parent)
        conn = sqlite3.connect(self.ledger_path, timeout=15, isolation_level=None)
        ensure_private_file(self.ledger_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _ensure_links(self) -> None:
        with closing(self._connect()) as conn:
            for statement in _LINK_SCHEMA:
                conn.execute(statement)

    def _write_link(self, *, claim_key: str, reservation_id: str, dimension: str, amount: float) -> None:
        moment = _now()
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO ai_admission_links (claim_key, reservation_id, dimension,"
                " amount, owner_id, state, created_at, updated_at, detail_json)"
                " VALUES (?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(claim_key) DO UPDATE SET state = excluded.state,"
                " updated_at = excluded.updated_at",
                (
                    claim_key,
                    reservation_id,
                    dimension,
                    float(amount),
                    self.owner,
                    STAGE_LINKED,
                    moment,
                    moment,
                    "{}",
                ),
            )

    def _link(self, claim_key: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM ai_admission_links WHERE claim_key = ?", (claim_key,)
            ).fetchone()
        return dict(row) if row else None

    def _owner_row(self, reservation_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT reservation_state, status, dispatch_state, dispatch_proven"
                " FROM ai_reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
        return dict(row) if row else None

    def _claim_stage(self, claim_key: str) -> str:
        found = self.authority.claim(claim_key)
        if not found:
            return ""
        return str(found["detail"].get("stage") or "")

    def _claim_state(self, claim_key: str) -> str:
        found = self.authority.claim(claim_key)
        return str(found["state"]) if found else ""

    # -- lifecycle --------------------------------------------------------

    def reserve(
        self,
        *,
        claim_key: str,
        dimension: str,
        amount: float,
        limit: float | None,
        request: reservations.ReservationRequest,
        now: float | None = None,
    ) -> LinkedAdmission:
        """Claim installation capacity, then persist the owner's reservation.

        A refusal at the claim returns before anything is written to the owner
        ledger: a request that does not fit must not leave a reservation behind
        that could later look like consumption.
        """

        claim: Claim = self.authority.admit(
            claim_key=claim_key,
            dimension=dimension,
            amount=amount,
            limit=limit,
            window=self.window,
            now=now,
            external_id=request.external_id,
        )
        if not claim.admitted:
            return LinkedAdmission(
                claim_key=claim_key,
                dimension=dimension,
                amount=amount,
                admitted=False,
                stage="",
                reason=claim.reason,
            )
        if claim.duplicate:
            # A redelivered attempt: the claim already exists. Reuse its recorded
            # reservation rather than opening a second one.
            link = self._link(claim_key)
            return LinkedAdmission(
                claim_key=claim_key,
                dimension=dimension,
                amount=float(claim.amount),
                admitted=True,
                stage=self._claim_stage(claim_key),
                reservation_id=str((link or {}).get("reservation_id") or ""),
                reason="duplicate_claim",
                duplicate=True,
            )

        self.authority.annotate(claim_key=claim_key, stage=STAGE_CLAIMED, reservation_id="")

        try:
            admission = reservations.reserve(request)
        except Exception:
            # The claim is held and annotated as never-linked. Recovery may release
            # it, because this branch proves no transport was attempted.
            self.authority.annotate(claim_key=claim_key, stage=STAGE_OWNER_WRITE_FAILED)
            logger.debug("owner reservation failed after an installation claim", exc_info=True)
            return LinkedAdmission(
                claim_key=claim_key,
                dimension=dimension,
                amount=amount,
                admitted=False,
                stage=STAGE_OWNER_WRITE_FAILED,
                reason="owner_reservation_failed",
            )

        try:
            self._write_link(
                claim_key=claim_key,
                reservation_id=admission.reservation_id,
                dimension=dimension,
                amount=amount,
            )
        except Exception:
            # The reservation exists and the claim is held; only the correlation is
            # missing. Annotating the claim keeps that recoverable, and refusing
            # dispatch is the conservative outcome.
            self.authority.annotate(
                claim_key=claim_key,
                stage=STAGE_OWNER_WRITE_FAILED,
                reservation_id=admission.reservation_id,
                unlinked=True,
            )
            return LinkedAdmission(
                claim_key=claim_key,
                dimension=dimension,
                amount=amount,
                admitted=False,
                stage=STAGE_OWNER_WRITE_FAILED,
                reservation_id=admission.reservation_id,
                reason="link_write_failed",
            )

        self.authority.annotate(
            claim_key=claim_key,
            stage=STAGE_LINKED,
            reservation_id=admission.reservation_id,
        )
        return LinkedAdmission(
            claim_key=claim_key,
            dimension=dimension,
            amount=amount,
            admitted=True,
            stage=STAGE_LINKED,
            reservation_id=admission.reservation_id,
            reason=admission.reason,
        )

    def mark_intent(self, admission: LinkedAdmission) -> LinkedAdmission:
        """Record durable dispatch intent for the linked reservation.

        Until this returns, :attr:`LinkedAdmission.may_dispatch` is false and the
        harness transport refuses to run. This is the only ordering guarantee that
        stops an unrecorded dispatch from becoming free capacity.
        """

        if not admission.admitted or not admission.reservation_id:
            raise DispatchRefused("cannot mark intent for an admission that was refused")
        reservations.mark_dispatch_intent(admission.reservation_id)
        self.authority.annotate(claim_key=admission.claim_key, stage=STAGE_INTENT)
        return LinkedAdmission(
            claim_key=admission.claim_key,
            dimension=admission.dimension,
            amount=admission.amount,
            admitted=True,
            stage=STAGE_INTENT,
            reservation_id=admission.reservation_id,
            reason=admission.reason,
        )

    def settle(
        self,
        admission: LinkedAdmission,
        *,
        status: str = "completed",
        usage: reservations.UsageEvidence | None = None,
        amount: float | None = None,
    ) -> bool:
        """Settle the owner reservation, then the installation claim, once.

        Owner first: if the process dies between them the claim stays ``reserved``
        and the owner row is settled, which recovery reads as "settled but
        unreconciled" and resolves by settling the claim at the owner's figure.
        The other order would let a claim settle against a reservation that was
        never written.
        """

        if not admission.reservation_id:
            return False
        settled = reservations.settle(admission.reservation_id, status=status, usage=usage)
        self.authority.settle(admission.claim_key, amount=amount, now=None)
        self.authority.annotate(claim_key=admission.claim_key, stage=STAGE_SETTLED)
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE ai_admission_links SET state = ?, updated_at = ? WHERE claim_key = ?",
                (STAGE_SETTLED, _now(), admission.claim_key),
            )
        return settled

    # -- recovery and inspection -----------------------------------------

    def sync_status(self, claim_key: str) -> dict[str, Any]:
        """Compare the claim against the owner ledger it should correspond to.

        This is the honest answer to "are these two files telling the same story",
        and it is what an operator would inspect before trusting a limit.
        """

        link = self._link(claim_key)
        claim_state = self._claim_state(claim_key)
        stage = self._claim_stage(claim_key)
        if link is None:
            return {
                "claim_key": claim_key,
                "consistent": False,
                "reason": "no_link_record",
                "claim_state": claim_state,
                "stage": stage,
            }
        owner = self._owner_row(str(link["reservation_id"]))
        if owner is None:
            return {
                "claim_key": claim_key,
                "consistent": False,
                "reason": "owner_reservation_missing",
                "claim_state": claim_state,
                "stage": stage,
            }
        owner_state = str(owner.get("reservation_state") or "")
        expected = {
            STATE_SETTLED: {"settled", "held_conservative"},
            STATE_RELEASED: {"released"},
        }.get(claim_state)
        consistent = expected is None or owner_state in expected
        return {
            "claim_key": claim_key,
            "consistent": consistent,
            "reason": "" if consistent else f"claim_{claim_state}_owner_{owner_state}",
            "claim_state": claim_state,
            "stage": stage,
            "owner_state": owner_state,
            "reservation_id": str(link["reservation_id"]),
        }

    def recover(self, *, older_than_seconds: float = 900.0, now: float | None = None) -> dict[str, Any]:
        """Resolve outstanding claims from durable evidence, never from timestamps alone.

        * ``claimed`` / ``owner_write_failed`` with no owner reservation -> the
          dispatch provably never happened, so the capacity is released.
        * ``linked`` with a settled owner row -> settle the claim at the owner's figure.
        * anything at ``intent`` -> held. A dispatch may have left the process.

        Two workers running this concurrently apply the same transitions twice and
        the second sees them already done, because every branch is guarded by the
        state it expects.
        """

        moment = float(now if now is not None else _now())
        del older_than_seconds  # kept for call-site compatibility; evidence decides
        released: list[str] = []
        held: list[str] = []
        reconciled: list[str] = []
        for claim in self.authority.claims(limit=1000):
            key = str(claim["claim_key"])
            if str(claim["state"]) != STATE_RESERVED:
                continue
            stage = self._claim_stage(key)
            link = self._link(key)
            if stage in SAFE_TO_RELEASE and link is None:
                if self.authority.release(key):
                    released.append(key)
                    continue
            if stage == STAGE_LINKED and link is not None:
                owner = self._owner_row(str(link["reservation_id"]))
                owner_state = str((owner or {}).get("reservation_state") or "")
                dispatch_state = str((owner or {}).get("dispatch_state") or "")
                if owner and owner_state == "settled":
                    self.authority.settle(key, now=moment)
                    self.authority.annotate(claim_key=key, stage=STAGE_SETTLED)
                    reconciled.append(key)
                    continue
                if owner and dispatch_state == "not_attempted":
                    # The ledger itself says nothing left the process, and no intent
                    # mark exists: this is positive evidence of non-dispatch, not a
                    # guess from a timestamp.
                    if self.authority.release(key):
                        with closing(self._connect()) as conn:
                            conn.execute(
                                "UPDATE ai_admission_links SET state = ?, updated_at = ?"
                                " WHERE claim_key = ?",
                                (STAGE_RELEASED, moment, key),
                            )
                        released.append(key)
                    continue
            # Anything else may have been dispatched: hold it, keep the capacity.
            if self.authority.hold(key, now=moment):
                held.append(key)
        return {
            "released": released,
            "held": held,
            "reconciled": reconciled,
            "evaluated_at": moment,
        }


__all__ = [
    "HARNESS_MARKER",
    "SAFE_TO_RELEASE",
    "STAGE_CLAIMED",
    "STAGE_INTENT",
    "STAGE_LINKED",
    "STAGE_OWNER_WRITE_FAILED",
    "STAGE_SETTLED",
    "DispatchRefused",
    "HarnessTicket",
    "IntegratedAdmission",
    "LinkedAdmission",
    "ProductionActivationRefused",
]
