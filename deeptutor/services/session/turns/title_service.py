"""Generated behavior slice of the unified turn runtime."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import TYPE_CHECKING, Any

from deeptutor.core.stream import StreamEvent, StreamEventType

from .._turn_runtime_shared import (
    _clip_text,
    _looks_like_error_payload,
    _sanitize_session_title,
    _TurnExecution,
)

logger = logging.getLogger(__name__)

#: A conversation name is a few words. Anything longer than this is not a title,
#: whatever it contains.
_MAX_TITLE_CHARS = 120

#: Consecutive words copied from the title prompt that make a candidate a dump
#: rather than a name. Lower than the answer guard's nine on purpose: a title is
#: four to eight words, so a nine-word overlap can never fit, and a shorter echo
#: still publishes instruction text into the sidebar.
_TITLE_LEAK_WORDS = 5


def _title_words(text: str) -> list[str]:
    return re.findall(r"[0-9a-z\u0600-\u06ff\u4e00-\u9fff]+", str(text or "").lower())


def _title_is_not_instruction_text(title: str, system_prompt: str) -> bool:
    """Whether *title* is a name rather than a copy of the title model's prompt.

    The title call is a second model round-trip whose output the reader sees in
    the sidebar, so it needs its own disclosure boundary: the answer guard's
    thresholds are tuned for long answers and would let a five-word echo
    through, which for a four-word title is most of it.

    Checked here: a length bound (a dump is never four to eight words) and
    verbatim overlap with the prompt this call actually sent.
    """
    candidate = str(title or "").strip()
    if not candidate:
        return False
    if len(candidate) > _MAX_TITLE_CHARS:
        return False
    words = _title_words(candidate)
    if len(words) < _TITLE_LEAK_WORDS:
        return True
    prompt_words = _title_words(system_prompt)
    if not prompt_words:
        return True
    prompt_grams = {
        tuple(prompt_words[index : index + _TITLE_LEAK_WORDS])
        for index in range(len(prompt_words) - _TITLE_LEAK_WORDS + 1)
    }
    for index in range(len(words) - _TITLE_LEAK_WORDS + 1):
        if tuple(words[index : index + _TITLE_LEAK_WORDS]) in prompt_grams:
            return False
    return True


def _title_does_not_claim_a_record_change(title: str) -> bool:
    """Whether *title* names the conversation without asserting saved progress.

    The title call has no tools, so no learning-record change can have happened
    during it: a title that says one did is false for the same reason an answer
    would be. The sidebar is a surface the learner reads.
    """
    from deeptutor.services.security.state_claim_guard import correct_unbacked_claims

    candidate = str(title or "")
    if not candidate.strip():
        return False
    return correct_unbacked_claims(candidate, state_changed=False, language="en") == candidate


def _title_is_usable(title: str, system_prompt: str) -> bool:
    """Every rule a generated conversation name has to satisfy."""
    return _title_is_not_instruction_text(
        title, system_prompt
    ) and _title_does_not_claim_a_record_change(title)


if TYPE_CHECKING:
    from deeptutor.services.session.protocol import SessionStoreProtocol


class SessionTitleService:
    if TYPE_CHECKING:
        store: SessionStoreProtocol

        async def _publish_live_event(
            self,
            execution: _TurnExecution,
            event: StreamEvent,
        ) -> dict[str, Any]: ...

    async def _maybe_generate_session_title(
        self,
        *,
        execution: _TurnExecution,
        session_id: str,
        ui_language: str,
    ) -> None:
        """Generate a short LLM-written title for a freshly-named session.

        Runs only when the session still carries the ``New conversation``
        sentinel — once a user manually renames the chat (or this method
        has already filled in a title), it short-circuits. Runs on the task
        model when one is configured, and otherwise on the LLM scope already
        active on the calling task, which is the user's currently selected
        model.
        """
        if not session_id:
            return
        session = await self.store.get_session(session_id)
        if not session:
            return
        current_title = str(session.get("title") or "").strip()
        if current_title and current_title != "New conversation":
            return

        messages = await self.store.get_messages(session_id)
        first_user = ""
        first_assistant = ""
        for m in messages:
            role = str(m.get("role") or "")
            content = str(m.get("content") or "").strip()
            if not content:
                continue
            if role == "user" and not first_user:
                first_user = content
            elif role == "assistant" and not first_assistant:
                first_assistant = content
            if first_user and first_assistant:
                break
        if not first_user or not first_assistant:
            return

        title = ""
        try:
            from deeptutor.services.llm import stream as llm_stream

            zh = str(ui_language or "").lower().startswith("zh")
            if zh:
                sys_prompt = (
                    "你需要为一段对话生成一个简洁的标题。"
                    "直接输出标题文本，不要引号、不要 Markdown 格式、"
                    '不要末尾标点、不要 "标题：" 这类前缀。'
                    "标题控制在 4-10 个汉字以内。"
                )
                user_prompt = (
                    "请基于以下对话生成标题：\n\n"
                    f"[用户]\n{_clip_text(first_user, 800)}\n\n"
                    f"[助手]\n{_clip_text(first_assistant, 1500)}"
                )
            else:
                sys_prompt = (
                    "You generate a concise, descriptive title for a "
                    "conversation. Output only the title as plain text "
                    "— no quotes, no markdown, no trailing punctuation, "
                    'no "Title:" prefix. Keep it 4-8 words.'
                )
                user_prompt = (
                    "Generate a title for this conversation:\n\n"
                    f"[User]\n{_clip_text(first_user, 800)}\n\n"
                    f"[Assistant]\n{_clip_text(first_assistant, 1500)}"
                )

            async def _collect_title() -> str:
                if os.getenv("DEEPTUTOR_CHAT_ENGINE") == "typescript-native":
                    from deeptutor.runtime.ts_engine.completion import complete_native
                    from deeptutor.runtime.ts_engine.config import compatibility_reason
                    from deeptutor.services.llm import get_llm_config

                    config = get_llm_config()
                    if not compatibility_reason(config):
                        return await complete_native(
                            config,
                            system=sys_prompt,
                            prompt=user_prompt,
                            temperature=0.3,
                            max_tokens=80,
                        )
                buf: list[str] = []
                async for c in llm_stream(
                    prompt=user_prompt,
                    system_prompt=sys_prompt,
                    temperature=0.3,
                    max_tokens=80,
                ):
                    buf.append(c)
                return "".join(buf)

            from deeptutor.services.model_selection.tasks import TaskKind, task_llm_scope

            # The scope is entered before the task is created so `wait_for`'s
            # inner task copies it; with no task model configured it is a no-op.
            with task_llm_scope(TaskKind.SESSION_TITLE):
                raw_title = await asyncio.wait_for(_collect_title(), timeout=20.0)
            if _looks_like_error_payload(raw_title):
                logger.debug("Title model streamed an error payload — falling back")
                raw_title = ""
            title = _sanitize_session_title(raw_title)
            # A title model can answer with its own instructions instead of a
            # title, and the sidebar renders whatever is stored. That text is
            # internal instruction material, so it must not become a
            # conversation name; fall back to the learner's own words below.
            if title and not _title_is_usable(title, sys_prompt):
                logger.debug("Title candidate was instruction text or a state claim — falling back")
                title = ""
        except asyncio.TimeoutError:
            logger.debug("Title LLM call timed out — falling back")
        except Exception:
            logger.debug("Title LLM call failed", exc_info=True)

        if not title:
            # Fallback: truncate the first user message so the sidebar
            # doesn't sit on "New conversation" indefinitely when the
            # title model errors out. Apply the state-claim guard so
            # untrusted mastery claims don't leak into the title.
            title = first_user[:50] + ("..." if len(first_user) > 50 else "")
            # Guard against untrusted claims leaking through the fallback
            from deeptutor.services.security.state_claim_guard import correct_unbacked_claims

            title = correct_unbacked_claims(title, state_changed=False, language="en") or ""

        if not title:
            return

        try:
            await self.store.update_session_title(session_id, title)
        except Exception:
            # Not debug: the conversation keeps its placeholder title forever
            # and nothing else reports it. A silent failure here is how the
            # sidebar ends up permanently wrong.
            logger.warning(
                "Could not store generated title for session %s", session_id, exc_info=True
            )
            return

        await self._publish_live_event(
            execution,
            StreamEvent(
                type=StreamEventType.SESSION_META,
                source="turn_runtime",
                stage="title",
                content=title,
                metadata={"title": title, "session_id": session_id},
            ),
        )
