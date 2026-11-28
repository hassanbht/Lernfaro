"""Embedding usage accounting.

Embeddings were the last confirmed hole in AI accounting: the embedding client
built its own provider transport, so its tokens reached the invoice but never the
ledger. This module closes it *at the one place every embedding provider goes
through* — ``EmbeddingClient.embed`` / ``embed_contents`` — rather than inside a
single adapter, so the OpenAI-compatible, Cohere, Jina, Gemini, DashScope and
legacy OpenAI-SDK backends are all covered by the same lifecycle.

The ledger is the canonical one (``deeptutor.services.llm.reservations``): no
second billing database exists, and an embedding row is an ordinary
``ai_reservations`` row with ``capability="embedding"``. That keeps chat, agent
loop and embedding rows in one table, one idempotency index and one reporting
surface.

Rules this module enforces, in order:

1. **One reservation per externally billable provider dispatch.** ``embed()``
   splits a job into batches; each batch is its own dispatch, its own
   reservation and its own settlement. A logical job is therefore *not* one
   reservation, and a multi-batch job cannot be released by cancelling one batch.
2. **Intent before transport.** ``mark_dispatch_intent`` is written and verified
   before the adapter runs. If it cannot be written the request is not sent
   (C5's invariant, unchanged).
3. **No fabricated output tokens.** Embedding providers report an input-side
   count; there is no completion. ``output_tokens`` stays ``None`` (missing),
   never ``0`` (measured zero), so the ledger does not claim a measurement it
   does not have.
4. **Local computation is not a provider charge.** A provider whose spec says
   ``is_local`` (Ollama, vLLM and friends) writes no ledger row at all: its
   vectors are computed on the machine, and counting them as consumption would
   inflate a quota that protects real money.
5. **Unknown is not free.** A dispatch that may have reached the provider and
   then failed, timed out or was cancelled settles conservatively at the full
   reservation through the same ``settle`` path chat uses.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from deeptutor.services.llm.reservations import (
    Admission,
    AdmissionDenied,
    AccountingUnavailable,
    ReservationRequest,
    TokenBound,
    mark_dispatch_intent,
    reserve,
    settle,
    load_policy,
    STATE_RESERVED,
)
from deeptutor.services.llm.reservations import UsageEvidence

logger = logging.getLogger(__name__)

#: Capability label written on every embedding ledger row. Reporting groups by
#: this column, so it is what makes embeddings a separate category rather than a
#: mislabelled chat completion.
CAPABILITY_EMBEDDING = "embedding"

#: The estimator's documented unit: characters per token. Same heuristic the
#: chat path uses (``usage_estimation``), applied to the batch's text.
CHARS_PER_TOKEN = 3.5

#: A multimodal content item costs a fixed allowance, mirroring the estimator's
#: image block. This is an application estimate, never a provider measurement.
ESTIMATED_MEDIA_TOKENS = 1024


def provider_is_billable(binding: str, spec: Any = None) -> bool:
    """Whether a dispatch to this provider can cost money.

    Unknown bindings are treated as billable: an unrecognised backend is
    *outside* what this module can prove free, and silently skipping it is how a
    real charge becomes invisible.
    """
    if spec is None:
        try:
            from deeptutor.services.config.provider_runtime import EMBEDDING_PROVIDERS

            spec = EMBEDDING_PROVIDERS.get((binding or "").strip().lower())
        except Exception:
            spec = None
    if spec is None:
        return True
    return not bool(getattr(spec, "is_local", False))


def estimate_input_tokens(
    texts: Sequence[str] | None = None,
    contents: Iterable[Mapping[str, Any]] | None = None,
) -> int:
    """Application-side upper estimate for one embedding batch.

    Deliberately the same coarse character heuristic as chat input estimation:
    there is no trustworthy model-specific tokenizer here, so the number is
    labelled an estimate everywhere it is used.
    """
    chars = 0
    media = 0
    for text in texts or ():
        chars += len(text or "")
    for item in contents or ():
        if not isinstance(item, Mapping):
            continue
        text = item.get("text")
        if isinstance(text, str):
            chars += len(text)
        if item.get("image") or item.get("video"):
            media += 1
    return int(chars / CHARS_PER_TOKEN) + media * ESTIMATED_MEDIA_TOKENS


def _first_int(source: Mapping[str, Any], keys: Sequence[str]) -> int | None:
    for key in keys:
        if key in source:
            value = source.get(key)
            if value is None or isinstance(value, bool):
                continue
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                continue
    return None


#: Input-side token keys, across the protocols this codebase actually speaks.
#: ``prompt_eval_count`` is Ollama's; it never reaches here for a billable row but
#: is kept so a self-hosted-but-remote Ollama is not silently reported as zero.
_INPUT_KEYS = (
    "prompt_tokens",
    "input_tokens",
    "promptTokenCount",
    "text_tokens",
    "prompt_eval_count",
    "tokens",
)

#: Total-side keys. Some providers report only a total.
_TOTAL_KEYS = ("total_tokens", "totalTokenCount", "billed_tokens")


def normalize_usage(
    usage: Mapping[str, Any] | None,
    *,
    model: str = "",
    source: str = "provider_reported",
    actual_model: str = "",
) -> UsageEvidence:
    """Turn a provider's own usage object into ledger evidence.

    Handles the protocols in this repository:

    * OpenAI-compatible and the OpenAI SDK — ``prompt_tokens`` / ``total_tokens``
    * Cohere — ``meta.billed_units`` with ``input_tokens`` / ``text_tokens``
    * Jina — ``usage.total_tokens`` / ``prompt_tokens``
    * Gemini — ``usageMetadata.promptTokenCount`` / ``totalTokenCount``
    * DashScope — normalised by its adapter

    ``output_tokens`` is always ``None``: an embedding has no completion, and a
    fabricated ``0`` would be indistinguishable from a measured zero.
    """
    data: Mapping[str, Any] = usage or {}
    nested = data.get("usage") if isinstance(data.get("usage"), Mapping) else None
    merged: dict[str, Any] = {}
    if nested:
        merged.update(nested)
    merged.update({k: v for k, v in data.items() if k != "usage"})

    prompt = _first_int(merged, _INPUT_KEYS)
    total = _first_int(merged, _TOTAL_KEYS)
    if prompt is None and total is not None:
        # A provider that reports only a total: the total *is* the input side for
        # an embedding, but record it where the protocol put it.
        prompt = total
    if prompt is None and total is None:
        return UsageEvidence(
            actual_model=actual_model or model,
            source="provider_absent",
            external_id="",
        )
    return UsageEvidence(
        input_tokens=prompt,
        output_tokens=None,
        total_tokens=total if total is not None else prompt,
        actual_model=actual_model or model,
        source=source,
    )


@dataclass
class EmbeddingDispatch:
    """The accounting identity of one provider dispatch.

    Returned by :func:`begin_embedding_dispatch` and settled exactly once. A
    dispatch with no ``reservation_id`` is either untracked (local provider, or
    audit-only when the store was unavailable) and settles to a no-op.
    """

    reservation_id: str = ""
    billable: bool = True
    tracked: bool = False
    model: str = ""
    binding: str = ""
    batch_items: int = 0
    reason: str = ""

    def settled(self, usage: Mapping[str, Any] | None, *, actual_model: str = "") -> bool:
        """Settle at the provider's own reported input tokens."""
        if not self.reservation_id:
            return False
        evidence = normalize_usage(
            usage, model=self.model, actual_model=actual_model or self.model
        )
        return settle(
            self.reservation_id,
            status="completed",
            usage=evidence,
        )

    def unavailable(self, *, status: str = "failed_after_dispatch") -> bool:
        """Settle conservatively: the request may already have been sent.

        ``completed`` without usage also lands here by construction — a provider
        that answered but reported nothing is charged at the reservation rather
        than recorded as free.
        """
        if not self.reservation_id:
            return False
        return settle(self.reservation_id, status=status)  # type: ignore[arg-type]

    def cancelled(self) -> bool:
        return self.unavailable(status="cancelled")

    def timed_out(self) -> bool:
        return self.unavailable(status="timed_out")


def begin_embedding_dispatch(
    *,
    binding: str,
    provider: str,
    model: str,
    texts: Sequence[str] | None = None,
    contents: Iterable[Mapping[str, Any]] | None = None,
    gateway_type: str = "direct",
    dispatch_key: str = "",
    attempt_index: int = 0,
    parent_id: str = "",
) -> EmbeddingDispatch:
    """Reserve, then durably mark intent — before any transport runs.

    Raises :class:`AdmissionDenied` when enforced admission refuses, and
    :class:`AccountingUnavailable` when the intent cannot be recorded. Both mean
    the caller must **not** dispatch; neither can be caught and turned into a
    send, because a billable request that leaves without its marker would look
    provably-unsent later and be released as free.
    """
    spec = None
    try:
        from deeptutor.services.config.provider_runtime import EMBEDDING_PROVIDERS

        spec = EMBEDDING_PROVIDERS.get((binding or "").strip().lower())
    except Exception:
        spec = None

    items = len(texts or ()) if texts is not None else len(list(contents or ()))
    if not provider_is_billable(binding, spec):
        # Local vectors: computed on this machine, so there is no provider
        # charge to record. Reported as untracked rather than as zero usage.
        return EmbeddingDispatch(
            billable=False,
            model=model,
            binding=binding,
            batch_items=items,
            reason="local_provider",
        )

    bound = TokenBound(
        input_tokens=estimate_input_tokens(texts, contents),
        # Embeddings have no generation: the output side is a real 0, not an
        # unknown, which is what makes this bound provable.
        output_tokens=0,
        kind="embedding_input_estimate",
    )
    request = ReservationRequest(
        capability=CAPABILITY_EMBEDDING,
        provider=provider,
        model=model,
        gateway_type=gateway_type,
        parent_id=parent_id,
        bound=bound,
        # A caller-supplied key dedupes an identical retried job; otherwise each
        # provider invocation gets its own identity.
        idempotency_key=dispatch_key or f"embedding:{uuid.uuid4().hex}",
        attempt_index=attempt_index,
    )

    try:
        admission: Admission = reserve(request)
    except Exception as exc:  # store unavailable
        # Only a policy we positively read as enforced turns this into a denial;
        # an unreadable policy keeps the historical audit-only behaviour, so a
        # fresh install without an organization settings file still embeds.
        try:
            mode = load_policy().mode
        except Exception:
            mode = "audit_only"
        if mode == "enforced":
            raise AdmissionDenied("reservation_store_unavailable") from exc
        logger.exception("Unable to reserve embedding capacity; continuing in audit mode")
        return EmbeddingDispatch(
            billable=True,
            model=model,
            binding=binding,
            batch_items=items,
            reason="store_unavailable_audit_only",
        )

    if not admission.admitted:
        raise AdmissionDenied(admission.reason or "capacity_exceeded")

    if not admission.tracked:
        return EmbeddingDispatch(
            billable=True,
            model=model,
            binding=binding,
            batch_items=items,
            reason=admission.reason or "untracked",
        )

    mark_dispatch_intent(admission.reservation_id)

    return EmbeddingDispatch(
        reservation_id=admission.reservation_id,
        billable=True,
        tracked=True,
        model=model,
        binding=binding,
        batch_items=items,
        reason=admission.reason,
    )


def settle_without_dispatch(reservation_id: str) -> bool:
    """Release a reservation whose transport provably never ran."""
    if not reservation_id:
        return False
    return settle(reservation_id, status="failed_before_dispatch")


def reserved_state() -> str:
    """The non-terminal reservation state, re-exported for tests and reporting."""
    return STATE_RESERVED


__all__ = [
    "CAPABILITY_EMBEDDING",
    "EmbeddingDispatch",
    "begin_embedding_dispatch",
    "estimate_input_tokens",
    "normalize_usage",
    "provider_is_billable",
    "reserved_state",
    "settle_without_dispatch",
]
