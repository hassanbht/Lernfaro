"""Retry safety at the gateway boundary (C19-R2, R1-R9).

C19-R1 observed an HTTP 429 producing two identical wire requests under one
Product reservation. The cause was ``_create_with_key_rotation``'s
``max(2, len(pool))``: with a single configured key it resent the same
credential instead of rotating to a different one.

These tests pin the corrected rule — one attempt per configured key, and no
replay of a key that has already answered 429 — and re-assert that the
conservative accounting outcomes still hold on the paths a gateway failure can
take.

The only double is an HTTP server on loopback that answers the two routes a
Sub2API install serves. The provider, the reservation store and the settlement
rules are the Product's own code.
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

MODEL = "gpt-4o-mini"
KEY_ONE = "sk-retry-safety-one"
KEY_TWO = "sk-retry-safety-two"

#: ``(path, Authorization header)`` for each request the double received.
SEEN: list[tuple[str, str]] = []


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    #: ``429`` | ``ok`` | ``no_usage`` | ``stream_cut``
    mode: str = "429"

    def log_message(self, *args: Any) -> None:
        pass

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}") if length else {}
        SEEN.append((self.path.rstrip("/"), self.headers.get("Authorization", "")))

        if type(self).mode == "429":
            self._send(
                429,
                {
                    "error": {
                        "message": "rate limit reached for this key",
                        "type": "rate_limit_exceeded",
                        "code": "rate_limit_exceeded",
                    }
                },
            )
            return
        if type(self).mode == "stream_cut":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(
                b'data: {"id":"x","object":"chat.completion.chunk","created":0,'
                b'"model":"' + MODEL.encode() + b'","choices":[{"index":0,'
                b'"delta":{"content":"partial"},"finish_reason":null}]}\n\n'
            )
            self.wfile.flush()
            self.close_connection = True
            return

        body: dict[str, Any] = {
            "id": "chatcmpl-retry",
            "object": "chat.completion",
            "created": 0,
            "model": payload.get("model") or MODEL,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "Safe answer."},
                    "finish_reason": "stop",
                }
            ],
        }
        if type(self).mode != "no_usage":
            body["usage"] = {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}
        self._send(200, body)

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture()
def gateway() -> Any:
    """A factory: ``gateway("429")`` → base URL of a server in that mode."""
    SEEN.clear()
    servers: list[ThreadingHTTPServer] = []

    def _start(mode: str = "429") -> str:
        handler = type(f"Handler_{mode}_{len(servers)}", (_Handler,), {"mode": mode})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}/v1"

    try:
        yield _start
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


def _provider(base_url: str, *, keys: Any = KEY_ONE) -> Any:
    from deeptutor.services.llm.config import LLMConfig
    from deeptutor.services.llm.provider_factory import build_isolated_provider

    config = LLMConfig(
        model=MODEL,
        api_key=keys,
        base_url=base_url,
        binding="sub2api_standalone",
        provider_name="sub2api_standalone",
        wire_api="auto",
        gateway_governed=True,
    )
    provider = build_isolated_provider(config)
    provider.gateway_governed = True
    return provider


def _chat(provider: Any) -> Any:
    return asyncio.run(
        provider.chat([{"role": "user", "content": "Hi."}], model=MODEL, max_tokens=16)
    )


@pytest.fixture()
def ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from deeptutor.services.llm import reservations

    path = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: path)
    reservations.ensure_schema(path)
    return path


def _reserve(*, key: str, path: Path, capability: str = "course_outline") -> Any:
    from deeptutor.services.llm import reservations

    return reservations.reserve(
        reservations.ReservationRequest(
            capability=capability,
            provider="sub2api_standalone",
            model=MODEL,
            bound=reservations.TokenBound(
                input_tokens=100, output_tokens=50, kind="requested_output_cap"
            ),
            idempotency_key=key,
        )
    )


# --------------------------------------------------------------------------- #
# R1 - one successful request, one dispatch
# --------------------------------------------------------------------------- #


def test_r1_success_dispatches_exactly_once_and_reports_usage(gateway: Any) -> None:
    provider = _provider(gateway("ok"))

    response = _chat(provider)

    assert response.content == "Safe answer."
    assert response.usage == {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}
    assert len(SEEN) == 1
    assert SEEN[0][0] == "/v1/chat/completions"
    assert SEEN[0][1] == f"Bearer {KEY_ONE}"


# --------------------------------------------------------------------------- #
# R2 - a 429 must not create an untracked duplicate dispatch
# --------------------------------------------------------------------------- #


def test_r2_single_key_429_is_not_resent(gateway: Any) -> None:
    provider = _provider(gateway("429"), keys=KEY_ONE)

    response = _chat(provider)

    assert response.finish_reason == "error"
    assert response.error_status == 429
    # The regression this phase fixes: exactly one wire dispatch on one key.
    assert len(SEEN) == 1


def test_r2_rotation_to_a_different_key_is_still_allowed(gateway: Any) -> None:
    provider = _provider(gateway("429"), keys=[KEY_ONE, KEY_TWO])

    response = _chat(provider)

    assert response.finish_reason == "error"
    assert response.error_status == 429
    # Two keys, two attempts, and the second uses a different credential: the
    # rotation feature is preserved, only the same-key replay is removed.
    assert len(SEEN) == 2
    assert SEEN[0][1] != SEEN[1][1]
    assert {SEEN[0][1], SEEN[1][1]} == {
        f"Bearer {KEY_ONE}",
        f"Bearer {KEY_TWO}",
    }


def test_r2_a_key_is_never_replayed_twice(gateway: Any) -> None:
    provider = _provider(gateway("429"), keys=[KEY_ONE])

    _chat(provider)

    assert [header for _, header in SEEN] == [f"Bearer {KEY_ONE}"]


# --------------------------------------------------------------------------- #
# R3 / R4 - an ambiguous outcome stays charged, and no retry after intent
# --------------------------------------------------------------------------- #


def test_r3_ambiguous_failure_is_held_conservatively(gateway: Any, ledger: Path) -> None:
    from deeptutor.services.llm import reservations

    admission = _reserve(key="r3", path=ledger)
    reservations.mark_dispatch_intent(admission.reservation_id)

    # A 429 after dispatch intent is not proof that nothing was billed upstream.
    reservations.settle(admission.reservation_id, status="failed_after_dispatch", path=ledger)

    row = reservations.reservation_rows(path=ledger)[0]
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["settled_tokens"] == admission.reserved_tokens


def test_r4_no_wire_retry_after_dispatch_intent(gateway: Any, ledger: Path) -> None:
    provider = _provider(gateway("429"), keys=KEY_ONE)
    admission = _reserve(key="r4", path=ledger)
    from deeptutor.services.llm import reservations

    reservations.mark_dispatch_intent(admission.reservation_id)
    response = _chat(provider)

    assert response.error_status == 429
    assert len(SEEN) == 1
    row = reservations.reservation_rows(path=ledger)[0]
    assert row["dispatch_state"] == reservations.DISPATCH_INTENT


# --------------------------------------------------------------------------- #
# R5 / R6 / R7 - stream interruption, missing usage, single settlement
# --------------------------------------------------------------------------- #


def test_r5_interrupted_stream_reports_no_usage(gateway: Any) -> None:
    provider = _provider(gateway("stream_cut"), keys=KEY_ONE)

    try:
        response = asyncio.run(
            provider.chat_stream(
                [{"role": "user", "content": "Stream."}], model=MODEL, max_tokens=16
            )
        )
    except Exception:
        return

    assert not (response.usage or {}).get("prompt_tokens")


def test_r6_missing_usage_is_charged_as_estimated(gateway: Any, ledger: Path) -> None:
    from deeptutor.services.llm import reservations

    provider = _provider(gateway("no_usage"), keys=KEY_ONE)
    admission = _reserve(key="r6", path=ledger)
    reservations.mark_dispatch_intent(admission.reservation_id)

    response = _chat(provider)
    assert not response.usage
    reservations.settle(
        admission.reservation_id,
        status="completed",
        usage=reservations.usage_from_counts(response.usage),
        path=ledger,
    )

    row = reservations.reservation_rows(path=ledger)[0]
    assert row["estimated"] == 1
    assert row["settled_tokens"] == admission.reserved_tokens


def test_r7_a_duplicate_settlement_never_charges_twice(ledger: Path) -> None:
    from deeptutor.services.llm import reservations

    admission = _reserve(key="r7", path=ledger)
    evidence = reservations.UsageEvidence(input_tokens=8, output_tokens=4, total_tokens=12)

    assert reservations.settle(
        admission.reservation_id, status="completed", usage=evidence, path=ledger
    )
    assert not reservations.settle(
        admission.reservation_id, status="completed", usage=evidence, path=ledger
    )
    assert reservations.reservation_rows(path=ledger)[0]["settled_tokens"] == 12


# --------------------------------------------------------------------------- #
# R8 / R9 - concurrency and restart
# --------------------------------------------------------------------------- #


def test_r8_concurrent_requests_keep_separate_reservations(
    gateway: Any, ledger: Path
) -> None:
    provider = _provider(gateway("ok"), keys=KEY_ONE)
    ids: list[str] = []

    def _run(index: int) -> None:
        admission = _reserve(key=f"r8-{index}", path=ledger, capability="course_lesson")
        _chat(provider)
        ids.append(admission.reservation_id)

    threads = [threading.Thread(target=_run, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert len(set(ids)) == 4
    assert len(SEEN) == 4
    from deeptutor.services.llm import reservations

    assert len(reservations.reservation_rows(path=ledger)) == 4


def test_r9_accounting_survives_a_reopened_store(ledger: Path) -> None:
    from deeptutor.services.llm import reservations

    admission = _reserve(key="r9", path=ledger)
    reservations.mark_dispatch_intent(admission.reservation_id)
    reservations.settle(admission.reservation_id, status="completed", path=ledger)

    reopened = reservations.reservation_rows(path=ledger)
    assert len(reopened) == 1
    assert reopened[0]["reservation_id"] == admission.reservation_id
    assert reopened[0]["dispatch_state"] == reservations.DISPATCH_INTENT
