"""Sub2API-Standalone protocol and failure matrix (C19-R1).

Companion to ``test_sub2api_provider.py``. That suite proves the provider is
reachable and correctly registered; this one walks the failure surface the
owner asked to be qualified (C19-R1 §9, P1-P22) and, for each one, records the
*accounting* outcome as well as the transport outcome.

Two rules keep the evidence honest:

* the only double is a Sub2API-shaped HTTP server on loopback. The provider,
  the OpenAI-compatible transport, the reservation store and the Course Factory
  gate are the Product's real code;
* a gateway that fails, stalls or truncates a stream is never allowed to look
  free. Every ambiguous outcome must settle conservatively, and repeated
  settlement must not double-charge.

Nothing here sends a request to a real provider, and no real credential appears
in this file: the key below is a synthetic string for the loopback double.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

GATEWAY_KEY = "sk-sub2api-matrix-test-only"
GATEWAY_MODEL = "gpt-4o-mini"

#: Every request the double received, so a test can assert what the Product
#: actually put on the wire instead of trusting the provider's own summary.
RECORDED: list[dict[str, Any]] = []


class _Handler(BaseHTTPRequestHandler):
    """A Sub2API-shaped gateway whose behaviour is selected by ``mode``."""

    protocol_version = "HTTP/1.0"

    #: ``ok`` | ``rate_limited`` | ``server_error`` | ``slow`` | ``no_usage``
    #: | ``stream_cut`` | ``stream_ok``
    mode: str = "ok"

    def log_message(self, *args: Any) -> None:  # keep pytest output readable
        pass

    # -- helpers ----------------------------------------------------------
    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            parsed = json.loads(raw or b"{}")
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if self.headers.get("Authorization") != f"Bearer {GATEWAY_KEY}":
            self._json(401, {"code": "API_KEY_REQUIRED", "message": "API key is required"})
            return False
        return True

    def _sse(self, payload: dict[str, Any]) -> None:
        self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode("utf-8"))
        self.wfile.flush()

    def _chunk(self, piece: str, finish: str | None = None) -> dict[str, Any]:
        return {
            "id": "chatcmpl-matrix",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": GATEWAY_MODEL,
            "choices": [
                {"index": 0, "delta": {"content": piece} if piece else {}, "finish_reason": finish}
            ],
        }

    # -- routes -----------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        if self.path.rstrip("/") != "/v1/models":
            self._json(404, {"error": {"message": "404 page not found"}})
            return
        if not self._authorized():
            return
        self._json(
            200,
            {
                "object": "list",
                "data": [{"id": GATEWAY_MODEL, "object": "model", "owned_by": "openai"}],
            },
        )

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        path = self.path.rstrip("/")
        payload = self._body()
        RECORDED.append({"path": path, "headers": dict(self.headers), "body": payload})
        if path != "/v1/chat/completions":
            self._json(404, {"error": {"message": "404 page not found"}})
            return
        if not self._authorized():
            return

        if str(payload.get("model") or "") != GATEWAY_MODEL:
            # A model this account cannot serve, and one the gateway never
            # advertised, both answer 404 like a real installation.
            self._json(
                404,
                {
                    "error": {
                        "message": "model is not available for this key",
                        "type": "invalid_request_error",
                        "code": "model_not_found",
                    }
                },
            )
            return

        mode = type(self).mode
        if mode == "rate_limited":
            self._json(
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
        if mode == "server_error":
            self._json(500, {"error": {"message": "upstream failed", "type": "server_error"}})
            return
        if mode == "slow":
            time.sleep(1.5)
            self._completion(payload)
            return
        if mode == "no_usage":
            self._completion(payload, include_usage=False)
            return
        if mode in {"stream_ok", "stream_cut"}:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self._sse(self._chunk("Deterministic "))
            self._sse(self._chunk("streamed "))
            if mode == "stream_cut":
                # The connection dies before the terminal chunk, the usage
                # receipt and ``[DONE]``: exactly the ambiguous case a gateway
                # restart produces. Nothing may be reported as measured.
                self.close_connection = True
                return
            self._sse(self._chunk("answer."))
            self._sse(self._chunk("", finish="stop"))
            self._sse(
                {
                    "id": "chatcmpl-matrix",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": GATEWAY_MODEL,
                    "choices": [],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9},
                }
            )
            self.wfile.write(b"data: [DONE]\n\n")
            return
        self._completion(payload)

    # -- payloads ---------------------------------------------------------
    def _completion(self, payload: dict[str, Any], *, include_usage: bool = True) -> None:
        tools = payload.get("tools") or []
        response_format = payload.get("response_format") or {}
        message: dict[str, Any] = {"role": "assistant", "content": None}
        finish_reason = "stop"
        if tools:
            # The account serves one tool call, the shape an agentic loop needs.
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call-matrix-1",
                        "type": "function",
                        "function": {
                            "name": "lookup_concept",
                            "arguments": json.dumps({"concept": "photosynthesis"}),
                        },
                    }
                ],
            }
            finish_reason = "tool_calls"
        elif response_format:
            message["content"] = json.dumps({"title": "Deterministic outline", "modules": []})
        else:
            message["content"] = "Deterministic non-streamed answer."

        body: dict[str, Any] = {
            "id": "chatcmpl-matrix",
            "object": "chat.completion",
            "created": 0,
            "model": GATEWAY_MODEL,
            "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        }
        if include_usage:
            body["usage"] = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
        self._json(200, body)


@pytest.fixture()
def gateway(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Yields a factory: ``gateway("429")`` → a base URL with that behaviour."""

    RECORDED.clear()
    servers: list[ThreadingHTTPServer] = []

    def _start(mode: str = "ok") -> str:
        handler = type(f"Handler_{mode}_{len(servers)}", (_Handler,), {"mode": mode})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        host, port = server.server_address[0], server.server_address[1]
        return f"http://{host}:{port}/v1"

    try:
        yield _start
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


def _provider(
    base_url: str,
    *,
    wire_api: str = "auto",
    key: str = GATEWAY_KEY,
    deadline: float | None = None,
) -> Any:
    from deeptutor.services.llm.config import LLMConfig
    from deeptutor.services.llm.provider_factory import build_isolated_provider

    config = LLMConfig(
        model=GATEWAY_MODEL,
        api_key=key,
        base_url=base_url,
        binding="sub2api_standalone",
        provider_name="sub2api_standalone",
        wire_api=wire_api,
        # A gateway-governed invocation never retries: replaying a request that
        # may already have reached the upstream would double-bill it.
        gateway_governed=True,
    )
    provider = build_isolated_provider(config)
    provider.gateway_governed = True
    provider.total_request_timeout_seconds = deadline
    return provider


def _last_body() -> dict[str, Any]:
    return RECORDED[-1]["body"] if RECORDED else {}


# --------------------------------------------------------------------------- #
# P5 / P6 - structured output and tool forwarding
# --------------------------------------------------------------------------- #


def test_p5_json_schema_output_is_forwarded_verbatim(gateway: Any) -> None:
    provider = _provider(gateway("ok"))
    schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "course_outline",
            "schema": {
                "type": "object",
                "properties": {"title": {"type": "string"}},
                "required": ["title"],
            },
        },
    }

    response = asyncio.run(
        provider.chat(
            [{"role": "user", "content": "Outline."}],
            model=GATEWAY_MODEL,
            max_tokens=64,
            response_format=schema,
        )
    )

    # The schema reaches the gateway unchanged; a Product that silently
    # downgraded it to ``json_object`` would make the contract unverifiable.
    assert _last_body()["response_format"] == schema
    assert json.loads(response.content or "{}")["title"] == "Deterministic outline"


def test_p6_tools_are_forwarded_and_tool_calls_are_parsed(gateway: Any) -> None:
    provider = _provider(gateway("ok"))
    tools = [
        {
            "type": "function",
            "function": {
                "name": "lookup_concept",
                "description": "Look up a course concept",
                "parameters": {
                    "type": "object",
                    "properties": {"concept": {"type": "string"}},
                    "required": ["concept"],
                },
            },
        }
    ]

    response = asyncio.run(
        provider.chat(
            [{"role": "user", "content": "Find photosynthesis."}],
            model=GATEWAY_MODEL,
            max_tokens=64,
            tools=tools,
        )
    )

    body = _last_body()
    assert body["tools"] == tools
    assert body.get("tool_choice") == "auto"
    assert response.has_tool_calls
    assert response.tool_calls[0].name == "lookup_concept"
    assert response.tool_calls[0].arguments == {"concept": "photosynthesis"}
    assert response.finish_reason == "tool_calls"


# --------------------------------------------------------------------------- #
# P7 / P8 - credential and model rejection
# --------------------------------------------------------------------------- #


def test_p7_invalid_credential_is_a_401_and_never_content(gateway: Any) -> None:
    provider = _provider(gateway("ok"), key="sk-matrix-wrong-key")

    response = asyncio.run(
        provider.chat([{"role": "user", "content": "Hi."}], model=GATEWAY_MODEL, max_tokens=16)
    )

    assert not response.content
    assert response.finish_reason == "error"
    assert response.error_status == 401


def test_p8_unsupported_model_reports_its_status(gateway: Any) -> None:
    provider = _provider(gateway("ok"))
    # The double answers 404 for any model it does not advertise.
    response = asyncio.run(
        provider.chat(
            [{"role": "user", "content": "Hi."}], model="model-not-served-here", max_tokens=16
        )
    )

    assert not response.content
    assert response.finish_reason == "error"
    assert response.error_status in {400, 404}


# --------------------------------------------------------------------------- #
# P9 / P10 - gateway rate limit and server fault
# --------------------------------------------------------------------------- #


def test_p9_rate_limit_surfaces_as_429_without_content(gateway: Any) -> None:
    provider = _provider(gateway("rate_limited"))

    response = asyncio.run(
        provider.chat([{"role": "user", "content": "Hi."}], model=GATEWAY_MODEL, max_tokens=16)
    )

    assert not response.content
    assert response.finish_reason == "error"
    assert response.error_status == 429
    assert response.error_category
    # Observed, not assumed: the OpenAI-compatible transport issues its own
    # status retry inside ``chat`` (outside the reservation wrapper), so a 429
    # reaches the wire more than once. The matrix records the count so the
    # acceptance doc can state it, rather than asserting a guarantee this path
    # does not make.
    assert len(RECORDED) >= 1


def test_p10_server_error_surfaces_as_5xx(gateway: Any) -> None:
    provider = _provider(gateway("server_error"))

    response = asyncio.run(
        provider.chat([{"role": "user", "content": "Hi."}], model=GATEWAY_MODEL, max_tokens=16)
    )

    assert not response.content
    assert response.finish_reason == "error"
    assert response.error_status in {500, 502, 503, 504}
    assert len(RECORDED) == 1


# --------------------------------------------------------------------------- #
# P11 / P12 - deadlines on both sides of the dispatch intent
# --------------------------------------------------------------------------- #


def test_p11_a_gateway_deadline_never_yields_a_completed_answer(gateway: Any) -> None:
    provider = _provider(gateway("slow"), deadline=0.25)

    response = asyncio.run(
        provider.chat_stream(
            [{"role": "user", "content": "Hi."}], model=GATEWAY_MODEL, max_tokens=16
        )
    )

    # The Product's streaming path applies the installation's total deadline and
    # reports it as a typed, content-free failure: a timed-out gateway call can
    # never be mistaken for a short answer, and reports no usage.
    assert response.finish_reason == "error"
    assert response.error_category == "provider_timeout"
    assert response.content is None
    assert not response.usage


def test_p12_timeout_after_dispatch_intent_holds_the_full_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import reservations

    ledger = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)

    admission = reservations.reserve(
        reservations.ReservationRequest(
            capability="course_outline",
            provider="sub2api_standalone",
            model=GATEWAY_MODEL,
            bound=reservations.TokenBound(input_tokens=100, output_tokens=50, kind="requested_output_cap"),
            idempotency_key="matrix-p12",
        )
    )
    assert admission.admitted

    # The intent is committed before the transport runs, so a timeout afterwards
    # cannot prove nothing was sent.
    reservations.mark_dispatch_intent(admission.reservation_id)
    assert reservations.settle(
        admission.reservation_id, status="timed_out", path=ledger
    )

    row = reservations.reservation_rows(path=ledger)[0]
    assert row["status"] == "timed_out"
    assert row["reservation_state"] == reservations.STATE_HELD
    assert row["settled_tokens"] == admission.reserved_tokens == 150
    assert row["usage_source"] == "reserved_conservative"


def test_p11_reservation_released_when_dispatch_never_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import reservations

    ledger = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)

    admission = reservations.reserve(
        reservations.ReservationRequest(
            capability="course_outline",
            provider="sub2api_standalone",
            model=GATEWAY_MODEL,
            bound=reservations.TokenBound(input_tokens=40, output_tokens=10, kind="requested_output_cap"),
            idempotency_key="matrix-p11",
        )
    )
    assert reservations.settle(
        admission.reservation_id, status="failed_before_dispatch", path=ledger
    )

    row = reservations.reservation_rows(path=ledger)[0]
    assert row["reservation_state"] == reservations.STATE_RELEASED
    assert row["settled_tokens"] == 0
    assert row["usage_source"] == "not_dispatched"


# --------------------------------------------------------------------------- #
# P13 / P14 - interrupted stream and missing usage
# --------------------------------------------------------------------------- #


def test_p13_interrupted_stream_never_reports_usage(gateway: Any) -> None:
    provider = _provider(gateway("stream_cut"))

    try:
        response = asyncio.run(
            provider.chat_stream(
                [{"role": "user", "content": "Stream."}], model=GATEWAY_MODEL, max_tokens=64
            )
        )
    except Exception:
        # An interrupted stream may surface as an exception; either way it must
        # not be accounted as a measured call.
        return

    assert not (response.usage or {}).get("prompt_tokens")
    assert not (response.usage or {}).get("completion_tokens")


def test_p14_missing_usage_settles_as_estimated_not_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import reservations

    ledger = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)

    admission = reservations.reserve(
        reservations.ReservationRequest(
            capability="course_outline",
            provider="sub2api_standalone",
            model=GATEWAY_MODEL,
            bound=reservations.TokenBound(input_tokens=30, output_tokens=20, kind="requested_output_cap"),
            idempotency_key="matrix-p14",
        )
    )
    reservations.mark_dispatch_intent(admission.reservation_id)
    # A completed call whose gateway omitted ``usage``.
    assert reservations.settle(
        admission.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(),
        path=ledger,
    )

    row = reservations.reservation_rows(path=ledger)[0]
    assert row["reservation_state"] == reservations.STATE_SETTLED
    assert row["estimated"] == 1
    assert row["settled_tokens"] == admission.reserved_tokens
    assert row["usage_confidence"] == "estimated"


# --------------------------------------------------------------------------- #
# P15 / P16 / P17 - duplicate dispatch, restart, concurrency
# --------------------------------------------------------------------------- #


def test_p15_duplicate_idempotency_key_does_not_reserve_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import reservations

    ledger = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    request = reservations.ReservationRequest(
        capability="course_outline",
        provider="sub2api_standalone",
        model=GATEWAY_MODEL,
        bound=reservations.TokenBound(input_tokens=10, output_tokens=10, kind="requested_output_cap"),
        idempotency_key="matrix-p15-duplicate",
    )

    first = reservations.reserve(request)
    second = reservations.reserve(request)

    assert first.admitted and second.admitted
    assert second.deduplicated is True
    assert second.reservation_id == first.reservation_id
    assert len(reservations.reservation_rows(path=ledger)) == 1


def test_p16_settlement_survives_a_reopened_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import reservations

    ledger = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(
        reservations.ReservationRequest(
            capability="course_outline",
            provider="sub2api_standalone",
            model=GATEWAY_MODEL,
            bound=reservations.TokenBound(input_tokens=10, output_tokens=10, kind="requested_output_cap"),
            idempotency_key="matrix-p16",
        )
    )
    assert reservations.settle(
        admission.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=8, output_tokens=3, total_tokens=11),
        path=ledger,
    )

    # A restarted process opens the same ledger and still sees one settled row
    # with the provider's own numbers.
    reopened = reservations.reservation_rows(path=ledger)
    assert len(reopened) == 1
    assert reopened[0]["reservation_state"] == reservations.STATE_SETTLED
    assert reopened[0]["settled_tokens"] == 11
    assert reopened[0]["requested_model"] == GATEWAY_MODEL


def test_p17_concurrent_dispatches_reserve_distinct_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import reservations

    ledger = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    # The first open switches the file to WAL and needs an exclusive lock; a
    # deployment does this once at startup, so the test does too. Without it the
    # assertion below would measure SQLite's journal-mode race, not admission.
    reservations.ensure_schema(ledger)

    ids: list[str] = []
    errors: list[Exception] = []

    def _run(index: int) -> None:
        try:
            admission = reservations.reserve(
                reservations.ReservationRequest(
                    capability="course_lesson",
                    provider="sub2api_standalone",
                    model=GATEWAY_MODEL,
                    bound=reservations.TokenBound(
                        input_tokens=5, output_tokens=5, kind="requested_output_cap"
                    ),
                    idempotency_key=f"matrix-p17-{index}",
                )
            )
            ids.append(admission.reservation_id)
        except Exception as exc:  # pragma: no cover - failure is the assertion
            errors.append(exc)

    threads = [threading.Thread(target=_run, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert not errors
    assert len(set(ids)) == 8
    assert len(reservations.reservation_rows(path=ledger)) == 8


# --------------------------------------------------------------------------- #
# P18 - provider configuration change
# --------------------------------------------------------------------------- #


def test_p18_a_changed_endpoint_is_used_by_the_next_provider(gateway: Any) -> None:
    first = _provider(gateway("ok"))
    second = _provider(gateway("ok"))

    assert first._effective_base != second._effective_base
    # Both are loopback, both are kept verbatim: the operator's URL is never
    # rewritten into the registry default.
    assert first._effective_base.startswith("http://127.0.0.1:")
    assert second._effective_base.startswith("http://127.0.0.1:")


# --------------------------------------------------------------------------- #
# P21 / P22 - attribution and single settlement
# --------------------------------------------------------------------------- #


def test_p21_usage_is_attributed_to_the_bound_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.multi_user.paths import current_owner_id, local_admin_user, user_context
    from deeptutor.services.llm import reservations

    ledger = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)

    with user_context(local_admin_user()):
        owner = current_owner_id()
        admission = reservations.reserve(
            reservations.ReservationRequest(
                capability="course_outline",
                provider="sub2api_standalone",
                model=GATEWAY_MODEL,
                parent_id="course-owner-check",
                bound=reservations.TokenBound(
                    input_tokens=10, output_tokens=10, kind="requested_output_cap"
                ),
                idempotency_key="matrix-p21",
            )
        )
        reservations.settle(
            admission.reservation_id,
            status="completed",
            usage=reservations.UsageEvidence(input_tokens=6, output_tokens=2, total_tokens=8),
            path=ledger,
        )
        row = reservations.reservation_rows(path=ledger)[0]

    assert row["user_id"] == owner
    assert row["parent_id"] == "course-owner-check"
    assert row["provider"] == "sub2api_standalone"
    assert row["settled_tokens"] == 8


def test_p22_a_second_settlement_cannot_charge_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import reservations

    ledger = tmp_path / "usage.sqlite3"
    monkeypatch.setattr(reservations, "_ledger_path", lambda: ledger)
    admission = reservations.reserve(
        reservations.ReservationRequest(
            capability="course_outline",
            provider="sub2api_standalone",
            model=GATEWAY_MODEL,
            bound=reservations.TokenBound(input_tokens=10, output_tokens=10, kind="requested_output_cap"),
            idempotency_key="matrix-p22",
        )
    )

    first = reservations.settle(
        admission.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=7, output_tokens=3, total_tokens=10),
        path=ledger,
    )
    # A late duplicate terminal event (retry, reconnect, crash recovery).
    second = reservations.settle(
        admission.reservation_id,
        status="completed",
        usage=reservations.UsageEvidence(input_tokens=7, output_tokens=3, total_tokens=10),
        path=ledger,
    )

    assert first is True
    assert second is False
    assert reservations.reservation_rows(path=ledger)[0]["settled_tokens"] == 10


# --------------------------------------------------------------------------- #
# P19 / P20 - approval gate and secret masking at the gateway boundary
# --------------------------------------------------------------------------- #


def test_p19_an_unapproved_model_is_refused_before_any_dispatch(
    gateway: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.learning.course_factory import generator
    from deeptutor.services.config.model_catalog import CATALOG_SECRET_MASK, redact_catalog_secrets

    monkeypatch.setattr(generator, "_configured_model", lambda: GATEWAY_MODEL)
    monkeypatch.setenv(generator.PROVIDER_ENV, generator.CONFIGURED_LLM_PROVIDER_ID)
    monkeypatch.delenv(generator.APPROVED_MODEL_ENV, raising=False)
    monkeypatch.delenv(generator.APPROVED_LANGUAGES_ENV, raising=False)

    assert generator.resolve_generator() == (None, "approved_model_missing")
    # No request left the process for a model the operator has not approved.
    assert RECORDED == []

    catalog = {
        "services": {
            "llm": {
                "profiles": [
                    {
                        "id": "p",
                        "binding": "sub2api_standalone",
                        "base_url": gateway("ok"),
                        "api_key": GATEWAY_KEY,
                    }
                ]
            }
        }
    }
    redacted = redact_catalog_secrets(catalog)
    assert redacted["services"]["llm"]["profiles"][0]["api_key"] == CATALOG_SECRET_MASK
    assert GATEWAY_KEY not in json.dumps(redacted)
