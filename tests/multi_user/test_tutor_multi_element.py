"""Phase 4.21 — server-authoritative multi-element visual generation.

These tests exercise the real backend path:

* a persisted, published course with multiple source documents and real chunks;
* ``/visual`` building a Concept Map (multiple nodes, grounded edges) and a
  Process Flow (multiple ordered steps) from authorised course material;
* citation metadata resolved from the persisted chunks, one per element;
* no client-supplied concept, relationship, or step treated as authoritative;
* read-only learner state left byte-for-byte unchanged.

Nothing is mocked: courses and chunks go through ``CourseStore``, retrieval
through ``retrieval.retrieve``.
"""

from __future__ import annotations

import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

DIGEST_C = "c" * 64
DIGEST_C2 = "d" * 64
DOCUMENT_C = "Biology Basics"
DOCUMENT_C2 = "Chemistry Primer"
SECTION_CELLS = "s-cells"
SECTION_PROCESSES = "s-processes"
SECTION_C2 = "s-reactions"

COURSE_C = "c-multi-1"
OBJECTIVE_MAP_ID = "o_multi_map"
OBJECTIVE_FLOW_ID = "o_multi_flow"

CONCEPT_PHOTO = "c_photo"
CONCEPT_CHLORO = "c_chloro"
CONCEPT_SUGAR = "c_sugar"

CHUNK_PHOTO = "chunk:multi-photo-0"
CHUNK_CHLORO = "chunk:multi-chloro-0"
CHUNK_SUGAR = "chunk:multi-sugar-0"
CHUNK_C2_SUGAR = "chunk:multi-c2-sugar-0"

CHUNK_PHOTO_TEXT = (
    "Photosynthesis converts light energy into stored chemical energy. "
    "Chlorophyll captures light and the plant makes glucose as fuel."
)
CHUNK_CHLORO_TEXT = (
    "Chlorophyll is the green pigment that absorbs light during photosynthesis."
)
CHUNK_SUGAR_TEXT = (
    "Glucose is the sugar produced by photosynthesis and stored as plant energy."
)
CHUNK_C2_SUGAR_TEXT = (
    "Glucose is a carbohydrate whose formation is driven by light reactions."
)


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
    tokens = {
        "learner-token": TokenPayload(username="learner", role="user", user_id=learner["id"]),
    }
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))

    app = FastAPI()
    app.include_router(tutor_router.router, prefix="/api/tutor")
    app.include_router(adaptive_router.router, prefix="/api/adaptive")
    return TestClient(app), {"learner": learner}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_course() -> None:
    """A published, multi-source course backing a concept map and a process flow."""
    from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION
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
        PrerequisiteSuggestion,
        SourceChunk,
        SourcePin,
    )
    from deeptutor.learning.course_factory.store import CourseStore

    course = Course(
        id=COURSE_C,
        title="Plant biology",
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-multi",
                document_key="biology.pdf",
                title=DOCUMENT_C,
                source_digest=DIGEST_C,
                page_count=10,
            ),
            SourcePin(
                kb_ref="kb-multi",
                document_key="chemistry.pdf",
                title=DOCUMENT_C2,
                source_digest=DIGEST_C2,
                page_count=6,
            ),
        ],
        sections=[
            BookSection(
                id=SECTION_CELLS,
                kb_ref="kb-multi",
                document_key="biology.pdf",
                source_digest=DIGEST_C,
                title="Cells and pigments",
                level=1,
                start_page=1,
                end_page=5,
                confidence="high",
                structure_revision=1,
            ),
            BookSection(
                id=SECTION_PROCESSES,
                kb_ref="kb-multi",
                document_key="biology.pdf",
                source_digest=DIGEST_C,
                title="Energy processes",
                level=1,
                start_page=6,
                end_page=10,
                confidence="high",
                structure_revision=1,
            ),
            BookSection(
                id=SECTION_C2,
                kb_ref="kb-multi",
                document_key="chemistry.pdf",
                source_digest=DIGEST_C2,
                title="Carbohydrate reactions",
                level=1,
                start_page=1,
                end_page=4,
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
                    title="Plant biology",
                    modules=[
                        OutlineModule(
                            id="m1",
                            title="Plant biology",
                            order=0,
                            section_ids=[SECTION_CELLS, SECTION_PROCESSES],
                            concepts=[
                                OutlineConcept(id=CONCEPT_PHOTO, name="Photosynthesis"),
                                OutlineConcept(id=CONCEPT_CHLORO, name="Chlorophyll"),
                                OutlineConcept(id=CONCEPT_SUGAR, name="Glucose"),
                            ],
                            objectives=[
                                OutlineObjective(
                                    id=OBJECTIVE_MAP_ID,
                                    text="Explain how photosynthesis converts light to stored energy",
                                    concept_ids=[
                                        CONCEPT_PHOTO,
                                        CONCEPT_CHLORO,
                                        CONCEPT_SUGAR,
                                    ],
                                ),
                                OutlineObjective(
                                    id=OBJECTIVE_FLOW_ID,
                                    text="Describe the ordered steps of photosynthesis",
                                    concept_ids=[CONCEPT_PHOTO],
                                ),
                            ],
                        )
                    ],
                    prerequisites=[
                        PrerequisiteSuggestion(
                            id="pre chloro->photo",
                            prerequisite_concept_id=CONCEPT_CHLORO,
                            dependent_concept_id=CONCEPT_PHOTO,
                            rationale="Chlorophyll absorbs the light photosynthesis needs.",
                            basis="source_sequence",
                            status="accepted",
                            evidence_ids=[CHUNK_CHLORO],
                        ),
                        PrerequisiteSuggestion(
                            id="pre photo->sugar",
                            prerequisite_concept_id=CONCEPT_PHOTO,
                            dependent_concept_id=CONCEPT_SUGAR,
                            rationale="Photosynthesis produces the glucose the plant stores.",
                            basis="source_sequence",
                            status="accepted",
                            evidence_ids=[CHUNK_PHOTO],
                        ),
                        # A rejected suggestion must never become an edge.
                        PrerequisiteSuggestion(
                            id="pre rejected",
                            prerequisite_concept_id=CONCEPT_SUGAR,
                            dependent_concept_id=CONCEPT_CHLORO,
                            rationale="Not a real prerequisite.",
                            basis="model_suggestion",
                            status="rejected",
                            evidence_ids=[],
                        ),
                        # A model suggestion is not an established fact.
                        PrerequisiteSuggestion(
                            id="pre model",
                            prerequisite_concept_id=CONCEPT_PHOTO,
                            dependent_concept_id=CONCEPT_CHLORO,
                            rationale="Model guessed a link.",
                            basis="model_suggestion",
                            status="suggested",
                            evidence_ids=[],
                        ),
                    ],
                ),
                lessons=[
                    Lesson(
                        id="l1",
                        module_id="m1",
                        title="Photosynthesis steps",
                        objectives=[OBJECTIVE_FLOW_ID],
                        blocks=[
                            LessonBlock(
                                id="b1",
                                heading="Absorb light",
                                body="Chlorophyll absorbs incoming light.",
                                evidence_ids=[CHUNK_CHLORO],
                            ),
                            LessonBlock(
                                id="b2",
                                heading="Convert energy",
                                body="Light energy is converted to chemical energy.",
                                evidence_ids=[CHUNK_PHOTO],
                            ),
                            LessonBlock(
                                id="b3",
                                heading="Store sugar",
                                body="The plant stores the resulting glucose.",
                                evidence_ids=[CHUNK_C2_SUGAR],
                            ),
                        ],
                    )
                ],
                evidence=[
                    Evidence(
                        id="ev-chloro",
                        kb_ref="kb-multi",
                        document_key="biology.pdf",
                        page=3,
                        quote=CHUNK_CHLORO_TEXT[:120],
                        verified=True,
                    ),
                    Evidence(
                        id="ev-photo",
                        kb_ref="kb-multi",
                        document_key="biology.pdf",
                        page=2,
                        quote=CHUNK_PHOTO_TEXT[:120],
                        verified=True,
                    ),
                    Evidence(
                        id="ev-sugar",
                        kb_ref="kb-multi",
                        document_key="biology.pdf",
                        page=4,
                        quote=CHUNK_SUGAR_TEXT[:120],
                        verified=True,
                    ),
                    Evidence(
                        id="ev-c2-sugar",
                        kb_ref="kb-multi",
                        document_key="chemistry.pdf",
                        page=2,
                        quote=CHUNK_C2_SUGAR_TEXT[:120],
                        verified=True,
                    ),
                ],
            )
        ],
    )
    store = CourseStore()
    try:
        store.delete(COURSE_C)
    except Exception:
        pass
    store.create(course)
    store.put_chunks(
        [
            SourceChunk(
                id=CHUNK_PHOTO,
                kb_ref="kb-multi",
                document_key="biology.pdf",
                source_digest=DIGEST_C,
                section_id=SECTION_CELLS,
                ordinal=0,
                pages=[2],
                spans=[PageSpan(page=2, start=0, end=len(CHUNK_PHOTO_TEXT))],
                chars=len(CHUNK_PHOTO_TEXT),
                text=CHUNK_PHOTO_TEXT,
            ),
            SourceChunk(
                id=CHUNK_CHLORO,
                kb_ref="kb-multi",
                document_key="biology.pdf",
                source_digest=DIGEST_C,
                section_id=SECTION_CELLS,
                ordinal=1,
                pages=[3],
                spans=[PageSpan(page=3, start=0, end=len(CHUNK_CHLORO_TEXT))],
                chars=len(CHUNK_CHLORO_TEXT),
                text=CHUNK_CHLORO_TEXT,
            ),
            SourceChunk(
                id=CHUNK_SUGAR,
                kb_ref="kb-multi",
                document_key="biology.pdf",
                source_digest=DIGEST_C,
                section_id=SECTION_PROCESSES,
                ordinal=0,
                pages=[4],
                spans=[PageSpan(page=4, start=0, end=len(CHUNK_SUGAR_TEXT))],
                chars=len(CHUNK_SUGAR_TEXT),
                text=CHUNK_SUGAR_TEXT,
            ),
            SourceChunk(
                id=CHUNK_C2_SUGAR,
                kb_ref="kb-multi",
                document_key="chemistry.pdf",
                source_digest=DIGEST_C2,
                section_id=SECTION_C2,
                ordinal=0,
                pages=[2],
                spans=[PageSpan(page=2, start=0, end=len(CHUNK_C2_SUGAR_TEXT))],
                chars=len(CHUNK_C2_SUGAR_TEXT),
                text=CHUNK_C2_SUGAR_TEXT,
            ),
        ],
        chunker_version=CHUNKER_VERSION,
        extraction_fingerprint="multi-fp",
        structure_revision=1,
    )


def _snapshot() -> dict:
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
    }


# ---- Concept map: multiple grounded nodes and edges ----------------------


def test_concept_map_generates_multiple_grounded_nodes_and_edges(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_C,
            "revision_id": "1",
            "objective_id": OBJECTIVE_MAP_ID,
            "visual_type": "concept_map",
            "title": "Photosynthesis concepts",
            # Client-supplied concepts/relations are ignored for an objective
            # request; the server builds them from the course outline.
            "concepts": [{"id": "c-forged", "label": "Forged concept"}],
            "relations": [{"source": "c-forged", "target": "c_photo"}],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "concept_map"

    labels = {node["label"] for node in visual["nodes"]}
    assert labels == {"Photosynthesis", "Chlorophyll", "Glucose"}, labels
    assert len(visual["nodes"]) == 3

    # Two accepted, source-grounded prerequisite edges.
    edges = {(e["source"], e["target"]) for e in visual["edges"]}
    assert (CONCEPT_CHLORO, CONCEPT_PHOTO) in edges, edges
    assert (CONCEPT_PHOTO, CONCEPT_SUGAR) in edges, edges
    assert len(visual["edges"]) == 2

    # Every node carries a citation resolved from its own persisted chunk.
    cites = {node["id"]: node.get("citation") for node in visual["nodes"]}
    for node_id, citation in cites.items():
        assert citation is not None, f"node {node_id} has no citation"
        assert citation["chunk_id"] in {
            CHUNK_PHOTO,
            CHUNK_CHLORO,
            CHUNK_SUGAR,
        }
        assert citation["document_title"] in {DOCUMENT_C, DOCUMENT_C2}
        assert citation["source_digest"] in {DIGEST_C, DIGEST_C2}
        # No chunk text or private path leaks into the citation.
        assert "text" not in citation and "quote" not in citation

    # The forged client concept never appears.
    assert "Forged concept" not in labels


def test_concept_map_omits_unsupported_relationships(
    mu_isolated_root, monkeypatch, as_user
):
    """Rejected and model-suggested edges must not become visual edges."""
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_C,
            "revision_id": "1",
            "objective_id": OBJECTIVE_MAP_ID,
            "visual_type": "concept_map",
            "title": "Photosynthesis concepts",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    edges = {(e["source"], e["target"]) for e in response.json()["visual"]["edges"]}
    # Only the two accepted source_sequence edges are present.
    assert edges == {(CONCEPT_CHLORO, CONCEPT_PHOTO), (CONCEPT_PHOTO, CONCEPT_SUGAR)}, edges


# ---- Process flow: multiple ordered steps --------------------------------


def test_process_flow_generates_multiple_ordered_steps(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_C,
            "revision_id": "1",
            "objective_id": OBJECTIVE_FLOW_ID,
            "visual_type": "process_flow",
            "title": "Photosynthesis process",
            # Client-supplied steps are ignored for an objective request.
            "steps": ["Forged step"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "process_flow"

    steps = visual["steps"]
    assert steps == ["Absorb light", "Convert energy", "Store sugar"], steps
    assert len(visual["nodes"]) == 3
    assert len(visual["edges"]) == 2  # next edges between consecutive steps

    # Order is preserved as step_0 -> step_1 -> step_2.
    edge_pairs = [(e["source"], e["target"]) for e in visual["edges"]]
    assert edge_pairs == [("step_0", "step_1"), ("step_1", "step_2")], edge_pairs

    # Each step cites its own evidence, including the cross-source step.
    cites = {node["id"]: node.get("citation") for node in visual["nodes"]}
    assert cites["step_0"]["chunk_id"] == CHUNK_CHLORO
    assert cites["step_0"]["document_title"] == DOCUMENT_C
    assert cites["step_1"]["chunk_id"] == CHUNK_PHOTO
    assert cites["step_1"]["document_title"] == DOCUMENT_C
    assert cites["step_2"]["chunk_id"] == CHUNK_C2_SUGAR
    assert cites["step_2"]["document_title"] == DOCUMENT_C2  # multi-source citation


def test_process_flow_without_ordered_lesson_is_empty(
    mu_isolated_root, monkeypatch, as_user
):
    """The map objective has no lesson, so a process flow is honestly empty."""
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_C,
            "revision_id": "1",
            "objective_id": OBJECTIVE_MAP_ID,
            "visual_type": "process_flow",
            "title": "No process here",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "process_flow"
    assert visual["steps"] == []
    assert visual["nodes"] == []
    assert visual["edges"] == []


# ---- Read-only learner state ---------------------------------------------


def test_visual_calls_leave_authoritative_learner_state_untouched(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
        before = _snapshot()

    client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_C,
            "revision_id": "1",
            "objective_id": OBJECTIVE_MAP_ID,
            "visual_type": "concept_map",
            "title": "Photosynthesis concepts",
        },
        headers=_auth("learner-token"),
    )
    client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_C,
            "revision_id": "1",
            "objective_id": OBJECTIVE_FLOW_ID,
            "visual_type": "process_flow",
            "title": "Photosynthesis process",
        },
        headers=_auth("learner-token"),
    )

    with as_user(users["learner"]["id"]):
        after = _snapshot()

    assert json.dumps(after, sort_keys=True) == json.dumps(before, sort_keys=True)
