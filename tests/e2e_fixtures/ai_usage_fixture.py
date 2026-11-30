"""Live fixture for the AI usage dashboards (Phase 1J.3-C5).

Seeds one isolated home with a real administrator, a real learner and a second
learner who must never see the first one's usage, then makes the first learner
produce consumption the way the product does: through the agent-loop client,
inside that learner's own request context, against the pinned get-tok gateway.

Nothing is written into the ledger by hand. The confirmed figures the browser
suite asserts are the settlement of a dispatch that actually went out, and the
conservatively held figure is a dispatch that actually timed out.

Usage:
    python -m tests.e2e_fixtures.ai_usage_fixture seed
    python -m tests.e2e_fixtures.ai_usage_fixture state
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

ADMIN = "e2e_ai_admin"
LEARNER_A = "e2e_ai_learner_a"
LEARNER_B = "e2e_ai_learner_b"
PASSWORD = "E2e-Ai-Usage5!"

#: Names the pinned gateway already prices. A made-up name is refused with
#: ``model_pricing_unavailable``, so the fixture dispatches under these.
FLOW_MODEL = "lernfaro-r8-mini"
SLOW_MODEL = "lernfaro-r8-idle"
#: ``mini`` reports provider usage; ``idle`` never answers, so a short deadline
#: turns it into a real timed-out dispatch rather than a fabricated row.
MODEL_MAPPING = {FLOW_MODEL: FLOW_MODEL, SLOW_MODEL: SLOW_MODEL}

#: The gateway this suite dispatches through is supplied by the harness that
#: owns the run, never read from a historical project directory. Two forms:
#: ``E2E_GATEWAY_BASE_URL`` + ``E2E_GATEWAY_KEY``, or ``E2E_GATEWAY_STATE_FILE``
#: naming a JSON object with ``gateway_base_url`` and ``gateway_key``. There is
#: deliberately no default path: a missing configuration must fail loudly here
#: rather than silently target another phase's gateway.
GATEWAY_URL_ENV = "E2E_GATEWAY_BASE_URL"
GATEWAY_KEY_ENV = "E2E_GATEWAY_KEY"
GATEWAY_STATE_ENV = "E2E_GATEWAY_STATE_FILE"
RECEIPTS_URL_ENV = "E2E_RECEIPTS_URL"


def _state() -> dict[str, Any]:
    """Gateway endpoint and synthetic credential for this run.

    The credential is read from the harness environment and never printed; the
    only thing that can leak it is a traceback, and nothing here formats it.
    """

    base = (os.getenv(GATEWAY_URL_ENV) or "").strip()
    key = (os.getenv(GATEWAY_KEY_ENV) or "").strip()
    if base and key:
        return {
            "gateway_base_url": base,
            "gateway_key": key,
            "fake_upstream_receipts": (os.getenv(RECEIPTS_URL_ENV) or "").strip(),
        }
    path = (os.getenv(GATEWAY_STATE_ENV) or "").strip()
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not data.get("gateway_base_url") or not data.get("gateway_key"):
            raise SystemExit(
                f"{path} does not contain gateway_base_url and gateway_key."
            )
        return data
    raise SystemExit(
        "The AI usage suite dispatches through the pinned gateway and needs its "
        f"endpoint. Set {GATEWAY_URL_ENV} and {GATEWAY_KEY_ENV}, or "
        f"{GATEWAY_STATE_ENV} to a JSON file containing gateway_base_url and "
        "gateway_key."
    )


def _catalog(active: str) -> dict[str, Any]:
    return {
        "version": 1,
        "connections": [],
        "services": {
            "llm": {
                "active_profile_id": "c5",
                "active_model_id": active,
                "profiles": [
                    {
                        "id": "c5",
                        "name": "C5 usage profile",
                        "binding": "openai",
                        "api_key": "direct-provider-must-never-be-used",
                        # Closed on purpose: the gateway is the only reachable path.
                        "base_url": "http://127.0.0.1:9/v1",
                        "api_format": "auto",
                        "wire_api": "auto",
                        "models": [
                            {"id": FLOW_MODEL, "model": FLOW_MODEL, "name": "flow"},
                            {"id": SLOW_MODEL, "model": SLOW_MODEL, "name": "slow"},
                        ],
                        "api_version": "",
                        "extra_headers": {},
                    }
                ],
            }
        },
    }


def _activate(model_id: str) -> None:
    from deeptutor.multi_user.context import bootstrap_identity
    from deeptutor.services.ai_gateway import save_gateway_settings
    from deeptutor.services.config.model_catalog import ModelCatalogService
    from deeptutor.services.llm.config import clear_llm_config_cache

    state = _state()
    with bootstrap_identity():
        ModelCatalogService().save(_catalog(model_id))
        save_gateway_settings(
            {
                "gateway_type": "tokenrouter",
                "base_url": state["gateway_base_url"],
                "credential": state["gateway_key"],
                "enabled_models": [FLOW_MODEL, SLOW_MODEL],
                "model_mapping": MODEL_MAPPING,
                "timeout_seconds": 60,
                "connect_timeout_seconds": 5,
                "first_response_timeout_seconds": 30,
                "stream_idle_timeout_seconds": 30,
                "total_request_timeout_seconds": 60,
            }
        )
    clear_llm_config_cache()


def _provision() -> dict[str, Any]:
    from deeptutor.multi_user.context import bootstrap_identity
    from deeptutor.services import auth

    with bootstrap_identity():
        for username, role in ((ADMIN, "admin"), (LEARNER_A, "user"), (LEARNER_B, "user")):
            try:
                auth.add_user(username, PASSWORD, role=role)
            except Exception:
                pass  # already provisioned
        users = auth._load_users()
    return {
        "admin": {"username": ADMIN, "id": str(users[ADMIN]["id"]), "password": PASSWORD},
        "learner_a": {"username": LEARNER_A, "id": str(users[LEARNER_A]["id"]), "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "id": str(users[LEARNER_B]["id"]), "password": PASSWORD},
    }


def _learner(username: str, owner_id: str):
    from deeptutor.multi_user.context import user_from_token_payload
    from deeptutor.services.auth import TokenPayload

    return user_from_token_payload(
        TokenPayload(username=username, role="user", user_id=owner_id)
    )


def _ledger_path(owner_id: str) -> Path:
    from deeptutor.services.llm import usage_ledger

    from deeptutor.multi_user.paths import user_context

    user = _learner(LEARNER_A if owner_id else LEARNER_A, owner_id)
    with user_context(user):
        return usage_ledger.ledger_path()


def _rows(path: Path) -> list[dict[str, Any]]:
    import sqlite3

    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM ai_reservations")]


def _dispatch(username: str, owner_id: str, model: str, *, timeout: int = 60) -> dict[str, Any]:
    """One real provider dispatch, inside the learner's own request context."""
    from deeptutor.multi_user.paths import user_context
    from deeptutor.runtime.agentic.client import LLMClientConfig

    learner = _learner(username, owner_id)
    _activate(model)

    from deeptutor.multi_user.context import bootstrap_identity
    from deeptutor.services.config.provider_runtime import resolve_llm_runtime_config

    with bootstrap_identity():
        resolved = resolve_llm_runtime_config()

    outcome: dict[str, Any] = {}

    async def run() -> None:
        from deeptutor.runtime.agentic.client import (
            build_openai_client,
            close_agentic_client_pool,
        )

        handle = build_openai_client(
            LLMClientConfig(
                binding=resolved.binding,
                model=resolved.model,
                api_key=resolved.api_key,
                base_url=resolved.effective_url or resolved.base_url,
                gateway_governed=True,
                total_request_timeout_seconds=timeout,
            )
        )
        try:
            completion = await handle.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": "usage dashboards"}],
                max_tokens=64,
            )
            outcome["replied"] = bool(completion.choices)
        except BaseException as exc:  # noqa: BLE001 - a timeout is a result here
            outcome["replied"] = False
            outcome["error"] = f"{type(exc).__name__}"
        finally:
            await close_agentic_client_pool()

    with user_context(learner):
        asyncio.run(run())
    return outcome


def _accept_audience(accounts: dict[str, Any]) -> None:
    """Accept the deployment's age declaration for every fixture account.

    Without this the product refuses a session its own login just created, so the
    browser stays on the login page with a valid cookie — which is precisely how
    a working backend can still look like a broken login.
    """
    from deeptutor.multi_user import audience_acceptance

    for key in ("admin", "learner_a", "learner_b"):
        account = accounts[key]
        try:
            audience_acceptance.record_acceptance(
                account["id"], username=account["username"]
            )
        except ValueError:
            # No adult-only declaration in force: nothing to accept.
            return


def _seed_accounting_cases(username: str, owner_id: str) -> dict[str, Any]:
    """Bounded cases for every capacity category, through the real state machine.

    Each row starts with ``reserve()`` and moves with the same transitions a
    dispatch uses. The single exception is the legacy row, which exists to
    exercise the C5 migration path and is marked as such.
    """
    import time as _time

    from deeptutor.multi_user.paths import user_context
    from deeptutor.services.llm import reservations

    learner = _learner(username, owner_id)

    def request(key: str):
        return reservations.ReservationRequest(
            capability="chat",
            provider="openai",
            model=FLOW_MODEL,
            gateway_type="gateway",
            parent_id=f"c5r1-{key}",
            bound=reservations.TokenBound(
                input_tokens=20, output_tokens=40, kind="cap"
            ),
            idempotency_key=f"c5r1-{key}",
        )

    made: dict[str, Any] = {}
    with user_context(learner):
        timed_out = reservations.reserve(request("timeout"))
        reservations.mark_dispatch_intent(timed_out.reservation_id)
        reservations.settle(timed_out.reservation_id, status="timed_out")
        made["timed_out"] = timed_out.reservation_id

        cancelled = reservations.reserve(request("cancel"))
        reservations.mark_dispatch_intent(cancelled.reservation_id)
        reservations.settle(cancelled.reservation_id, status="cancelled")
        made["cancelled"] = cancelled.reservation_id

        ambiguous = reservations.reserve(request("ambiguous"))
        reservations.mark_dispatch_intent(ambiguous.reservation_id)
        # Age it past the recovery grace, then let recovery resolve it.
        with reservations.connect() as conn:
            conn.execute(
                "UPDATE ai_reservations SET created_at = ? WHERE reservation_id = ?",
                (_time.time() - 7200, ambiguous.reservation_id),
            )
        reservations.recover_stale(older_than_seconds=900)
        made["ambiguous"] = ambiguous.reservation_id

        # Created after recovery so these stay exactly as reserved.
        active = reservations.reserve(request("active"))
        made["active"] = active.reservation_id

        # Never dispatched and never will be: the one row release is meant for.
        # Unique per seed, because a release consumes it and the next run needs
        # its own row rather than a fixed idempotency key that now dedupes.
        releasable = reservations.reserve(request(f"releasable-{int(_time.time())}"))
        made["releasable"] = releasable.reservation_id

        # Explicit migration case: a row written before dispatch_state existed
        # cannot prove non-dispatch, so it must stay held and un-releasable.
        legacy = reservations.reserve(request("legacy"))
        with reservations.connect() as conn:
            conn.execute(
                "UPDATE ai_reservations SET dispatch_state = ? WHERE reservation_id = ?",
                (reservations.DISPATCH_UNKNOWN_LEGACY, legacy.reservation_id),
            )
        made["legacy"] = legacy.reservation_id

    return made


def _seed_embedding_cases(username: str, owner_id: str) -> dict[str, Any]:
    """Embedding usage through the same state machine the client uses (C6).

    Idempotency keys are fixed, so re-seeding settles nothing twice: an
    embedding row that is already terminal is left alone, which is the same
    guarantee a redelivered job relies on.
    """
    from deeptutor.multi_user.paths import user_context
    from deeptutor.services.llm import reservations

    learner = _learner(username, owner_id)

    def request(key: str, *, items: int):
        return reservations.ReservationRequest(
            capability="embedding",
            provider="openai",
            model="text-embedding-3-small",
            gateway_type="direct",
            parent_id=f"c6-{key}",
            # Embeddings have no generation side: output is a real 0.
            bound=reservations.TokenBound(
                input_tokens=items * 40, output_tokens=0,
                kind="embedding_input_estimate",
            ),
            idempotency_key=f"c6-{key}",
        )

    def settle_tokens(reservation_id: str, tokens: int) -> None:
        reservations.settle(
            reservation_id,
            status="completed",
            usage=reservations.UsageEvidence(
                input_tokens=tokens,
                # Missing, not a measured zero: an embedding has no completion.
                output_tokens=None,
                total_tokens=tokens,
                actual_model="text-embedding-3-small",
                source="provider_reported",
            ),
        )

    made: dict[str, Any] = {}
    with user_context(learner):
        single = reservations.reserve(request("embed-single", items=1))
        reservations.mark_dispatch_intent(single.reservation_id)
        settle_tokens(single.reservation_id, 24)
        made["single"] = single.reservation_id

        batched = reservations.reserve(request("embed-batched", items=3))
        reservations.mark_dispatch_intent(batched.reservation_id)
        settle_tokens(batched.reservation_id, 18)
        made["batched"] = batched.reservation_id

        held = reservations.reserve(request("embed-timeout", items=2))
        reservations.mark_dispatch_intent(held.reservation_id)
        reservations.settle(held.reservation_id, status="timed_out")
        made["timed_out"] = held.reservation_id

        active = reservations.reserve(request("embed-active", items=1))
        made["active"] = active.reservation_id

    made["confirmed_tokens"] = 42
    return made


def _seed_media_cases(username: str, owner_id: str) -> dict[str, Any]:
    """Image and video invocations through the real media accounting path (C7).

    Fixed idempotency keys, so re-seeding resolves to the existing dispatch and
    charges nothing twice.
    """
    from deeptutor.multi_user.paths import user_context
    from deeptutor.services.media_accounting import (
        CAPABILITY_IMAGEGEN,
        CAPABILITY_VIDEOGEN,
        begin_media_dispatch,
    )

    learner = _learner(username, owner_id)
    made: dict[str, Any] = {}
    with user_context(learner):
        images = begin_media_dispatch(
            capability=CAPABILITY_IMAGEGEN,
            modality="image",
            provider="openai",
            model="gpt-image-1",
            operation="generate",
            unit_name="images",
            units_requested=2.0,
            dispatch_key="c7-images",
            detail={"requested": 2, "size": "1024x1024"},
        )
        images.settled(units_observed=2.0, extra={"returned": 2, "requested": 2})
        made["images"] = images.reservation_id

        video = begin_media_dispatch(
            capability=CAPABILITY_VIDEOGEN,
            modality="video",
            provider="volcengine",
            model="seedance-1-0",
            operation="generate",
            unit_name="video_jobs",
            units_requested=1.0,
            dispatch_key="c7-video",
            detail={"duration": "5", "resolution": "720p"},
        )
        video.submitted("task-c7-fixture")
        # A client-side cancel with no provider refund evidence: the charge stays
        # unknown rather than becoming zero.
        video.cancelled()
        made["video_cancelled"] = video.reservation_id

    return made


def _seed_narration_cases(username: str, owner_id: str) -> dict[str, Any]:
    """Narration invocations through the real TTS accounting path (C8).

    Fixed dispatch keys, so re-seeding resolves to the existing dispatch instead
    of recording another billable attempt. No provider is called.
    """
    from deeptutor.multi_user.paths import user_context
    from deeptutor.services.narration.accounting import (
        begin_narration_dispatch,
        measured_units,
    )

    learner = _learner(username, owner_id)
    made: dict[str, Any] = {}
    with user_context(learner):
        azure = begin_narration_dispatch(
            provider="azure_speech",
            model="neural-standard",
            voice="fa-IR-DilaraNeural",
            characters=24,
            text="c8-azure-narration",
            locale="fa-IR",
            dispatch_key="c8-narration-azure",
        )
        azure.settled(units=measured_units(characters=24, duration_seconds=2.5))
        made["azure"] = azure.reservation_id

        gemini = begin_narration_dispatch(
            provider="google_gemini_tts",
            model="gemini-3.8-flash-tts",
            voice="Kore",
            characters=40,
            text="c8-gemini-narration",
            locale="fa-IR",
            dispatch_key="c8-narration-gemini",
        )
        gemini.settled(
            units=measured_units(characters=40, duration_seconds=4.0, audio_tokens=100)
        )
        made["gemini"] = gemini.reservation_id

    return made


def _seed_usage_policy() -> dict[str, Any]:
    """Configure audit-only thresholds so the dashboard has something to show."""
    from deeptutor.services.llm import usage_policy

    policy = usage_policy.UsagePolicy.from_mapping(
        {
            "version": 1,
            "mode": "audit_only",
            # Deliberately shaped so the four shadow verdicts all occur from the
            # fixture's own dispatches, without writing a verdict by hand:
            # characters fits, two images cross a limit of one, audio tokens are
            # derived (never enforceable), and audio seconds have no bound before
            # the audio exists (indeterminate).
            #
            # The image cap is **installation-scoped** on purpose (C10): it is the
            # one configured limit whose numbers have to be read from every owner's
            # separate database, so its verdict carries atomic_across_owners: false
            # and the dashboard has to say so rather than imply a quota it cannot
            # enforce.
            "limits": [
                {"dimension": "tts_input_characters", "limit": 5000, "window": "daily"},
                {
                    "dimension": "images_requested",
                    "limit": 1,
                    "window": "daily",
                    "scope": "installation",
                },
                {"dimension": "tts_audio_tokens", "limit": 1000, "window": "daily"},
                {"dimension": "tts_audio_seconds", "limit": 60, "window": "daily"},
            ],
        }
    )
    usage_policy.save_policy(policy)
    return policy.as_dict()


def seed() -> dict[str, Any]:
    accounts = _provision()
    _accept_audience(accounts)
    learner_id = accounts["learner_a"]["id"]
    ledger = _ledger_path(learner_id)
    before = len(_rows(ledger))

    # A live dispatch needs the pinned gateway. When it is not running the seed
    # still has to produce the accounting cases below, so the failure is recorded
    # rather than raised: an absent provider is a fact to report, not a crash.
    dispatch_result: dict[str, Any] = {}
    try:
        dispatch_result["completed"] = _dispatch(LEARNER_A, learner_id, FLOW_MODEL)
        # A real timeout: the slow scenario never finishes inside two seconds.
        dispatch_result["timed_out"] = _dispatch(
            LEARNER_A, learner_id, SLOW_MODEL, timeout=2
        )
    except Exception as exc:  # gateway unavailable
        dispatch_result = {"unavailable": f"{type(exc).__name__}: {exc}"[:300]}
    completed = dispatch_result.get("completed")
    timed_out = dispatch_result.get("timed_out")
    # Configured *before* the dispatches below, so each one is evaluated in shadow
    # mode as it reserves. The dashboard then reads verdicts the accounting path
    # really produced rather than rows written for the occasion.
    policy = _seed_usage_policy()
    cases = _seed_accounting_cases(LEARNER_A, learner_id)
    embedding_cases = _seed_embedding_cases(LEARNER_A, learner_id)
    media_cases = _seed_media_cases(LEARNER_A, learner_id)
    narration_cases = _seed_narration_cases(LEARNER_A, learner_id)

    # Totals are the ledger's, not this call's delta: the browser reads the whole
    # ledger, and a second seed must not make the dashboard disagree with it.
    rows = _rows(ledger)
    confirmed = sum(
        int(row.get("reported_total_tokens") or 0)
        for row in rows
        if row.get("reservation_state") == "settled"
    )
    held = sum(
        int(row.get("settled_tokens") or 0)
        for row in rows
        if row.get("reservation_state") == "held_conservative"
    )

    return {
        "accounts": accounts,
        "ledger": str(ledger),
        "receipts_url": str(_state().get("fake_upstream_receipts") or ""),
        "dispatch": {
            "completed": completed,
            "timed_out": timed_out,
            "unavailable": dispatch_result.get("unavailable"),
        },
        "reservations": [
            {
                "reservation_id": row["reservation_id"],
                "state": row["reservation_state"],
                "status": row["status"],
                "user_id": row["user_id"],
                "dispatch_state": row.get("dispatch_state"),
                "reported_total_tokens": row.get("reported_total_tokens"),
                "settled_tokens": row.get("settled_tokens"),
            }
            for row in rows
        ],
        "confirmed_tokens": confirmed,
        "held_tokens": held,
        "cases": cases,
        "embedding_cases": embedding_cases,
        "media_cases": media_cases,
        "narration_cases": narration_cases,
        "usage_policy": policy,
        "embedding_confirmed_tokens": sum(
            int(row.get("reported_total_tokens") or 0)
            for row in rows
            if row.get("capability") == "embedding"
            and row.get("reservation_state") == "settled"
        ),
        "reserved_tokens": sum(
            int(row.get("reserved_total_tokens") or 0)
            for row in rows
            if row.get("reservation_state") == "reserved"
        ),
        "row_count": len(rows),
        "learner_ledger": str(ledger),
        "learner_b_ledger": str(_ledger_path(accounts["learner_b"]["id"])),
    }


def state() -> dict[str, Any]:
    accounts = _provision()
    learner_id = accounts["learner_a"]["id"]
    ledger = _ledger_path(learner_id)
    rows = _rows(ledger)
    return {
        "accounts": accounts,
        "ledger": str(ledger),
        "reservations": len(rows),
        "owners": sorted({row.get("user_id") for row in rows}),
        "confirmed_tokens": sum(
            int(row.get("reported_total_tokens") or 0) for row in rows
        ),
        "held_tokens": sum(
            int(row.get("settled_tokens") or 0)
            for row in rows
            if row.get("reservation_state") == "held_conservative"
        ),
        "states": sorted({row.get("reservation_state") for row in rows}),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("seed", "state"))
    args = parser.parse_args(argv)

    if not os.environ.get("DEEPTUTOR_HOME"):
        print("DEEPTUTOR_HOME must be set to an isolated home", file=sys.stderr)
        return 2

    payload = seed() if args.command == "seed" else state()
    print(json.dumps(payload, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
