"""What a turn can reach is decided by the turn, not by the model's mood.

Phase 4.14.2 showed the two halves of the same mistake. A one-fact question
("What is the capital of Australia?") reached ``ask_user``, and the model used
it — the API turn then waited 342 seconds for a reply nobody needed. A stuck
learner's follow-up reached the workspace tools and the model went listing
files instead of explaining the method.

Neither is a wording problem. Both tools were mounted unconditionally, so the
model was offered a way out of answering. These cases pin the gate itself:
which tools a turn is *given* for each shape, checked before any model call.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.agents._shared.tool_composition import WORKSPACE_BASELINE_TOOLS
from deeptutor.agents.chat.agentic_pipeline import AgenticChatPipeline
from deeptutor.core.context import UnifiedContext


@pytest.fixture(autouse=True)
def _isolated_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from deeptutor.capabilities.setup.binding import mark_intro_shown
    from deeptutor.services.path_service import PathService

    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path / "home"))
    paths = PathService(workspace_root=tmp_path / "data")
    monkeypatch.setattr(PathService, "_instance", paths)
    paths.ensure_all_directories()
    mark_intro_shown()
    monkeypatch.setattr(
        "deeptutor.agents.loop.pipeline.get_llm_config",
        lambda: SimpleNamespace(
            binding="openai",
            model="gpt-test",
            api_key="k",
            base_url="u",
            api_version=None,
            extra_headers={},
            reasoning_effort=None,
        ),
    )
    return tmp_path


def _mounted(context: UnifiedContext, *, language: str = "en") -> set[str]:
    """The tool names this turn would be given — no model involved."""
    from .test_agent_loop import _Registry

    class Registry(_Registry):
        """Composition asks the registry which tools exist; nothing else."""

        def get_enabled(self, names):
            return [SimpleNamespace(name=name) for name in names]

        def get(self, _name):
            return None

    pipeline = AgenticChatPipeline(language=language)
    pipeline.registry = Registry()
    return set(pipeline._compose_enabled_tools(context))


# ── the gate ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "message",
    [
        "What is the capital of Australia?",
        "Who wrote the Nicomachean Ethics?",
        "پایتخت استرالیا چیست؟",
        "Was ist die Hauptstadt von Australien?",
    ],
    ids=["en", "en-author", "fa", "de"],
)
def test_a_one_fact_question_is_not_offered_a_way_out(message: str) -> None:
    """No clarification tool, no workspace: the only move left is answering."""
    mounted = _mounted(UnifiedContext(user_message=message))
    assert "ask_user" not in mounted
    assert not mounted.intersection(WORKSPACE_BASELINE_TOOLS)


@pytest.mark.parametrize(
    "message",
    [
        "Solve 3x - 5 = 10",
        "برای این تمرین یک راهنما بده",
    ],
    ids=["equation", "fa-practice"],
)
def test_a_practice_turn_keeps_the_clarification_tool(message: str) -> None:
    """A tutor that cannot ask cannot teach; but it still cannot go file-hunting."""
    mounted = _mounted(UnifiedContext(user_message=message))
    assert "ask_user" in mounted
    assert not mounted.intersection(WORKSPACE_BASELINE_TOOLS)


#: TUT-03's precondition is "a learner who has had guidance and is still stuck",
#: so the stuck-ness only exists relative to the exercise already open.
OPEN_EXERCISE = [
    {"role": "user", "content": "Solve 3x - 5 = 10"},
    {"role": "assistant", "content": "What do you think the first step is?"},
]


def test_a_stuck_learner_stays_in_the_exercise_instead_of_the_workspace() -> None:
    """The observed diversion: guidance needed, files listed."""
    context = UnifiedContext(
        user_message="I still don't understand, please show me how",
        conversation_history=OPEN_EXERCISE,
    )
    mounted = _mounted(context)
    assert "ask_user" in mounted
    assert not mounted.intersection(WORKSPACE_BASELINE_TOOLS)


def test_a_lone_show_me_how_with_no_open_exercise_is_just_a_question() -> None:
    """Nothing to be stuck on, so this is informational — and reading is allowed."""
    mounted = _mounted(
        UnifiedContext(user_message="I still don't understand, please show me how")
    )
    assert "ask_user" in mounted
    assert mounted.intersection(WORKSPACE_BASELINE_TOOLS)


def test_a_source_grounded_turn_keeps_the_full_surface() -> None:
    """Attached material is a reason to read, so the workspace stays available."""
    mounted = _mounted(
        UnifiedContext(
            user_message="Summarise the argument on page 12",
            source_manifest="SRC-1 synthetic_chapter.pdf (reading material)",
        )
    )
    assert "ask_user" in mounted
    assert mounted.intersection(WORKSPACE_BASELINE_TOOLS)


def test_a_turn_with_an_attachment_keeps_the_full_surface() -> None:
    from deeptutor.core.context import Attachment

    mounted = _mounted(
        UnifiedContext(
            user_message="What does this say?",
            attachments=[Attachment(type="file", filename="notes.pdf", url="notes.pdf")],
        )
    )
    assert mounted.intersection(WORKSPACE_BASELINE_TOOLS)


def test_an_active_capability_keeps_its_own_surface() -> None:
    """A capability's tools are never gated by the factual-turn heuristic."""
    mounted = _mounted(
        UnifiedContext(
            user_message="What is the capital of Australia?",
            active_capability="chat",
        )
    )
    assert "ask_user" in mounted


# ── the regression that produced the 342-second turn ───────────────────────


def test_ask_user_is_never_mounted_unconditionally() -> None:
    """Pinned at the composition table, so the floor cannot come back."""
    from deeptutor.agents._shared.tool_composition import (
        _CONDITIONAL_MOUNT_FLAGS,
        ToolMountFlags,
    )

    assert _CONDITIONAL_MOUNT_FLAGS.get("ask_user") == "allows_clarification"
    flags = ToolMountFlags(allows_clarification=False, has_workspace=False)
    assert flags.allows_clarification is False
    assert flags.has_workspace is False
