"""What a token count is, before anything claims it is a bill.

Three numbers are easy to confuse and are kept apart here on purpose:

* an **exact local count** of a serialization this process built with a real
  tokenizer — reproducible, and still not what the provider bills;
* an **estimated** count from the historical ``chars / 3.5`` ratio, which C11
  measured under-counting Persian text and blind to tool schemas;
* a **provider-reported** figure, which only exists after the call.

The reservation needs one number *before* dispatch, so it takes the larger of the
two local measurements. That direction is deliberate: over-reserving wastes headroom
and is recoverable, under-reserving admits a request that can exceed its own cap.

Nothing here is ever labelled provider-confirmed. ``provenance`` says which local
measurement won, ``confidence`` says how far it can be trusted, and
``components_omitted`` names what was *not* counted — because a count that silently
omits tool schemas is the defect C11 found, and the fix is to say so, not to widen
the number.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from . import model_bounds
from .usage_estimation import ESTIMATED_IMAGE_TOKENS, estimate_prompt_tokens

#: Serialization the Product itself builds, counted with the model's encoding.
PROVENANCE_EXACT = "exact_local_tokenization"
#: Counted, but some request components were not available at this seam.
PROVENANCE_PARTIAL = "exact_local_tokenization_partial"
#: No tokenizer applies; the historical character ratio is all there is.
PROVENANCE_ESTIMATED = "estimated_char_ratio"
#: Nothing could be counted at all (no tokenizer, no usable messages).
PROVENANCE_UNKNOWN = "unverified_unknown"

CONFIDENCE_EXACT_LOCAL = "exact_local"
CONFIDENCE_ESTIMATED = "estimated"
CONFIDENCE_UNKNOWN = "unknown"


@dataclass(frozen=True)
class TokenMeasurement:
    """One pre-dispatch input measurement, with its own provenance."""

    requested_model: str
    resolved_model: str
    provider: str
    protocol: str
    encoding: str | None
    qualification: str
    ratio_estimate: int
    exact_local_tokens: int | None
    reserved_input_tokens: int
    provenance: str
    confidence: str
    images: int = 0
    components_measured: tuple[str, ...] = ()
    components_omitted: tuple[str, ...] = ()
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def provider_confirmed(self) -> bool:
        """Always false: a pre-dispatch measurement cannot be a provider receipt."""

        return False

    @property
    def exact(self) -> bool:
        return self.provenance == PROVENANCE_EXACT

    def as_dict(self) -> dict[str, Any]:
        return {
            "requested_model": self.requested_model,
            "resolved_model": self.resolved_model or self.requested_model,
            "provider": self.provider,
            "protocol": self.protocol,
            "encoding": self.encoding,
            "qualification": self.qualification,
            "ratio_estimate": self.ratio_estimate,
            "exact_local_tokens": self.exact_local_tokens,
            "reserved_input_tokens": self.reserved_input_tokens,
            "provenance": self.provenance,
            "confidence": self.confidence,
            "images": self.images,
            "components_measured": list(self.components_measured),
            "components_omitted": list(self.components_omitted),
            "provider_confirmed": False,
        }


def _ratio(messages: Any) -> int:
    try:
        return max(0, int(estimate_prompt_tokens(messages)))
    except Exception:  # noqa: BLE001 - a broken estimator must not block a dispatch
        return 0


def measure_input(
    messages: Any,
    *,
    model: str = "",
    provider: str = "",
    protocol: str = "openai_chat",
    tools: Sequence[Mapping[str, Any]] | None = None,
    response_format: Mapping[str, Any] | None = None,
    resolved_model: str = "",
    components_known: bool = True,
) -> TokenMeasurement:
    """Measure one request's input, honestly labelling what was counted.

    ``resolved_model`` is what a gateway mapping says the request will actually run
    on. It is recorded, never assumed to share the requested model's tokenizer —
    :func:`model_bounds.qualify` was asked about the *requested* name, so a mapping
    that changes families leaves the qualification pointing at the wrong encoding
    and the provenance stays conditional rather than becoming exact.
    """

    qualification = model_bounds.qualify(provider=provider, model=model, protocol=protocol)
    ratio = _ratio(messages)

    measured: tuple[str, ...] = ()
    omitted: tuple[str, ...] = ()
    exact: int | None = None
    images = 0
    encoding: str | None = qualification.encoding
    if messages:
        measured += ("messages",)
    # ``components_known`` is the seam telling us whether it saw the whole request.
    # A seam holding the provider kwargs does; a low-level caller that only has
    # messages does not, and must not be described as having counted tools it never
    # saw.
    if tools:
        measured += ("tool_schemas",)
    elif not components_known:
        omitted += ("tool_schemas",)
    if response_format:
        measured += ("response_format",)
    elif not components_known:
        omitted += ("response_format",)

    if qualification.encoding is not None and messages:
        try:
            bound = model_bounds.bound_for(
                list(messages) if isinstance(messages, (list, tuple)) else messages,
                model=model,
                tools=tools,
                response_format=response_format,
            )
            exact = int(bound.bound)
            images = bound.images
            encoding = bound.encoding
        except (model_bounds.EncodingUnavailable, TypeError, ValueError):
            # No tokenizer data, or a message shape the counter cannot walk: keep
            # the ratio and label the result estimated rather than pretend.
            exact = None
            encoding = None
    if messages and isinstance(messages, (list, tuple)):
        images = images or sum(
            1
            for message in messages
            if isinstance(message, dict)
            and isinstance(message.get("content"), list)
            and any(
                isinstance(block, dict)
                and block.get("type") in {"image_url", "input_image", "image"}
                for block in message["content"]
            )
        )

    if exact is None:
        reserved = ratio
        provenance = PROVENANCE_ESTIMATED if messages else PROVENANCE_UNKNOWN
        confidence = CONFIDENCE_ESTIMATED if messages else CONFIDENCE_UNKNOWN
    else:
        reserved = max(ratio, exact)
        if omitted:
            provenance = PROVENANCE_PARTIAL
        else:
            provenance = PROVENANCE_EXACT
        confidence = CONFIDENCE_EXACT_LOCAL

    mapping_changed = bool(resolved_model) and resolved_model != model
    if mapping_changed and provenance == PROVENANCE_EXACT:
        # The count is exact for the *requested* name's encoding. Once a gateway maps
        # the request elsewhere, that encoding describes a model that will not run,
        # so the result is a partial measurement rather than an exact one.
        provenance = PROVENANCE_PARTIAL
    detail = {
        "qualification_reason": qualification.reason,
        # A mapping that changes the model name invalidates the encoding the
        # requested name resolved to. Say so instead of shipping a confident number.
        "gateway_mapping_changed_model": mapping_changed,
    }
    if mapping_changed:
        detail["encoding_valid_for"] = model
        detail["resolved_model"] = resolved_model

    return TokenMeasurement(
        requested_model=model,
        resolved_model=resolved_model,
        provider=provider,
        protocol=protocol,
        encoding=encoding,
        qualification=qualification.verdict,
        ratio_estimate=ratio,
        exact_local_tokens=exact,
        reserved_input_tokens=reserved,
        provenance=provenance,
        confidence=confidence,
        images=images,
        components_measured=measured,
        components_omitted=omitted,
        detail=detail,
    )


def measure_embedding_input(
    texts: Sequence[str],
    *,
    model: str = "",
    provider: str = "",
) -> TokenMeasurement:
    """Embedding input is a list of strings, not a message list.

    Counted per item with the model's encoding and no chat framing: an embedding
    request has no roles, no tool schemas and no assistant history, so applying the
    chat envelope here would over-count for the wrong reason and hide the real one.
    """

    qualification = model_bounds.qualify(
        provider=provider, model=model, protocol="openai_embeddings"
    )
    items = [str(text or "") for text in texts]
    exact: int | None = None
    if qualification.encoding is not None and items:
        try:
            exact = sum(model_bounds.measure_tokens(text, model=model) for text in items)
        except model_bounds.EncodingUnavailable:
            exact = None
    ratio = sum(max(1, int(len(text) / 3.5)) for text in items)

    if exact is None:
        reserved, provenance, confidence = ratio, PROVENANCE_ESTIMATED, CONFIDENCE_ESTIMATED
    else:
        reserved = max(ratio, exact)
        provenance, confidence = PROVENANCE_EXACT, CONFIDENCE_EXACT_LOCAL
    return TokenMeasurement(
        requested_model=model,
        resolved_model="",
        provider=provider,
        protocol="openai_embeddings",
        encoding=qualification.encoding,
        qualification=qualification.verdict,
        ratio_estimate=ratio,
        exact_local_tokens=exact,
        reserved_input_tokens=reserved,
        provenance=provenance,
        confidence=confidence,
        components_measured=("items",) if items else (),
        components_omitted=("chat_framing",),
        detail={
            "items": len(items),
            "qualification_reason": qualification.reason,
            "framing_applied": False,
        },
    )


__all__ = [
    "CONFIDENCE_ESTIMATED",
    "CONFIDENCE_EXACT_LOCAL",
    "CONFIDENCE_UNKNOWN",
    "ESTIMATED_IMAGE_TOKENS",
    "PROVENANCE_ESTIMATED",
    "PROVENANCE_EXACT",
    "PROVENANCE_PARTIAL",
    "PROVENANCE_UNKNOWN",
    "TokenMeasurement",
    "measure_embedding_input",
    "measure_input",
]
