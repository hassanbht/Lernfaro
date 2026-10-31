"""The exclusive branch of ``compose_enabled_tools`` consults the built-in whitelist.

Regression for an ``UnboundLocalError``: the ``_builtin_allowed`` helper was
defined below the exclusive branch that calls it, so every exclusive turn
(subagent, Obsidian vault) crashed before composing a single tool. These tests
call the branch directly, with and without a whitelist, and pin that the
non-exclusive composition did not move.
"""

from __future__ import annotations

from deeptutor.agents._shared.tool_composition import ToolMountFlags, compose_enabled_tools
from deeptutor.runtime.registry.tool_registry import get_tool_registry


def _compose(**kwargs) -> list[str]:
    defaults = {
        "registry": get_tool_registry(),
        "requested_tools": ["web_search"],
        "optional_whitelist": ["web_search"],
        "mount_flags": ToolMountFlags(),
    }
    return compose_enabled_tools(**(defaults | kwargs))


def test_an_exclusive_turn_with_a_whitelist_composes_instead_of_raising() -> None:
    composed = _compose(
        capability_owned=["consult_subagent"],
        exclusive=True,
        builtin_whitelist={"rag"},
        mount_flags=ToolMountFlags(has_kb=True),
    )

    # ``ask_user`` is outside the whitelist, so the floor is withheld; the
    # coexisting RAG tool is inside it, so it survives.
    assert "ask_user" not in composed
    assert "rag" in composed
    assert "consult_subagent" in composed
    assert "web_search" not in composed


def test_an_exclusive_turn_without_a_whitelist_keeps_the_clarification_floor() -> None:
    composed = _compose(capability_owned=["vault_search"], exclusive=True)

    assert composed.count("ask_user") == 1
    assert "vault_search" in composed
    assert "rag" not in composed


def test_an_exclusive_turn_never_mounts_a_tool_twice() -> None:
    composed = _compose(
        capability_owned=["consult_subagent", "consult_subagent", "ask_user"],
        exclusive=True,
        forced=["ask_user"],
    )

    assert len(composed) == len(set(composed))


def test_the_non_exclusive_branch_still_honours_the_whitelist() -> None:
    allowed = _compose(builtin_whitelist={"web_fetch"})
    unrestricted = _compose()

    assert "web_fetch" in allowed
    assert "github" not in allowed
    assert {"web_fetch", "github", "web_search"} <= set(unrestricted)
