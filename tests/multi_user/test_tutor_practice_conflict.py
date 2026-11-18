"""Phase 4.25.3 — Guided Practice cross-objective conflict policy.

The defect these tests lock down: selecting a Visual Tutor element for objective
A must never silently resume or display an unfinished practice question for
objective B on the same learning path.

Behaviour under test (``POST /api/tutor/practice/start``):

* no active practice question       -> start the selected objective;
* same objective already active      -> explicit, safe resume (``resumed`` true);
* a different objective is active    -> ``409 pending_elsewhere`` and the other
  learner-visible session is left exactly as it was;
* the active question's objective cannot be proven (blank/unknown id)
                                     -> ``409 pending_ambiguous`` (fail closed);
* a tutor question (not practice) is active
                                     -> the existing generic refusal is kept;
* the authority returns a foreign objective between the pre-flight check and the
  write                                -> ``409`` and no foreign question is
  returned (post-start identity verification).

Nothing is mocked: courses go through ``CourseStore``, paths through
``LearningStore``, and starting/resuming through ``practice.start``.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import adaptive as adaptive_router
from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import tutor as tutor_router
from deeptutor.learning.course_factory.models import (
    BookSection,
    Course,
    CourseOutline,
    CourseRevision,
    Lesson,
    LessonBlock,
    OutlineConcept,
    OutlineModule,
    OutlineObjective,
    SourcePin,
)
from deeptutor.learning.course_factory.store import CourseStore
from deeptutor.learning.models import (
    InteractionStatus,
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    MasteryInteraction,
    PendingOption,
    PendingQuestion,
    PracticeItem,
)
from deeptutor.learning.practice import start as practice_start
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.multi_user.identity import save_user
from deeptutor.multi_user.models import CurrentUser
from deeptutor.multi_user.paths import scope_for_user, user_context
from deeptutor.services.auth import TokenPayload, hash_password

COURSE_ID = "c-conflict-1"
OBJECTIVE_ID = "o_conflict"
REVISION_ID = "1"
PATH_ID = "p-conflict-1"

CONCEPT_PHOTO = "c_photo"
CONCEPT_CHLORO = "c_chloro"

KP_PHOTO = "kp-photo"
KP_CHLORO = "kp-chloro"

DIGEST = "d" * 64


def _identity(user_id: str, username: str) -> CurrentUser:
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
    return TestClient(app), {"learner": learner, "other": other}


def _auth(token: str = "learner-token") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_course() -> None:
    """One objective that declares two concepts, i.e. two selectable elements."""
    course = Course(
        id=COURSE_ID,
        title="Plant energy",
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-conflict",
                document_key="plants.pdf",
                title="Plant biology",
                source_digest=DIGEST,
                page_count=8,
            ),
        ],
        sections=[
            BookSection(
                id="s-plants",
                kb_ref="kb-conflict",
                document_key="plants.pdf",
                source_digest=DIGEST,
                title="Plants",
                level=1,
                start_page=1,
                end_page=8,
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
                    title="Plant energy",
                    modules=[
                        OutlineModule(
                            id="m1",
                            title="Plant energy",
                            order=0,
                            section_ids=["s-plants"],
                            concepts=[
                                OutlineConcept(id=CONCEPT_PHOTO, name="Photosynthesis"),
                                OutlineConcept(id=CONCEPT_CHLORO, name="Chlorophyll"),
                            ],
                            objectives=[
                                OutlineObjective(
                                    id=OBJECTIVE_ID,
                                    text="Explain how plants capture light energy",
                                    concept_ids=[CONCEPT_PHOTO, CONCEPT_CHLORO],
                                )
                            ],
                        )
                    ],
                ),
                lessons=[
                    Lesson(
                        id="l1",
                        module_id="m1",
                        title="Plant energy",
                        objectives=[OBJECTIVE_ID],
                        blocks=[
                            LessonBlock(
                                id="b-light",
                                heading="Absorb light",
                                body="Chlorophyll absorbs incoming light.",
                                evidence_ids=[],
                            ),
                        ],
                    )
                ],
            )
        ],
    )
    store = CourseStore()
    try:
        store.delete(COURSE_ID)
    except Exception:
        pass
    store.create(course)


def _seed_path(user_id: str) -> None:
    """A path with two knowledge points, each with one published question."""
    names = {KP_PHOTO: "Photosynthesis", KP_CHLORO: "Chlorophyll"}
    progress = LearningProgress(book_id=PATH_ID, name="Plant biology goal")
    progress.modules = [
        LearningModule(
            id="m1",
            name="Plant biology",
            order=0,
            knowledge_points=[
                KnowledgePoint(
                    id=kp_id,
                    name=name,
                    type=KnowledgeType.PROCEDURE,
                    module_id="m1",
                )
                for kp_id, name in names.items()
            ],
        )
    ]
    for kp_id in names:
        progress.knowledge_types[kp_id] = KnowledgeType.PROCEDURE
    progress.practice_items = [
        PracticeItem(
            item_id=f"item-{kp_id}",
            knowledge_point_id=kp_id,
            prompt=f"Which statement about {name.lower()} is correct?",
            options=[
                PendingOption(label="A", body=f"{name} stores light energy as sugar."),
                PendingOption(label="B", body=f"{name} happens only in the roots."),
                PendingOption(label="C", body=f"{name} releases minerals into the air."),
            ],
            expected_label="A",
            explanation=f"{name} is described in the lesson.",
            difficulty="easy",
        )
        for kp_id, name in names.items()
    ]
    with user_context(_identity(user_id, user_id)):
        LearningStore().save(progress)


def _start_practice(user_id: str, kp_id: str) -> dict:
    """Create a real, active ``practice:`` session on the learner's path."""
    with user_context(_identity(user_id, user_id)):
        result = practice_start(
            LearningService(LearningStore()), path_id=PATH_ID, objective_id=kp_id
        )
    assert result["session"] is not None, result
    return result["session"]


def _start_payload(element_id: str) -> dict:
    return {
        "course_id": COURSE_ID,
        "revision_id": REVISION_ID,
        "objective_id": OBJECTIVE_ID,
        "visual_element_id": element_id,
        "visual_element_type": "concept",
    }


def _post(client: TestClient, element_id: str):
    return client.post(
        "/api/tutor/practice/start", json=_start_payload(element_id), headers=_auth()
    )


@pytest.fixture()
def ready(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner_id = users["learner"]["id"]
    with as_user(learner_id):
        _seed_course()
    _seed_path(learner_id)
    return client, learner_id


# ---- No active session -----------------------------------------------------


def test_no_active_practice_starts_the_selected_objective(ready):
    client, _learner_id = ready

    response = _post(client, CONCEPT_PHOTO)

    assert response.status_code == 200, response.text
    session = response.json()["session"]
    assert session["objective"]["id"] == KP_PHOTO
    assert session["question"]["objective"]["id"] == KP_PHOTO
    assert session["status"] == "awaiting_answer"
    assert not session.get("resumed")


# ---- Same objective: explicit resume --------------------------------------


def test_same_objective_resumes_the_same_question_explicitly(ready):
    client, _learner_id = ready

    first = _post(client, CONCEPT_PHOTO)
    assert first.status_code == 200, first.text
    first_session = first.json()["session"]

    second = _post(client, CONCEPT_PHOTO)
    assert second.status_code == 200, second.text
    resumed = second.json()["session"]

    assert resumed["resumed"] is True
    assert resumed["session_id"] == first_session["session_id"]
    assert resumed["question"]["question_id"] == first_session["question"]["question_id"]
    assert resumed["objective"]["id"] == KP_PHOTO


# ---- Different objective: stable conflict, nothing leaks ------------------


def test_different_objective_is_pending_elsewhere_and_shows_no_question(ready):
    client, learner_id = ready

    started = _post(client, CONCEPT_PHOTO)
    assert started.status_code == 200, started.text
    photo_session = started.json()["session"]

    conflict = _post(client, CONCEPT_CHLORO)
    assert conflict.status_code == 409, conflict.text
    detail = conflict.json()["detail"]
    assert detail["code"] == "pending_elsewhere"
    assert detail["active_objective"] == {"id": KP_PHOTO, "name": "Photosynthesis"}
    assert detail["selected_objective"] == {"id": KP_CHLORO, "name": "Chlorophyll"}
    # A conflict names objectives; it never carries a question or answer key.
    assert "session" not in conflict.json()
    serialized = conflict.text
    for forbidden in ("expected_answer", "explanation", "question_id", "options"):
        assert forbidden not in serialized, forbidden

    # The learner-visible session is untouched and still resumable.
    resumed = _post(client, CONCEPT_PHOTO)
    assert resumed.status_code == 200, resumed.text
    body = resumed.json()["session"]
    assert body["session_id"] == photo_session["session_id"]
    assert body["question"]["question_id"] == photo_session["question"]["question_id"]
    assert body["objective"]["id"] == KP_PHOTO
    assert body["status"] == "awaiting_answer"

    # Exactly one active interaction remains on the path.
    with user_context(_identity(learner_id, learner_id)):
        active = LearningStore().get_active_interaction(PATH_ID)
    assert active is not None
    assert active.question.knowledge_point_id == KP_PHOTO


def test_conflict_survives_reopening_the_store(ready):
    client, learner_id = ready
    assert _post(client, CONCEPT_PHOTO).status_code == 200
    assert _post(client, CONCEPT_CHLORO).status_code == 409

    with user_context(_identity(learner_id, learner_id)):
        store = LearningStore()
        active = store.get_active_interaction(PATH_ID)
        interactions = store.list_interactions(PATH_ID)
    assert active is not None
    assert active.question.knowledge_point_id == KP_PHOTO
    assert len(interactions) == 1


# ---- Ambiguous active identity: fail closed -------------------------------


@pytest.mark.parametrize("kp_id", ["", "kp-not-in-this-path"])
def test_unprovable_active_objective_is_pending_ambiguous(ready, kp_id):
    client, learner_id = ready

    ghost = MasteryInteraction(
        interaction_id="q-ghost",
        path_id=PATH_ID,
        question=PendingQuestion(
            question_id="q-ghost",
            knowledge_point_id=kp_id,
            module_id="m1",
            prompt="Which statement is correct?",
            question_type="choice",
            expected_answer="A",
            options=[
                PendingOption(label="A", body="One"),
                PendingOption(label="B", body="Two"),
            ],
        ),
        status=InteractionStatus.REGISTERED,
        session_id="practice:ghost",
    )
    with user_context(_identity(learner_id, learner_id)):
        with LearningStore().transaction(PATH_ID) as tx:
            tx.put_interaction(ghost)

    response = _post(client, CONCEPT_PHOTO)

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "pending_ambiguous"
    assert detail["selected_objective"] == {"id": KP_PHOTO, "name": "Photosynthesis"}
    assert "active_objective" not in detail
    assert "question_id" not in response.text

    # The unprovable interaction is left exactly as it was.
    with user_context(_identity(learner_id, learner_id)):
        active = LearningStore().get_active_interaction(PATH_ID)
    assert active is not None
    assert active.interaction_id == "q-ghost"
    assert active.status == InteractionStatus.REGISTERED


def test_tutor_question_on_the_path_keeps_the_generic_refusal(ready):
    """A waiting tutor question is not a practice conflict; the old contract holds."""
    client, learner_id = ready

    tutor_question = MasteryInteraction(
        interaction_id="q-tutor",
        path_id=PATH_ID,
        question=PendingQuestion(
            question_id="q-tutor",
            knowledge_point_id=KP_PHOTO,
            module_id="m1",
            prompt="Explain photosynthesis.",
            question_type="free_text",
        ),
        status=InteractionStatus.REGISTERED,
        session_id="s-chat-1",
    )
    with user_context(_identity(learner_id, learner_id)):
        with LearningStore().transaction(PATH_ID) as tx:
            tx.put_interaction(tutor_question)

    response = _post(client, CONCEPT_PHOTO)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "practice_conflict"


# ---- Post-start verification (race window) --------------------------------


def test_post_start_foreign_objective_is_refused_and_not_returned(ready, monkeypatch):
    """If the authority resumes another objective after the pre-check, refuse."""
    client, _learner_id = ready

    def foreign_start(service, *, path_id="", objective_id="", **_kwargs):
        progress = service.store.load(path_id)
        from deeptutor.learning.practice import _session_fields

        interaction = service.store.get_active_interaction(path_id)
        if interaction is None:
            foreign = MasteryInteraction(
                interaction_id="q-foreign",
                path_id=path_id,
                question=PendingQuestion(
                    question_id="q-foreign",
                    knowledge_point_id=KP_CHLORO,
                    module_id="m1",
                    prompt="A question for a different objective",
                    question_type="choice",
                    expected_answer="A",
                    options=[
                        PendingOption(label="A", body="One"),
                        PendingOption(label="B", body="Two"),
                    ],
                ),
                status=InteractionStatus.REGISTERED,
                session_id="practice:foreign",
            )
            with service.store.transaction(path_id) as tx:
                tx.put_interaction(foreign)
            interaction = foreign
        return {"session": {**_session_fields(progress, interaction), "resumed": True}}

    monkeypatch.setattr(tutor_router, "practice_start", foreign_start)

    response = _post(client, CONCEPT_PHOTO)

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "pending_elsewhere"
    assert detail["active_objective"]["id"] == KP_CHLORO
    assert detail["selected_objective"]["id"] == KP_PHOTO
    # The foreign question text never reaches the client.
    assert "A question for a different objective" not in response.text


# ---- Concurrency ----------------------------------------------------------


def test_concurrent_starts_for_different_objectives_never_cross(ready):
    """Two objectives started together: at most one wins, and no answer crosses."""
    client, learner_id = ready

    def call(element_id: str):
        return element_id, client.post(
            "/api/tutor/practice/start", json=_start_payload(element_id), headers=_auth()
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(call, [CONCEPT_PHOTO, CONCEPT_CHLORO]))

    successes = []
    conflicts = []
    for element_id, response in results:
        assert response.status_code in (200, 409), response.text
        if response.status_code == 200:
            successes.append((element_id, response.json()["session"]))
        else:
            conflicts.append((element_id, response.json()["detail"]))

    # Whatever the interleaving, a 200 may only carry the objective that was asked
    # for; a caller must never receive the other objective's question.
    expected = {CONCEPT_PHOTO: KP_PHOTO, CONCEPT_CHLORO: KP_CHLORO}
    for element_id, session in successes:
        assert session["objective"]["id"] == expected[element_id]
        assert session["question"]["objective"]["id"] == expected[element_id]

    # Two different objectives cannot both become the active question.
    active_ids = {session["objective"]["id"] for _element, session in successes}
    assert len(active_ids) <= 1

    with user_context(_identity(learner_id, learner_id)):
        active = LearningStore().get_active_interaction(PATH_ID)
        interactions = LearningStore().list_interactions(PATH_ID)
    assert active is not None
    assert len([i for i in interactions if i.status != InteractionStatus.ABANDONED]) == 1
    if successes:
        assert active.question.knowledge_point_id == successes[0][1]["objective"]["id"]
    for _element, detail in conflicts:
        assert detail["code"] in ("pending_elsewhere", "pending_ambiguous")
