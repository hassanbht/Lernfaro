"""Live fixture for the C19-R7 authenticated accounting acceptance (A1-A16).

Two synthetic authors each produce real settlement rows, and nothing is written
into a ledger by hand. Every row here is the outcome of a dispatch the product
itself made: an OpenAI-compatible request that left the process, was answered by
a synthetic upstream bound to ``127.0.0.1``, and was then settled by the
instrumented client.

The owner is never passed in. Each dispatch enters ``user_context`` for the
author it belongs to, so the ledger path and the ``user_id`` column both come
from the authenticated request context — the same derivation the API uses.

Usage:
    python -m tests.e2e_fixtures.c19r7_accounting_fixture seed
    python -m tests.e2e_fixtures.c19r7_accounting_fixture state
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ADMIN = "c19r7_admin"
AUTHOR_A = "c19r7_author_a"
AUTHOR_B = "c19r7_author_b"
PASSWORD = "C19r7-Accounting5!"

#: One identifier, priced by nothing: the synthetic upstream reports usage, and
#: provider-reported usage is what the ledger stores. No real model is involved.
MODEL = "c19r7-accounting-model"
API_KEY = "c19r7-synthetic-key"

#: Three dispatches for A and two for B, launched together. The asymmetry is the
#: point: a shared or fallback owner would show up as five rows in one ledger.
DISPATCHES = {"author_a": 3, "author_b": 2}

PROMPT_TOKENS = 11
COMPLETION_TOKENS = 7
TOTAL_TOKENS = PROMPT_TOKENS + COMPLETION_TOKENS


class _Upstream(BaseHTTPRequestHandler):
    """A minimal OpenAI-compatible endpoint that reports usage and nothing else."""

    protocol_version = "HTTP/1.1"
    calls = 0
    lock = threading.Lock()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        if self.path.rstrip("/").endswith("/models"):
            self._send(
                200,
                {
                    "object": "list",
                    "data": [{"id": MODEL, "object": "model", "owned_by": "synthetic"}],
                },
            )
            return
        self._send(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": "not found"}})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            request = json.loads(raw or b"{}")
        except ValueError:
            request = {}
        with _Upstream.lock:
            _Upstream.calls += 1
            index = _Upstream.calls
        self._send(
            200,
            {
                "id": f"chatcmpl-c19r7-{index}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": request.get("model") or MODEL,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": PROMPT_TOKENS,
                    "completion_tokens": COMPLETION_TOKENS,
                    "total_tokens": TOTAL_TOKENS,
                },
            },
        )


def _provision() -> dict[str, Any]:
    from deeptutor.multi_user.context import bootstrap_identity
    from deeptutor.services import auth

    with bootstrap_identity():
        for username, role in ((ADMIN, "admin"), (AUTHOR_A, "user"), (AUTHOR_B, "user")):
            try:
                auth.add_user(username, PASSWORD, role=role)
            except Exception:
                pass  # already provisioned
        users = auth._load_users()
    return {
        "admin": {"username": ADMIN, "id": str(users[ADMIN]["id"]), "password": PASSWORD},
        "author_a": {"username": AUTHOR_A, "id": str(users[AUTHOR_A]["id"]), "password": PASSWORD},
        "author_b": {"username": AUTHOR_B, "id": str(users[AUTHOR_B]["id"]), "password": PASSWORD},
    }


def _accept_audience(accounts: dict[str, Any]) -> None:
    from deeptutor.multi_user import audience_acceptance

    for key in ("admin", "author_a", "author_b"):
        account = accounts[key]
        try:
            audience_acceptance.record_acceptance(account["id"], username=account["username"])
        except ValueError:
            return  # no adult-only declaration in force


def _author(account: dict[str, Any]):
    from deeptutor.multi_user.context import user_from_token_payload
    from deeptutor.services.auth import TokenPayload

    return user_from_token_payload(
        TokenPayload(username=account["username"], role="user", user_id=account["id"])
    )


def _ledger_path(account: dict[str, Any]) -> Path:
    from deeptutor.multi_user.paths import user_context
    from deeptutor.services.llm import usage_ledger

    with user_context(_author(account)):
        return usage_ledger.ledger_path()


def _rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'ai_reservations'"
        ).fetchone():
            return []
        return [
            dict(row)
            for row in conn.execute(
                "SELECT reservation_id, user_id, capability, reservation_state,"
                " reported_total_tokens, settled_tokens, gateway_type"
                " FROM ai_reservations ORDER BY created_at"
            )
        ]


def _configure(base_url: str) -> None:
    """Point the product's own LLM service at the synthetic upstream.

    Direct, not gateway-governed: the gateway is a separate feature, and an
    accounting row must be produced by the path an ordinary deployment uses.
    """
    from deeptutor.multi_user.context import bootstrap_identity
    from deeptutor.services.ai_gateway import save_gateway_settings
    from deeptutor.services.config.model_catalog import ModelCatalogService
    from deeptutor.services.llm.config import clear_llm_config_cache

    catalog = {
        "version": 1,
        "connections": [],
        "services": {
            "llm": {
                "active_profile_id": "c19r7",
                "active_model_id": MODEL,
                "profiles": [
                    {
                        "id": "c19r7",
                        "name": "C19-R7 accounting profile",
                        "binding": "openai",
                        "api_key": API_KEY,
                        "base_url": base_url,
                        "api_format": "auto",
                        "wire_api": "auto",
                        "models": [{"id": MODEL, "model": MODEL, "name": "accounting"}],
                        "api_version": "",
                        "extra_headers": {},
                    }
                ],
            }
        },
    }
    with bootstrap_identity():
        ModelCatalogService().save(catalog)
        save_gateway_settings({"gateway_type": "direct"})
    clear_llm_config_cache()


def _start_upstream() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return server, f"http://{host}:{port}/v1"


def _dispatch_concurrently(accounts: dict[str, Any], config: Any) -> dict[str, Any]:
    """Every author's dispatches at once, each inside its own request context."""
    from deeptutor.multi_user.paths import user_context
    from deeptutor.runtime.agentic.client import (
        LLMClientConfig,
        build_openai_client,
        close_agentic_client_pool,
    )

    plan = [
        (accounts[key], number)
        for key, count in DISPATCHES.items()
        for number in range(count)
    ]

    outcomes: list[dict[str, Any]] = []

    async def one(account: dict[str, Any], number: int) -> None:
        handle = build_openai_client(
            LLMClientConfig(
                binding=config.binding,
                model=config.model,
                api_key=config.api_key,
                base_url=config.effective_url or config.base_url,
                gateway_governed=False,
                total_request_timeout_seconds=60,
            )
        )
        with user_context(_author(account)):
            try:
                completion = await handle.chat.completions.create(
                    model=MODEL,
                    messages=[{"role": "user", "content": f"accounting {number}"}],
                    max_tokens=32,
                )
                outcomes.append({"owner": account["username"], "ok": bool(completion.choices)})
            except BaseException as exc:  # noqa: BLE001 - reported, not swallowed
                outcomes.append(
                    {"owner": account["username"], "ok": False, "error": type(exc).__name__}
                )

    async def run() -> None:
        try:
            await asyncio.gather(*(one(account, number) for account, number in plan))
        finally:
            await close_agentic_client_pool()

    asyncio.run(run())
    return {"dispatches": outcomes, "planned": len(plan)}


def seed() -> dict[str, Any]:
    accounts = _provision()
    _accept_audience(accounts)

    server, base_url = _start_upstream()
    try:
        _configure(base_url)
        from deeptutor.multi_user.context import bootstrap_identity
        from deeptutor.services.config.provider_runtime import resolve_llm_runtime_config

        with bootstrap_identity():
            config = resolve_llm_runtime_config()
        outcome = _dispatch_concurrently(accounts, config)
    finally:
        server.shutdown()
        server.server_close()

    ledger_a = _ledger_path(accounts["author_a"])
    ledger_b = _ledger_path(accounts["author_b"])
    rows_a = _rows(ledger_a)
    rows_b = _rows(ledger_b)

    return {
        "accounts": accounts,
        "model": MODEL,
        "upstream_calls": _Upstream.calls,
        "dispatches": outcome,
        "ledger_a": str(ledger_a),
        "ledger_b": str(ledger_b),
        "rows_a": rows_a,
        "rows_b": rows_b,
        "confirmed_a": sum(int(row.get("reported_total_tokens") or 0) for row in rows_a),
        "confirmed_b": sum(int(row.get("reported_total_tokens") or 0) for row in rows_b),
        "home": str(os.environ.get("DEEPTUTOR_HOME") or ""),
    }


def state() -> dict[str, Any]:
    """Re-read the persisted ledgers, with no dispatch and no reconfiguration."""
    accounts = _provision()
    ledger_a = _ledger_path(accounts["author_a"])
    ledger_b = _ledger_path(accounts["author_b"])
    rows_a = _rows(ledger_a)
    rows_b = _rows(ledger_b)
    return {
        "accounts": accounts,
        "ledger_a": str(ledger_a),
        "ledger_b": str(ledger_b),
        "rows_a": rows_a,
        "rows_b": rows_b,
        "confirmed_a": sum(int(row.get("reported_total_tokens") or 0) for row in rows_a),
        "confirmed_b": sum(int(row.get("reported_total_tokens") or 0) for row in rows_b),
        "owners_a": sorted({row.get("user_id") for row in rows_a}),
        "owners_b": sorted({row.get("user_id") for row in rows_b}),
        "admin_ledger": str(
            _ledger_path({"username": ADMIN, "id": accounts["admin"]["id"]})
        ),
        "admin_rows": len(
            _rows(_ledger_path({"username": ADMIN, "id": accounts["admin"]["id"]}))
        ),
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
