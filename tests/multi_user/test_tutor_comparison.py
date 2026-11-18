"""Phase 4.22 — server-authoritative comparison matrix generation.

These tests exercise the real backend path:

* a persisted, published, multi-source course with real chunks;
* ``/api/tutor/visual`` with ``visual_type=comparison_matrix`` building entities,
  dimensions and cells from authorised course material through retrieval;
* per-cell citation metadata resolved from the persisted chunks;
* missing cells left explicitly missing, never fabricated;
* client-supplied entities, values and citations are never trusted.

Nothing is mocked: courses and chunks go through ``CourseStore``, retrieval
through ``retrieval.retrieve``.
"""

from __future__ import annotations

import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

DIGEST_BIO = "b" * 64
DIGEST_CHEM = "c" * 64
DOCUMENT_BIO = "Biology Basics"
DOCUMENT_CHEM = "Chemistry Primer"

COURSE_COMP = "c-comp-1"
OBJECTIVE_COMP_ID = "o_comp_matrix"

CONCEPT_PHOTO = "c_photo"
CONCEPT_RESPIRATION = "c_respiration"

CHUNK_PHOTO_LIGHT = "chunk:comp-photo-light-0"
CHUNK_PHOTO_ENERGY = "chunk:comp-photo-energy-0"
CHUNK_PHOTO_LOCATION = "chunk:comp-photo-location-0"
CHUNK_RESP_LIGHT = "chunk:comp-resp-light-0"
CHUNK_RESP_ENERGY = "chunk:comp-resp-energy-0"
CHUNK_RESP_LOCATION = "chunk:comp-resp-location-0"
CHUNK_CHEM_SUGAR = "chunk:comp-chem-sugar-0"

SECTION_ENERGY = "s-energy"
SECTION_CHEM = "s-chem"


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


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_course() -> None:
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

    course = Course(
        id=COURSE_COMP,
        title="Cell energy",
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-comp",
                document_key="biology.pdf",
                title=DOCUMENT_BIO,
                source_digest=DIGEST_BIO,
                page_count=10,
            ),
            SourcePin(
                kb_ref="kb-comp",
                document_key="chemistry.pdf",
                title=DOCUMENT_CHEM,
                source_digest=DIGEST_CHEM,
                page_count=4,
            ),
        ],
        sections=[
            BookSection(
                id=SECTION_ENERGY,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                title="Energy",
                level=1,
                start_page=1,
                end_page=6,
                confidence="high",
                structure_revision=1,
            ),
            BookSection(
                id=SECTION_CHEM,
                kb_ref="kb-comp",
                document_key="chemistry.pdf",
                source_digest=DIGEST_CHEM,
                title="Chemistry",
                level=1,
                start_page=1,
                end_page=2,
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
                            section_ids=[SECTION_ENERGY, SECTION_CHEM],
                            concepts=[
                                OutlineConcept(id=CONCEPT_PHOTO, name="Photosynthesis"),
                                OutlineConcept(id=CONCEPT_RESPIRATION, name="Cellular Respiration"),
                            ],
                            objectives=[
                                OutlineObjective(
                                    id=OBJECTIVE_COMP_ID,
                                    text="Compare photosynthesis and cellular respiration",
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
                        title="Comparing cell energy",
                        objectives=[OBJECTIVE_COMP_ID],
                        blocks=[
                            LessonBlock(id="d_light", heading="Light requirement", body="", evidence_ids=[]),
                            LessonBlock(id="d_energy", heading="Energy product", body="", evidence_ids=[]),
                            LessonBlock(id="d_location", heading="Location", body="", evidence_ids=[]),
                            LessonBlock(id="d_chemistry", heading="Chemical formula", body="", evidence_ids=[]),
                            LessonBlock(id="d_history", heading="Historical origin", body="", evidence_ids=[]),
                        ],
                    )
                ],
                evidence=[
                    Evidence(id="ev-bio", kb_ref="kb-comp", document_key="biology.pdf", page=2, quote="x", verified=True),
                    Evidence(id="ev-chem", kb_ref="kb-comp", document_key="chemistry.pdf", page=2, quote="x", verified=True),
                ],
            )
        ],
    )
    store = CourseStore()
    try:
        store.delete(COURSE_COMP)
    except Exception:
        pass
    store.create(course)
    store.put_chunks(
        [
            SourceChunk(
                id=CHUNK_PHOTO_LIGHT,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=0,
                pages=[1],
                spans=[PageSpan(page=1, start=0, end=len("Photosynthesis requires light."))],
                chars=len("Photosynthesis requires light."),
                text="Photosynthesis requires light.",
            ),
            SourceChunk(
                id=CHUNK_PHOTO_ENERGY,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=1,
                pages=[2],
                spans=[PageSpan(page=2, start=0, end=len("Photosynthesis stores energy as glucose."))],
                chars=len("Photosynthesis stores energy as glucose."),
                text="Photosynthesis stores energy as glucose.",
            ),
            SourceChunk(
                id=CHUNK_PHOTO_LOCATION,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=2,
                pages=[3],
                spans=[PageSpan(page=3, start=0, end=len("Photosynthesis location is the chloroplasts."))],
                chars=len("Photosynthesis location is the chloroplasts."),
                text="Photosynthesis location is the chloroplasts.",
            ),
            SourceChunk(
                id=CHUNK_RESP_LIGHT,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=3,
                pages=[4],
                spans=[PageSpan(page=4, start=0, end=len("Cellular respiration does not need light."))],
                chars=len("Cellular respiration does not need light."),
                text="Cellular respiration does not need light.",
            ),
            SourceChunk(
                id=CHUNK_RESP_ENERGY,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=4,
                pages=[5],
                spans=[PageSpan(page=5, start=0, end=len("Cellular respiration releases energy as ATP."))],
                chars=len("Cellular respiration releases energy as ATP."),
                text="Cellular respiration releases energy as ATP.",
            ),
            SourceChunk(
                id=CHUNK_RESP_LOCATION,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=5,
                pages=[6],
                spans=[PageSpan(page=6, start=0, end=len("Cellular respiration location is the mitochondria."))],
                chars=len("Cellular respiration location is the mitochondria."),
                text="Cellular respiration location is the mitochondria.",
            ),
            SourceChunk(
                id=CHUNK_CHEM_SUGAR,
                kb_ref="kb-comp",
                document_key="chemistry.pdf",
                source_digest=DIGEST_CHEM,
                section_id=SECTION_CHEM,
                ordinal=0,
                pages=[2],
                spans=[PageSpan(page=2, start=0, end=len("Photosynthesis glucose chemical formula C6H12O6."))],
                chars=len("Photosynthesis glucose chemical formula C6H12O6."),
                text="Photosynthesis glucose chemical formula C6H12O6.",
            ),
        ],
        chunker_version=CV,
        extraction_fingerprint="comp-fp",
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


# ---- Valid two-entity comparison ------------------------------------------


def test_comparison_generates_two_entities_with_grounded_cells(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_COMP,
            "revision_id": "1",
            "objective_id": OBJECTIVE_COMP_ID,
            "visual_type": "comparison_matrix",
            "title": "Cell energy comparison",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "comparison_matrix"

    entity_ids = {e["id"] for e in visual["entities"]}
    assert entity_ids == {CONCEPT_PHOTO, CONCEPT_RESPIRATION}, entity_ids
    assert len(visual["entities"]) == 2

    dimension_ids = {d["id"] for d in visual["dimensions"]}
    #: "Historical origin" has no supporting evidence, so the dimension fails
    #: eligibility and is dropped (Phase 4.23 dimension eligibility).  Four
    #: evidenced dimensions remain.
    assert {"d_light", "d_energy", "d_location", "d_chemistry"} <= dimension_ids
    assert "d_history" not in dimension_ids

    cells = {(c["entity_id"], c["dimension_id"]): c for c in visual["cells"]}
    # Seven populated cells across two sources.
    assert len(cells) == 7, cells

    # Every populated cell cites its own persisted chunk.
    for key, cell in cells.items():
        assert cell["value"], key
        assert cell["citation"] is not None, key
        assert cell["citation"]["chunk_id"] in {
            CHUNK_PHOTO_LIGHT,
            CHUNK_PHOTO_ENERGY,
            CHUNK_PHOTO_LOCATION,
            CHUNK_RESP_LIGHT,
            CHUNK_RESP_ENERGY,
            CHUNK_RESP_LOCATION,
            CHUNK_CHEM_SUGAR,
        }, key
        assert cell["citation"]["document_title"] in {DOCUMENT_BIO, DOCUMENT_CHEM}

    # Multi-source cell: Photosynthesis x Chemical formula cites chemistry.
    chem_cell = cells[(CONCEPT_PHOTO, "d_chemistry")]
    assert chem_cell["citation"]["chunk_id"] == CHUNK_CHEM_SUGAR
    assert chem_cell["citation"]["document_title"] == DOCUMENT_CHEM
    assert chem_cell["citation"]["source_digest"] == DIGEST_CHEM

    # Biology cells cite biology.
    light_cell = cells[(CONCEPT_PHOTO, "d_light")]
    assert light_cell["citation"]["chunk_id"] == CHUNK_PHOTO_LIGHT
    assert light_cell["citation"]["document_title"] == DOCUMENT_BIO


def test_comparison_missing_cells_are_explicit(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_COMP,
            "revision_id": "1",
            "objective_id": OBJECTIVE_COMP_ID,
            "visual_type": "comparison_matrix",
            "title": "Cell energy comparison",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    cells = {(c["entity_id"], c["dimension_id"]): c for c in response.json()["visual"]["cells"]}

    # No source covers history: every cell on that dimension stays missing.
    assert (CONCEPT_PHOTO, "d_history") not in cells
    assert (CONCEPT_RESPIRATION, "d_history") not in cells
    # The chemistry source says nothing about respiration's formula.
    assert (CONCEPT_RESPIRATION, "d_chemistry") not in cells


def test_comparison_multi_source_cell_provenance(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_COMP,
            "revision_id": "1",
            "objective_id": OBJECTIVE_COMP_ID,
            "visual_type": "comparison_matrix",
            "title": "Cell energy comparison",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    cells = {(c["entity_id"], c["dimension_id"]): c for c in response.json()["visual"]["cells"]}

    # The chemistry-sourced cell cites the chemistry document, page 2.
    chem_cell = cells[(CONCEPT_PHOTO, "d_chemistry")]
    cite = chem_cell["citation"]
    assert cite["document_title"] == DOCUMENT_CHEM
    assert cite["source_digest"] == DIGEST_CHEM
    assert cite["page"] == 2
    assert cite["chunk_id"] == CHUNK_CHEM_SUGAR
    # No page-number or section-ID collision: the biology cells name biology.
    bio_cell = cells[(CONCEPT_PHOTO, "d_light")]
    assert bio_cell["citation"]["document_title"] == DOCUMENT_BIO
    assert bio_cell["citation"]["source_digest"] == DIGEST_BIO
    assert bio_cell["citation"]["source_digest"] != cite["source_digest"]


# ---- Client is never trusted ----------------------------------------------


def test_comparison_client_unknown_entity_is_dropped(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_COMP,
            "revision_id": "1",
            "objective_id": OBJECTIVE_COMP_ID,
            "visual_type": "comparison_matrix",
            "title": "Cell energy comparison",
            # Client names an unknown entity and forged labels for authorised ones.
            # The server resolves entities against the outline and uses course
            # labels; client labels and unknown ids are never authoritative.
            "entities": [
                {"id": "c-forged", "label": "Forged concept"},
                {"id": CONCEPT_PHOTO, "label": "Whatever the client says"},
                {"id": CONCEPT_RESPIRATION, "label": "Client invention"},
            ],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200, response.text
    entities = response.json()["visual"]["entities"]
    entity_ids = {e["id"] for e in entities}
    assert "c-forged" not in entity_ids, entities
    assert entity_ids == {CONCEPT_PHOTO, CONCEPT_RESPIRATION}, entity_ids
    labels = {e["id"]: e["label"] for e in entities}
    assert labels[CONCEPT_PHOTO] == "Photosynthesis", labels
    assert labels[CONCEPT_RESPIRATION] == "Cellular Respiration", labels


# ---- Cross-user and revision guards ----------------------------------------


def test_comparison_cross_user_is_forbidden(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_COMP,
            "revision_id": "1",
            "objective_id": OBJECTIVE_COMP_ID,
            "visual_type": "comparison_matrix",
            "title": "Cell energy comparison",
        },
        headers=_auth("other-token"),
    )
    assert response.status_code == 404, response.text


def test_comparison_stale_revision_is_refused(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
    response = client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_COMP,
            "revision_id": "999",
            "objective_id": OBJECTIVE_COMP_ID,
            "visual_type": "comparison_matrix",
            "title": "Cell energy comparison",
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422, response.text


# ---- Read-only learner state -----------------------------------------------


def test_comparison_visual_leaves_authoritative_learner_state_untouched(
    mu_isolated_root, monkeypatch, as_user
):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course()
        before = _snapshot()

    client.post(
        "/api/tutor/visual",
        json={
            "course_id": COURSE_COMP,
            "revision_id": "1",
            "objective_id": OBJECTIVE_COMP_ID,
            "visual_type": "comparison_matrix",
            "title": "Cell energy comparison",
        },
        headers=_auth("learner-token"),
    )

    with as_user(users["learner"]["id"]):
        after = _snapshot()

    assert json.dumps(after, sort_keys=True) == json.dumps(before, sort_keys=True)
