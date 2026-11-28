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

STATE_FILE = Path("D:/AI/gateway-r8/state.json")


def _state() -> dict[str, Any]:
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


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


def seed() -> dict[str, Any]:
    accounts = _provision()
    learner_id = accounts["learner_a"]["id"]
    ledger = _ledger_path(learner_id)
    before = len(_rows(ledger))

    completed = _dispatch(LEARNER_A, learner_id, FLOW_MODEL)
    # A real timeout: the slow scenario never finishes inside two seconds.
    timed_out = _dispatch(LEARNER_A, learner_id, SLOW_MODEL, timeout=2)

    rows = _rows(ledger)[before:]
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
        "dispatch": {"completed": completed, "timed_out": timed_out},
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
