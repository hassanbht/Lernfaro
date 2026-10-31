"""Which provider speaks which locale — one recorded answer, resolved once.

Before this module the product had a *voice* per locale (:mod:`.voices`) but the
*provider* was decided by whichever environment variable happened to be exported:
``fa-IR`` meant Azure because the Azure pilot was the only narrator wired in.
The owner has since listened to both vendors and chosen Gemini for Persian, so
"which provider speaks ``fa-IR``" is now a product decision that has to be
configurable, persisted and validated — not a side effect of a deployment's env.

Three rules, the same three the voice table keeps.

* **A default is a product decision, recorded once.** :data:`DEFAULT_ROUTES` is
  the owner's listening verdict as shipped: Gemini for Persian, Azure for
  Austrian German and English. Only the Persian route changed; the other two are
  the voices that were already shipping.
* **Lookup, never position.** A locale is a dictionary key. Nothing here returns
  ``list[0]``, so adding a locale cannot silently change another's provider.
* **Fail closed.** A locale with no route, a disabled route, an unknown provider,
  an incompatible voice or a model nobody recorded all resolve to *no provider*
  with a reason. Nothing falls back to a neighbouring provider: a different
  provider is a different voice, so an automatic fallback would change how a
  lesson sounds without anyone deciding to.

Scope note
----------
This module owns **routing**, and routing only. It does not read credentials,
call a provider or decide that a request is allowed. :func:`route_readiness`
composes those facts by asking the adapters and the egress policy, and is
deliberately the *only* place that answers "is this route usable right now?" so
readiness reporting and the lesson runner cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import os
from typing import Any, Mapping

from deeptutor.services.narration import voices

#: Azure Speech, the existing production narrator.
PROVIDER_AZURE = "azure_speech"
#: Google Gemini TTS. Persian only on this deployment, and deny-by-default at the
#: egress gate until an operator approves it.
PROVIDER_GEMINI = "google_gemini_tts"

#: Bumped when the persisted meaning of a route changes.
ROUTE_VERSION = 1

#: The settings file this configuration is persisted to, under
#: ``data/user/settings/``. A separate file from the model catalog on purpose:
#: the catalog describes *credentials and endpoints*, this describes *product
#: routing*, and an operator editing one should not be able to disturb the other.
SETTINGS_NAME = "narration_routes"


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """What one provider will accept, for validation and for the settings UI.

    ``models`` and ``voices`` are closed lists. That is the point: a settings
    form is an interface, not an escape hatch, so a value that is not on the
    provider's own documented list is refused at save time rather than sent to a
    provider that would bill for a failed request.
    """

    provider_id: str
    label: str
    #: Model identifiers this adapter will actually name.
    models: tuple[str, ...]
    #: Voices this adapter will actually ask for.
    voices: tuple[str, ...]
    default_model: str
    #: The provider's own default voice, or ``""`` where the choice is
    #: locale-dependent (Azure names a voice per locale). The settings form uses
    #: this to preselect a sensible voice and never to invent one.
    default_voice: str
    #: Whether a per-locale speaking style is meaningful for this provider.
    supports_style: bool
    #: The environment variable that supplies the credential (presence only is
    #: ever reported; the value is never read into this module).
    credential_env: str
    #: Category used with the egress policy, so ``tts:azure_speech`` and
    #: ``tts:google_gemini_tts`` are approved independently.
    egress_category: str = "tts"

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider_id,
            "label": self.label,
            "models": list(self.models),
            "voices": list(self.voices),
            "default_model": self.default_model,
            "default_voice": self.default_voice,
            "supports_style": self.supports_style,
            "credential_env": self.credential_env,
        }


def _provider_specs() -> dict[str, ProviderSpec]:
    """The provider table, built lazily from each adapter's own constants.

    Lazy and derived rather than duplicated: the model list and the voice list
    must be the ones the adapter enforces, or the settings form would offer a
    value the adapter then refuses.
    """

    from deeptutor.services.narration.azure_speech import (
        OUTPUT_FORMATS,
        documented_voices,
    )
    from deeptutor.services.narration.gemini_tts import (
        DEFAULT_MODEL as GEMINI_DEFAULT_MODEL,
    )
    from deeptutor.services.narration.gemini_tts import (
        DEFAULT_VOICE as DEFAULT_GEMINI_VOICE,
    )
    from deeptutor.services.narration.gemini_tts import (
        MODELS as GEMINI_MODELS,
    )
    from deeptutor.services.narration.gemini_tts import (
        PREBUILT_VOICES,
    )

    del OUTPUT_FORMATS  # imported to fail fast if the adapter contract changes
    return {
        PROVIDER_AZURE: ProviderSpec(
            provider_id=PROVIDER_AZURE,
            label="Azure Speech",
            # Azure's adapter reports one model version (``MODEL_VERSION``); the
            # routing model is a passthrough, so it is offered as that one value.
            models=("neural",),
            voices=documented_voices(),
            default_model="neural",
            # Locale-dependent: the voice table names one per locale, and the form
            # derives it from the locale rather than from a global default.
            default_voice="",
            supports_style=False,
            credential_env="AZURE_SPEECH_KEY",
        ),
        PROVIDER_GEMINI: ProviderSpec(
            provider_id=PROVIDER_GEMINI,
            label="Google Gemini TTS",
            models=tuple(GEMINI_MODELS),
            voices=tuple(PREBUILT_VOICES),
            default_model=GEMINI_DEFAULT_MODEL,
            default_voice=DEFAULT_GEMINI_VOICE,
            supports_style=True,
            credential_env="GEMINI_API_KEY",
        ),
    }


def provider_specs() -> dict[str, ProviderSpec]:
    """Every provider an administrator may route to."""

    return _provider_specs()


@dataclass(frozen=True, slots=True)
class LocaleRoute:
    """One locale's provider, model and voice, as recorded by an administrator."""

    locale: str
    provider: str
    model: str
    voice: str
    #: Sent as ``speech_metadata.style`` on providers that support it. Empty on
    #: Azure, whose standard neural voices ignore it — storing a style Azure
    #: silently drops would let the interface claim an accent it never applied.
    style: str = ""
    enabled: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "locale": self.locale,
            "provider": self.provider,
            "model": self.model,
            "voice": self.voice,
            "style": self.style,
            "enabled": self.enabled,
        }


class RouteError(ValueError):
    """A route that cannot be persisted without guessing or sending junk."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail)


def _gemini_style() -> str:
    from deeptutor.services.narration.gemini_tts import PERSIAN_STYLE_INSTRUCTION

    return PERSIAN_STYLE_INSTRUCTION


def default_voice_for(provider: str, locale: str) -> str:
    """The recorded default voice for a provider, or ``""``.

    Azure keeps using :mod:`.voices`, which is where its owner-approved table
    lives and where a ``de``-versus-``de-AT`` confusion is already refused.
    Gemini has no per-locale voice table — Google's prebuilt list carries no
    accent labels — so it uses the adapter's documented default, and the exact
    voice is recorded in the route rather than inferred.
    """

    if provider == PROVIDER_GEMINI:
        from deeptutor.services.narration.gemini_tts import DEFAULT_VOICE

        return DEFAULT_VOICE
    return voices.default_voice(locale)


def default_routes() -> dict[str, LocaleRoute]:
    """The shipping routes: the owner's listening verdict, plus the untouched two.

    ``fa-IR`` moves to Gemini. ``de-AT`` and ``en-US`` stay on the Azure voices
    they already had. ``en`` is recorded separately because an unspecified
    English request is a real, supported locale in this product and must not be
    served by whatever the last environment variable said.
    """

    return {
        "fa-IR": LocaleRoute(
            locale="fa-IR",
            provider=PROVIDER_GEMINI,
            model=_gemini_default_model(),
            voice=default_voice_for(PROVIDER_GEMINI, "fa-IR"),
            # The instruction that was actually tested: contemporary Iranian
            # Persian, English technical terms read as English, transcript read
            # verbatim. It is guidance, not a guarantee, and the route says so by
            # being editable.
            style=_gemini_style(),
            enabled=True,
        ),
        "de-AT": LocaleRoute(
            locale="de-AT",
            provider=PROVIDER_AZURE,
            model="neural",
            voice=default_voice_for(PROVIDER_AZURE, "de-AT"),
            enabled=True,
        ),
        "en-US": LocaleRoute(
            locale="en-US",
            provider=PROVIDER_AZURE,
            model="neural",
            voice=default_voice_for(PROVIDER_AZURE, "en-US"),
            enabled=True,
        ),
        "en": LocaleRoute(
            locale="en",
            provider=PROVIDER_AZURE,
            model="neural",
            voice=default_voice_for(PROVIDER_AZURE, "en"),
            enabled=True,
        ),
    }


def _gemini_default_model() -> str:
    from deeptutor.services.narration.gemini_tts import DEFAULT_MODEL

    return DEFAULT_MODEL


#: Locales an administrator may configure. Deliberately explicit: this is the set
#: of languages the product narrates, and a route for an unlisted locale would be
#: a configuration nothing can ever use.
SUPPORTED_ROUTE_LOCALES: tuple[str, ...] = ("fa-IR", "de-AT", "en-US", "en")

#: Locales that must never be auto-derived from a more general tag. ``de`` is not
#: ``de-AT``: an Austrian voice reading standard German is the wrong accent, and
#: the voice table already refuses the substitution.
NON_ALIASED_LOCALES: tuple[str, ...] = ("de",)


def validate_route(
    route: LocaleRoute, *, specs: Mapping[str, ProviderSpec] | None = None
) -> LocaleRoute:
    """Return the route normalised, or raise :class:`RouteError`.

    Everything is checked against the provider's *own* contract, so a Gemini
    voice name is never judged by Azure's ``xx-XX-NameNeural`` pattern and an
    Azure voice is never accepted by Gemini's prebuilt list. That asymmetry is
    the reason this function exists: a name-shaped check would have refused
    ``Charon`` for being the wrong shape rather than the wrong provider.
    """

    table = dict(specs) if specs is not None else provider_specs()
    locale = voices.canonical_locale(route.locale)
    if not locale:
        raise RouteError("invalidLocale", "The locale is not a valid language tag.")
    if locale in NON_ALIASED_LOCALES:
        raise RouteError(
            "localeNotSupported",
            (
                f"{locale} is not the same locale as {locale}-AT or {locale}-DE; "
                "configure the exact locale instead."
            ),
        )
    if locale not in SUPPORTED_ROUTE_LOCALES:
        raise RouteError(
            "localeNotSupported",
            f"{locale} is not a locale this deployment narrates.",
        )

    spec = table.get(str(route.provider or "").strip())
    if spec is None:
        # No arbitrary provider id, and therefore no arbitrary endpoint: a route
        # names a provider this code knows how to build, never a URL.
        raise RouteError(
            "unknownProvider",
            f"{route.provider!r} is not a narration provider this deployment supports.",
        )

    model = str(route.model or "").strip() or spec.default_model
    if model not in spec.models:
        raise RouteError(
            "unsupportedModel",
            f"{model!r} is not a model {spec.label} offers ({', '.join(spec.models)}).",
        )

    voice = str(route.voice or "").strip()
    if not voice:
        raise RouteError("invalidVoice", "A route must name a voice.")
    if voice not in spec.voices:
        raise RouteError(
            "unsupportedVoice",
            f"{voice!r} is not a voice {spec.label} offers.",
        )
    if spec.provider_id == PROVIDER_AZURE:
        # Azure's rule is locale compatibility, not list membership alone: the
        # list carries Persian, German and English voices, and an English voice
        # may not read a Persian lesson.
        if not voices.voice_matches_locale(locale, voice):
            raise RouteError(
                "voiceLocaleMismatch",
                f"{voice} does not speak {locale}.",
            )

    style = str(route.style or "").strip()
    if style and not spec.supports_style:
        raise RouteError(
            "styleUnsupported",
            f"{spec.label} does not apply a speaking style, so one cannot be stored.",
        )
    if style:
        # The same bounds the request contract enforces, applied at save time so a
        # style that could never be sent is not persisted and then reported as a
        # mysterious synthesis failure.
        from deeptutor.services.narration.contract import MAX_STYLE_CHARS, NarrationRequest

        if len(style) > MAX_STYLE_CHARS:
            raise RouteError(
                "styleTooLong",
                f"A speaking style may contain at most {MAX_STYLE_CHARS} characters.",
            )
        try:
            NarrationRequest(text="x", locale=locale, voice=voice, style=style).validate()
        except Exception as exc:  # NarrationRequestError, with a translatable message
            raise RouteError("invalidStyle", str(exc)) from exc

    return replace(
        route, locale=locale, provider=spec.provider_id, model=model, voice=voice, style=style
    )


def validate_routes(routes: Mapping[str, LocaleRoute]) -> dict[str, LocaleRoute]:
    """Validate a whole table, refusing the first bad row.

    Keyed by canonical locale, so ``FA-IR`` and ``fa-ir`` cannot both be stored
    as different routes for the same language.
    """

    validated: dict[str, LocaleRoute] = {}
    for key, route in routes.items():
        candidate = validate_route(replace(route, locale=route.locale or key))
        if candidate.locale in validated:
            raise RouteError(
                "duplicateLocale",
                f"{candidate.locale} is configured more than once.",
            )
        validated[candidate.locale] = candidate
    return validated


@dataclass(frozen=True, slots=True)
class RouteResolution:
    """The answer to "which provider speaks this locale?", with its provenance."""

    locale: str
    route: LocaleRoute | None = None
    #: ``"configured"`` when a stored route was used, ``"default"`` when the
    #: recorded decision applies, ``""`` when nothing resolved.
    source: str = ""
    #: Stable reason code; ``""`` means a route was resolved.
    reason_key: str = ""
    detail: str = ""

    @property
    def resolved(self) -> bool:
        return self.route is not None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "locale": self.locale,
            "source": self.source,
            "reason_key": self.reason_key,
            "resolved": self.resolved,
        }
        if self.route is not None:
            payload.update(self.route.as_dict())
        return payload


def resolve(locale: str, *, routes: Mapping[str, LocaleRoute] | None = None) -> RouteResolution:
    """Resolve one locale to a provider, or explain why nothing is configured.

    ``routes`` is the persisted table; ``None`` means "use the recorded defaults",
    which is what a fresh installation has. A stored table is *complete* (see
    :func:`normalise_routes`), so a locale missing from it was deliberately
    removed rather than forgotten — and that is reported as unconfigured instead
    of being re-filled from the defaults.
    """

    canonical = voices.canonical_locale(locale)
    if not canonical:
        return RouteResolution(
            locale=str(locale or ""),
            reason_key="providerNotConfigured",
            detail="The narration locale is not a valid language tag.",
        )

    table = default_routes() if routes is None else dict(routes)
    route = table.get(canonical)
    if route is None:
        return RouteResolution(
            locale=canonical,
            reason_key="providerNotConfigured",
            detail=f"No narration provider is configured for {canonical}.",
        )

    try:
        route = validate_route(route)
    except RouteError as exc:
        # A stored-but-invalid route is a configuration fault, and it fails the
        # locale closed rather than being repaired into something nobody chose.
        return RouteResolution(
            locale=canonical,
            reason_key="invalidRoute",
            detail=exc.detail,
        )

    if not route.enabled:
        return RouteResolution(
            locale=canonical,
            reason_key="routeDisabled",
            detail=f"Narration for {canonical} is turned off in the settings.",
        )

    return RouteResolution(
        locale=canonical,
        route=route,
        source="configured" if routes is not None else "default",
    )


def normalise_routes(raw: Any) -> dict[str, LocaleRoute]:
    """Read a persisted table into routes, dropping rows that will not validate.

    Dropping rather than raising is the file layer's job, not the request path's:
    a hand-edited file with one bad row must not stop the server from starting,
    and the surviving rows must keep working. The dropped locale then resolves as
    unconfigured, which is visible in readiness.
    """

    defaults = default_routes()
    if not isinstance(raw, dict):
        return defaults

    stored = raw.get("routes")
    stored = stored if isinstance(stored, list) else []

    parsed: dict[str, LocaleRoute] = {}
    for row in stored:
        if not isinstance(row, dict):
            continue
        try:
            route = LocaleRoute(
                locale=str(row.get("locale") or ""),
                provider=str(row.get("provider") or ""),
                model=str(row.get("model") or ""),
                voice=str(row.get("voice") or ""),
                style=str(row.get("style") or ""),
                enabled=bool(row.get("enabled", True)),
            )
            validated = validate_route(route)
        except RouteError:
            continue
        parsed[validated.locale] = validated

    if not parsed:
        # An explicitly empty file is *not* "restore the defaults": the operator
        # removed every route, and silently re-adding them would undo that. Only a
        # file with no ``routes`` key at all is treated as a fresh installation.
        return {} if isinstance(raw.get("routes"), list) else defaults

    # A locale that has a stored row keeps it; one added to the product later
    # inherits its recorded default rather than arriving unconfigured.
    merged = dict(parsed)
    for locale, route in defaults.items():
        merged.setdefault(locale, route)
    return merged


def routes_to_payload(routes: Mapping[str, LocaleRoute]) -> dict[str, Any]:
    """The persisted shape, versioned so a later migration can tell them apart."""

    return {
        "version": ROUTE_VERSION,
        "routes": [route.as_dict() for _locale, route in sorted(routes.items())],
    }


def load_routes() -> dict[str, LocaleRoute]:
    """The configured route table, from the JSON settings store.

    Falls back to the recorded defaults when the store cannot be read, because a
    read failure must not make every locale unconfigured — the *defaults* are a
    product decision, and losing the ability to read an override is not a reason
    to stop narrating. The fallback is returned, not written, so a broken store is
    never repaired by guessing.
    """

    try:
        from deeptutor.services.config.runtime_settings import (
            get_runtime_settings_service,
        )

        payload = get_runtime_settings_service().load_narration_routes()
    except Exception:  # pragma: no cover - defensive; defaults are always usable
        return default_routes()
    return normalise_routes(payload)


def save_routes(routes: Mapping[str, LocaleRoute]) -> dict[str, LocaleRoute]:
    """Persist a validated table and return **what was stored**.

    Raises :class:`RouteError` before writing anything, so a refusal never leaves a
    half-applied table.

    The return value is read back from the store rather than echoing the argument:
    a locale the caller omitted keeps its recorded default, and the interface has
    to be told that explicitly instead of inferring it from a payload that does
    not mention the locale at all.
    """

    validated = validate_routes(routes)
    from deeptutor.services.config.runtime_settings import (
        get_runtime_settings_service,
    )

    service = get_runtime_settings_service()
    service.save_narration_routes(routes_to_payload(validated))
    return normalise_routes(service.load_narration_routes())


def known_locales() -> tuple[str, ...]:
    """Locales the settings interface offers, in a stable order."""

    return SUPPORTED_ROUTE_LOCALES


def route_for_execution(
    locale: str, *, routes: Mapping[str, LocaleRoute] | None = None
) -> RouteResolution:
    """Resolve the route a job will *actually* run with, honouring the env overrides.

    Two environment settings predate this module and are still honoured, because
    an operator who has already exported them should not silently get a different
    voice after an upgrade:

    * ``DEEPTUTOR_AZURE_SPEECH_VOICE`` overrides the Azure voice **for its own
      locale only**, exactly as :func:`.voices.resolve` already decided.
    * ``DEEPTUTOR_GEMINI_TTS_VOICE`` / ``DEEPTUTOR_GEMINI_TTS_MODEL`` override the
      Gemini route, validated against the Gemini adapter's lists.

    An override that does not validate is *ignored and reported*, never applied:
    a typo must not become a narrator.
    """

    resolution = resolve(locale, routes=routes)
    if not resolution.resolved or resolution.route is None:
        return resolution

    source = os.environ
    selected = resolution.route
    route = selected
    if route.provider == PROVIDER_AZURE:
        override = str(source.get("DEEPTUTOR_AZURE_SPEECH_VOICE", "") or "").strip()
        if override and voices.voice_matches_locale(route.locale, override):
            try:
                route = validate_route(replace(route, voice=override))
            except RouteError:
                route = selected
    elif route.provider == PROVIDER_GEMINI:
        voice = str(source.get("DEEPTUTOR_GEMINI_TTS_VOICE", "") or "").strip()
        model = str(source.get("DEEPTUTOR_GEMINI_TTS_MODEL", "") or "").strip()
        if voice or model:
            try:
                route = validate_route(
                    replace(
                        route,
                        voice=voice or route.voice,
                        model=model or route.model,
                    )
                )
            except RouteError:
                route = selected

    # ``override`` is reported whenever the *effective* voice or model differs
    # from the recorded route, so an operator can tell "my export won" from "my
    # export was refused" without diffing two payloads.
    changed = route.voice != selected.voice or route.model != selected.model
    return replace(resolution, route=route, source="override" if changed else resolution.source)


def _credential_present(provider: str, environ: Mapping[str, str]) -> bool:
    """Whether the provider's credential is supplied. Presence only."""

    env_name = provider_specs()[provider].credential_env if provider in provider_specs() else ""
    return bool(env_name and str(environ.get(env_name, "") or "").strip())


def route_readiness(
    locale: str,
    *,
    environ: Mapping[str, str] | None = None,
    routes: Mapping[str, LocaleRoute] | None = None,
) -> dict[str, Any]:
    """Everything needed to say honestly whether this locale can speak *now*.

    Six separate facts, because they need six different fixes and the interface
    must not collapse them into one:

    ``configured``
        A validated route exists (provider, model and voice all recorded).
    ``credential_present``
        The provider's key is in the environment. Presence only — never read,
        never echoed, never hashed.
    ``available``
        The provider's own gate is satisfied: for Azure the pilot switch and a
        budget, for Gemini the production switch and a job ceiling.
    ``eligible``
        A recorded determination says this provider's terms permit *this
        product's audience*. Credentials and egress approvals say nothing about
        this, and neither can substitute for it.
    ``approved``
        The egress policy permits ``tts:<provider>`` in this runtime.
    ``ready``
        All five. Only this one means a lesson may speak.

    ``ready`` is *not* a claim that a request was made or that any audio exists.

    The order the blockers are reported in is deliberate: a missing key, a
    switched-off provider, an unresolved audience determination and an unapproved
    provider are four different pieces of work, and each one that is fixed first
    unmasks the next. Eligibility is reported before egress on purpose — approving
    egress for a provider whose terms do not cover this audience would be the
    wrong thing to do, so the operator is told about the determination first.
    """

    source = os.environ if environ is None else environ
    from deeptutor.services.narration import eligibility as eligibility_policy
    from deeptutor.services.security.egress import provider_allowed, provider_id

    resolution = route_for_execution(locale, routes=routes)
    payload: dict[str, Any] = {
        **resolution.as_dict(),
        "configured": resolution.resolved,
        "credential_present": False,
        "available": False,
        "eligible": False,
        "approved": False,
        "ready": False,
        "enabled": bool(resolution.route.enabled) if resolution.route else False,
        "provider_label": "",
        "endpoint_host": "",
    }
    if not resolution.resolved or resolution.route is None:
        return payload

    route = resolution.route
    spec = provider_specs()[route.provider]
    payload["provider_label"] = spec.label

    if route.provider == PROVIDER_AZURE:
        from deeptutor.services.narration.azure_speech import AzureSpeechSettings

        settings = AzureSpeechSettings.from_env(dict(source))
        payload["credential_present"] = bool(settings.key)
        payload["available"] = bool(settings.configured and settings.pilot_enabled)
        payload["endpoint_host"] = _host(settings.endpoint_url)
        approval_endpoint = settings.endpoint_url
    elif route.provider == PROVIDER_GEMINI:
        from deeptutor.services.narration.gemini_tts import (
            GeminiProductionBudget,
            GeminiTtsSettings,
            production_gate,
        )

        settings = GeminiTtsSettings.from_env(dict(source))
        payload["credential_present"] = bool(settings.api_key)
        gate = production_gate(dict(source))
        budget = GeminiProductionBudget.from_env(dict(source))
        payload["available"] = bool(settings.configured and gate.enabled and budget.approved)
        payload["production_gate"] = gate.as_dict()
        payload["budget"] = budget.as_dict()
        payload["endpoint_host"] = _host(settings.endpoint_url)
        approval_endpoint = settings.endpoint_url
    else:  # pragma: no cover - validate_route refuses unknown providers
        return payload

    # The audience determination is asked of the same environment map as the
    # credentials, so a report cannot be half-built from two different worlds.
    eligibility = eligibility_policy.determination_for(route.provider, source)
    payload["eligible"] = eligibility.eligible
    payload["eligibility"] = eligibility.as_dict()
    if not eligibility.eligible:
        payload["eligibility_requirements"] = list(
            eligibility_policy.outstanding_requirements(route.provider, source)
        )

    payload["approved"] = provider_allowed(
        provider_id(spec.egress_category, route.provider),
        endpoint=approval_endpoint,
    )
    payload["ready"] = bool(
        payload["configured"]
        and payload["credential_present"]
        and payload["available"]
        and payload["eligible"]
        and payload["approved"]
    )
    if not payload["ready"]:
        if not payload["credential_present"]:
            payload["reason_key"] = "credentialMissing"
        elif not payload["available"]:
            # Azure's gate *is* the pilot switch, and that code is what the
            # readiness surface has always reported for it; Gemini's is a separate
            # production switch, so it gets its own name.
            payload["reason_key"] = (
                "pilotDisabled" if route.provider == PROVIDER_AZURE else "providerDisabled"
            )
        elif not payload["eligible"]:
            # Not a credential problem and not an egress problem: somebody has to
            # obtain a determination from the provider before this route means
            # anything. Naming it here is the whole point of the phase.
            payload["reason_key"] = eligibility.reason_key
            payload["detail"] = eligibility.detail
        else:
            payload["reason_key"] = "providerNotApproved"
    return payload


def _host(endpoint: str) -> str:
    try:
        return str(endpoint).split("/")[2]
    except IndexError:  # pragma: no cover - only a malformed URL loses the host
        return ""


__all__ = [
    "NON_ALIASED_LOCALES",
    "PROVIDER_AZURE",
    "PROVIDER_GEMINI",
    "ProviderSpec",
    "ROUTE_VERSION",
    "RouteError",
    "RouteResolution",
    "SETTINGS_NAME",
    "SUPPORTED_ROUTE_LOCALES",
    "LocaleRoute",
    "default_routes",
    "default_voice_for",
    "known_locales",
    "load_routes",
    "normalise_routes",
    "save_routes",
    "provider_specs",
    "resolve",
    "route_for_execution",
    "route_readiness",
    "routes_to_payload",
    "validate_route",
    "validate_routes",
]
