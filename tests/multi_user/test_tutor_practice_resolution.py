"""Phase 4.25.1 — Guided Practice acceptance: resolver, disclosure, lifecycle.

These tests close the gaps the Phase 4.25 report left open. They exercise the
real ``POST /api/tutor/practice/start`` route over the real ``CourseStore`` and
``LearningStore`` (nothing is mocked except token decoding), and assert:

* each visual element type resolves only inside the requested objective;
* forged / out-of-objective elements and unsupported types fail closed;
* a concept matching more than one knowledge point is refused (409), not
  resolved by whichever path sorted first;
* the practice-start HTTP response carries no answer key;
* starting practice writes no assessment, mastery or review state;
* the answer lifecycle grades through the existing service, is idempotent on
  replay, and never re-grades a finalised question into a second attempt.
"""

from __future__ import annotations

import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import tutor as tutor_router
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
    SourcePin,
)
from deeptutor.learning.course_factory.store import CourseStore
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
)
from deeptutor.learning.practice import submit_answer
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.multi_user.identity import save_user
from deeptutor.multi_user.models import CurrentUser
from deeptutor.multi_user.paths import scope_for_user, user_context
from deeptutor.services.auth import TokenPayload, hash_password

COURSE_ID = "c-accept-1"
REVISION_ID = "1"
OBJECTIVE_A = "o_compare"
OBJECTIVE_B = "o_transport"
CONCEPT_PHOTO = "c_photo"
CONCEPT_RESP = "c_resp"
CONCEPT_STOMATA = "c_stomata"
PATH_ID = "p-accept-1"
DIGEST = "c" * 64

#: Field names that would disclose the answer key before grading. The list is
#: intentionally broad: any of these present in a pre-answer payload is a leak.
FORBIDDEN_BEFORE_GRADING = {
    "expected_answer",
    "correct_answer",
    "correct_label",
    "correct_body",
    "correct_option",
    "answer_key",
    "is_correct",
    "explanation",
    "graded",
}


def _identity(user_id: str) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        username=user_id,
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
    return TestClient(app), {"learner": learner, "other": other}


def _auth(token: str = "learner-token") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_course(*, duplicate_step_label: bool = False) -> None:
    blocks = [
        LessonBlock(
            id="b_light",
            heading="Light requirement",
            body="Whether the process needs light.",
            evidence_ids=[],
        )
    ]
    if duplicate_step_label:
        blocks.append(
            LessonBlock(
                id="b_light_again",
                heading="Light requirement",
                body="Repeated heading in the same lesson.",
                evidence_ids=[],
            )
        )
    course = Course(
        id=COURSE_ID,
        title="Plant energy",
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-accept",
                document_key="plants.pdf",
                title="Plants",
                source_digest=DIGEST,
                page_count=4,
            )
        ],
        sections=[
            BookSection(
                id="s-energy",
                kb_ref="kb-accept",
                document_key="plants.pdf",
                source_digest=DIGEST,
                title="Energy",
                level=1,
                start_page=1,
                end_page=4,
                confidence="high",
                structure_revision=1,
            )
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
                            section_ids=["s-energy"],
                            concepts=[
                                OutlineConcept(id=CONCEPT_PHOTO, name="Photosynthesis"),
                                OutlineConcept(id=CONCEPT_RESP, name="Cellular Respiration"),
                                OutlineConcept(id=CONCEPT_STOMATA, name="Stomata"),
                            ],
                            objectives=[
                                # Objective A owns only photosynthesis.
                                OutlineObjective(
                                    id=OBJECTIVE_A,
                                    text="Explain photosynthesis",
                                    concept_ids=[CONCEPT_PHOTO],
                                ),
                                # Objective B owns the other two concepts.
                                OutlineObjective(
                                    id=OBJECTIVE_B,
                                    text="Compare respiration and stomata",
                                    concept_ids=[CONCEPT_RESP, CONCEPT_STOMATA],
                                ),
                            ],
                        )
                    ],
                ),
                lessons=[
                    Lesson(
                        id="l1",
                        module_id="m1",
                        title="Plant energy",
                        objectives=[OBJECTIVE_A],
                        blocks=blocks,
                    ),
                    Lesson(
                        id="l2",
                        module_id="m1",
                        title="Gas exchange",
                        objectives=[OBJECTIVE_B],
                        blocks=[
                            LessonBlock(
                                id="b_stomata",
                                heading="Guard cells",
                                body="How stomata open.",
                                evidence_ids=[],
                            )
                        ],
                    ),
                ],
                evidence=[
                    Evidence(
                        id="ev-plants",
                        kb_ref="kb-accept",
                        document_key="plants.pdf",
                        page=1,
                        quote="x",
                        verified=True,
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


def _seed_path(user_id: str, path_id: str, kps: list[tuple[str, str]]) -> None:
    progress = LearningProgress(book_id=path_id, name=f"Path {path_id}")
    points = []
    for kp_id, name in kps:
        points.append(
            KnowledgePoint(id=kp_id, name=name, type=KnowledgeType.PROCEDURE, module_id="m1")
        )
        progress.knowledge_types[kp_id] = KnowledgeType.PROCEDURE
    progress.modules = [LearningModule(id="m1", name="Plant energy", order=1, knowledge_points=points)]
    with user_context(_identity(user_id)):
        LearningStore().save(progress)


def _seed_graded_question(user_id: str, path_id: str, kp_id: str) -> None:
    """One graded choice question, so the objective has a usable practice item."""

    from deeptutor.learning.models import PendingOption, PendingQuestion
    from deeptutor.learning.scheduler import SpacedRepetitionScheduler

    pending = PendingQuestion(
        question_id=f"q-{kp_id}",
        knowledge_point_id=kp_id,
        module_id="m1",
        prompt="What does photosynthesis produce?",
        question_type="choice",
        expected_answer="A",
        options=[
            PendingOption(label="A", body="Glucose"),
            PendingOption(label="B", body="Nitrogen"),
            PendingOption(label="C", body="Salt"),
        ],
        explanation="Photosynthesis stores energy as glucose.",
        difficulty="medium",
    )
    with user_context(_identity(user_id)):
        service = LearningService(LearningStore())
        service.register_question(path_id, pending, session_id="seed", turn_id="seed")
        service.grade_interaction(
            path_id,
            answer="A",
            question_id=pending.question_id,
            scheduler=SpacedRepetitionScheduler(),
            session_id="seed",
        )


def _start(client, **overrides):
    body = {
        "course_id": COURSE_ID,
        "revision_id": REVISION_ID,
        "objective_id": OBJECTIVE_A,
        "visual_element_id": CONCEPT_PHOTO,
        "visual_element_type": "concept",
    }
    body.update(overrides)
    return client.post("/api/tutor/practice/start", json=body, headers=_auth())


def _keys(value) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            found.add(str(key))
            found |= _keys(item)
    elif isinstance(value, list):
        for item in value:
            found |= _keys(item)
    return found


# ---- Element resolution ---------------------------------------------------


def test_concept_node_resolves_to_its_own_objective(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    response = _start(client)
    assert response.status_code == 200, response.text
    assert response.json()["session"]["objective"]["id"] == "kp-photo"


def test_concept_from_another_objective_is_refused(mu_isolated_root, monkeypatch, as_user):
    """A module concept that this objective does not own must not resolve."""

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-resp", "Cellular Respiration")])
    _seed_graded_question(learner, PATH_ID, "kp-resp")

    response = _start(client, visual_element_id=CONCEPT_RESP)
    assert response.status_code == 404, response.text


def test_forged_concept_id_is_refused(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    response = _start(client, visual_element_id="made-up-concept")
    assert response.status_code == 404, response.text


def test_step_label_resolves_through_the_authoritative_flow(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-light", "Light requirement")])
    _seed_graded_question(learner, PATH_ID, "kp-light")

    response = _start(
        client, visual_element_id="Light requirement", visual_element_type="step"
    )
    assert response.status_code == 200, response.text
    assert response.json()["session"]["objective"]["id"] == "kp-light"


def test_forged_step_label_is_refused(mu_isolated_root, monkeypatch, as_user):
    """A step label the objective's flow never displays cannot resolve."""

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-light", "Light requirement")])
    _seed_graded_question(learner, PATH_ID, "kp-light")

    response = _start(client, visual_element_id="Inject the payload", visual_element_type="step")
    assert response.status_code == 404, response.text


def test_step_from_another_objective_is_refused(mu_isolated_root, monkeypatch, as_user):
    """A real step of a different objective must not cross the objective line."""

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-guard", "Guard cells")])
    _seed_graded_question(learner, PATH_ID, "kp-guard")

    response = _start(client, visual_element_id="Guard cells", visual_element_type="step")
    assert response.status_code == 404, response.text


def test_duplicate_step_label_is_ambiguous(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course(duplicate_step_label=True)
    _seed_path(learner, PATH_ID, [("kp-light", "Light requirement")])
    _seed_graded_question(learner, PATH_ID, "kp-light")

    response = _start(
        client, visual_element_id="Light requirement", visual_element_type="step"
    )
    assert response.status_code == 409, response.text
    assert "ambiguous" in response.json()["detail"].lower()


def test_comparison_entity_without_a_supported_cell_is_refused(
    mu_isolated_root, monkeypatch, as_user
):
    """No retrieval evidence means no resolvable cell, so practice fails closed.

    The course's pinned source has no indexed chunks, so the server-authoritative
    matrix contains no populated cell for this entity. The endpoint must refuse
    rather than fall back to the concept's name.
    """

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    response = _start(client, visual_element_id=CONCEPT_PHOTO, visual_element_type="entity")
    assert response.status_code in (409, 404), response.text
    assert "session" not in response.json()


def test_unsupported_element_type_is_rejected(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])

    response = _start(client, visual_element_type="citation")
    assert response.status_code == 422, response.text


def test_unexpected_request_field_is_rejected(mu_isolated_root, monkeypatch, as_user):
    """A client cannot smuggle mastery, answers or objective claims."""

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])

    response = _start(client, expected_answer="A")
    assert response.status_code == 422, response.text


def test_unauthenticated_start_is_rejected(mu_isolated_root, monkeypatch):
    client, _users = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/practice/start",
        json={
            "course_id": COURSE_ID,
            "revision_id": REVISION_ID,
            "objective_id": OBJECTIVE_A,
            "visual_element_id": CONCEPT_PHOTO,
            "visual_element_type": "concept",
        },
    )
    assert response.status_code in (401, 403), response.text


# ---- Ambiguous knowledge point matching ----------------------------------


def test_concept_name_in_two_paths_is_ambiguous(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])
    _seed_path(learner, "p-accept-2", [("kp-photo-2", "Photosynthesis")])
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    response = _start(client)
    assert response.status_code == 409, response.text
    assert "more than one" in response.json()["detail"]


def test_duplicate_names_within_one_path_are_ambiguous(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(
        learner,
        PATH_ID,
        [("kp-photo", "Photosynthesis"), ("kp-photo-dup", "Photosynthesis")],
    )
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    response = _start(client)
    assert response.status_code == 409, response.text


def test_similar_but_unequal_name_does_not_match(mu_isolated_root, monkeypatch, as_user):
    """Matching is exact: no fuzzy or case-folded candidate is ever selected."""

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis ")])

    response = _start(client)
    assert response.status_code == 404, response.text


# ---- Answer-key non-disclosure and read-only boundary ---------------------


def test_practice_start_response_discloses_no_answer_key(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    response = _start(client)
    assert response.status_code == 200, response.text
    body = response.json()

    leaked = _keys(body) & FORBIDDEN_BEFORE_GRADING
    assert not leaked, f"answer key fields leaked before grading: {sorted(leaked)}"

    question = body["session"]["question"]
    assert question["prompt"]
    assert len(question["options"]) == 3
    # No graded result travels with an open question.
    assert "feedback" not in body["session"]


def test_starting_practice_writes_no_learning_state(mu_isolated_root, monkeypatch, as_user):
    """Opening a question card is session preparation, not learning evidence."""

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    with user_context(_identity(learner)):
        before = LearningStore().load(PATH_ID)

    response = _start(client)
    assert response.status_code == 200, response.text

    with user_context(_identity(learner)):
        after = LearningStore().load(PATH_ID)

    assert after is not None and before is not None
    assert len(after.quiz_attempts) == len(before.quiz_attempts)
    assert after.mastery_levels == before.mastery_levels
    assert after.repetition_states == before.repetition_states
    assert after.learning_evidence == before.learning_evidence


# ---- Full answer lifecycle ------------------------------------------------


def test_answer_grades_once_and_replay_is_immutable(mu_isolated_root, monkeypatch, as_user):
    """Successful/incorrect/replay/conflicting submission over one session."""

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    started = _start(client)
    assert started.status_code == 200, started.text
    session = started.json()["session"]
    session_id = session["session_id"]
    # The expected answer is not available before grading, so submit blind.
    chosen = session["question"]["options"][0]["label"]

    with user_context(_identity(learner)):
        service = LearningService(LearningStore())
        first = submit_answer(
            service, path_id=PATH_ID, session_id=session_id, answer=chosen
        )
        first_feedback = first["feedback"]
        assert first_feedback["outcome"] in ("correct", "incorrect")
        assert first_feedback["correct_label"]
        assert first_feedback["explanation"]
        assert first_feedback["replayed"] is False
        assert first_feedback["mastery"]["attempts"] == 2  # seeded attempt + this one
        assert first_feedback["review"]["next_review_at"] is not None

        progress = LearningStore().load(PATH_ID)
        assert progress is not None
        attempts = [a for a in progress.quiz_attempts if a.knowledge_point_id == "kp-photo"]
        assert len(attempts) == 2

        # Duplicate submission of the same answer: stored result, no new attempt.
        replay = submit_answer(
            service, path_id=PATH_ID, session_id=session_id, answer=chosen
        )
        assert replay["feedback"]["replayed"] is True
        assert replay["feedback"]["outcome"] == first_feedback["outcome"]
        assert replay["feedback"]["mastery"]["attempts"] == 2

        # Conflicting retry: the committed result is immutable.
        other = next(
            option["label"] for option in session["question"]["options"] if option["label"] != chosen
        )
        conflicting = submit_answer(
            service, path_id=PATH_ID, session_id=session_id, answer=other
        )
        assert conflicting["feedback"]["outcome"] == first_feedback["outcome"]
        assert conflicting["feedback"]["correct_label"] == first_feedback["correct_label"]
        assert conflicting["feedback"]["learner_label"] == first_feedback["learner_label"]

    with user_context(_identity(learner)):
        reloaded = LearningStore().load(PATH_ID)
    assert reloaded is not None
    assert [
        a for a in reloaded.quiz_attempts if a.knowledge_point_id == "kp-photo"
    ].__len__() == 2


def test_answer_route_rejects_another_learners_session(mu_isolated_root, monkeypatch, as_user):
    """Another account cannot grade a session it does not own."""

    client, users = _client(mu_isolated_root, monkeypatch)
    learner = users["learner"]["id"]
    other = users["other"]["id"]
    with as_user(learner):
        _seed_course()
    _seed_path(learner, PATH_ID, [("kp-photo", "Photosynthesis")])
    _seed_graded_question(learner, PATH_ID, "kp-photo")

    started = _start(client)
    assert started.status_code == 200, started.text
    session_id = started.json()["session"]["session_id"]

    from deeptutor.learning.practice import PracticeNotFound

    with user_context(_identity(other)):
        service = LearningService(LearningStore())
        try:
            submit_answer(service, path_id=PATH_ID, session_id=session_id, answer="A")
        except PracticeNotFound:
            pass
        else:  # pragma: no cover - the only acceptable outcome is a refusal
            raise AssertionError("another learner's session was graded")

    with user_context(_identity(learner)):
        progress = LearningStore().load(PATH_ID)
    assert progress is not None
    # The seeded question is the only graded attempt: nothing crossed users.
    assert len([a for a in progress.quiz_attempts if not a.voided]) == 1
