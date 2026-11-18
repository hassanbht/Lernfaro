"""Genuine Adaptive Learning -> Visual Tutor evidence integration.

These tests exercise the path a learner actually takes, at the level the browser
depends on but with a deterministic fixture:

1. a persisted course with a published revision, a real objective, a pinned
   source, a persisted source chunk and the section association that makes the
   chunk eligible for that objective;
2. ``/context`` returning the objective's concepts and the chunk ids retrieval
   found for them;
3. ``/visual`` building the spec from that context and attaching citation
   metadata resolved from the persisted chunk;
4. the authoritative learner state (mastery paths, quiz attempts, repetition
   state, review queue) being byte-for-byte unchanged by either call.

Nothing is mocked: the course and chunks go through ``CourseStore``, retrieval
goes through ``retrieval.retrieve``, and the only synthetic things are the
account and the documents.
"""

from __future__ import annotations

import json
import time
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _identity(user_id: str, username: str):
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user

    return CurrentUser(
        id=user_id,
        username=username,
        role="user",
        scope=scope_for_user(user_id, is_admin=False),
    )


def _client(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers import adaptive as adaptive_router
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.api.routers import tutor as tutor_router
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import TokenPayload, hash_password

    save_user("root", hash_password("root-password"), role="admin")
    learner = save_user("learner", hash_password("learner-password"), preset="learner")
    second = save_user("learner2", hash_password("learner2-password"), preset="learner")
    tokens = {
        "learner-token": TokenPayload(username="learner", role="user", user_id=learner["id"]),
        "second-token": TokenPayload(username="learner2", role="user", user_id=second["id"]),
    }
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))

    app = FastAPI()
    app.include_router(tutor_router.router, prefix="/api/tutor")
    app.include_router(adaptive_router.router, prefix="/api/adaptive")
    return TestClient(app), {"learner": learner, "second": second}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


DIGEST = "a" * 64
DOCUMENT_TITLE = "Plant Energy Systems"
SECTION_TITLE = "Light Reactions"
CHUNK_ID = "chunk:light-reactions-0"
CHUNK_TEXT = (
    "Photosynthesis converts light energy into chemical energy. Chlorophyll "
    "absorbs light, and the plant stores the resulting energy as sugar."
)
OTHER_CHUNK_ID = "chunk:appendix-0"
OTHER_CHUNK_TEXT = "Appendix: printing history and cover design notes."


def _seed_course(course_id: str = "c-evidence-1", *, publish: bool = True):
    """A persisted course whose objective ``o1`` has real retrievable evidence."""
    from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION
    from deeptutor.learning.course_factory.models import (
        BookSection,
        Course,
        CourseOutline,
        CourseRevision,
        OutlineConcept,
        OutlineModule,
        OutlineObjective,
        PageSpan,
        SourceChunk,
        SourcePin,
    )
    from deeptutor.learning.course_factory.store import CourseStore

    course = Course(
        id=course_id,
        title="Plant Energy",
        state="published" if publish else "ready_for_publication",
        sources=[
            SourcePin(
                kb_ref="kb-plants",
                document_key="plants.pdf",
                title=DOCUMENT_TITLE,
                source_digest=DIGEST,
                page_count=12,
            )
        ],
        documents=[],
        sections=[
            BookSection(
                id="s-light",
                kb_ref="kb-plants",
                document_key="plants.pdf",
                source_digest=DIGEST,
                title=SECTION_TITLE,
                level=1,
                start_page=1,
                end_page=6,
                confidence="high",
                structure_revision=1,
            ),
            BookSection(
                id="s-appendix",
                kb_ref="kb-plants",
                document_key="plants.pdf",
                source_digest=DIGEST,
                title="Appendix",
                level=1,
                start_page=7,
                end_page=12,
                confidence="low",
                structure_revision=1,
            ),
        ],
        structure_revision=1,
        structure_state="approved",
        current_revision=1,
        published_revision=1 if publish else 0,
        revisions=[
            CourseRevision(
                number=1,
                state="published" if publish else "approved",
                outline=CourseOutline(
                    title="Plant Energy",
                    modules=[
                        OutlineModule(
                            id="m1",
                            title="Energy in plants",
                            order=0,
                            section_ids=["s-light"],
                            concepts=[
                                OutlineConcept(id="c_light", name="Photosynthesis"),
                                OutlineConcept(id="c_pigment", name="Pigment chromatography"),
                            ],
                            objectives=[
                                OutlineObjective(
                                    id="o1",
                                    text="Explain how photosynthesis stores light energy",
                                    concept_ids=["c_light"],
                                ),
                                OutlineObjective(
                                    id="o2",
                                    text="Describe the history of the printing press",
                                    concept_ids=["c_pigment"],
                                ),
                            ],
                        )
                    ],
                ),
            )
        ],
    )
    store = CourseStore()
    store.create(course)
    store.put_chunks(
        [
            SourceChunk(
                id=CHUNK_ID,
                kb_ref="kb-plants",
                document_key="plants.pdf",
                source_digest=DIGEST,
                section_id="s-light",
                ordinal=0,
                pages=[2, 3],
                spans=[
                    PageSpan(page=2, start=0, end=70),
                    PageSpan(page=3, start=70, end=len(CHUNK_TEXT)),
                ],
                chars=len(CHUNK_TEXT),
                text=CHUNK_TEXT,
            ),
            SourceChunk(
                id=OTHER_CHUNK_ID,
                kb_ref="kb-plants",
                document_key="plants.pdf",
                source_digest=DIGEST,
                section_id="s-appendix",
                ordinal=0,
                pages=[9],
                spans=[PageSpan(page=9, start=0, end=len(OTHER_CHUNK_TEXT))],
                chars=len(OTHER_CHUNK_TEXT),
                text=OTHER_CHUNK_TEXT,
            ),
        ],
        chunker_version=CHUNKER_VERSION,
        extraction_fingerprint="fixture-fp",
        structure_revision=1,
    )
    return course


def _seed_learning_state(path_id: str = "path-evidence-1") -> None:
    """One mastery path with the authoritative records a learner already has."""
    from deeptutor.learning.models import (
        KnowledgePoint,
        LearningModule,
        LearningProgress,
        QuizAttempt,
        RepetitionState,
        ReviewTask,
    )
    from deeptutor.learning.storage import LearningStore

    now = time.time()
    state = RepetitionState(next_review_at=now + 86_400, interval_index=2)
    progress = LearningProgress(
        book_id=path_id,
        name="Plant energy goal",
        modules=[
            LearningModule(
                id="m1",
                name="Energy in plants",
                order=0,
                knowledge_points=[
                    KnowledgePoint(
                        id="kp1", name="Photosynthesis", type="memory", module_id="m1"
                    )
                ],
            )
        ],
        current_module_id="m1",
        mastery_levels={"kp1": 0.42},
        quiz_attempts=[
            QuizAttempt(
                question_id="q1",
                knowledge_point_id="kp1",
                module_id="m1",
                is_correct=True,
                mastery_estimate=0.42,
                timestamp=now,
            )
        ],
        repetition_states={"kp1": state},
        review_queue=[
            ReviewTask(
                id="review-1",
                knowledge_point_id="kp1",
                knowledge_type="memory",
                due_at=now + 86_400,
                priority=0,
                state=state,
            )
        ],
    )
    LearningStore().save(progress)


def _snapshot() -> dict:
    """Canonical snapshot of this learner's authoritative learning state."""
    from deeptutor.learning.course_factory.store import CourseStore
    from deeptutor.learning.storage import LearningStore

    learning = LearningStore()
    paths: dict[str, dict] = {}
    for path_id in learning.list_all():
        progress = learning.load(path_id)
        if progress is None:
            continue
        paths[path_id] = json.loads(progress.model_dump_json())
    courses = CourseStore().list_courses()
    return {
        "paths": paths,
        "course_versions": {course.id: course.version for course in courses},
        "course_sections": {course.id: len(course.sections) for course in courses},
    }


# ---- Retrieval is the authority on evidence -------------------------------


def test_context_returns_objective_evidence_from_real_retrieval(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c-evidence-1", "revision_id": "1", "objective_id": "o1"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    ctx = response.json()["context"]

    # The objective's own statement and concepts, not a client claim.
    assert ctx["objective_text"] == "Explain how photosynthesis stores light energy"
    assert ctx["objective_ids"] == ["o1"]
    assert [c["name"] for c in ctx["concepts"]] == ["Photosynthesis"]
    assert ctx["concepts"][0]["evidence_refs"][:1] == [CHUNK_ID]
    assert ctx["evidence_refs"][:1] == [CHUNK_ID]
    # Opaque ids only: no chunk text and no private paths in the context.
    assert CHUNK_TEXT not in response.text
    assert "plants.pdf" not in json.dumps(ctx["concepts"])

    # Independently re-run retrieval and require the same answer: the context is
    # not a bespoke query, it is the existing retrieval path.
    from deeptutor.learning.course_factory.retrieval import retrieve
    from deeptutor.learning.course_factory.store import CourseStore

    with as_user(users["learner"]["id"]):
        course = CourseStore().load("c-evidence-1")
        pack = retrieve(
            CourseStore(),
            pins=course.sources,
            sections=[s for s in course.sections if s.id == "s-light"],
            query="Explain how photosynthesis stores light energy",
        )
    assert CHUNK_ID in pack.chunk_ids
    assert set(ctx["evidence_refs"]).issubset(set(pack.chunk_ids))


def test_visual_built_from_context_cites_persisted_chunk(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    ctx_response = client.post(
        "/api/tutor/context",
        json={"course_id": "c-evidence-1", "revision_id": "1", "objective_id": "o1"},
        headers=_auth("learner-token"),
    )
    assert ctx_response.status_code == 200
    ctx = ctx_response.json()["context"]

    # Exactly what the browser sends after loading the objective context.
    payload = {
        "course_id": "c-evidence-1",
        "revision_id": "1",
        "objective_id": "o1",
        "visual_type": "concept_map",
        "title": ctx["objective_text"][:120],
        "concepts": [
            {"id": c["id"], "label": c["name"], "evidence_refs": c["evidence_refs"]}
            for c in ctx["concepts"]
        ],
        "evidence_refs": ctx["evidence_refs"],
    }
    response = client.post(
        "/api/tutor/visual", json=payload, headers=_auth("learner-token")
    )
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "concept_map"
    assert [node["label"] for node in visual["nodes"]] == ["Photosynthesis"]

    citation = visual["nodes"][0]["citation"]
    assert citation["chunk_id"] == CHUNK_ID
    assert citation["document_title"] == DOCUMENT_TITLE
    assert citation["document_key"] == "plants.pdf"
    assert citation["source_digest"] == DIGEST
    assert citation["section_title"] == SECTION_TITLE
    assert citation["page"] in (2, 3)
    # A citation names where a claim came from; it never carries the claim.
    assert "text" not in citation and "quote" not in citation
    assert CHUNK_TEXT not in response.text

    # The chunk the citation names is really persisted in this account's store.
    from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION
    from deeptutor.learning.course_factory.store import CourseStore

    with as_user(users["learner"]["id"]):
        persisted = CourseStore().chunks_for_source(
            kb_ref="kb-plants",
            document_key="plants.pdf",
            source_digest=DIGEST,
            chunker_version=CHUNKER_VERSION,
        )
    assert CHUNK_ID in {chunk.id for chunk in persisted}


def test_objective_without_evidence_reports_no_citation(
    mu_isolated_root, monkeypatch, as_user
):
    """An objective with no supporting passage must not borrow a neighbour's."""
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    ctx_response = client.post(
        "/api/tutor/context",
        json={"course_id": "c-evidence-1", "revision_id": "1", "objective_id": "o2"},
        headers=_auth("learner-token"),
    )
    assert ctx_response.status_code == 200
    ctx = ctx_response.json()["context"]
    assert ctx["evidence_refs"] == []
    assert ctx["concepts"][0]["evidence_refs"] == []

    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": "c-evidence-1",
            "revision_id": "1",
            "objective_id": "o2",
            "visual_type": "concept_map",
            "title": ctx["objective_text"][:120],
            "concepts": [
                {"id": c["id"], "label": c["name"], "evidence_refs": c["evidence_refs"]}
                for c in ctx["concepts"]
            ],
            "evidence_refs": ctx["evidence_refs"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    nodes = response.json()["visual"]["nodes"]
    assert [node["label"] for node in nodes] == ["Pigment chromatography"]
    assert nodes[0]["evidence_refs"] == []
    assert nodes[0].get("citation") is None


# ---- Read-only learner state ---------------------------------------------


def test_tutor_calls_leave_authoritative_learner_state_untouched(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
        _seed_learning_state()
        before = _snapshot()

    # The snapshot must actually contain learner state, or "unchanged" is empty.
    assert "path-evidence-1" in before["paths"]
    assert before["paths"]["path-evidence-1"]["mastery_levels"] == {"kp1": 0.42}
    assert len(before["paths"]["path-evidence-1"]["quiz_attempts"]) == 1
    assert len(before["paths"]["path-evidence-1"]["review_queue"]) == 1

    context = client.post(
        "/api/tutor/context",
        json={"course_id": "c-evidence-1", "revision_id": "1", "objective_id": "o1"},
        headers=_auth("learner-token"),
    )
    assert context.status_code == 200
    visual = client.post(
        "/api/tutor/visual",
        json={
            "course_id": "c-evidence-1",
            "revision_id": "1",
            "objective_id": "o1",
            "visual_type": "concept_map",
            "title": "Photosynthesis",
            "concepts": [
                {"id": "c_light", "label": "Photosynthesis", "evidence_refs": [CHUNK_ID]}
            ],
        },
        headers=_auth("learner-token"),
    )
    assert visual.status_code == 200
    assert visual.json()["visual"]["nodes"][0]["citation"]["chunk_id"] == CHUNK_ID

    with as_user(users["learner"]["id"]):
        after = _snapshot()

    assert json.dumps(after, sort_keys=True) == json.dumps(before, sort_keys=True)


def test_adaptive_dashboard_lists_published_course_objectives(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course("c-evidence-1", publish=True)
    response = client.get("/api/adaptive/dashboard", headers=_auth("learner-token"))
    assert response.status_code == 200, response.text
    data = response.json()
    entries = {entry["objective_id"]: entry for entry in data["course_objectives"]}
    assert set(entries) == {"o1", "o2"}
    assert entries["o1"]["course_id"] == "c-evidence-1"
    assert entries["o1"]["revision_id"] == 1
    assert entries["o1"]["course_title"] == "Plant Energy"
    assert entries["o1"]["module_name"] == "Energy in plants"
    assert entries["o1"]["source_count"] == 1
    # The projection is additive: the recommendation payload is untouched.
    assert "recommendation" in data
    assert data["objectives"] == []


def test_adaptive_dashboard_hides_unpublished_course_objectives(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course("c-draft-1", publish=False)
    response = client.get("/api/adaptive/dashboard", headers=_auth("learner-token"))
    assert response.status_code == 200
    assert response.json()["course_objectives"] == []


def test_adaptive_dashboard_course_objectives_are_owner_scoped(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course("c-evidence-1", publish=True)
    own = client.get("/api/adaptive/dashboard", headers=_auth("learner-token"))
    other = client.get("/api/adaptive/dashboard", headers=_auth("second-token"))
    assert own.status_code == 200 and other.status_code == 200
    assert len(own.json()["course_objectives"]) == 2
    assert other.json()["course_objectives"] == []


def test_context_rejects_objective_from_another_course(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course("c-evidence-1")
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c-evidence-1", "revision_id": "1", "objective_id": "o-foreign"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422
    assert "photosynthesis" not in response.text.lower()


def test_context_rejects_stale_revision(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course("c-evidence-1")
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c-evidence-1", "revision_id": "2", "objective_id": "o1"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422


def test_visual_rejects_foreign_chunk_reference(mu_isolated_root, monkeypatch, as_user):
    """A chunk from the course's appendix is real but is not evidence here."""
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course("c-evidence-1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": "c-evidence-1",
            "revision_id": "1",
            "objective_id": "o1",
            "visual_type": "concept_map",
            "title": "Photosynthesis",
            "concepts": [
                {
                    "id": "c_light",
                    "label": "Photosynthesis",
                    "evidence_refs": [OTHER_CHUNK_ID, CHUNK_ID],
                }
            ],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    node = response.json()["visual"]["nodes"][0]
    assert node["evidence_refs"] == [CHUNK_ID]
    assert node["citation"]["chunk_id"] == CHUNK_ID


def test_unknown_course_returns_404_without_leaking_data(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course("c-evidence-1")
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c-evidence-1", "revision_id": "1"},
        headers=_auth("second-token"),
    )
    assert response.status_code == 404
    assert "Plant" not in response.text
    assert CHUNK_TEXT not in response.text
