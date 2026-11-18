"""Phase 4.25 — Guided Practice: Visual Tutor → Adaptive Practice bridge.

Tests the ``POST /api/tutor/practice/start`` endpoint which resolves a Visual
Tutor element (concept map node, process flow step or comparison matrix cell)
to a knowledge point on the learner's own path and starts a practice session
through the existing Adaptive Practice path.

Nothing is mocked: courses and chunks go through ``CourseStore``, learning
paths through ``LearningStore``, and practice through ``practice.start``.
"""

from __future__ import annotations

import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import adaptive as adaptive_router
from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import mastery_practice as mastery_practice_router
from deeptutor.api.routers import tutor as tutor_router
from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION as CV
from deeptutor.learning.course_factory.models import (
    BookSection,
    Course,
    CourseOutline,
    CourseRevision,
    Evidence,
    Lesson,
    LessonBlock,
    OutlineConcept,
    OutlineModule,
    OutlineObjective,
    PageSpan,
    SourceChunk,
    SourcePin,
)
from deeptutor.learning.course_factory.store import CourseStore
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    PendingOption,
    PendingQuestion,
    PracticeItem,
    QuizAttempt,
)
from deeptutor.learning.scheduler import SpacedRepetitionScheduler
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.multi_user.identity import save_user
from deeptutor.multi_user.models import CurrentUser
from deeptutor.multi_user.paths import scope_for_user, user_context
from deeptutor.services.auth import TokenPayload, hash_password

COURSE_PRACTICE = "c-practice-1"
OBJECTIVE_PRACTICE_ID = "o_practice_matrix"
REVISION_ID = "1"

CONCEPT_PHOTO = "c_photo"
CONCEPT_RESPIRATION = "c_resp"

PATH_ID = "p-practice-1"
KP_PHOTO_ID = "kp-photo"
KP_RESP_ID = "kp-resp"

DIGEST_BIO = "b" * 64
DOCUMENT_BIO = "Biology Basics"


def _identity(user_id: str, username: str):
    return CurrentUser(
        id=user_id,
        username=username,
        role="user",
        scope=scope_for_user(user_id, is_admin=False),
    )


def _client(mu_isolated_root, monkeypatch):
    save_user("root", hash_password("root-password"), role="admin")
    learner = save_user("learner", hash_password("learner-password"), preset="learner")
    other = save_user("other", hash_password("other-password"), preset="learner")
    tokens = {
        "learner-token": TokenPayload(username="learner", role="user", user_id=learner["id"]),
        "other-token": TokenPayload(username="other", role="user", user_id=other["id"]),
    }
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))

    app = FastAPI()
    app.include_router(tutor_router.router, prefix="/api/tutor")
    app.include_router(adaptive_router.router, prefix="/api/adaptive")
    app.include_router(
        mastery_practice_router.router, prefix="/api/mastery-paths/practice"
    )
    return TestClient(app), {"learner": learner, "other": other}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_course() -> None:
    course = Course(
        id=COURSE_PRACTICE,
        title="Cell energy",
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-practice",
                document_key="biology.pdf",
                title=DOCUMENT_BIO,
                source_digest=DIGEST_BIO,
                page_count=6,
            ),
        ],
        sections=[
            BookSection(
                id="s-energy",
                kb_ref="kb-practice",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                title="Energy",
                level=1,
                start_page=1,
                end_page=6,
                confidence="high",
                structure_revision=1,
            ),
        ],
        structure_revision=1,
        structure_state="approved",
        current_revision=1,
        published_revision=1,
        revisions=[
            CourseRevision(
                number=1,
                state="published",
                published_at=time.time(),
                outline=CourseOutline(
                    title="Cell energy",
                    modules=[
                        OutlineModule(
                            id="m1",
                            title="Cell energy",
                            order=0,
                            section_ids=["s-energy"],
                            concepts=[
                                OutlineConcept(id=CONCEPT_PHOTO, name="Photosynthesis"),
                                OutlineConcept(id=CONCEPT_RESPIRATION, name="Cellular Respiration"),
                            ],
                            objectives=[
                                OutlineObjective(
                                    id=OBJECTIVE_PRACTICE_ID,
                                    text="Compare photosynthesis and respiration",
                                    concept_ids=[CONCEPT_PHOTO, CONCEPT_RESPIRATION],
                                )
                            ],
                        )
                    ],
                ),
                lessons=[
                    Lesson(
                        id="l1",
                        module_id="m1",
                        title="Cell energy",
                        objectives=[OBJECTIVE_PRACTICE_ID],
                        blocks=[
                            LessonBlock(
                                id="b_light",
                                heading="Light requirement",
                                body="Whether the process needs light.",
                                evidence_ids=[],
                            ),
                        ],
                    ),
                ],
                evidence=[
                    Evidence(
                        id="ev-bio",
                        kb_ref="kb-practice",
                        document_key="biology.pdf",
                        page=2,
                        quote="x",
                        verified=True,
                    ),
                ],
            ),
        ],
    )
    store = CourseStore()
    try:
        store.delete(COURSE_PRACTICE)
    except Exception:
        pass
    store.create(course)


def _seed_path_with_kp(user_id: str, kp_id: str, kp_name: str) -> None:
    from deeptutor.learning.storage import LearningStore

    progress = LearningProgress(book_id=PATH_ID, name="Practice path")
    kp = KnowledgePoint(
        id=kp_id,
        name=kp_name,
        type=KnowledgeType.PROCEDURE,
        module_id="m1",
    )
    progress.modules = [
        LearningModule(id="m1", name="Cell energy", order=1, knowledge_points=[kp])
    ]
    progress.knowledge_types[kp_id] = KnowledgeType.PROCEDURE
    with user_context(_identity(user_id, user_id)):
        LearningStore().save(progress)


def _seed_graded_question(user_id: str, kp_id: str, question_id: str, correct: bool) -> None:
    from deeptutor.learning.practice import start as practice_start
    from deeptutor.learning.pending import PublicPendingQuestion

    pending = PendingQuestion(
        question_id=question_id,
        knowledge_point_id=kp_id,
        module_id="m1",
        prompt="What is the product of photosynthesis?",
        question_type="choice",
        expected_answer="A",
        options=[
            PendingOption(label="A", body="Glucose"),
            PendingOption(label="B", body="Oxygen"),
            PendingOption(label="C", body="ATP"),
        ],
        explanation="Photosynthesis stores energy as glucose.",
        difficulty="medium",
    )
    with user_context(_identity(user_id, user_id)):
        store = LearningStore()
        service = LearningService(store)
        service.register_question(PATH_ID, pending, session_id="s-1", turn_id="t-1")
        label = pending.expected_answer if correct else "B"
        service.grade_interaction(
            PATH_ID,
            answer=label,
            question_id=question_id,
            scheduler=SpacedRepetitionScheduler(),
            session_id="s-1",
        )


# ---- Tests ----

def test_tutor_practice_start_from_concept_map_node(mu_isolated_root, monkeypatch, as_user):
    """Selecting a Concept Map node starts a practice session for its KP."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_course()
    _seed_path_with_kp(learner_id, KP_PHOTO_ID, "Photosynthesis")
    _seed_graded_question(learner_id, KP_PHOTO_ID, "q-photo-1", correct=True)

    response = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": COURSE_PRACTICE,
            "revision_id": REVISION_ID,
            "objective_id": OBJECTIVE_PRACTICE_ID,
            "visual_element_id": CONCEPT_PHOTO,
            "visual_element_type": "concept",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["session"] is not None, body
    assert body["session"]["objective"]["id"] == KP_PHOTO_ID
    assert body["session"]["path_id"] == PATH_ID
    assert body["session"]["status"] == "awaiting_answer"
    assert body["session"]["question"]["question_id"] is not None
    assert len(body["session"]["question"]["options"]) >= 2


def test_tutor_practice_start_no_matching_path_is_404(mu_isolated_root, monkeypatch, as_user):
    """When no learning path has a KP matching the concept, the endpoint
    returns 404 with an honest message."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_course()
    # Seed a path with a DIFFERENT KP name so no match exists.
    _seed_path_with_kp(learner_id, "kp-other", "Something Else")

    response = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": COURSE_PRACTICE,
            "revision_id": REVISION_ID,
            "objective_id": OBJECTIVE_PRACTICE_ID,
            "visual_element_id": CONCEPT_PHOTO,
            "visual_element_type": "concept",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 404, response.text


def test_tutor_practice_start_unknown_course_is_404(mu_isolated_root, monkeypatch):
    client, users = _client(mu_isolated_root, monkeypatch)

    response = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": "nonexistent-course",
            "revision_id": REVISION_ID,
            "objective_id": OBJECTIVE_PRACTICE_ID,
            "visual_element_id": CONCEPT_PHOTO,
            "visual_element_type": "concept",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 404, response.text


def test_tutor_practice_start_unknown_objective_is_404(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_course()
    _seed_path_with_kp(learner_id, KP_PHOTO_ID, "Photosynthesis")

    response = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": COURSE_PRACTICE,
            "revision_id": REVISION_ID,
            "objective_id": "nonexistent-objective",
            "visual_element_id": CONCEPT_PHOTO,
            "visual_element_type": "concept",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422, response.text


def test_tutor_practice_start_cross_user_is_404(mu_isolated_root, monkeypatch, as_user):
    """A learner cannot start practice on another learner's path."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_course()
    _seed_path_with_kp(learner_id, KP_PHOTO_ID, "Photosynthesis")
    _seed_graded_question(learner_id, KP_PHOTO_ID, "q-photo-1", correct=True)

    # Other user tries to access learner's course + path
    response = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": COURSE_PRACTICE,
            "revision_id": REVISION_ID,
            "objective_id": OBJECTIVE_PRACTICE_ID,
            "visual_element_id": CONCEPT_PHOTO,
            "visual_element_type": "concept",
        },
        headers=_auth("other-token"),
    )
    assert response.status_code == 404, response.text


def test_tutor_practice_start_process_flow_step(mu_isolated_root, monkeypatch, as_user):
    """Selecting a Process Flow step starts practice for its KP."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_course()
    _seed_path_with_kp(learner_id, KP_PHOTO_ID, "Light requirement")
    _seed_graded_question(learner_id, KP_PHOTO_ID, "q-light-1", correct=False)

    response = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": COURSE_PRACTICE,
            "revision_id": REVISION_ID,
            "objective_id": OBJECTIVE_PRACTICE_ID,
            "visual_element_id": "Light requirement",
            "visual_element_type": "step",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["session"] is not None, body
    assert body["session"]["objective"]["id"] == KP_PHOTO_ID


def test_tutor_practice_start_no_question_is_409(mu_isolated_root, monkeypatch, as_user):
    """When a path exists with a matching KP but no graded question, the
    endpoint returns 409 (no practice content available)."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_course()
    _seed_path_with_kp(learner_id, KP_PHOTO_ID, "Photosynthesis")
    # No graded question seeded.

    response = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": COURSE_PRACTICE,
            "revision_id": REVISION_ID,
            "objective_id": OBJECTIVE_PRACTICE_ID,
            "visual_element_id": CONCEPT_PHOTO,
            "visual_element_type": "concept",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 409, response.text


# ---------------------------------------------------------------------------
# Phase 4.43.4 — POST /api/tutor/practice/chat-card/attach
# ---------------------------------------------------------------------------

CHAT_PRACTICE_COURSE = "c-chat-practice-1"
CHAT_PRACTICE_MODULE = "m_chat"
CHAT_PRACTICE_CONCEPT = "c_chat_photo"
CHAT_PRACTICE_OBJECTIVE = "obj_chat_photo"
CHAT_PRACTICE_KP = "kp_chat_photo"
CHAT_PRACTICE_ITEM = "item_chat_photo"
CHAT_PRACTICE_REVISION = 1


def _seed_chat_practice_course() -> None:
    """One course, one module, one concept, one 1:1 objective (published)."""
    course = Course(
        id=CHAT_PRACTICE_COURSE,
        title="Chat practice course",
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-chat",
                document_key="biology.pdf",
                title="Biology Basics",
                source_digest="d" * 64,
                page_count=6,
            ),
        ],
        sections=[
            BookSection(
                id="s-energy",
                kb_ref="kb-chat",
                document_key="biology.pdf",
                source_digest="d" * 64,
                title="Energy",
                level=1,
                start_page=1,
                end_page=6,
                confidence="high",
                structure_revision=1,
            ),
        ],
        structure_revision=1,
        structure_state="approved",
        current_revision=CHAT_PRACTICE_REVISION,
        published_revision=CHAT_PRACTICE_REVISION,
        revisions=[
            CourseRevision(
                number=CHAT_PRACTICE_REVISION,
                state="published",
                published_at=time.time(),
                outline=CourseOutline(
                    title="Chat practice course",
                    modules=[
                        OutlineModule(
                            id=CHAT_PRACTICE_MODULE,
                            title="Energy",
                            order=0,
                            section_ids=["s-energy"],
                            concepts=[OutlineConcept(id=CHAT_PRACTICE_CONCEPT, name="Photosynthesis")],
                            objectives=[
                                OutlineObjective(
                                    id=CHAT_PRACTICE_OBJECTIVE,
                                    text="Explain photosynthesis",
                                    concept_ids=[CHAT_PRACTICE_CONCEPT],
                                )
                            ],
                        )
                    ],
                ),
                lessons=[
                    Lesson(
                        id="l1",
                        module_id=CHAT_PRACTICE_MODULE,
                        title="Energy",
                        objectives=[CHAT_PRACTICE_OBJECTIVE],
                        blocks=[
                            LessonBlock(
                                id="b_light",
                                heading="Light requirement",
                                body="Whether the process needs light.",
                                evidence_ids=[],
                            ),
                        ],
                    ),
                ],
                evidence=[
                    Evidence(
                        id="ev-bio",
                        kb_ref="kb-chat",
                        document_key="biology.pdf",
                        page=2,
                        quote="x",
                        verified=True,
                    ),
                ],
            ),
        ],
    )
    store = CourseStore()
    try:
        store.delete(CHAT_PRACTICE_COURSE)
    except Exception:
        pass
    store.create(course)


def _seed_chat_practice_path(user_id: str) -> None:
    """A learning path on the course path with a published course item."""
    kp = KnowledgePoint(
        id=CHAT_PRACTICE_KP,
        name="Photosynthesis",
        type=KnowledgeType.CONCEPT,
        module_id=CHAT_PRACTICE_MODULE,
        course_id=CHAT_PRACTICE_COURSE,
        course_module_id=CHAT_PRACTICE_MODULE,
        course_concept_id=CHAT_PRACTICE_CONCEPT,
    )
    option_a = PendingOption(label="A", body="Glucose")
    option_b = PendingOption(label="B", body="Oxygen")
    item = PracticeItem(
        item_id=CHAT_PRACTICE_ITEM,
        knowledge_point_id=CHAT_PRACTICE_KP,
        prompt="What is the product of photosynthesis?",
        options=[option_a, option_b],
        expected_label="A",
        explanation="Photosynthesis stores energy as glucose.",
        origin="learner_approved_ai_draft",
        course_context={
            "course_id": CHAT_PRACTICE_COURSE,
            "course_revision": CHAT_PRACTICE_REVISION,
            "module_id": CHAT_PRACTICE_MODULE,
            "concept_id": CHAT_PRACTICE_CONCEPT,
        },
    )
    progress = LearningProgress(
        book_id=f"course-{CHAT_PRACTICE_COURSE}",
        name="Chat practice path",
    )
    progress.source_course_revision = CHAT_PRACTICE_REVISION
    progress.modules = [
        LearningModule(id=CHAT_PRACTICE_MODULE, name="Energy", order=1, knowledge_points=[kp])
    ]
    progress.practice_items = [item]
    with user_context(_identity(user_id, user_id)):
        LearningStore().save(progress)


def _attach(client, token: str, session_id: str, course_id: str, concept_id: str):
    return client.post(
        "/api/tutor/practice/chat-card/attach",
        json={
            "session_id": session_id,
            "course_id": course_id,
            "concept_id": concept_id,
        },
        headers=_auth(token),
    )


# ---- Tests ----

def test_tutor_practice_chat_card_attach_first(mu_isolated_root, monkeypatch, as_user):
    """First attach creates one card event and returns its identity."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_chat_practice_course()
    _seed_chat_practice_path(learner_id)

    # Establish a real chat session belonging to the learner.
    session_store = None
    from deeptutor.services.session import get_session_store

    session_id = ""
    with as_user(learner_id):
        session_store = get_session_store()
        session = asyncio_run(session_store.create_session(title="Chat practice", session_id="sess-chat-1"))
        session_id = str(session["id"])

    response = _attach(client, "learner-token", session_id, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] is True
    assert body["session_id"] == session_id
    assert isinstance(body["card_id"], str) and body["card_id"]
    assert body["context"]["course_id"] == CHAT_PRACTICE_COURSE
    assert body["context"]["concept_id"] == CHAT_PRACTICE_CONCEPT
    assert body["context"]["objective_id"] == CHAT_PRACTICE_KP
    assert body["available"] is True


def test_tutor_practice_chat_card_attach_duplicate_returns_same_card(mu_isolated_root, monkeypatch, as_user):
    """Repeating the same attach returns the existing card identity."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_chat_practice_course()
    _seed_chat_practice_path(learner_id)
    session_id = _create_chat_session(as_user, learner_id, "sess-chat-dup")

    first = _attach(client, "learner-token", session_id, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert first.status_code == 200
    card_id = first.json()["card_id"]

    second = _attach(client, "learner-token", session_id, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert second.status_code == 200
    assert second.json()["created"] is False
    assert second.json()["card_id"] == card_id

    # Only one card event was persisted.
    from deeptutor.services.session import get_session_store

    with as_user(learner_id):
        messages = asyncio_run(get_session_store().get_messages(session_id))
    card_events = [
        e
        for m in messages
        for e in (m.get("events") or [])
        if e.get("type") == "course_practice"
    ]
    assert len(card_events) == 1


def test_tutor_practice_chat_card_attach_duplicate_after_reopen(mu_isolated_root, monkeypatch, as_user):
    """Duplicate attach after the store reopens still returns one card."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_chat_practice_course()
    _seed_chat_practice_path(learner_id)
    session_id = _create_chat_session(as_user, learner_id, "sess-chat-reopen")

    first = _attach(client, "learner-token", session_id, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert first.status_code == 200
    card_id = first.json()["card_id"]

    # Reopen the store under a fresh instance (simulates a backend restart).
    from deeptutor.services.session import get_session_store

    with as_user(learner_id):
        store = get_session_store()
        _ = asyncio_run(store.get_session(session_id))

    second = _attach(client, "learner-token", session_id, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert second.status_code == 200
    assert second.json()["created"] is False
    assert second.json()["card_id"] == card_id


def test_tutor_practice_chat_card_attach_different_session_is_separate_card(
    mu_isolated_root, monkeypatch, as_user
):
    """The same concept in a different session is a separate card."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_chat_practice_course()
    _seed_chat_practice_path(learner_id)

    session_a = _create_chat_session(as_user, learner_id, "sess-chat-a")
    session_b = _create_chat_session(as_user, learner_id, "sess-chat-b")

    a = _attach(client, "learner-token", session_a, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    b = _attach(client, "learner-token", session_b, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert a.status_code == 200 and b.status_code == 200
    assert a.json()["card_id"] != b.json()["card_id"]


def test_tutor_practice_chat_card_attach_unknown_session_is_404(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    response = _attach(client, "learner-token", "no-such-session", CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert response.status_code == 404, response.text


def test_tutor_practice_chat_card_attach_unknown_course_is_404(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    session_id = _create_chat_session(as_user, learner_id, "sess-chat-nocourse")
    response = _attach(client, "learner-token", session_id, "no-such-course", CHAT_PRACTICE_CONCEPT)
    assert response.status_code == 404, response.text


def test_tutor_practice_chat_card_attach_cross_user_is_404(
    mu_isolated_root, monkeypatch, as_user
):
    """Another learner cannot attach a card to this learner's course path."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_chat_practice_course()
    _seed_chat_practice_path(learner_id)
    session_id = _create_chat_session(as_user, learner_id, "sess-chat-cross")

    response = _attach(client, "other-token", session_id, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert response.status_code == 404, response.text


def test_tutor_practice_chat_card_full_flow_start_submit_and_reload(
    mu_isolated_root, monkeypatch, as_user
):
    """Attach → persist → Start → Submit → grade → reload restores card + grade."""
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]

    with as_user(learner_id):
        _seed_chat_practice_course()
    _seed_chat_practice_path(learner_id)
    session_id = _create_chat_session(as_user, learner_id, "sess-chat-flow")

    # 1. Attach the server-originated card.
    attached = _attach(client, "learner-token", session_id, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert attached.status_code == 200, attached.text
    card_id = attached.json()["card_id"]
    assert attached.json()["created"] is True

    # 2. The card is persisted as a course_practice MessageSegment with identifiers only.
    from deeptutor.services.session import get_session_store

    with as_user(learner_id):
        messages = asyncio_run(get_session_store().get_messages(session_id))
    card_events = [
        e
        for m in messages
        for e in (m.get("events") or [])
        if e.get("type") == "course_practice"
    ]
    assert len(card_events) == 1, card_events
    payload = (card_events[0].get("metadata") or {}).get("course_practice") or {}
    assert payload["card_id"] == card_id
    assert payload["course_id"] == CHAT_PRACTICE_COURSE
    assert payload["concept_id"] == CHAT_PRACTICE_CONCEPT
    assert payload["practice_item_id"] == CHAT_PRACTICE_ITEM
    assert payload["origin"] == "server"
    # No question text, answer key, options or explanation is stored.
    for forbidden in (
        "prompt",
        "expected_answer",
        "expected_label",
        "choice_map",
        "options",
        "explanation",
    ):
        assert forbidden not in json.dumps(card_events[0]), forbidden

    # 3. Start the canonical practice interaction (reuses /practice/start).
    started = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": CHAT_PRACTICE_COURSE,
            "revision_id": str(CHAT_PRACTICE_REVISION),
            "objective_id": CHAT_PRACTICE_OBJECTIVE,
            "visual_element_id": CHAT_PRACTICE_CONCEPT,
            "visual_element_type": "concept",
        },
        headers=_auth("learner-token"),
    )
    assert started.status_code == 200, started.text
    practice_session = started.json()["session"]
    assert practice_session is not None
    practice_session_id = practice_session["session_id"]
    # The question card carries no answer key before submission.
    question = practice_session["question"]
    assert question["question_id"]
    assert len(question["options"]) >= 2
    assert "expected_answer" not in json.dumps(question)

    # 4. Submit an answer through the canonical answer route (practice.submit_answer
    #    -> LearningService.grade_interaction), within the learner's user scope.
    from deeptutor.learning import practice as practice_mod
    from deeptutor.learning.service import LearningService
    path_id = practice_session["path_id"]
    with as_user(learner_id):
        graded = practice_mod.submit_answer(
            LearningService(LearningStore()),
            path_id=path_id,
            session_id=practice_session_id,
            answer="A",
        )
    feedback = graded["feedback"]
    assert feedback["outcome"] in ("correct", "incorrect")
    # The graded result releases the key only after submission.
    assert "correct_label" in feedback

    # 5. Reload: re-attaching is idempotent and still one card.
    again = _attach(client, "learner-token", session_id, CHAT_PRACTICE_COURSE, CHAT_PRACTICE_CONCEPT)
    assert again.status_code == 200
    assert again.json()["created"] is False
    assert again.json()["card_id"] == card_id

    with as_user(learner_id):
        messages = asyncio_run(get_session_store().get_messages(session_id))
    card_events = [
        e
        for m in messages
        for e in (m.get("events") or [])
        if e.get("type") == "course_practice"
    ]
    assert len(card_events) == 1


def test_concurrent_chat_card_attach_one_card(
    mu_isolated_root, monkeypatch, as_user
):
    """Ten simultaneous identical attaches must yield exactly one card event.

    The attach endpoint looks up an existing card (``get_messages``) and then
    appends (``add_message``) in two separate store transactions, so concurrent
    requests can both observe "absent" before either appends. This test drives
    real concurrent HTTP against the attach route and asserts the dedup resolves
    to a single card.

    Runs every request in one event loop (httpx ASGI transport); the shared
    store lock serialises the per-call transactions. Under a multi-worker
    server the two-transaction boundary would be a genuine cross-process race,
    which is why the atomic ``ensure_course_practice_card`` store method is
    used by the endpoint.
    """
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    with as_user(learner_id):
        _seed_chat_practice_course()
    _seed_chat_practice_path(learner_id)
    session_id = _create_chat_session(as_user, learner_id, "sess-chat-concurrent")

    app = FastAPI()
    app.include_router(tutor_router.router, prefix="/api/tutor")

    import asyncio
    import httpx

    async def run() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:

            async def attach_one() -> httpx.Response:
                return await c.post(
                    "/api/tutor/practice/chat-card/attach",
                    json={
                        "session_id": session_id,
                        "course_id": CHAT_PRACTICE_COURSE,
                        "concept_id": CHAT_PRACTICE_CONCEPT,
                    },
                    headers=_auth("learner-token"),
                )

            return await asyncio.gather(*[attach_one() for _ in range(10)])

    responses = asyncio_run(run())

    assert all(response.status_code == 200 for response in responses), [
        (response.status_code, response.text) for response in responses
    ]
    card_ids = [response.json()["card_id"] for response in responses]
    created_flags = [response.json()["created"] for response in responses]
    # Exactly one request creates; every successful request resolves to the
    # same persisted card_id.
    assert len(set(card_ids)) == 1, card_ids
    assert created_flags.count(True) == 1, created_flags

    # Exactly one logical course_practice event is persisted.
    from deeptutor.services.session import get_session_store

    with as_user(learner_id):
        store = get_session_store()
        messages = asyncio_run(store.get_messages(session_id))
    card_events = [
        e
        for m in messages
        for e in (m.get("events") or [])
        if e.get("type") == "course_practice"
    ]
    assert len(card_events) == 1, card_events
    assert card_events[0]["metadata"]["course_practice"]["card_id"] == card_ids[0]


def test_course_practice_card_boundary_is_atomic(
    mu_isolated_root, monkeypatch, as_user
):
    """The read-then-write boundary is racy; ``ensure_course_practice_card`` is not.

    Two coroutines each read "no card", yield, then both append would store two
    cards.  That reproduces the old non-atomic boundary.  The atomic method
    (single ``BEGIN IMMEDIATE`` transaction) stores exactly one.
    """
    from deeptutor.services.session import get_session_store

    learner_id = "learner-atomic"
    import asyncio

    # Everything below runs inside the learner's user scope so the
    # user-scoped session store resolves to the same database that holds
    # the seeded course and the created chat session.
    with as_user(learner_id):
        _seed_chat_practice_course()
        event = _card_event(learner_id)
        _seed_chat_practice_path(learner_id)
        session_id = _create_chat_session(as_user, learner_id, "sess-chat-atomic")
        atomic_session_id = _create_chat_session(as_user, learner_id, "sess-chat-atomic-2")

        async def run_all() -> tuple[int, list[str], int]:
            store = get_session_store()

            async def racy_append() -> None:
                # Simulate the old non-atomic boundary: read, yield, then write.
                messages = await store.get_messages(session_id)
                already = any(
                    e.get("type") == "course_practice"
                    for m in messages
                    for e in (m.get("events") or [])
                )
                await asyncio.sleep(0)  # yield: another coroutine can append here
                if not already:
                    await store.add_message(
                        session_id,
                        "assistant",
                        "",
                        "",
                        events=[event],
                    )

            await asyncio.gather(racy_append(), racy_append())
            messages = await store.get_messages(session_id)
            racy_count = sum(
                1
                for m in messages
                for e in (m.get("events") or [])
                if e.get("type") == "course_practice"
            )

            async def atomic_attach() -> str:
                return (await store.ensure_course_practice_card(
                    atomic_session_id,
                    "course-" + CHAT_PRACTICE_COURSE,
                    CHAT_PRACTICE_ITEM,
                    event,
                ))[0]

            card_ids = await asyncio.gather(atomic_attach(), atomic_attach())
            messages = await store.get_messages(atomic_session_id)
            card_events = [
                e
                for m in messages
                for e in (m.get("events") or [])
                if e.get("type") == "course_practice"
            ]
            return racy_count, list(card_ids), len(card_events)

        racy_count, card_ids, card_event_count = asyncio_run(run_all())
        assert racy_count == 2, racy_count  # the race is demonstrated
        assert len(set(card_ids)) == 1, card_ids
        assert card_event_count == 1, card_event_count


def _card_event(learner_id: str) -> dict[str, Any]:
    from deeptutor.learning.chat_practice import build_course_practice_event
    from deeptutor.learning.course_factory.store import CourseStore
    from deeptutor.learning.models import KnowledgePoint, KnowledgeType

    course = CourseStore().load(CHAT_PRACTICE_COURSE)
    revision = course.published()
    module = revision.outline.modules[0]
    concept = module.concepts[0]
    kp = KnowledgePoint(
        id=CHAT_PRACTICE_KP,
        name="Photosynthesis",
        type=KnowledgeType.CONCEPT,
        module_id=CHAT_PRACTICE_MODULE,
        course_id=CHAT_PRACTICE_COURSE,
        course_module_id=CHAT_PRACTICE_MODULE,
        course_concept_id=CHAT_PRACTICE_CONCEPT,
    )
    practice_item = type("Item", (), {"item_id": CHAT_PRACTICE_ITEM})()
    return build_course_practice_event(
        card_id="cp-boundary",
        course=course,
        revision=revision,
        module=module,
        concept=concept,
        objective_id=CHAT_PRACTICE_OBJECTIVE,
        knowledge_point=kp,
        practice_item=practice_item,
        path_id="course-" + CHAT_PRACTICE_COURSE,
    )


def _create_chat_session(as_user, learner_id: str, session_id: str) -> str:
    from deeptutor.services.session import get_session_store

    with as_user(learner_id):
        store = get_session_store()
        session = asyncio_run(store.create_session(title="Chat practice", session_id=session_id))
        return str(session["id"])
    from deeptutor.services.session import get_session_store

    with as_user(learner_id):
        store = get_session_store()
        session = asyncio_run(store.create_session(title="Chat practice", session_id=session_id))
        return str(session["id"])


def asyncio_run(coro):
    import asyncio

    return asyncio.run(coro)
