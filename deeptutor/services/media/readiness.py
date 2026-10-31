"""What this deployment can actually do right now, stage by stage.

The distinction this module exists for is **available ≠ approved**. A TTS model
selected in Settings is *configured*; the production egress gate may still refuse
to send anything to it. Both facts are reported separately so the interface can
say "configure your voice provider" in one deployment and "your operator has not
approved this provider" in another, instead of one vague "video generation is
unavailable".

Two stages are special:

* **Visuals are local in this phase.** Scene diagrams are drawn on the server by
  :mod:`deeptutor.services.media.local_visuals`; nothing leaves the machine, so
  there is no external provider to approve. The stage is ready exactly when the
  renderer is importable.
* **Assembly has two failure modes.** The binaries can be missing, or present but
  unusable for licensing reasons (a GPL build, or no permitted encoder pair).
  Both are reported, because the second one looks like success to a naive probe.

Nothing here contacts a provider. Configuration is read from the environment and
the model catalog, approval from the egress policy, and tool availability from
the filesystem.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from deeptutor.services.media import local_visuals
from deeptutor.services.media.assembly import probe_tools

#: Bumped when the meaning of a readiness field changes.
POLICY_VERSION = "media_readiness.v3"


def _iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _model_stage(category: str, resolver_name: str) -> dict[str, Any]:
    """Probe one model-catalog stage: configured, and then approved."""

    from deeptutor.services.security.egress import (
        model_provider_is_local,
        provider_allowed,
        provider_id,
    )

    try:
        from deeptutor.services.config import provider_runtime

        resolver = getattr(provider_runtime, resolver_name)
        config = resolver()
    except Exception as exc:  # unconfigured is the common, expected case
        return {
            "configured": False,
            "approved": False,
            "provider": "",
            "model": "",
            "reason_key": "providerNotConfigured",
            "detail": type(exc).__name__,
        }

    name = str(getattr(config, "provider_name", "") or "")
    endpoint = str(getattr(config, "base_url", "") or "")
    approved = provider_allowed(
        provider_id(category, name or "unknown"),
        endpoint=endpoint,
        local_capable=model_provider_is_local(name),
    )
    return {
        "configured": True,
        "approved": approved,
        "provider": name,
        "model": str(getattr(config, "model", "") or ""),
        "reason_key": "" if approved else "providerNotApproved",
        "detail": "",
    }


def _narration_stage(
    *, routes: Any = None, environ: Any = None
) -> dict[str, Any]:
    """The voice stage, resolved through the per-locale routing configuration.

    One resolution function, shared with the runner: the stage reports the
    provider, model and voice a lesson would *actually* use, and the job builds its
    narrator from this same payload. Reading the configuration here and again in
    the router is how readiness and execution came to disagree in an earlier
    phase; there is now a single answer.

    Five facts are kept apart because they need different fixes: a locale with no
    route, one whose provider credential is absent, one whose provider switch is
    off, one the egress policy has not approved, and one that is ready. Collapsing
    them into "narration unavailable" tells an operator nothing actionable.

    ``routes`` and ``environ`` exist so a test can exercise a specific
    configuration without writing to the settings store.
    """

    from deeptutor.multi_user import audience as audience_policy
    from deeptutor.services.narration import routing
    from deeptutor.services.narration import voices as voice_table
    from deeptutor.services.narration.azure_speech import LESSON_LOCALE

    if routes is None:
        routes = routing.load_routes()
    state = routing.route_readiness(LESSON_LOCALE, environ=environ, routes=routes)

    provider = str(state.get("provider") or "")
    voice = str(state.get("voice") or "")
    resolved = bool(state.get("configured"))
    credential = bool(state.get("credential_present"))
    approved = bool(state.get("ready"))

    reason = str(state.get("reason_key") or "")
    if approved:
        reason = ""
    elif credential and not resolved:
        # A credential without a route means nothing can be built from it; naming
        # the route as the problem is the only actionable sentence here.
        reason = "providerNotConfigured"

    payload: dict[str, Any] = {
        # ``configured`` keeps its meaning for the interface — something is set up
        # for this locale — while ``approved`` keeps its meaning — it may speak
        # now. A route with no credential is configured-but-not-approved.
        "configured": bool(resolved and credential),
        "approved": approved,
        "provider": provider,
        "model": str(state.get("model") or ""),
        # ``kind`` names the provider the runner must build. It is the routing
        # provider id, not a hardcoded vendor, so a stage can never claim Azure
        # while the route selects Gemini.
        "kind": provider,
        "pilot": provider == routing.PROVIDER_AZURE,
        "selected_voice": voice,
        "voice_source": str(state.get("source") or ""),
        "locale": str(state.get("locale") or LESSON_LOCALE),
        "style": str(state.get("style") or ""),
        "enabled": bool(state.get("enabled")),
        "credential_present": credential,
        "provider_available": bool(state.get("available")),
        # Whether a recorded determination says this provider's terms cover this
        # product's audience. Separate from ``provider_approved`` (the egress
        # policy) because the two are different decisions taken by different
        # people, and one cannot stand in for the other.
        "provider_eligible": bool(state.get("eligible")),
        "provider_approved": bool(state.get("approved")),
        "provider_label": str(state.get("provider_label") or ""),
        "endpoint_host": str(state.get("endpoint_host") or ""),
        "routes": [
            route.as_dict() for _locale, route in sorted(routes.items())
        ],
        # The whole voice table, so an operator can see which locales can be
        # narrated and which have no voice yet.
        "locale_voices": voice_table.table(),
        "unresolved_locales": voice_table.unresolved_locales(
            sorted({*voice_table.DEFAULT_VOICES, *voice_table.UNMAPPED_LOCALES})
        ),
        "reason_key": reason,
        "detail": str(state.get("detail") or ""),
        # Who this deployment serves, recorded beside the route rather than folded
        # into its readiness: an adult-only audience does not make a route ready,
        # and a gate that reported otherwise would be claiming a provider
        # determination this code cannot make.
        "audience": audience_policy.state(environ),
    }

    if provider == routing.PROVIDER_AZURE:
        from deeptutor.services.narration.azure_speech import AzureSpeechSettings

        settings = AzureSpeechSettings.from_env(environ)
        payload.update(
            {
                "region": settings.region,
                "eu_region": settings.eu_region,
                "budget_usd": settings.budget_usd,
            }
        )
    elif provider == routing.PROVIDER_GEMINI:
        payload.update(
            {
                "production_gate": state.get("production_gate") or {},
                "budget": state.get("budget") or {},
                "eligibility": state.get("eligibility") or {},
                "eligibility_requirements": state.get("eligibility_requirements") or [],
            }
        )
    return payload


def _visual_stage() -> dict[str, Any]:
    """The stills stage: the local abstract renderer."""

    capabilities = local_visuals.capabilities()
    if not capabilities["available"]:
        return {
            "configured": False,
            "approved": False,
            "provider": "local-abstract",
            "model": "",
            "kind": "local",
            "reason_key": "rendererUnavailable",
            "detail": "Pillow is not importable on this server.",
        }
    return {
        "configured": True,
        # Nothing leaves the machine, so no external-provider approval applies.
        "approved": True,
        "provider": "local-abstract",
        "model": "local-abstract.v1",
        "kind": "local",
        "reason_key": "",
        "detail": "",
        "capabilities": capabilities,
    }


def probe() -> dict[str, Any]:
    """The current stage-by-stage readiness report."""

    tools = probe_tools()
    narration = _narration_stage()
    visuals = _visual_stage()
    text_to_video = _model_stage("videogen", "resolve_videogen_runtime_config")
    text_to_video_ready = bool(
        text_to_video.get("configured") and text_to_video.get("approved")
    )
    assembly = tools.as_dict()
    # The lesson pipeline — per-scene narration, per-scene diagrams, FFmpeg
    # assembly — is the product's video. It is ready only when all three stages
    # are. Anything less means the only renderable output is a single
    # text-to-video clip, which the job records as ``clip_only``.
    lesson_ready = bool(
        narration.get("configured")
        and narration.get("approved")
        and visuals.get("configured")
        and visuals.get("approved")
        and assembly.get("available")
        and not assembly.get("codec_blocked")
    )
    return {
        "policy_version": POLICY_VERSION,
        "checked_at": _iso(),
        "narration": narration,
        "visuals": visuals,
        "assembly": assembly,
        "text_to_video": text_to_video,
        # A text-to-video provider is not used by the lesson pipeline; it is the
        # fallback that can render ONE grounded scene. This flag says that
        # fallback exists, and the job says ``clip_only`` when it was used, so a
        # single shot is never presented as a narrated lesson.
        "text_to_video_used": text_to_video_ready,
        "lesson_ready": lesson_ready,
        "clip_only": not lesson_ready,
    }


def stage_summary(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten a readiness report into the stages a learner is told about."""

    narration = report.get("narration") or {}
    visuals = report.get("visuals") or {}
    assembly = report.get("assembly") or {}
    return [
        {
            "stage": "script",
            "ready": True,
            "reason_key": "",
        },
        {
            "stage": "narration",
            "ready": bool(narration.get("configured") and narration.get("approved")),
            "reason_key": ""
            if narration.get("configured") and narration.get("approved")
            else str(narration.get("reason_key") or "providerNotConfigured"),
        },
        {
            "stage": "visuals",
            "ready": bool(visuals.get("configured") and visuals.get("approved")),
            "reason_key": ""
            if visuals.get("configured") and visuals.get("approved")
            else str(visuals.get("reason_key") or "providerNotConfigured"),
        },
        {
            "stage": "assembly",
            "ready": bool(assembly.get("available") and not assembly.get("codec_blocked")),
            "reason_key": ""
            if assembly.get("available") and not assembly.get("codec_blocked")
            else str(assembly.get("codec_blocked") or "toolMissing"),
        },
    ]


__all__ = ["POLICY_VERSION", "probe", "stage_summary"]
