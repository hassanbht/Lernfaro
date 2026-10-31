"""Production policy for consulting subagents.

Local-CLI backends (Claude Code, Codex, Grok, Kimi, opencode, ...) run an
autonomous agent as a subprocess on the application host and contact their own
vendors. Production has no isolated runner for them, so they are unavailable
there. Remote backends must be approved external providers and may not run
with permission prompts bypassed. The in-process partner backend runs DeepTutor's
own loop, whose model and tool calls are gated where they happen.
"""

from __future__ import annotations

from typing import Any

#: Modes that let a headless agent act without asking (Claude Code /
#: Antigravity / Grok spellings).
BYPASS_PERMISSION_MODES = frozenset(
    {"bypasspermissions", "acceptedits", "dontask", "dangerously-skip-permissions", "yolo"}
)


def _bypasses_permissions(config: Any) -> bool:
    if config is None:
        return False
    mode = str(getattr(config, "permission_mode", "") or "").strip().lower()
    if mode in BYPASS_PERMISSION_MODES:
        return True
    if bool(getattr(config, "auto_approve", False)):
        return True
    return str(getattr(config, "sandbox", "") or "").strip().lower() == "danger-full-access"


def subagent_refusal(backend: Any, config: Any) -> str:
    """Why this consult must not run ("" when it may).

    Outside production nothing changes. In production: local CLIs are refused,
    any permission-bypassing configuration is refused, and a remote backend
    must be an approved external provider.
    """
    from deeptutor.services.security.egress import ExternalProviderDenied, require_provider
    from deeptutor.services.security.production import production_mode

    if not production_mode():
        return ""
    kind = str(getattr(backend, "kind", "") or "unknown")
    if getattr(backend, "local_cli", True):
        return (
            f"The {kind} subagent runs a local CLI on the application host; it is "
            "unavailable in production until an isolated runner exists for it."
        )
    from deeptutor.services.subagent.partner import PartnerBackend

    if isinstance(backend, PartnerBackend):
        # Partner and partner-group consults run DeepTutor's own loop in process.
        return ""
    if _bypasses_permissions(config):
        return (
            f"The {kind} subagent is configured to bypass permission prompts "
            "(permission_mode / auto_approve / sandbox); production refuses that mode."
        )
    try:
        require_provider(f"subagent:{kind}")
    except ExternalProviderDenied as exc:
        return str(exc)
    return ""


__all__ = ["BYPASS_PERMISSION_MODES", "subagent_refusal"]
