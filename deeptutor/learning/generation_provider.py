"""Resolve Lernfaro generation models from DeepTutor's native model catalog.

Lernfaro's ``course_outline``, ``course_lesson`` and ``practice_draft``
generation resolve their provider and model from DeepTutor's existing Settings
model catalog (``model_catalog.json``) through the shared LLM configuration
(:func:`deeptutor.services.llm.get_llm_config`, which resolves via
:func:`deeptutor.services.config.provider_runtime.resolve_llm_runtime_config`).

There is no parallel provider registry, no separate credentials page, and no
client-supplied model: the backend resolves the administrator's active LLM
profile from trusted server-side settings. The existing ``configured-llm``
environment gate remains the enablement switch; this module makes the model
resolution explicit and validates required capabilities before any call is
made, failing closed when a required capability is unsupported.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging

# Imported lazily inside the resolver so monkeypatches of
# ``deeptutor.services.llm.get_llm_config`` (used by the conformance tests)
# take effect at call time.

logger = logging.getLogger(__name__)

#: The three generation purposes Lernfaro performs through the LLM.
#: Each requires structured (JSON) output.
GENERATION_PURPOSES: frozenset[str] = frozenset(
    {"course_outline", "course_lesson", "practice_draft"}
)

#: Capabilities required for every Lernfaro generation purpose.
REQUIRED_CAPABILITIES: frozenset[str] = frozenset({"json_output"})


class GenerationUnavailable(RuntimeError):
    """Lernfaro generation cannot be served through native configuration.

    Carries a stable, content-free code; never source text.
    """

    code = "generation_unavailable"

    def __init__(self, code: str, message: str = ""):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ResolvedGenerationModel:
    """The native-config model resolved for one generation purpose."""

    purpose: str | None
    config: object
    provider: str
    model: str
    base_url: str | None
    api_format: str
    supports_structured_output: bool
    context_window: int | None


def _purpose_valid(purpose: str | None) -> None:
    if purpose is not None and purpose not in GENERATION_PURPOSES:
        raise GenerationUnavailable(
            "unknown_purpose", f"Unknown generation purpose: {purpose!r}"
        )


def resolve_generation_model(purpose: str | None = None) -> ResolvedGenerationModel:
    """Resolve the administrator's active LLM model for *purpose*.

    The configuration is read from DeepTutor's native Settings model catalog
    via :func:`deeptutor.services.llm.get_llm_config` (server-side, trusted).
    Nothing about the result can be influenced by client input.

    Fail closed: raises :class:`GenerationUnavailable` when no model is
    configured or the model lacks structured-output support.
    """

    _purpose_valid(purpose)

    from deeptutor.services.llm import get_llm_config
    from deeptutor.services.llm.capabilities import supports_response_format

    try:
        config = get_llm_config()
    except Exception as exc:  # no model configured, catalog unreadable, etc.
        logger.debug("Native generation config resolution failed", exc_info=True)
        raise GenerationUnavailable(
            "provider_not_configured",
            "No LLM provider is configured in Settings > Language models.",
        ) from exc

    model = str(getattr(config, "model", "") or "")
    if not model:
        raise GenerationUnavailable(
            "provider_not_configured",
            "No LLM provider is configured in Settings > Language models.",
        )

    binding = str(getattr(config, "binding", "") or "") or "openai"
    supports_json = supports_response_format(binding, model)

    if not supports_json:
        raise GenerationUnavailable(
            "structured_output_unsupported",
            f"The configured model {model!r} does not support structured JSON output.",
        )

    return ResolvedGenerationModel(
        purpose=purpose,
        config=config,
        provider=str(getattr(config, "provider_name", "") or binding),
        model=model,
        base_url=getattr(config, "base_url", None),
        api_format=str(getattr(config, "api_format", "") or "auto"),
        supports_structured_output=True,
        context_window=getattr(config, "context_window", None),
    )


__all__ = [
    "GenerationUnavailable",
    "GENERATION_PURPOSES",
    "REQUIRED_CAPABILITIES",
    "ResolvedGenerationModel",
    "resolve_generation_model",
]
