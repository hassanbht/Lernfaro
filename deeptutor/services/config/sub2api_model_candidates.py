"""Owner-reported Sub2API model candidates for the native provider.

The owner confirmed these identifiers work on their own Sub2API account. That
makes them *candidates* an operator may add to a ``sub2api_standalone``
provider profile through the ordinary model editor — it does not make every
other capability (streaming, tools, structured output, reasoning) true, and it
does not authorize a live generation call. This module deliberately holds no
pricing, token limits or tokenizer assumptions: none of those were verified
against the provider.

An owner-reported model that ``/v1/models`` does not enumerate stays
selectable as a manually configured candidate. Discovery being incomplete is
not evidence that the model is unsupported.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

SUB2API_MODEL_CANDIDATES_SCHEMA_VERSION = "deeptutor.sub2api-model-candidates/v1"
SUB2API_PROVIDER_NAME = "sub2api_standalone"

# Exactly the twelve identifiers the owner reported as working.
SUB2API_OWNER_MODELS: tuple[str, ...] = (
    "gpt-6",
    "gpt-6-astra",
    "gpt-6-sol",
    "gpt-6-luna",
    "gpt-6.1-sol",
    "gpt-6.1-terra",
    "gpt-6.2-sol",
    "gpt-6.2-astra",
    "gpt-5.6",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
)

UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Sub2apiModelCandidate:
    """One installation-scoped candidate and what is actually known about it."""

    model: str
    qualification: str = "owner_reported"
    discovery: str = "not_verified"
    chat_completions: str = UNKNOWN
    responses: str = UNKNOWN
    streaming: str = UNKNOWN
    tools: str = UNKNOWN
    json_output: str = UNKNOWN
    strict_json_schema: str = UNKNOWN
    reasoning_controls: str = UNKNOWN
    usage_reporting: str = UNKNOWN
    verified_at: str = ""
    evidence: str = ""

    def public_dict(self) -> dict[str, Any]:
        """Return the wire shape, with unknowns stated rather than guessed."""

        return {
            "model": self.model,
            "provider": SUB2API_PROVIDER_NAME,
            "qualification": self.qualification,
            "discovery": self.discovery,
            "protocols": {
                "chat_completions": self.chat_completions,
                "responses": self.responses,
            },
            "streaming": self.streaming,
            "tools": self.tools,
            "json_output": self.json_output,
            "strict_json_schema": self.strict_json_schema,
            "reasoning_controls": self.reasoning_controls,
            "usage_reporting": self.usage_reporting,
            "pricing": UNKNOWN,
            "context_window": UNKNOWN,
            "verified_at": self.verified_at,
            "evidence": self.evidence,
        }


_CANDIDATES: tuple[Sub2apiModelCandidate, ...] = tuple(
    Sub2apiModelCandidate(model=model) for model in SUB2API_OWNER_MODELS
)
_BY_MODEL = {candidate.model: candidate for candidate in _CANDIDATES}


def sub2api_model_candidates() -> list[Sub2apiModelCandidate]:
    """Return the owner-reported candidates without creating any profile."""

    return list(_CANDIDATES)


def sub2api_model_candidate(model: str) -> Sub2apiModelCandidate | None:
    return _BY_MODEL.get(model.strip())


def qualify_sub2api_candidate(
    model: str, **verified: Any
) -> Sub2apiModelCandidate:
    """Record a verified capability for one candidate; unknowns stay unknown."""

    candidate = _BY_MODEL.get(model.strip())
    if candidate is None:
        raise ValueError(f"{model!r} is not an owner-reported Sub2API model.")
    allowed = {
        "discovery",
        "chat_completions",
        "responses",
        "streaming",
        "tools",
        "json_output",
        "strict_json_schema",
        "reasoning_controls",
        "usage_reporting",
        "verified_at",
        "evidence",
    }
    unknown_fields = set(verified) - allowed - {"qualification"}
    if unknown_fields:
        raise ValueError(
            f"Unknown qualification fields: {', '.join(sorted(unknown_fields))}"
        )
    return replace(candidate, **verified)


__all__ = [
    "SUB2API_MODEL_CANDIDATES_SCHEMA_VERSION",
    "SUB2API_PROVIDER_NAME",
    "SUB2API_OWNER_MODELS",
    "Sub2apiModelCandidate",
    "qualify_sub2api_candidate",
    "sub2api_model_candidate",
    "sub2api_model_candidates",
]
