"""Token bounds per provider/model/encoding, with the caveats kept in the type.

C10 marked `llm_input_tokens` and `embedding_input_tokens` conditionally eligible
because the Product's only pre-dispatch estimate is `len(str(messages)) / 3.5`. The
question C11 has to answer is narrower and answerable: *for which models can a
defensible upper bound actually be computed, and is the production estimate one?*

Three things this module will not do:

* It will not invent a tokenizer for a model it does not recognise. An unknown
  model returns ``encoding=None`` and is ``UNQUALIFIED`` — that is the correct
  answer, not a fallback ratio.
* It will not claim a *strict* bound. A bound computed with an encoding is exact
  for that encoding; whether the provider's tokenizer is that encoding is a
  documented property, cited rather than proven here. :attr:`Qualification.universal`
  is therefore always ``False``.
* It will not treat a passing fixture set as a proof. The measurement it returns is
  ``fixture_set_verified`` and says so in its own field.

What it *can* prove, and does in `tests/services/llm/test_model_bounds.py`, is
whether the production estimate is an upper bound at all. For German and Persian
text it is not: 3.5 characters per token is a Latin-text average, and a script that
averages fewer characters per token makes the estimate an *under*-count.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .usage_estimation import ESTIMATED_IMAGE_TOKENS, estimate_prompt_tokens

#: Documented encodings per model family (OpenAI tokenizer documentation). A prefix
#: match is deliberate: a *new* member of a documented family is still the same
#: tokenizer, while a new family is not covered until somebody adds it.
#:
#: The Product itself never uses this table to *bill* anything; it exists so a
#: pre-dispatch reservation can be computed from a real tokenizer instead of a
#: character ratio.
ENCODING_BY_PREFIX: tuple[tuple[str, str], ...] = (
    ("gpt-4o", "o200k_base"),
    ("gpt-4.1", "o200k_base"),
    ("gpt-4.5", "o200k_base"),
    ("gpt-5", "o200k_base"),
    ("o1", "o200k_base"),
    ("o3", "o200k_base"),
    ("o4", "o200k_base"),
    ("text-embedding-3", "cl100k_base"),
    ("text-embedding-ada", "cl100k_base"),
    ("gpt-3.5", "cl100k_base"),
    ("gpt-4", "cl100k_base"),
)

#: Providers whose wire protocol this table is meaningful for. A gateway that
#: rewrites the request into a different shape invalidates the count, which is why
#: the protocol is part of the tuple rather than an assumption.
PROTOCOLS_WITH_TOKENIZER = ("openai_chat", "openai_responses", "openai_embeddings")

#: Per-message framing the provider adds around content (role markers, separators).
#: Small and deliberate: it is an allowance, not a measurement, and it is added
#: *after* the counted tokens so it can only make the bound larger.
FRAMING_TOKENS_PER_MESSAGE = 4
#: Priming tokens for the request as a whole.
FRAMING_TOKENS_BASE = 8

QUALIFIED = "QUALIFIED"
CONDITIONALLY_ELIGIBLE = "CONDITIONALLY_ELIGIBLE"
UNVERIFIED = "UNVERIFIED"
NOT_ELIGIBLE = "NOT_ELIGIBLE"


class EncodingUnavailable(RuntimeError):
    """The encoding's data files are not present locally, so nothing can be counted."""


@dataclass(frozen=True)
class Qualification:
    """Whether a bound may be computed for one exact tuple."""

    provider: str
    model: str
    protocol: str
    encoding: str | None
    verdict: str
    reason: str
    #: Never true: this table qualifies an encoding, not a provider's behaviour.
    universal: bool = False
    source: str = "documented model family encoding"

    @property
    def eligible(self) -> bool:
        return self.verdict == QUALIFIED

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "protocol": self.protocol,
            "encoding": self.encoding,
            "verdict": self.verdict,
            "reason": self.reason,
            "universal": self.universal,
            "source": self.source,
        }


@dataclass(frozen=True)
class Bound:
    """A computed pre-dispatch bound and how it compares to what Product reserves."""

    encoding: str
    counted_tokens: int
    framing_tokens: int
    bound: int
    production_estimate: int
    #: Positive means Product's estimate is *below* the computed bound.
    estimate_shortfall: int
    images: int = 0
    #: What the measurement covers. Never "a universal guarantee".
    scope: str = "fixture_set_verified"

    @property
    def estimate_is_upper_bound(self) -> bool:
        return self.production_estimate >= self.bound

    def as_dict(self) -> dict[str, Any]:
        return {
            "encoding": self.encoding,
            "counted_tokens": self.counted_tokens,
            "framing_tokens": self.framing_tokens,
            "bound": self.bound,
            "production_estimate": self.production_estimate,
            "estimate_shortfall": self.estimate_shortfall,
            "estimate_is_upper_bound": self.estimate_is_upper_bound,
            "scope": self.scope,
        }


def encoding_for(model: str) -> str | None:
    """The encoding for *model*, or ``None`` when no family matches."""

    name = str(model or "").strip().lower()
    if not name:
        return None
    for prefix, encoding in ENCODING_BY_PREFIX:
        if name.startswith(prefix):
            return encoding
    return None


def qualify(*, provider: str, model: str, protocol: str) -> Qualification:
    """Qualify one provider/model/protocol tuple.

    A gateway that rewrites requests is *not* the same protocol as a direct call, so
    a gateway protocol returns ``CONDITIONALLY_ELIGIBLE`` even when the encoding is
    known: the tokenizer still applies to the text, but the serialized shape the
    provider receives is chosen elsewhere.
    """

    encoding = encoding_for(model)
    protocol_name = str(protocol or "").strip()
    if encoding is None:
        return Qualification(
            provider=str(provider or ""),
            model=str(model or ""),
            protocol=protocol_name,
            encoding=None,
            verdict=UNVERIFIED,
            reason=(
                "no documented tokenizer for this model family; a character ratio is "
                "not a substitute for a tokenizer"
            ),
        )
    if protocol_name not in PROTOCOLS_WITH_TOKENIZER:
        return Qualification(
            provider=str(provider or ""),
            model=str(model or ""),
            protocol=protocol_name,
            encoding=encoding,
            verdict=CONDITIONALLY_ELIGIBLE,
            reason=(
                "the encoding is known, but this protocol's serialized shape is "
                "produced by a gateway the Product does not control"
            ),
        )
    return Qualification(
        provider=str(provider or ""),
        model=str(model or ""),
        protocol=protocol_name,
        encoding=encoding,
        verdict=QUALIFIED,
        reason="documented encoding, counted over the Product's own serialized request",
    )


def assess_output_cap(*, provider: str, model: str, protocol: str, max_tokens: int = 512) -> dict[str, Any]:
    """Whether the Product can *ask* for an output cap, and whether that is a bound.

    These are two different questions and only the first is answerable offline. The
    Product does choose the right parameter name per family; nothing in this
    repository can show that a provider honours it, and there is no paid call in
    this phase to find out. So the verdict here is never ``QUALIFIED``: a request
    parameter is a request, not a measured ceiling.
    """

    from .config import get_token_limit_kwargs, uses_max_completion_tokens

    parameter = "max_completion_tokens" if uses_max_completion_tokens(model) else "max_tokens"
    kwargs = get_token_limit_kwargs(model, max_tokens)
    protocol_name = str(protocol or "")
    if protocol_name not in PROTOCOLS_WITH_TOKENIZER or not kwargs:
        return {
            "provider": provider,
            "model": model,
            "protocol": protocol_name,
            "parameter": parameter,
            "verdict": NOT_ELIGIBLE,
            "reason": (
                "the Product cannot set an output cap on this protocol, so no "
                "count-based ceiling exists to enforce"
            ),
            "adherence_verified": False,
        }
    return {
        "provider": provider,
        "model": model,
        "protocol": protocol_name,
        "parameter": parameter,
        "requested": int(kwargs.get(parameter, max_tokens)),
        "verdict": CONDITIONALLY_ELIGIBLE,
        "reason": (
            "the parameter is set correctly for this family, but an ignored cap, an "
            "internal gateway retry, or a reasoning-token overrun cannot be ruled "
            "out without a paid provider response"
        ),
        "adherence_verified": False,
    }


def _tokenizer(encoding: str):
    try:
        import tiktoken
    except ImportError as exc:  # pragma: no cover - dependency is pinned in the venv
        raise EncodingUnavailable("tiktoken is not installed") from exc
    try:
        return tiktoken.get_encoding(encoding)
    except Exception as exc:  # noqa: BLE001 - cache miss, offline machine, version skew
        raise EncodingUnavailable(
            f"the {encoding} encoding is not available locally: {type(exc).__name__}"
        ) from exc


def serialize_request(
    messages: Sequence[Mapping[str, Any]],
    *,
    tools: Sequence[Mapping[str, Any]] | None = None,
    response_format: Mapping[str, Any] | None = None,
) -> str:
    """A stable serialization of the request this Product would send.

    Deliberately not `str(messages)`: Python's repr of a dict is not what goes on
    the wire, and counting it would produce a number that describes nothing. Keys
    are sorted so the count is deterministic, and tool schemas are included because
    a tool definition is prompt tokens the provider bills for.
    """

    import json

    envelope: dict[str, Any] = {"messages": list(messages)}
    if tools:
        envelope["tools"] = list(tools)
    if response_format:
        envelope["response_format"] = dict(response_format)
    return json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def bound_for(
    messages: Sequence[Mapping[str, Any]],
    *,
    model: str,
    tools: Sequence[Mapping[str, Any]] | None = None,
    response_format: Mapping[str, Any] | None = None,
) -> Bound:
    """Count the request and compare it with what the Product would reserve.

    Raises :class:`EncodingUnavailable` rather than falling back to a ratio: an
    unqualified model must look unqualified, not quietly credible.
    """

    encoding = encoding_for(model)
    if encoding is None:
        raise EncodingUnavailable(f"no documented tokenizer for {model!r}")
    tokenizer = _tokenizer(encoding)
    text = serialize_request(messages, tools=tools, response_format=response_format)
    counted = len(tokenizer.encode(text, disallowed_special=()))
    images = sum(1 for message in messages for _ in _image_blocks(message))
    framing = FRAMING_TOKENS_BASE + FRAMING_TOKENS_PER_MESSAGE * (len(messages) + len(tools or ()))
    bound = counted + framing + images * ESTIMATED_IMAGE_TOKENS
    estimate = int(estimate_prompt_tokens(list(messages)))
    return Bound(
        encoding=encoding,
        counted_tokens=counted,
        framing_tokens=framing,
        bound=bound,
        production_estimate=estimate,
        estimate_shortfall=bound - estimate,
        images=images,
    )


def _image_blocks(message: Mapping[str, Any]) -> list[Any]:
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [
        block
        for block in content
        if isinstance(block, dict)
        and block.get("type") in {"image_url", "input_image", "image"}
    ]


def measure_tokens(text: str, *, model: str) -> int:
    """Exact token count for one string, for tests and diagnostics."""

    encoding = encoding_for(model)
    if encoding is None:
        raise EncodingUnavailable(f"no documented tokenizer for {model!r}")
    return len(_tokenizer(encoding).encode(str(text), disallowed_special=()))


__all__ = [
    "CONDITIONALLY_ELIGIBLE",
    "ENCODING_BY_PREFIX",
    "FRAMING_TOKENS_BASE",
    "FRAMING_TOKENS_PER_MESSAGE",
    "NOT_ELIGIBLE",
    "PROTOCOLS_WITH_TOKENIZER",
    "QUALIFIED",
    "UNVERIFIED",
    "Bound",
    "EncodingUnavailable",
    "Qualification",
    "assess_output_cap",
    "bound_for",
    "encoding_for",
    "measure_tokens",
    "qualify",
    "serialize_request",
]
