"""Per-turn accounting of what the chat loop put in the model's context window.

The composer surfaces "how full is the window, and what is filling it". Those
numbers only mean something if they describe the request the provider actually
received, so everything here measures *already-assembled* material — the
:class:`PromptBlock` list that produced the system prompt string, the tool
schemas that went into the call kwargs, and the final call's message list.
Re-deriving any of it would let the readout drift from what was sent.

The public entry point never raises: a context readout is an informational
extra and must never sink a turn.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
import json
import logging
from typing import Any

from deeptutor.capabilities.protocol import PromptBlock
from deeptutor.services.llm.context_window import (
    coerce_positive_int,
    known_context_window,
    resolve_effective_context_window,
)

logger = logging.getLogger(__name__)

TokenCounter = Callable[[str], int]

#: ``PromptBlock.name`` -> segment key. The general/runtime_policy/loop trio is
#: the loop's fixed preamble and reads as one line to a user; every other named
#: block earns its own. Names absent here are capability playbooks, which are
#: summed under ``capability``.
_BLOCK_SEGMENTS: dict[str, str] = {
    "general": "system_prompt",
    "runtime_policy": "system_prompt",
    "loop": "system_prompt",
    "runtime_snapshot_policy": "system_prompt",
    "persona_style": "persona_style",
    "partner_turn_policy": "partner_turn_policy",
    "memory": "memory",
    "learning_journal": "learning_journal",
    "tools": "tool_manifest",
    "knowledge_base_note": "knowledge_base_note",
    "skills": "skills",
    "sources": "sources",
    "extended_tools": "extended_tools",
    "notebooks": "notebooks",
    "workspace": "workspace",
    "workspace_instructions": "workspace_instructions",
}
_CAPABILITY_SEGMENT = "capability"


@dataclass(slots=True)
class LLMRequestSnapshot:
    """What one real provider call carried, captured at call time.

    ``messages`` must be a shallow copy: the loop appends to its own list every
    round, and the budget describes one request, not the list's end state.
    """

    messages: list[dict[str, Any]] = field(default_factory=list)
    tool_schemas: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class ContextWindowInfo:
    """The window, where the number came from, and what the server will serve.

    Three different quantities were being reported as one. Phase 4.14.2 showed
    the cost: the readout said ``32768`` with ``estimated: false`` while the
    Ollama instance serving the request had ``num_ctx`` at 4096, so "68% free"
    described a window the model never had.

    ``source`` names the origin — a configured catalog value is authoritative
    for *planning* but is not evidence of what the runtime accepts. ``served``
    is that second fact when it can be known without asking the provider (a
    local server's context length is a configuration value, not a guess).
    """

    window: int
    estimated: bool
    #: ``"configured"`` (catalog), ``"model_name"`` (known table), ``"heuristic"``.
    source: str = "heuristic"
    #: What a local server is configured to serve, when that is knowable.
    served: int | None = None
    #: True when the provider serves from a local runtime whose window is set
    #: outside this app and was not declared. Ollama's VRAM-derived default is
    #: the case that matters: it is not readable without asking the server, and
    #: a catalog figure is not evidence about it. Saying "unknown" is the
    #: honest answer, and the one Phase 4.14.2 needed.
    served_unknown: bool = False

    @property
    def effective(self) -> int:
        """The smaller of the two: a window larger than the server's is not real."""
        return min(self.window, self.served) if self.served else self.window


def resolve_window_info(
    *,
    context_window: Any = None,
    model: str = "",
    max_tokens: Any = None,
    binding: str = "",
) -> ContextWindowInfo:
    """Resolve the turn's window and report how it was obtained.

    A configured window is used verbatim, deliberately NOT routed through
    :func:`resolve_effective_context_window`: that helper clamps to
    ``MAX_EFFECTIVE_CONTEXT_WINDOW`` because it sizes the *history planning*
    budget, where an over-large window is a liability. The readout has the
    opposite duty — it must show the same number the operator sees on the
    model's settings page, or one window reads as two figures in two places.

    Only the fallback branch shares the planner's model-name heuristic, and an
    absent or unparseable value is exactly what selects it, so the same probe
    decides both the window and the ``estimated`` flag.
    """
    served = _local_served_window(binding)
    local = (binding or "").strip().lower() in _LOCAL_SERVER_BINDINGS
    # A local runtime with no declared window: the catalog number is *not* what
    # the server will accept, and pretending otherwise is the exact error this
    # field exists to prevent.
    unknown = local and served is None
    configured = coerce_positive_int(context_window)
    if configured is not None:
        return ContextWindowInfo(
            window=configured,
            estimated=False,
            source="configured",
            served=served,
            served_unknown=unknown,
        )
    known = known_context_window(model)
    if known is not None:
        return ContextWindowInfo(
            window=known,
            estimated=False,
            source="model_name",
            served=served,
            served_unknown=unknown,
        )
    return ContextWindowInfo(
        window=resolve_effective_context_window(model=model, max_tokens=max_tokens),
        estimated=True,
        source="heuristic",
        served=served,
        served_unknown=unknown,
    )


#: Bindings whose context window is a local server setting the app does not own.
_LOCAL_SERVER_BINDINGS = frozenset({"ollama", "lmstudio", "llamacpp", "vllm"})


def _local_served_window(binding: str) -> int | None:
    """The window a local server will actually accept, when it is declared.

    Only a declared value is reported. Probing the server would mean a network
    call inside a measurement that must never fail a turn, and inferring it
    from the model name would repeat the mistake this field exists to prevent.
    ``OLLAMA_CONTEXT_LENGTH`` is the documented default for ``num_ctx`` on the
    server side, so it is the one value that can be trusted without asking.
    """
    if (binding or "").strip().lower() not in _LOCAL_SERVER_BINDINGS:
        return None
    import os

    raw = os.environ.get("OLLAMA_CONTEXT_LENGTH") or os.environ.get("OLLAMA_NUM_CTX")
    return coerce_positive_int(raw)


def detect_counter_name() -> str:
    """Name of the tokenizer ``count_tokens`` will actually use in this process.

    ``count_tokens`` swallows a missing or broken tiktoken and silently drops to
    a chars/4 estimate; probing the same import keeps the reported counter from
    claiming an accuracy the numbers do not have.
    """
    try:
        import tiktoken

        tiktoken.get_encoding("cl100k_base")
    except Exception:
        return "heuristic"
    return "cl100k_base"


def count_conversation_tokens(
    messages: Sequence[dict[str, Any]],
    counter: TokenCounter,
) -> int:
    """Tokens of a request's messages, minus the leading system prompt.

    The system prompt is itemized block by block, so counting it here as well
    would put it in the total twice.
    """
    total = 0
    for index, message in enumerate(messages):
        if index == 0 and message.get("role") == "system":
            continue
        total += _message_tokens(message, counter)
    return total


def build_context_budget(
    *,
    blocks: Sequence[PromptBlock],
    request: LLMRequestSnapshot,
    model: str = "",
    context_window: Any = None,
    max_tokens: Any = None,
    loaded_deferred_names: Iterable[str] = (),
    deferred_tool_count: int = 0,
    counter: TokenCounter | None = None,
    binding: str = "",
) -> dict[str, Any] | None:
    """Break the turn's last real request down into context-window segments.

    Returns ``None`` — never raises — when anything about the measurement goes
    wrong, so the caller simply omits the field.
    """
    try:
        return _build(
            blocks=blocks,
            request=request,
            model=model,
            context_window=context_window,
            max_tokens=max_tokens,
            loaded_deferred_names=loaded_deferred_names,
            deferred_tool_count=deferred_tool_count,
            counter=counter or _default_counter(),
            binding=binding,
        )
    except Exception:
        logger.warning("context budget measurement failed", exc_info=True)
        return None


def _build(
    *,
    blocks: Sequence[PromptBlock],
    request: LLMRequestSnapshot,
    model: str,
    context_window: Any,
    max_tokens: Any,
    loaded_deferred_names: Iterable[str],
    deferred_tool_count: int,
    counter: TokenCounter,
    binding: str = "",
) -> dict[str, Any]:
    block_totals = _prompt_block_tokens(blocks, counter)
    from .prompt_blocks import RUNTIME_BLOCK_NAMES

    runtime_snapshot = next(
        (m for m in reversed(request.messages) if m.get("_context_snapshot")), None
    )
    dynamic_blocks = (
        [b for b in blocks if b.name in RUNTIME_BLOCK_NAMES] if runtime_snapshot else []
    )
    system_blocks = [b for b in blocks if b not in dynamic_blocks]
    dynamic_tokens = sum(_prompt_block_tokens(dynamic_blocks, counter).values())
    totals: dict[str, int] = {}
    _merge(totals, block_totals)
    _merge(
        totals,
        {
            "system_prompt": _render_overhead(
                request.messages, _prompt_block_tokens(system_blocks, counter), counter
            )
        },
    )
    _merge(totals, _tool_schema_tokens(request.tool_schemas, set(loaded_deferred_names), counter))
    _merge(
        totals,
        {"messages": max(0, count_conversation_tokens(request.messages, counter) - dynamic_tokens)},
    )

    # Rank once, then derive both the emitted segments and the total from it,
    # so ``used_tokens == sum(segments[].tokens)`` holds by construction rather
    # than by re-reading the dicts that were just built.
    ranked = [
        (key, tokens)
        for key, tokens in sorted(totals.items(), key=lambda item: (-item[1], item[0]))
        if tokens > 0
    ]
    segments: list[dict[str, Any]] = [{"key": key, "tokens": tokens} for key, tokens in ranked]
    used = sum(tokens for _, tokens in ranked)
    window = resolve_window_info(
        context_window=context_window,
        model=model,
        max_tokens=max_tokens,
        binding=binding,
    )
    effective = window.effective
    counter_name = detect_counter_name()
    return {
        "window": window.window,
        "window_estimated": window.estimated,
        # Provenance, so a catalog figure is never read as a served one. The
        # composer can then say "32768 configured, 4096 served" instead of
        # showing a number the provider would have truncated.
        "window_source": window.source,
        "window_served": window.served,
        "window_served_unknown": window.served_unknown,
        "window_effective": effective,
        "used_tokens": used,
        # Measured against the window the request could actually use.
        "free_tokens": max(0, effective - used),
        "model": model,
        # Probed, not derived from ``counter``: the parameter exists so tests can
        # inject a deterministic stand-in, and production always takes the
        # default, so the probe and the counter in use are the same thing there.
        "counter": counter_name,
        # A chars/4 estimate is an estimate. Reporting a token count from it as
        # though it were exact is the same class of error as the window figure.
        "tokens_estimated": counter_name != "cl100k_base",
        "deferred_tool_count": max(0, int(deferred_tool_count)),
        "segments": segments,
    }


def _prompt_block_tokens(
    blocks: Sequence[PromptBlock],
    counter: TokenCounter,
) -> dict[str, int]:
    totals: dict[str, int] = {}
    for block in blocks:
        content = (block.content or "").strip()
        if not content:
            continue  # the assembler's join drops empty blocks too
        key = _BLOCK_SEGMENTS.get(block.name, _CAPABILITY_SEGMENT)
        # Measure the rendered form: the "## name" heading ships with the block.
        totals[key] = totals.get(key, 0) + counter(f"## {block.name}\n{content}")
    return totals


def _render_overhead(
    messages: Sequence[dict[str, Any]],
    block_totals: dict[str, int],
    counter: TokenCounter,
) -> int:
    """Tokens the shipped system prompt carries beyond its blocks' own text.

    :meth:`ChatPromptAssembler.render` welds the blocks together with ``---``
    separators and appends the language directive, so the string that shipped
    is larger than the sum of its parts. Taking the difference against the
    message that actually went out keeps the readout tied to the request — a
    reimplementation of the joiner here would silently drift the next time its
    format changes.
    """
    if not messages:
        return 0
    head = messages[0]
    if head.get("role") != "system":
        return 0
    content = head.get("content")
    if not isinstance(content, str):
        return 0
    return max(0, counter(content) - sum(block_totals.values()))


def _tool_schema_tokens(
    schemas: Sequence[dict[str, Any]],
    loaded_deferred_names: set[str],
    counter: TokenCounter,
) -> dict[str, int]:
    """Split the sent schemas by origin: built-in registry vs deferred loader."""
    totals = {"system_tools": 0, "mcp_tools": 0}
    for schema in schemas:
        if not isinstance(schema, dict):
            continue
        key = "mcp_tools" if _schema_name(schema) in loaded_deferred_names else "system_tools"
        totals[key] += counter(_dumps(schema))
    return totals


def _message_tokens(message: dict[str, Any], counter: TokenCounter) -> int:
    total = 0
    content = message.get("content")
    if isinstance(content, str):
        total += counter(content)
    elif isinstance(content, list):
        # Multimodal parts: only text is countable here — image parts are billed
        # by the provider in units this counter cannot see.
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                total += counter(str(part.get("text") or ""))
    tool_calls = message.get("tool_calls")
    if isinstance(tool_calls, list) and tool_calls:
        # Requested tool calls stay in-conversation for the rest of the turn,
        # so their arguments occupy the window just like message text.
        total += counter(_dumps(tool_calls))
    return total


def _schema_name(schema: dict[str, Any]) -> str:
    function = schema.get("function")
    if isinstance(function, dict):
        return str(function.get("name") or "")
    return str(schema.get("name") or "")


def _merge(totals: dict[str, int], more: dict[str, int]) -> None:
    for key, tokens in more.items():
        totals[key] = totals.get(key, 0) + tokens


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _default_counter() -> TokenCounter:
    # Imported lazily: ``context_builder`` pulls in the agent base classes, and
    # a module-level import from an agents module would close a cycle.
    from deeptutor.services.session.context_builder import count_tokens

    return count_tokens


__all__ = [
    "ContextWindowInfo",
    "LLMRequestSnapshot",
    "TokenCounter",
    "build_context_budget",
    "count_conversation_tokens",
    "detect_counter_name",
    "resolve_window_info",
]
