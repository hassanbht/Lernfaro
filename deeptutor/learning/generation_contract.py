"""The provider-neutral contract every learning generation purpose shares.

One module states what a purpose *is* (schema, grounding, size, timeout, whether
it may stream), what a provider must declare to serve it, how a failure is
named, what may be sent, and which readiness claims the server is allowed to
make. It never calls a provider: the adapters in
:mod:`deeptutor.learning.question_drafting` and
:mod:`deeptutor.learning.course_factory.generator` remain the only code that
reaches a model, and each keeps its own operator gate.

Why one contract instead of per-feature constants: the two gates grew the same
vocabulary separately (what a provider supports, which failure it hit, how long
a call may take). Duplicated vocabulary drifts — one surface learns a new error
and the other keeps calling it ``generation_error`` — and a provider comparison
cannot be made against a moving target. The rules that must not drift live here;
the feature modules stay authoritative for their own prompts, schemas and
authorization.

Deliberate non-goals:

* No registry of live providers, no credentials, no client. Configuring a
  provider is an operator action in the feature modules, not an entry here.
* No fallback routing. A resolver returns one provider or a reason; nothing in
  this module picks another when one fails.
* No cost model by default. ``Pricing`` exists so a caller that has trustworthy
  per-token prices can attach an estimate; without prices the cost stays
  ``None`` rather than inventing a number.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import time
from typing import Any, Awaitable, Callable, Literal, Mapping

CONTRACT_VERSION = "generation-contract.v1"

#: The generation operations this product actually performs. Chat itself calls
#: no provider: a persisted practice card is rendered from stored items, and the
#: tutor surfaces own their own gates, so they are deliberately absent.
GenerationPurpose = Literal["course_outline", "course_lesson", "practice_draft"]


class ContractViolation(ValueError):
    """A request or declaration breaks the shared contract."""

    code = "contract_violation"


class PrivacyViolation(ContractViolation):
    """A payload carries data the purpose is not allowed to send."""

    code = "privacy_violation"


@dataclass(frozen=True)
class PurposeSpec:
    """What one generation purpose requires of a provider and of a request."""

    purpose: str
    output_schema: str
    structured_output_required: bool
    pinned_source_required: bool
    citations_required: bool
    #: Pages of one pinned document a single request may carry. Practice stays
    #: at the Phase 4.43 boundary (three); course generation legitimately reads
    #: a retrieval pack from a whole book, so it declares a larger, explicit cap
    #: instead of quietly exceeding the practice one.
    max_pages: int
    max_context_chars: int
    max_output_tokens: int
    timeout_seconds: float
    #: Course and draft generation are batch operations with progress events;
    #: nothing streams partial items to the browser.
    streams_to_browser: bool
    records_usage: bool


#: The caps mirror the feature modules' own constants so a change is visible in
#: one place; the tests in ``test_generation_contract`` pin the agreement.
PURPOSES: dict[str, PurposeSpec] = {
    "course_outline": PurposeSpec(
        purpose="course_outline",
        output_schema="course-factory.v2:outline",
        structured_output_required=True,
        pinned_source_required=True,
        citations_required=True,
        max_pages=24,
        max_context_chars=120_000,
        max_output_tokens=8_000,
        timeout_seconds=120.0,
        streams_to_browser=False,
        records_usage=True,
    ),
    "course_lesson": PurposeSpec(
        purpose="course_lesson",
        output_schema="course-factory.v2:lesson",
        structured_output_required=True,
        pinned_source_required=True,
        citations_required=True,
        max_pages=24,
        max_context_chars=120_000,
        max_output_tokens=8_000,
        timeout_seconds=120.0,
        streams_to_browser=False,
        records_usage=True,
    ),
    "practice_draft": PurposeSpec(
        purpose="practice_draft",
        output_schema="question-draft.v1",
        structured_output_required=True,
        pinned_source_required=True,
        citations_required=True,
        max_pages=3,
        max_context_chars=12_000,
        max_output_tokens=4_000,
        timeout_seconds=90.0,
        streams_to_browser=False,
        records_usage=True,
    ),
}


def purpose_spec(purpose: str) -> PurposeSpec:
    spec = PURPOSES.get(str(purpose))
    if spec is None:
        raise ContractViolation(f"unknown generation purpose: {purpose!r}")
    return spec


def purposes_for(surface: str) -> tuple[PurposeSpec, ...]:
    """The purposes one feature surface owns (``course_factory``/``practice``)."""

    if surface == "course_factory":
        return (PURPOSES["course_outline"], PURPOSES["course_lesson"])
    if surface == "practice":
        return (PURPOSES["practice_draft"],)
    raise ContractViolation(f"unknown generation surface: {surface!r}")


# --------------------------------------------------------------------------
# What a provider declares, and what it may not silently claim
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ProviderCapabilities:
    """A provider's own declaration, checked against a purpose before use.

    A declaration is a claim, not proof. Whether a provider really returns the
    schema is decided by parsing and validating its output, which the feature
    modules do; this object only prevents asking a provider for something it
    never said it could do.
    """

    provider_id: str
    model_id: str
    purposes: frozenset[str]
    languages: tuple[str, ...]
    structured_output: bool
    streaming: bool = False
    max_context_tokens: int | None = None
    max_output_tokens: int = 0
    test_only: bool = False

    def supports(self, purpose: str) -> bool:
        return purpose in self.purposes

    def problems(self, purpose: str, language: str | None = None) -> list[str]:
        """Everything that stops this provider serving ``purpose`` here."""

        spec = purpose_spec(purpose)
        found: list[str] = []
        if not self.supports(purpose):
            found.append("purpose_unsupported")
        if spec.structured_output_required and not self.structured_output:
            found.append("structured_output_unsupported")
        if language is not None and language not in self.languages:
            found.append("language_not_approved")
        if self.max_output_tokens and self.max_output_tokens < spec.max_output_tokens:
            found.append("output_limit_too_small")
        if spec.streams_to_browser and not self.streaming:
            found.append("streaming_unsupported")
        return found

    def public_view(self) -> dict[str, Any]:
        return {
            "provider": self.provider_id,
            "model": self.model_id,
            "purposes": sorted(self.purposes),
            "languages": list(self.languages),
            "structured_output": self.structured_output,
            "streaming": self.streaming,
            "test_only": self.test_only,
        }


# --------------------------------------------------------------------------
# Readiness: seven distinct states, never collapsed into "enabled"
# --------------------------------------------------------------------------

_READINESS_LADDER: tuple[tuple[str, str], ...] = (
    ("configured", "configured"),
    ("credentials_present", "credentials_present"),
    ("endpoint_verified", "endpoint_verified"),
    ("model_identified", "model_identified"),
    ("capabilities_supported", "capabilities_supported"),
    ("test_request_passed", "test_request_passed"),
    ("approved_for_production", "approved_for_production"),
)


@dataclass(frozen=True)
class ReadinessFacts:
    """Only facts somebody actually established may be true here.

    The default is "nothing is known", so an unconfigured deployment reports
    ``unconfigured`` rather than borrowing an optimistic default. A gate that
    reads configuration but contacts nothing sets ``configured`` and
    ``model_identified`` at most; ``endpoint_verified`` and
    ``test_request_passed`` mean a call really succeeded.
    """

    configured: bool = False
    credentials_present: bool = False
    endpoint_verified: bool = False
    model_identified: bool = False
    capabilities_supported: bool = False
    test_request_passed: bool = False
    approved_for_production: bool = False
    test_only: bool = False


@dataclass(frozen=True)
class Readiness:
    facts: ReadinessFacts
    state: str
    missing: tuple[str, ...]
    reason: str = ""

    @property
    def ready_for_production(self) -> bool:
        """Only a fully established, non-test provider is production-ready."""

        return self.state == "approved_for_production" and not self.facts.test_only

    @property
    def generates_in_production(self) -> bool:
        return self.ready_for_production

    def public_view(self) -> dict[str, Any]:
        """What an operator or the UI may see. Contains no secret material."""

        return {
            "state": self.state,
            "reason": self.reason,
            "test_only": self.facts.test_only,
            "ready_for_production": self.ready_for_production,
            "generates_in_production": self.generates_in_production,
            "checks": {name: bool(getattr(self.facts, name)) for name, _ in _READINESS_LADDER},
            "missing": list(self.missing),
        }


def assess_readiness(facts: ReadinessFacts, *, reason: str = "") -> Readiness:
    """The highest state reached without skipping a rung."""

    state = "unconfigured"
    missing: list[str] = []
    for attribute, name in _READINESS_LADDER:
        reached = bool(getattr(facts, attribute))
        if not reached:
            missing.append(name)
            continue
        if missing:
            # A rung proved without the ones below it proves nothing: a
            # successful test call does not make credentials "present" in a
            # report a reviewer reads in order.
            continue
        state = name
    return Readiness(facts=facts, state=state, missing=tuple(missing), reason=reason)


# --------------------------------------------------------------------------
# Failures: one vocabulary for every surface
# --------------------------------------------------------------------------

#: Stable, content-free categories. A provider message can echo the prompt, so
#: classification looks at exception types only and never at their text.
ErrorCategory = Literal[
    "cancelled",
    "timeout",
    "authentication",
    "invalid_model",
    "rate_limited",
    "context_length",
    "not_permitted",
    "schema_invalid",
    "output_too_large",
    "unavailable",
    "refused",
    "unknown",
]


def classify_error(exc: BaseException) -> str:
    """Map an exception onto :data:`ErrorCategory` without reading its text."""

    if isinstance(exc, asyncio.CancelledError):
        return "cancelled"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ContractViolation):
        return "schema_invalid"
    try:  # lazy: importing the LLM stack must not be a module-import cost
        from deeptutor.services.security.egress import ExternalProviderDenied
        from deeptutor.services.llm import exceptions as llm_errors
    except Exception:  # pragma: no cover - import guard for partial installs
        llm_errors = None  # type: ignore[assignment]
        ExternalProviderDenied = ()  # type: ignore[assignment,misc]
    if isinstance(exc, ExternalProviderDenied):
        return "not_permitted"
    if llm_errors is not None:
        if isinstance(exc, llm_errors.LLMTimeoutError):
            return "timeout"
        if isinstance(exc, llm_errors.ProviderContextWindowError):
            return "context_length"
        if isinstance(exc, llm_errors.LLMRateLimitError):
            return "rate_limited"
        if isinstance(exc, llm_errors.LLMModelNotFoundError):
            return "invalid_model"
        if isinstance(exc, llm_errors.LLMAuthenticationError):
            return "authentication"
    code = str(getattr(exc, "code", "") or "")
    if code:
        # A feature refusal has already named itself (``generation_timeout`` …);
        # keep its code so the UI string it maps to does not change.
        return code
    return "unknown"


# --------------------------------------------------------------------------
# Usage: recorded where the provider really reports it
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Pricing:
    """Per-million-token prices, supplied by an operator. Never guessed."""

    input_per_million_tokens: float
    output_per_million_tokens: float
    currency: str = "USD"

    def cost(self, input_tokens: int | None, output_tokens: int | None) -> float | None:
        if input_tokens is None or output_tokens is None:
            return None
        return round(
            input_tokens / 1_000_000 * self.input_per_million_tokens
            + output_tokens / 1_000_000 * self.output_per_million_tokens,
            6,
        )


@dataclass(frozen=True)
class GenerationUsage:
    purpose: str
    provider_id: str
    model_id: str
    input_chars: int = 0
    output_chars: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    tokens_estimated: bool = False
    duration_ms: int = 0
    attempts: int = 1
    outcome: str = "succeeded"
    error_category: str = ""
    #: Internal provider-neutral failure class (see ``services.llm.error_mapping``)
    #: and the HTTP status behind it. Both are metadata, never provider text.
    provider_category: str = ""
    http_status: int | None = None
    estimated_cost: float | None = None
    currency: str = ""

    def log_fields(self) -> dict[str, Any]:
        """A log-safe view: counts and identities, never prompt or source text."""

        return {
            "purpose": self.purpose,
            "provider": self.provider_id,
            "model": self.model_id,
            "input_chars": self.input_chars,
            "output_chars": self.output_chars,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "tokens_estimated": self.tokens_estimated,
            "duration_ms": self.duration_ms,
            "attempts": self.attempts,
            "outcome": self.outcome,
            "error_category": self.error_category,
            "provider_category": self.provider_category,
            "http_status": self.http_status,
            "estimated_cost": self.estimated_cost,
            "currency": self.currency,
        }

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class GenerationOutcome:
    """One call's text (on success) and its honest accounting."""

    text: str
    usage: GenerationUsage

    @property
    def failed(self) -> bool:
        return bool(self.usage.error_category) or self.usage.outcome != "succeeded"

    @property
    def error_category(self) -> str:
        return self.usage.error_category


def _estimate_tokens(text: str) -> int | None:
    if not text:
        return 0
    try:
        from deeptutor.services.llm.usage_estimation import estimate_prompt_tokens

        return int(estimate_prompt_tokens([{"role": "user", "content": text}]))
    except Exception:  # pragma: no cover - estimator is optional
        return None


async def execute(
    call: Callable[[], Awaitable[str]],
    *,
    purpose: str,
    provider_id: str,
    model_id: str,
    input_text: str = "",
    timeout_seconds: float | None = None,
    attempts: int = 1,
    pricing: Pricing | None = None,
    usage_sink: Callable[[GenerationUsage], None] | None = None,
    classifier: Callable[[BaseException], str] | None = None,
    provider_usage: Callable[[], Mapping[str, int] | None] | None = None,
) -> GenerationOutcome:
    """Run one bounded provider call and classify what happened.

    Cancellation is not an error and is not swallowed: ``CancelledError``
    propagates so the caller's ``finally`` blocks run, but the usage record is
    still handed to ``usage_sink`` first, so a cancelled request is counted.
    Every other exception becomes a category; the caller decides whether that is
    a 409, a 502 or a stored failure. No prompt or source text is placed in the
    record. ``classifier`` lets a feature keep its own established code (a UI
    string is already keyed to ``provider_not_permitted``, for example) while
    still reporting through one record shape; the default is the shared
    vocabulary. ``provider_usage`` lets an adapter hand back the token counts
    the provider actually reported; when it returns nothing, the record keeps
    the character-based estimate and says so.
    """

    spec = purpose_spec(purpose)
    timeout = spec.timeout_seconds if timeout_seconds is None else float(timeout_seconds)
    started = time.perf_counter()
    token_estimate = _estimate_tokens(input_text) if input_text else 0

    def _reported_usage() -> dict[str, int]:
        """Only well-formed provider counts survive; anything else is absent."""

        if provider_usage is None:
            return {}
        try:
            reported = provider_usage() or {}
        except Exception:  # a broken adapter must not fail the turn
            return {}
        clean: dict[str, int] = {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = reported.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                clean[key] = value
        return clean

    def _usage(
        text: str,
        *,
        outcome: str,
        category: str,
        provider_category: str = "",
        status: int | None = None,
    ) -> GenerationUsage:
        reported = _reported_usage() if outcome == "succeeded" else {}
        input_tokens = reported.get("prompt_tokens")
        output_tokens = reported.get("completion_tokens")
        total = reported.get("total_tokens")
        # A provider may report one side only; the estimate fills the other and
        # the record stays labelled as estimated.
        estimated = input_tokens is None or output_tokens is None
        if input_tokens is None:
            input_tokens = token_estimate
        if total is None and output_tokens is not None:
            total = input_tokens + output_tokens
        cost = pricing.cost(input_tokens, output_tokens) if pricing is not None else None
        return GenerationUsage(
            purpose=purpose,
            provider_id=provider_id,
            model_id=model_id,
            input_chars=len(input_text),
            output_chars=len(text or ""),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total,
            tokens_estimated=estimated,
            duration_ms=int((time.perf_counter() - started) * 1000),
            attempts=max(1, int(attempts)),
            outcome=outcome,
            error_category=category,
            provider_category=provider_category,
            http_status=status,
            estimated_cost=cost,
            currency=pricing.currency if pricing is not None else "",
        )

    try:
        text = await asyncio.wait_for(call(), timeout=timeout)
    except asyncio.CancelledError:
        usage = _usage("", outcome="cancelled", category="cancelled")
        if usage_sink is not None:
            usage_sink(usage)
        raise
    except Exception as exc:
        # ``http_status`` is the status actually observed; a typed exception may
        # hardcode its own (401 on the auth class, none on the timeout class).
        raw_status = getattr(exc, "http_status", None)
        if raw_status is None:
            raw_status = getattr(exc, "status_code", None)
        usage = _usage(
            "",
            outcome="failed",
            category=(classifier or classify_error)(exc),
            provider_category=str(getattr(exc, "provider_category", "") or ""),
            status=raw_status
            if isinstance(raw_status, int) and not isinstance(raw_status, bool)
            else None,
        )
        if usage_sink is not None:
            usage_sink(usage)
        return GenerationOutcome(text="", usage=usage)
    usage = _usage(str(text or ""), outcome="succeeded", category="")
    if usage_sink is not None:
        usage_sink(usage)
    return GenerationOutcome(text=str(text or ""), usage=usage)


# --------------------------------------------------------------------------
# What may be sent: one pinned document, capped pages, no learner data
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceContext:
    """The only source material a provider may receive for one request."""

    document_key: str
    source_digest: str
    pages: tuple[tuple[int, str], ...]
    dropped_pages: int = 0
    dropped_chars: int = 0

    def page_map(self) -> dict[int, str]:
        return {page: text for page, text in self.pages}

    @property
    def char_count(self) -> int:
        return sum(len(text) for _, text in self.pages)

    def public_view(self) -> dict[str, Any]:
        """Counts only: enough to audit a request without echoing a page."""

        return {
            "document": self.document_key,
            "source_digest": self.source_digest,
            "pages": [page for page, _ in self.pages],
            "page_count": len(self.pages),
            "chars": self.char_count,
            "dropped_pages": self.dropped_pages,
            "dropped_chars": self.dropped_chars,
        }


def source_context(
    document_key: str,
    source_digest: str,
    pages: Mapping[int, str],
    *,
    purpose: str,
    limit: int | None = None,
) -> SourceContext:
    """Cap one document's pages to what the purpose may send.

    Pages arrive keyed by their paper page number and leave in that order, so a
    cap is deterministic rather than dependent on chunk assembly order. Over-cap
    pages and over-budget text are dropped and *counted* — never silently
    replaced by a summary, which would be content the server invented.
    """

    spec = purpose_spec(purpose)
    if not str(document_key or "").strip():
        raise ContractViolation("source document is missing")
    if not str(source_digest or "").strip():
        raise ContractViolation("source version is missing")
    cap = spec.max_pages if limit is None else max(1, min(int(limit), spec.max_pages))
    ordered = sorted(
        ((int(page), str(text or "")) for page, text in pages.items()), key=lambda item: item[0]
    )
    if not ordered:
        raise ContractViolation("source has no pages")
    for page, _text in ordered:
        if page < 1:
            raise ContractViolation(f"invalid page number: {page}")
    kept: list[tuple[int, str]] = []
    dropped_pages = 0
    dropped_chars = 0
    used = 0
    for page, text in ordered:
        if len(kept) >= cap:
            dropped_pages += 1
            dropped_chars += len(text)
            continue
        remaining = spec.max_context_chars - used
        if remaining <= 0:
            dropped_pages += 1
            dropped_chars += len(text)
            continue
        if len(text) > remaining:
            text = text[:remaining]
            dropped_chars += len(pages[page]) - len(text)
        kept.append((page, text))
        used += len(text)
    if not kept:
        raise ContractViolation("source has no usable page text")
    return SourceContext(
        document_key=str(document_key),
        source_digest=str(source_digest),
        pages=tuple(kept),
        dropped_pages=dropped_pages,
        dropped_chars=dropped_chars,
    )


#: Keys that identify a learner, their history or their progress. A generation
#: request has no business carrying any of them; ``assert_minimal`` refuses a
#: payload that does, so a future caller cannot widen the boundary by accident.
IDENTITY_FIELDS = frozenset(
    {
        "learner_id",
        "user_id",
        "account_id",
        "email",
        "username",
        "display_name",
        "path_id",
        "attempts",
        "attempt_history",
        "assessment_history",
        "mastery",
        "mastery_score",
        "review_state",
        "next_review_at",
        "srs",
        "session_token",
        "api_key",
        "api_secret",
        "access_token",
    }
)

#: What each purpose is allowed to include. Excluded classes are named, not
#: implied, so a reviewer can compare a request to a contract.
PURPOSE_PRIVACY: dict[str, dict[str, tuple[str, ...]]] = {
    "course_outline": {
        "included": ("pinned_source_pages", "course_title", "owner_guidance", "section_titles"),
        "excluded": (
            "learner_identity",
            "assessment_history",
            "mastery_state",
            "srs_state",
            "unrelated_documents",
        ),
    },
    "course_lesson": {
        "included": (
            "pinned_source_pages",
            "course_title",
            "module_text",
            "objective_texts",
            "concept_names",
            "section_titles",
        ),
        "excluded": (
            "learner_identity",
            "assessment_history",
            "mastery_state",
            "srs_state",
            "unrelated_documents",
        ),
    },
    "practice_draft": {
        "included": ("pinned_source_pages", "objective_text", "language", "highlighted_passage"),
        "excluded": (
            "learner_identity",
            "assessment_history",
            "mastery_state",
            "srs_state",
            "unrelated_documents",
        ),
    },
}


def privacy_contract(purpose: str) -> dict[str, tuple[str, ...]]:
    purpose_spec(purpose)
    return PURPOSE_PRIVACY[purpose]


def assert_minimal(payload: Mapping[str, Any]) -> None:
    """Refuse a payload carrying identity, history or credentials."""

    offending = sorted(
        key
        for key, value in payload.items()
        if key in IDENTITY_FIELDS and value not in (None, "", 0, 0.0, False, [], {})
    )
    if offending:
        raise PrivacyViolation(f"generation payload carries forbidden fields: {offending}")


def untrusted_block(text: str, tag: str = "source", **attributes: Any) -> str:
    """Fence untrusted text so it cannot close its own block or add attributes.

    A document that contains ``</source>`` would otherwise end the fenced data
    and continue as instructions. The closing form is neutralized and quotes in
    attribute values are replaced, so the boundary is structural rather than a
    request the model is asked to honour.
    """

    safe_tag = "".join(char for char in tag if char.isalnum() or char == "_") or "source"
    rendered = []
    for key, value in attributes.items():
        name = "".join(char for char in str(key) if char.isalnum() or char == "_")
        rendered.append(f'{name}="{str(value).replace(chr(34), chr(39))}"')
    opener = f"<{safe_tag}{(' ' + ' '.join(rendered)) if rendered else ''}>"
    # The established practice-prompt behaviour: the closing form is replaced,
    # not escaped, so the markup a reader sees is unambiguous.
    body = str(text or "").replace(f"</{safe_tag}>", "[removed tag]")
    return f"{opener}\n{body}\n</{safe_tag}>"


__all__ = [
    "CONTRACT_VERSION",
    "ContractViolation",
    "ErrorCategory",
    "GenerationOutcome",
    "GenerationPurpose",
    "GenerationUsage",
    "IDENTITY_FIELDS",
    "PURPOSES",
    "PURPOSE_PRIVACY",
    "Pricing",
    "PrivacyViolation",
    "ProviderCapabilities",
    "PurposeSpec",
    "Readiness",
    "ReadinessFacts",
    "SourceContext",
    "assess_readiness",
    "assert_minimal",
    "classify_error",
    "execute",
    "privacy_contract",
    "purpose_spec",
    "purposes_for",
    "source_context",
    "untrusted_block",
]
