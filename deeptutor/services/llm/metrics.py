"""Task-local turn accounting at the LLM transport boundaries.

No prompts, credentials or responses are retained. Parallel child tasks share
one collector; different turns/users get different ContextVar bindings.
"""

from __future__ import annotations

from contextvars import ContextVar
import logging
import time
from typing import Any
import uuid

from .usage_estimation import estimate_prompt_tokens
from .usage_frame import usage_breakdown


class TurnUsage:
    def __init__(self, *, session_id: str = "", turn_id: str = "", source: str = "") -> None:
        self.session_id = session_id
        self.turn_id = turn_id or uuid.uuid4().hex
        self.source = source
        self.calls: list[dict[str, Any]] = []

    def summary(self) -> dict[str, Any] | None:
        if not self.calls:
            return None
        calls = self.calls
        totals = {
            key: sum(c.get(key, 0) or 0 for c in calls)
            for key in (
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
                "reasoning_tokens",
                "duration_seconds",
            )
        }
        cache_calls = [c for c in calls if c.get("cache_read_input_tokens") is not None]
        cache_input = sum(c["prompt_tokens"] for c in cache_calls)
        timed = [c for c in calls if c.get("ttft_seconds") is not None]
        generated = [c for c in calls if c.get("generation_seconds") and not c["estimated"]]
        generation_seconds = sum(c["generation_seconds"] for c in generated)
        return {
            **totals,
            "total_calls": len(calls),
            "cache_reported_calls": len(cache_calls),
            "cache_input_tokens": cache_input,
            "cache_hit_rate": (
                totals["cache_read_input_tokens"] / cache_input if cache_input else None
            ),
            "ttft_seconds": (sum(c["ttft_seconds"] for c in timed) / len(timed) if timed else None),
            "ttft_calls": len(timed),
            "generation_seconds": generation_seconds,
            "timed_completion_tokens": sum(c["completion_tokens"] for c in generated),
            "tokens_per_second": (
                sum(c["completion_tokens"] for c in generated) / generation_seconds
                if generation_seconds
                else None
            ),
            "estimated_calls": sum(c["estimated"] for c in calls),
            "call_details": list(calls),
        }


current_usage: ContextVar[TurnUsage | None] = ContextVar("llm_turn_usage", default=None)
# Prevent native adapter and factory instrumentation from counting the same call twice.
measurement_active: ContextVar[bool] = ContextVar("llm_measurement_active", default=False)


class CallMeasurement:
    """One measured provider dispatch.

    This is the single shared seam both approved dispatch families pass through:
    ``LLMProvider._call_with_retry`` (native completions and streaming) and
    ``instrument_client`` (the raw OpenAI-compatible client the agent loop
    builds). Capacity is therefore reserved here, immediately before the
    transport call, and settled here, immediately after it.

    A nested meter is disabled (``measurement_active``), which is what stops one
    dispatch from producing two reservations. Only the outermost meter — the
    one that actually talks to the provider — accounts.
    """

    def __init__(
        self,
        *,
        model: str = "",
        provider: str = "",
        messages: Any = None,
        max_output_tokens: int | None = None,
        gateway_type: str = "direct",
        attempt_index: int = 0,
        capability: str = "",
        parent_id: str = "",
        tools: Any = None,
        response_format: Any = None,
    ):
        self.enabled = not measurement_active.get()
        # Tool schemas and structured-output schemas are prompt tokens. They are
        # forwarded only when the seam that opens the meter actually has them, and
        # ``token_measurement`` records which components it could count.
        self.tools = tools
        self.response_format = response_format
        self.collector = current_usage.get() if self.enabled else None
        self.call_id = uuid.uuid4().hex
        self.started_at = time.time()
        self.ledger = None
        if self.enabled:
            from .usage_ledger import ledger_path

            try:
                self.ledger = ledger_path()
            except Exception:
                logging.getLogger(__name__).exception("Unable to resolve usage ledger")
        self.model, self.provider = model, provider
        self.gateway_type = gateway_type
        self.capability = capability or (self.collector.source if self.collector else "")
        self.parent_id = parent_id or (self.collector.turn_id if self.collector else "")
        self.admission = None
        self.reservation_id = ""
        self.dispatched = False
        if self.enabled:
            self._admit(messages, max_output_tokens, attempt_index)
        self.started = time.perf_counter()
        self.first: float | None = None
        self.last: float | None = None
        self.output_chars = 0
        # Estimate only when the API does not report usage; never persist message text.
        self.estimated_prompt_tokens = estimate_prompt_tokens(messages) if self.enabled else 0
        self.usage: Any = None
        self.finished = False

    def _admit(
        self, messages: Any, max_output_tokens: int | None, attempt_index: int
    ) -> None:
        """Reserve capacity for this dispatch, before it reaches the transport.

        A store failure is logged and the call continues in audit-only mode; in
        enforced mode ``admit_dispatch`` raises ``AdmissionDenied`` instead, so a
        quota that cannot be recorded is never silently bypassed.
        """
        from .reservations import admit_dispatch

        self.admission = admit_dispatch(
            capability=self.capability,
            provider=self.provider,
            model=self.model,
            gateway_type=self.gateway_type,
            messages=messages,
            max_output_tokens=max_output_tokens,
            parent_id=self.parent_id,
            attempt_index=attempt_index,
            tools=self.tools,
            response_format=self.response_format,
        )
        if self.admission is not None and self.admission.reservation_id:
            self.reservation_id = self.admission.reservation_id

    def require_admission(self) -> None:
        """Refuse the dispatch when enforced admission denied it.

        Called immediately before the transport, so a denied request produces
        zero upstream sends and leaves no active reservation behind.
        """
        if self.admission is not None and not self.admission.admitted:
            from .reservations import AdmissionDenied

            raise AdmissionDenied(
                self.admission.reason, reserved_tokens=self.admission.reserved_tokens
            )

    def begin_dispatch(self) -> None:
        """Durable dispatch-intent transition, immediately before the transport.

        A reservation alone never means "dispatched"; this is the separate
        transition that makes a later unknown outcome un-releasable.

        The write is **not** best-effort. C4 logged a failure here and dispatched
        anyway, which left the row saying ``dispatch_proven = 0`` for a request
        that really did reach the gateway — recovery would then have released it
        as free. ``mark_dispatch_intent`` raises instead, and because this runs
        before ``call(...)`` the exception means nothing was sent.
        """
        if not self.reservation_id or self.dispatched:
            return
        from .reservations import mark_dispatch_intent

        mark_dispatch_intent(self.reservation_id)
        self.dispatched = True

    def _terminal_status(self, status: str) -> str:
        if status == "completed":
            return "completed"
        if not self.dispatched:
            return "failed_before_dispatch"
        if status == "interrupted":
            return "cancelled"
        return "failed_after_dispatch"

    def _settle(self, status: str, counts: dict[str, Any], *, estimated: bool) -> None:
        """Settle exactly once, from what is actually known.

        Confirmed usage is only recorded when the provider reported it; an
        estimated record is passed as *no* evidence so the reservation's own
        bound is charged and the row is labelled ``estimated``. A cancelled or
        timed-out dispatch keeps its full reservation.
        """
        if not self.reservation_id:
            return
        from .reservations import settle_dispatch

        evidence = None
        if not estimated:
            evidence = {
                "prompt_tokens": counts.get("prompt_tokens"),
                "completion_tokens": counts.get("completion_tokens"),
                "total_tokens": counts.get("total_tokens"),
                "cache_read_input_tokens": counts.get("cache_read_input_tokens"),
                "reasoning_tokens": counts.get("reasoning_tokens"),
            }
        settle_dispatch(
            self.reservation_id,
            status=self._terminal_status(status),
            counts=evidence if evidence and evidence.get("total_tokens") else None,
            actual_model=self.model,
        )

    def delta(self, value: Any) -> None:
        if not value:
            return
        now = time.perf_counter()
        if self.first is None:
            self.first = now
        self.last = now
        self.output_chars += len(str(value))

    def chunk(self, chunk: Any) -> None:
        if usage := usage_breakdown(getattr(chunk, "usage", None)):
            self.usage = usage
        for choice in getattr(chunk, "choices", []) or []:
            delta = getattr(choice, "delta", None)
            if delta is not None:
                self.delta(getattr(delta, "content", None))
                self.delta(
                    getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
                )
                for tool in getattr(delta, "tool_calls", []) or []:
                    self.delta(getattr(getattr(tool, "function", None), "arguments", None))

    def finish(self, response: Any = None, *, status: str = "completed") -> None:
        if self.finished or not self.enabled:
            return
        self.finished = True
        if response is not None:
            self.usage = getattr(response, "usage", None) or self.usage
        counts = usage_breakdown(self.usage)
        estimated = not bool(counts)
        if estimated:
            response_text = getattr(response, "content", "") or ""
            if not response_text:
                for choice in getattr(response, "choices", []) or []:
                    message = getattr(choice, "message", None)
                    response_text += str(getattr(message, "content", "") or "")
                    response_text += str(getattr(message, "reasoning_content", "") or "")
            output = self.output_chars or len(response_text)
            counts = {
                "prompt_tokens": self.estimated_prompt_tokens,
                "completion_tokens": int(output / 3.5),
            }
            counts["total_tokens"] = sum(counts.values())
        duration = time.perf_counter() - self.started
        # Use last model delta, excluding usage-only trailers and UI rendering.
        generation = self.last - self.first if self.first is not None and self.last else 0
        record = {
            "call_id": self.call_id,
            **counts,
            "model": self.model,
            "provider": self.provider,
            "status": status,
            "estimated": estimated,
            "duration_seconds": duration,
            "ttft_seconds": self.first - self.started if self.first is not None else None,
            "generation_seconds": generation if generation > 0 else None,
            "tokens_per_second": (
                counts["completion_tokens"] / generation
                if generation > 0 and not estimated
                else None
            ),
            "cache_hit_rate": (
                counts["cache_read_input_tokens"] / counts["prompt_tokens"]
                if "cache_read_input_tokens" in counts and counts["prompt_tokens"]
                else None
            ),
        }
        if self.collector is not None:
            self.collector.calls.append(record)
        if self.ledger is not None:
            from .usage_ledger import record_call

            try:
                record_call(
                    self.ledger,
                    record,
                    started_at=self.started_at,
                    session_id=self.collector.session_id if self.collector else "",
                    turn_id=self.collector.turn_id if self.collector else "",
                    source=self.collector.source if self.collector else "",
                    reservation_id=self.reservation_id,
                )
            except Exception:
                logging.getLogger(__name__).exception("Unable to persist LLM usage")
        self._settle(status, counts, estimated=estimated)


async def measure_provider_call(
    call: Any,
    *,
    provider: str = "",
    attempt_index: int = 0,
    gateway_type: str = "direct",
    capability: str = "",
    **kwargs: Any,
) -> Any:
    """Measure each provider attempt, before callbacks are buffered by the factory.

    ``attempt_index`` and ``gateway_type`` describe the dispatch for accounting
    and are keyword-only so they are never forwarded to the provider's request.
    """
    meter = CallMeasurement(
        model=kwargs.get("model") or "",
        provider=provider,
        messages=kwargs.get("messages"),
        max_output_tokens=kwargs.get("max_tokens") or kwargs.get("max_completion_tokens"),
        gateway_type=gateway_type,
        attempt_index=attempt_index,
        capability=capability,
        tools=kwargs.get("tools"),
        response_format=kwargs.get("response_format"),
    )
    meter.require_admission()
    meter.begin_dispatch()
    for key in ("on_content_delta", "on_reasoning_delta", "on_tool_args_delta"):
        callback = kwargs.get(key)
        if callback is not None:

            def wrap(original: Any) -> Any:
                async def measured(*args: Any, **kw: Any) -> Any:
                    meter.delta(args[-1] if args else None)
                    return await original(*args, **kw)

                return measured

            kwargs[key] = wrap(callback)
    token = measurement_active.set(True)
    try:
        response = await call(**kwargs)
        meter.finish(
            response, status="failed" if response.finish_reason == "error" else "completed"
        )
        return response
    except BaseException:
        meter.finish(status="interrupted")
        raise
    finally:
        measurement_active.reset(token)


class MeasuredStream:
    def __init__(self, stream: Any, meter: CallMeasurement):
        self.stream, self.meter = stream, meter
        self.iterator: Any = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self.stream, name)

    def __aiter__(self) -> Any:
        return self

    async def __anext__(self) -> Any:
        token = measurement_active.set(True)
        try:
            if self.iterator is None:
                self.iterator = self.stream.__aiter__()
            chunk = await self.iterator.__anext__()
            self.meter.chunk(chunk)
            return chunk
        except StopAsyncIteration:
            self.meter.finish()
            raise
        except BaseException:
            self.meter.finish(status="interrupted")
            raise
        finally:
            measurement_active.reset(token)

    async def close(self) -> None:
        self.meter.finish(status="interrupted")
        close = getattr(self.stream, "close", None) or getattr(self.stream, "aclose", None)
        if close:
            await close()

    async def aclose(self) -> None:
        await self.close()

    async def __aenter__(self) -> Any:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()


def instrument_client(
    client: Any,
    *,
    model: str = "",
    provider: str = "",
    gateway_type: str = "direct",
) -> Any:
    create = client.chat.completions.create

    async def measured_create(**kwargs: Any) -> Any:
        meter = CallMeasurement(
            model=kwargs.get("model") or model,
            provider=provider,
            messages=kwargs.get("messages"),
            max_output_tokens=kwargs.get("max_tokens") or kwargs.get("max_completion_tokens"),
            gateway_type=gateway_type,
            tools=kwargs.get("tools"),
            response_format=kwargs.get("response_format"),
        )
        meter.require_admission()
        meter.begin_dispatch()
        token = measurement_active.set(True)
        try:
            result = await create(**kwargs)
            if kwargs.get("stream"):
                return MeasuredStream(result, meter)
            meter.finish(result)
            return result
        except BaseException:
            meter.finish(status="failed")
            raise
        finally:
            measurement_active.reset(token)

    client.chat.completions.create = measured_create
    return client
