"""Chat practice card resolution: identity, ambiguity and read-only behaviour."""

from __future__ import annotations

import json
import time

import pytest

from deeptutor.learning import chat_practice
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.learning.course_factory.models import (
    CourseOutline,
    CourseRevision,
    OutlineConcept,
    OutlineModule,
    OutlineObjective,
)
from deeptutor.learning.models import (
    KnowledgePoint,
    LearningModule,
    LearningProgress,
    PendingOption,
    PracticeItem,
)


def _module(
    module_id: str = "mod-1",
    *,
    concept_ids: list[str] | None = None,
    objective_ids: list[str] | None = None,
) -> OutlineModule:
    return OutlineModule(
        id=module_id,
        title="Cell biology",
        order=0,
        concepts=[OutlineConcept(id="c-1", name="Mitochondria")],
        objectives=[
            OutlineObjective(
                id="obj-1",
                text="Explain mitochondrial function",
                concept_ids=concept_ids if concept_ids is not None else ["c-1"],
            ),
            *[
                OutlineObjective(id=extra, text="Extra objective", concept_ids=["c-1"])
                for extra in (objective_ids or [])
            ],
        ],
    )


def _revision(*modules: OutlineModule) -> CourseRevision:
    return CourseRevision(
        number=1,
        state="published",
        outline=CourseOutline(modules=list(modules)),
    )


def test_select_concept_returns_the_unique_stable_identity() -> None:
    module, concept = chat_practice.select_concept(_revision(_module()), "c-1")
    assert module.id == "mod-1"
    assert concept.name == "Mitochondria"


def test_select_concept_refuses_a_missing_id() -> None:
    with pytest.raises(chat_practice.ChatPracticeNotFound) as exc:
        chat_practice.select_concept(_revision(_module()), "c-missing")
    assert exc.value.code == "concept_not_found"
    assert exc.value.status == 404


def test_select_concept_refuses_a_duplicated_id() -> None:
    revision = _revision(
        _module("mod-1"),
        _module("mod-2"),
    )
    with pytest.raises(chat_practice.ChatPracticeConflict) as exc:
        chat_practice.select_concept(revision, "c-1")
    assert exc.value.code == "ambiguous_concept"
    assert exc.value.status == 409


def _kp(kp_id: str, **kwargs) -> KnowledgePoint:
    return KnowledgePoint(
        id=kp_id, name="Mitochondria", type="concept", module_id="m-1", **kwargs
    )


def _progress(*knowledge_points: KnowledgePoint) -> LearningProgress:
    return LearningProgress(
        book_id="course-crs-1",
        modules=[
            LearningModule(
                id="m-1", name="Cell biology", order=0, knowledge_points=list(knowledge_points)
            )
        ]
    )


def test_match_knowledge_points_requires_the_complete_ref() -> None:
    complete = _kp("kp-1", course_id="crs-1", course_module_id="mod-1", course_concept_id="c-1")
    # A legacy, unbound point with the same display name must not be selected.
    legacy = _kp("kp-2")
    progress = _progress(complete, legacy)

    assert [
        kp.id
        for kp in chat_practice.match_knowledge_points(progress, ("crs-1", "mod-1", "c-1"))
    ] == ["kp-1"]


def test_match_knowledge_points_never_matches_by_display_name() -> None:
    progress = _progress(_kp("kp-1"))
    assert chat_practice.match_knowledge_points(progress, ("crs-1", "mod-1", "c-1")) == []


def test_match_knowledge_points_is_empty_for_a_partial_ref() -> None:
    complete = _kp("kp-1", course_id="crs-1", course_module_id="mod-1", course_concept_id="c-1")
    progress = _progress(complete)
    assert chat_practice.match_knowledge_points(progress, ("crs-1", "", "c-1")) == []


def test_objective_for_refuses_a_concept_with_two_objectives() -> None:
    assert chat_practice.objective_for(_module(), "c-1") is not None
    assert chat_practice.objective_for(_module(objective_ids=["obj-2"]), "c-1") is None


def test_a_course_item_is_recognised_by_its_persisted_course_context() -> None:
    option = PendingOption(label="A", body="Which organelle produces ATP?")
    course_item = PracticeItem(
        item_id="item-1",
        knowledge_point_id="kp-1",
        prompt="Which organelle produces ATP?",
        options=[option],
        expected_label="A",
        explanation="By oxidative phosphorylation.",
        origin="learner_approved_ai_draft",
        course_context={"course_id": "crs-1", "course_revision": 1},
    )
    hand_authored = PracticeItem(
        item_id="item-2",
        knowledge_point_id="kp-1",
        prompt="Which organelle produces ATP?",
        options=[option],
        expected_label="A",
        explanation="By oxidative phosphorylation.",
        origin="learner_authored",
    )
    progress = _progress()
    progress.practice_items = [course_item, hand_authored]

    assert chat_practice._is_course_item(progress, "item-1") is True
    assert chat_practice._is_course_item(progress, "item-2") is False


# ---------------------------------------------------------------------------
# Persisted course_practice card round-trip (Phase 4.43.4)
# ---------------------------------------------------------------------------

_FORBIDDEN_PAYLOAD_KEYS = (
    "prompt",
    "question",
    "expected_answer",
    "expected_label",
    "correct_answer",
    "choice_map",
    "options",
    "explanation",
    "grading",
)


def _course_practice_event(
    card_id: str,
    course_id: str,
    course_revision: int,
    module_id: str,
    concept_id: str,
    practice_item_id: str,
    learning_path_id: str,
    knowledge_point_id: str,
    practice_session_id: str | None = None,
) -> dict:
    return {
        "type": "course_practice",
        "source": "server",
        "stage": "",
        "content": "",
        "metadata": {
            "course_practice": {
                "card_type": "course_practice",
                "schema_version": 1,
                "card_id": card_id,
                "course_id": course_id,
                "course_revision": course_revision,
                "module_id": module_id,
                "concept_id": concept_id,
                "practice_item_id": practice_item_id,
                "learning_path_id": learning_path_id,
                "knowledge_point_id": knowledge_point_id,
                "practice_session_id": practice_session_id,
                "origin": "server",
            }
        },
        "timestamp": time.time(),
        "seq": 1,
    }


@pytest.mark.asyncio
async def test_course_practice_card_round_trip_survives_store_reopen(tmp_path):
    """A server-originated course_practice card persists and is restored.

    The store must keep the card event across a store close/reopen and only
    safe identifiers may survive serialization.
    """
    db_path = tmp_path / "phase-4434-chat.db"
    store = SQLiteSessionStore(db_path=db_path)

    session = await store.create_session(title="Practice chat", session_id="sess-practice-1")
    session_id = str(session["id"])

    event = _course_practice_event(
        card_id="card-1",
        course_id="crs-1",
        course_revision=1,
        module_id="mod-1",
        concept_id="c-1",
        practice_item_id="item-1",
        learning_path_id="course-crs-1",
        knowledge_point_id="kp-1",
    )

    msg_id = await store.add_message(
        session_id,
        "assistant",
        "",
        capability="",
        events=[event],
    )

    # Reopen the store in a new process (simulates a backend restart).
    reopened = SQLiteSessionStore(db_path=db_path)
    messages = await reopened.get_messages(session_id)

    assert len(messages) == 1, messages
    message = messages[0]
    assert int(message["id"]) == int(msg_id)
    assert message["role"] == "assistant"

    card_events = [e for e in (message.get("events") or []) if e.get("type") == "course_practice"]
    assert len(card_events) == 1, card_events
    stored = card_events[0]
    meta = stored.get("metadata") or {}
    payload = meta.get("course_practice") or {}

    # Safe identifiers survive serialization and restoration.
    assert payload["card_type"] == "course_practice"
    assert payload["schema_version"] == 1
    assert payload["card_id"] == "card-1"
    assert payload["course_id"] == "crs-1"
    assert payload["course_revision"] == 1
    assert payload["module_id"] == "mod-1"
    assert payload["concept_id"] == "c-1"
    assert payload["practice_item_id"] == "item-1"
    assert payload["learning_path_id"] == "course-crs-1"
    assert payload["knowledge_point_id"] == "kp-1"
    assert payload["origin"] == "server"

    # No protected grading / question content is stored.
    serialized = json.dumps(stored)
    for forbidden in _FORBIDDEN_PAYLOAD_KEYS:
        assert forbidden not in serialized, forbidden
