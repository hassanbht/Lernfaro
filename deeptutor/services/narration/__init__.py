"""Narration: a provider-independent voice contract for lesson scenes.

Public surface:

* :class:`NarrationRequest` / :class:`NarrationResult` — the contract.
* :class:`AzureSpeechProvider` — the real provider for the Persian pilot.
* :class:`StubNarrationProvider` — a deterministic test double that never
  pretends to be speech.
* :class:`NarrationService` — cache, price and budget around one provider.
* :func:`narrator_for_pilot` — the helper the HTTP layer uses to decide whether
  a lesson may speak, and in which voice.

Nothing here imports the lesson pipeline; the dependency runs the other way.
"""

from __future__ import annotations

from typing import Any

from deeptutor.services.narration import routing, voices
from deeptutor.services.narration.azure_speech import (
    FA_IR_VOICES,
    LESSON_LOCALE,
    AzureSpeechProvider,
    AzureSpeechSettings,
    provider_from_env,
    selected_voice,
    selected_voice_for,
    voice_selection,
)
from deeptutor.services.narration.cache import (
    CachedNarration,
    NarrationCache,
    account_cache_root,
)
from deeptutor.services.narration.contract import (
    NarrationCapabilities,
    NarrationError,
    NarrationProvider,
    NarrationRequest,
    NarrationRequestError,
    NarrationResult,
)
from deeptutor.services.narration.pricing import PriceUnknown, price_for
from deeptutor.services.narration.service import (
    LessonNarrator,
    NarrationBudget,
    NarrationService,
    NarratorBinding,
    service_for,
)
from deeptutor.services.narration.stub import StubNarrationProvider


def pilot_narration_state(environ: dict[str, str] | None = None) -> dict[str, Any]:
    """Readiness facts for the narration stage, without contacting Azure.

    Three outcomes are distinguished, because they need different fixes:

    * nothing configured — an operator must add the key and region;
    * configured but the pilot is off or has no budget — an operator must decide
      to spend;
    * enabled — the stage may run, subject to the egress policy for
      ``tts:azure_speech``.
    """

    settings = AzureSpeechSettings.from_env(environ)
    provider = AzureSpeechProvider(settings)
    capabilities = provider.capabilities()
    selection = voice_selection(LESSON_LOCALE, environ)
    return {
        "provider": capabilities.provider_id,
        "model": provider.model_version,
        "configured": capabilities.configured,
        "enabled": capabilities.enabled,
        "pilot": settings.pilot_enabled,
        "budget_usd": settings.budget_usd,
        "region": settings.region,
        "eu_region": settings.eu_region,
        "voices": list(capabilities.voices),
        # Which voice a lesson may speak in. The default comes from the recorded
        # locale table (an owner decision), not from a position in a list and not
        # from the environment; the environment can override it per locale. Empty
        # means no voice is recorded for this locale, which fails the stage closed.
        "selected_voice": selection.voice,
        "voice_source": selection.source,
        "voice_reason_key": selection.reason_key,
        "locale": selection.locale,
        # The whole mapping, so an operator can see which locales can be narrated
        # and which have no voice yet, instead of discovering it per lesson.
        "locale_voices": voices.table(),
        "unresolved_locales": voices.unresolved_locales(
            sorted({*voices.DEFAULT_VOICES, *voices.UNMAPPED_LOCALES})
        ),
        "reason_key": capabilities.reason_key,
        "problems": settings.problems(),
    }


def provider_for_route(
    route: routing.LocaleRoute,
    *,
    job_max_usd: float | None = None,
    environ: dict[str, str] | None = None,
    transport: Any = None,
) -> NarrationProvider:
    """Build the adapter one resolved route names.

    Only providers in :func:`routing.provider_specs` can be built, so a stored
    route can never become an arbitrary HTTP target. Each branch also honours its
    own gate: Azure keeps the pilot switch and its budget, Gemini uses the
    *production* switch and the per-job ceiling — neither adapter is loosened
    here.
    """

    if route.provider == routing.PROVIDER_GEMINI:
        from dataclasses import replace

        from deeptutor.services.narration.gemini_tts import provider_for_production

        provider = provider_for_production(
            environ=environ, job_max_usd=job_max_usd, transport=transport
        )
        # The route records the model, so the adapter must narrate with *that* one.
        # Without this the adapter speaks its class default and the model an
        # administrator selected — including the Flash-Lite option — would be a
        # stored preference that never reached a request. ``model_version`` is a
        # plain class attribute, so the instance value takes precedence over it and
        # ``LessonNarrator`` puts it in the request.
        provider.settings = replace(provider.settings, model=route.model)
        provider.model_version = route.model
        return provider
    if route.provider == routing.PROVIDER_AZURE:
        return provider_from_env(transport=transport)
    # Unreachable through ``routing.validate_route``; raising rather than
    # defaulting keeps a corrupt row from silently building an Azure narrator.
    raise ValueError(f"No narration adapter for provider {route.provider!r}.")


def narrator_for_route(
    route: routing.LocaleRoute,
    *,
    user_id: str | None,
    budget_usd: float | None,
    use_cache: bool = True,
    provider: NarrationProvider | None = None,
    environ: dict[str, str] | None = None,
) -> LessonNarrator:
    """The per-lesson narrator for one resolved route.

    The voice, locale, output format and speaking style all come from the route,
    so the job speaks exactly what an administrator recorded — not what an
    environment variable happened to contain. There is no fallback branch: a route
    that cannot be built raises, and the caller reports it instead of narrating in
    a voice nobody chose.

    ``environ`` is forwarded to the adapter so that the gates which decide whether
    the request may be sent are evaluated against the *same* environment map the
    readiness report was built from. Passing ``None`` reads the process environment,
    which is what a real job does; passing a map is how a test proves that the
    report and the runner agree about one configuration rather than two.
    """

    resolved = provider or provider_for_route(
        route, job_max_usd=budget_usd, environ=environ
    )
    service = service_for(
        resolved, user_id=user_id, budget_usd=budget_usd, use_cache=use_cache
    )
    # Azure's request token and Gemini's MIME type are different identifiers for
    # different containers; each must be asked for in its own vocabulary.
    output_format = (
        "audio/wav"
        if route.provider == routing.PROVIDER_GEMINI
        else "audio-24khz-48kbitrate-mono-mp3"
    )
    return service.narrator(
        NarratorBinding(
            locale=route.locale,
            voice=route.voice,
            output_format=output_format,
            style=route.style,
            # The recorded model travels with the binding, so it reaches the
            # request even when a caller supplied its own provider instance.
            model=route.model,
        )
    )


def narrator_for_pilot(
    *,
    user_id: str | None,
    voice: str,
    budget_usd: float | None,
    locale: str = "fa-IR",
    use_cache: bool = True,
    provider: NarrationProvider | None = None,
) -> LessonNarrator:
    """Build the per-lesson narrator for the Azure pilot."""

    resolved = provider or provider_from_env()
    service = service_for(
        resolved, user_id=user_id, budget_usd=budget_usd, use_cache=use_cache
    )
    return service.narrator(
        NarratorBinding(locale=locale, voice=voice, output_format="audio-24khz-48kbitrate-mono-mp3")
    )


__all__ = [
    "AzureSpeechProvider",
    "AzureSpeechSettings",
    "LESSON_LOCALE",
    "CachedNarration",
    "FA_IR_VOICES",
    "LessonNarrator",
    "NarrationBudget",
    "NarrationCache",
    "NarrationCapabilities",
    "NarrationError",
    "NarrationProvider",
    "NarrationRequest",
    "NarrationRequestError",
    "NarrationResult",
    "NarrationService",
    "NarratorBinding",
    "PriceUnknown",
    "StubNarrationProvider",
    "account_cache_root",
    "narrator_for_pilot",
    "narrator_for_route",
    "pilot_narration_state",
    "price_for",
    "provider_for_route",
    "provider_from_env",
    "routing",
    "selected_voice",
    "selected_voice_for",
    "service_for",
    "voices",
]
