"""Phase 4.23 — visual grounding quality and evidence evaluation.

These tests exercise the real backend path over a persisted, published,
multi-source course (``CourseStore`` + ``put_chunks`` + ``retrieval``,
nothing mocked) and cover the Phase 4.23 grounding scenarios:

A - clearly supported information
B - entity mentioned without the requested property (missing cell)
C - same entity + attribute in several passages; value matches the cited
    passage; an unrelated entity mention is not substituted
D - negation preserved, never reversed
E - conflicting sources -> explicit conflict state, both identities preserved
F - weak lexical match -> missing cell
G - repeated identifiers across documents -> citations stay document-scoped
H - ordered lesson blocks become a Process Flow; lesson-less objective empty
"""

from __future__ import annotations

import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

DIGEST_A = "d" * 64
DIGEST_B = "e" * 64
DOCUMENT_A = "Energy Sources"
DOCUMENT_B = "Cell Chemistry"

COURSE_GROUND = "e2e-ground-course"
REVISION = 1
OBJECTIVE_COMP_ID = "o_ground_matrix"
OBJECTIVE_FLOW_ID = "o_ground_flow"
OBJECTIVE_MAP_ID = "o_ground_map"
OBJECTIVE_EMPTY_ID = "o_ground_empty"

CONCEPT_PHOTO = "c_photo"
CONCEPT_RESP = "c_resp"
CONCEPT_COMB = "c_comb"

# Chunks
CHUNK_PHOTO_LIGHT = "chunk:g-photo-light"
CHUNK_PHOTO_LIGHT2 = "chunk:g-photo-light-2"
CHUNK_PHOTO_ENERGY = "chunk:g-photo-energy"
CHUNK_PHOTO_FORMULA = "chunk:g-photo-formula"
CHUNK_PHOTO_FAME = "chunk:g-photo-fame"
CHUNK_RESP_LIGHT = "chunk:g-resp-light"
CHUNK_RESP_ENERGY = "chunk:g-resp-energy"
CHUNK_RESP_LOCATION_MITO = "chunk:g-resp-location-mito"
CHUNK_RESP_LOCATION_CYTO = "chunk:g-resp-location-cyto"
CHUNK_COMB_NOTE = "chunk:g-comb-note"
CHUNK_CHEM_NOTE = "chunk:g-chem-note"

# Dimension (lesson block) ids
D_LIGHT = "b_light"
D_ENERGY = "b_energy"
D_LOCATION = "b_location"
D_FORMULA = "b_formula"
D_ORIGIN = "b_origin"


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


def _section(section_id, title, start, end, *, kb_ref, document_key, source_digest):
    from deeptutor.learning.course_factory.models import BookSection

    return BookSection(
        id=section_id,
        kb_ref=kb_ref,
        document_key=document_key,
        source_digest=source_digest,
        title=title,
        level=1,
        start_page=start,
        end_page=end,
        confidence="high",
        structure_revision=1,
    )


def _seed_course_ground() -> None:
    """Published, multi-source grounding course (mirrors the live fixture)."""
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
        id=COURSE_GROUND,
        title="Cell energy grounding",
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-ground",
                document_key="energy-sources.pdf",
                title=DOCUMENT_A,
                source_digest=DIGEST_A,
                page_count=6,
            ),
            SourcePin(
                kb_ref="kb-ground",
                document_key="cell-chemistry.pdf",
                title=DOCUMENT_B,
                source_digest=DIGEST_B,
                page_count=4,
            ),
        ],
        sections=[
            _section("s-energy", "Energy", 1, 6,
                     kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A),
            _section("s-energy", "Energy", 1, 4,
                     kb_ref="kb-ground", document_key="cell-chemistry.pdf", source_digest=DIGEST_B),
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
                    title="Cell energy grounding",
                    modules=[
                        OutlineModule(
                            id="m1",
                            title="Cell energy",
                            order=0,
                            section_ids=["s-energy", "s-energy"],
                            concepts=[
                                OutlineConcept(id=CONCEPT_PHOTO, name="Photosynthesis"),
                                OutlineConcept(id=CONCEPT_RESP, name="Cellular Respiration"),
                                OutlineConcept(id=CONCEPT_COMB, name="Combustion"),
                            ],
                            objectives=[
                                OutlineObjective(id=OBJECTIVE_COMP_ID,
                                                 text="Compare photosynthesis, respiration and combustion",
                                                 concept_ids=[CONCEPT_PHOTO, CONCEPT_RESP, CONCEPT_COMB]),
                                OutlineObjective(id=OBJECTIVE_FLOW_ID,
                                                 text="Describe the ordered steps of cellular respiration",
                                                 concept_ids=[CONCEPT_RESP]),
                                OutlineObjective(id=OBJECTIVE_MAP_ID,
                                                 text="Concepts of cell energy",
                                                 concept_ids=[CONCEPT_PHOTO, CONCEPT_RESP, CONCEPT_COMB]),
                            ],
                        ),
                        OutlineModule(
                            id="m2",
                            title="Unordered facts",
                            order=1,
                            section_ids=["s-energy"],
                            concepts=[OutlineConcept(id=CONCEPT_COMB, name="Combustion")],
                            objectives=[
                                OutlineObjective(id=OBJECTIVE_EMPTY_ID,
                                                 text="A process with no ordered lesson",
                                                 concept_ids=[CONCEPT_COMB]),
                            ],
                        ),
                    ],
                ),
                lessons=[
                    Lesson(
                        id="l1",
                        module_id="m1",
                        title="Cell energy",
                        objectives=[OBJECTIVE_FLOW_ID],
                        blocks=[
                            LessonBlock(id=D_LIGHT, heading="Light requirement",
                                        body="Whether the process needs light.",
                                        evidence_ids=[CHUNK_PHOTO_LIGHT]),
                            LessonBlock(id=D_ENERGY, heading="Energy product",
                                        body="What energy carrier the process yields.",
                                        evidence_ids=[CHUNK_PHOTO_ENERGY]),
                            LessonBlock(id=D_LOCATION, heading="Location",
                                        body="Where in the cell the process occurs.",
                                        evidence_ids=[CHUNK_RESP_LOCATION_MITO]),
                            LessonBlock(id=D_FORMULA, heading="Chemical formula",
                                        body="The chemical formula involved.",
                                        evidence_ids=[CHUNK_PHOTO_FORMULA]),
                            LessonBlock(id=D_ORIGIN, heading="Historical origin",
                                        body="When the process was first described.",
                                        evidence_ids=[]),
                        ],
                    ),
                ],
                evidence=[
                    Evidence(id="ev-a", kb_ref="kb-ground", document_key="energy-sources.pdf", page=1,
                             quote="Photosynthesis requires light."[:120], verified=True),
                ],
            )
        ],
    )
    store = CourseStore()
    try:
        store.delete(COURSE_GROUND)
    except Exception:
        pass
    store.create(course)
    store.put_chunks(
        [
            SourceChunk(id=CHUNK_PHOTO_LIGHT, kb_ref="kb-ground", document_key="energy-sources.pdf",
                        source_digest=DIGEST_A, section_id="s-energy", ordinal=0, pages=[1],
                        spans=[PageSpan(page=1, start=0, end=len("Photosynthesis requires light."))],
                        chars=len("Photosynthesis requires light."), text="Photosynthesis requires light."),
            SourceChunk(id=CHUNK_PHOTO_LIGHT2, kb_ref="kb-ground", document_key="energy-sources.pdf",
                        source_digest=DIGEST_A, section_id="s-energy", ordinal=1, pages=[6],
                        spans=[PageSpan(page=6, start=0, end=len("Photosynthesis requires light."))],
                        chars=len("Photosynthesis requires light."), text="Photosynthesis requires light."),
            SourceChunk(id=CHUNK_PHOTO_ENERGY, kb_ref="kb-ground", document_key="energy-sources.pdf",
                        source_digest=DIGEST_A, section_id="s-energy", ordinal=2, pages=[2],
                        spans=[PageSpan(page=2, start=0, end=len("Photosynthesis stores energy as glucose."))],
                        chars=len("Photosynthesis stores energy as glucose."), text="Photosynthesis stores energy as glucose."),
            SourceChunk(id=CHUNK_PHOTO_FORMULA, kb_ref="kb-ground", document_key="cell-chemistry.pdf",
                        source_digest=DIGEST_B, section_id="s-energy", ordinal=0, pages=[2],
                        spans=[PageSpan(page=2, start=0, end=len("Photosynthesis glucose chemical formula C6H12O6."))],
                        chars=len("Photosynthesis glucose chemical formula C6H12O6."), text="Photosynthesis glucose chemical formula C6H12O6."),
            SourceChunk(id=CHUNK_PHOTO_FAME, kb_ref="kb-ground", document_key="energy-sources.pdf",
                        source_digest=DIGEST_A, section_id="s-energy", ordinal=3, pages=[6],
                        spans=[PageSpan(page=6, start=0, end=len("Photosynthesis is a famous biological process."))],
                        chars=len("Photosynthesis is a famous biological process."), text="Photosynthesis is a famous biological process."),
            SourceChunk(id=CHUNK_RESP_LIGHT, kb_ref="kb-ground", document_key="energy-sources.pdf",
                        source_digest=DIGEST_A, section_id="s-energy", ordinal=4, pages=[3],
                        spans=[PageSpan(page=3, start=0, end=len("Cellular respiration does not need light."))],
                        chars=len("Cellular respiration does not need light."), text="Cellular respiration does not need light."),
            SourceChunk(id=CHUNK_RESP_ENERGY, kb_ref="kb-ground", document_key="energy-sources.pdf",
                        source_digest=DIGEST_A, section_id="s-energy", ordinal=5, pages=[4],
                        spans=[PageSpan(page=4, start=0, end=len("Cellular respiration releases energy as ATP."))],
                        chars=len("Cellular respiration releases energy as ATP."), text="Cellular respiration releases energy as ATP."),
            SourceChunk(id=CHUNK_RESP_LOCATION_MITO, kb_ref="kb-ground", document_key="energy-sources.pdf",
                        source_digest=DIGEST_A, section_id="s-energy", ordinal=6, pages=[3],
                        spans=[PageSpan(page=3, start=0, end=len("Cellular respiration location is the mitochondria."))],
                        chars=len("Cellular respiration location is the mitochondria."), text="Cellular respiration location is the mitochondria."),
            SourceChunk(id=CHUNK_RESP_LOCATION_CYTO, kb_ref="kb-ground", document_key="cell-chemistry.pdf",
                        source_digest=DIGEST_B, section_id="s-energy", ordinal=1, pages=[3],
                        spans=[PageSpan(page=3, start=0, end=len("Cellular respiration location is the cytoplasm."))],
                        chars=len("Cellular respiration location is the cytoplasm."), text="Cellular respiration location is the cytoplasm."),
            SourceChunk(id=CHUNK_COMB_NOTE, kb_ref="kb-ground", document_key="cell-chemistry.pdf",
                        source_digest=DIGEST_B, section_id="s-energy", ordinal=2, pages=[1],
                        spans=[PageSpan(page=1, start=0, end=len("Combustion is a rapid oxidation reaction."))],
                        chars=len("Combustion is a rapid oxidation reaction."), text="Combustion is a rapid oxidation reaction."),
            SourceChunk(id=CHUNK_CHEM_NOTE, kb_ref="kb-ground", document_key="cell-chemistry.pdf",
                        source_digest=DIGEST_B, section_id="s-energy", ordinal=3, pages=[4],
                        spans=[PageSpan(page=4, start=0, end=len("The chemical process is complex."))],
                        chars=len("The chemical process is complex."), text="The chemical process is complex."),
        ],
        chunker_version=CV,
        extraction_fingerprint="e2e-ground-fp",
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


def _post_visual(client, token, objective_id, visual_type="comparison_matrix", extra=None):
    payload = {
        "course_id": COURSE_GROUND,
        "revision_id": str(REVISION),
        "objective_id": objective_id,
        "visual_type": visual_type,
        "title": "grounding",
    }
    if extra:
        payload.update(extra)
    return client.post("/api/tutor/visual", json=payload, headers=_auth(token))


# ---- Comparison: Scenario A (clearly supported) ---------------------------

def test_comparison_supported_cells_and_multi_source(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_COMP_ID)
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "comparison_matrix"

    entity_ids = {e["id"] for e in visual["entities"]}
    assert entity_ids == {CONCEPT_PHOTO, CONCEPT_RESP, CONCEPT_COMB}, entity_ids

    dimension_ids = {d["id"] for d in visual["dimensions"]}
    assert {D_LIGHT, D_ENERGY, D_LOCATION, D_FORMULA} <= dimension_ids
    #: "Historical origin" has no supporting evidence -> dimension dropped.
    assert D_ORIGIN not in dimension_ids

    cells = {(c["entity_id"], c["dimension_id"]): c for c in visual["cells"]}

    # Photo x Light: supported, value from the cited passage.
    cell = cells[(CONCEPT_PHOTO, D_LIGHT)]
    assert cell["status"] == "supported"
    assert cell["value"] == "Photosynthesis requires light."
    assert cell["citation"]["chunk_id"] in {CHUNK_PHOTO_LIGHT, CHUNK_PHOTO_LIGHT2}
    assert cell["citation"]["document_title"] == DOCUMENT_A

    # Photo x Formula: supported and multi-source (chemistry document).
    cell = cells[(CONCEPT_PHOTO, D_FORMULA)]
    assert cell["status"] == "supported"
    assert cell["citation"]["chunk_id"] == CHUNK_PHOTO_FORMULA
    assert cell["citation"]["document_title"] == DOCUMENT_B
    assert cell["citation"]["source_digest"] == DIGEST_B

    # Resp x Energy: supported.
    cell = cells[(CONCEPT_RESP, D_ENERGY)]
    assert cell["status"] == "supported"
    assert cell["value"] == "Cellular respiration releases energy as ATP."


# ---- Comparison: Scenario D (negation preserved) --------------------------

def test_comparison_negation_preserved(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_COMP_ID)
    assert response.status_code == 200, response.text
    cells = {(c["entity_id"], c["dimension_id"]): c for c in response.json()["visual"]["cells"]}

    cell = cells[(CONCEPT_RESP, D_LIGHT)]
    assert cell["status"] == "supported"
    #: Negation is preserved verbatim, never flipped to a positive claim.
    assert cell["value"] == "Cellular respiration does not need light."
    assert cell["citation"]["chunk_id"] == CHUNK_RESP_LIGHT


# ---- Comparison: Scenario B (entity mentioned, property absent) -----------

def test_comparison_entity_without_property_is_missing(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_COMP_ID)
    assert response.status_code == 200, response.text
    cells = {(c["entity_id"], c["dimension_id"]): c for c in response.json()["visual"]["cells"]}

    #: Combustion is named in the source but states no location/energy property.
    assert (CONCEPT_COMB, D_LIGHT) not in cells
    assert (CONCEPT_COMB, D_ENERGY) not in cells
    assert (CONCEPT_COMB, D_LOCATION) not in cells
    assert (CONCEPT_COMB, D_FORMULA) not in cells

    #: Photosynthesis states no location either.
    assert (CONCEPT_PHOTO, D_LOCATION) not in cells


# ---- Comparison: Scenario C (multiple mentions; cited passage controls) -----

def test_comparison_cited_controls_value(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_COMP_ID)
    assert response.status_code == 200, response.text
    cells = {(c["entity_id"], c["dimension_id"]): c for c in response.json()["visual"]["cells"]}

    # Two independent passages state the same value -> deduplicated, no false
    # conflict, and the cited passage actually contains the value.
    cell = cells[(CONCEPT_PHOTO, D_LIGHT)]
    assert cell["status"] == "supported"
    assert cell["value"] == "Photosynthesis requires light."
    assert cell["citation"]["chunk_id"] in {CHUNK_PHOTO_LIGHT, CHUNK_PHOTO_LIGHT2}
    cited_text = {
        CHUNK_PHOTO_LIGHT: "Photosynthesis requires light.",
        CHUNK_PHOTO_LIGHT2: "Photosynthesis requires light.",
    }[cell["citation"]["chunk_id"]]
    assert cell["value"] in cited_text


# ---- Comparison: Scenario E + G (conflict, document-scoped) ---------------

def test_comparison_conflict_preserves_both_identities(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_COMP_ID)
    assert response.status_code == 200, response.text
    cells = {(c["entity_id"], c["dimension_id"]): c for c in response.json()["visual"]["cells"]}

    cell = cells[(CONCEPT_RESP, D_LOCATION)]
    assert cell["status"] == "conflict", cell
    values = {v["value"] for v in cell["values"]}
    assert values == {
        "Cellular respiration location is the mitochondria.",
        "Cellular respiration location is the cytoplasm.",
    }, values
    #: Both source identities preserved; same page/section id across docs does
    #: not collapse them (Scenario G).
    refs_a = [v for v in cell["values"] if v["citation"]["source_digest"] == DIGEST_A]
    refs_b = [v for v in cell["values"] if v["citation"]["source_digest"] == DIGEST_B]
    assert len(refs_a) == 1 and refs_a[0]["citation"]["chunk_id"] == CHUNK_RESP_LOCATION_MITO
    assert len(refs_b) == 1 and refs_b[0]["citation"]["chunk_id"] == CHUNK_RESP_LOCATION_CYTO
    assert refs_a[0]["citation"]["page"] == 3 and refs_b[0]["citation"]["page"] == 3
    assert refs_a[0]["citation"]["document_title"] == DOCUMENT_A
    assert refs_b[0]["citation"]["document_title"] == DOCUMENT_B


# ---- Comparison: Scenario F (weak lexical match -> missing) ----------------

def test_comparison_weak_lexical_match_is_missing(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_COMP_ID)
    assert response.status_code == 200, response.text
    cells = {(c["entity_id"], c["dimension_id"]): c for c in response.json()["visual"]["cells"]}

    #: "The chemical process is complex." shares "chemical" with the formula
    #: dimension but states no formula and names no entity.  The only formula
    #: cell is the genuinely supported one from the chemistry source.
    formula_cell = cells[(CONCEPT_PHOTO, D_FORMULA)]
    assert formula_cell["status"] == "supported"
    assert formula_cell["value"] == "Photosynthesis glucose chemical formula C6H12O6."
    assert formula_cell["citation"]["chunk_id"] == CHUNK_PHOTO_FORMULA
    assert formula_cell["citation"]["document_title"] == DOCUMENT_B

    #: No cell cites the weak-match passage.
    for cell in cells.values():
        if cell.get("status") == "conflict":
            cited = {v["citation"]["chunk_id"] for v in cell["values"] if v.get("citation")}
        else:
            cited = {cell.get("citation", {}).get("chunk_id")}
        assert CHUNK_CHEM_NOTE not in cited


# ---- Client-is-never-trusted ----------------------------------------------

def test_comparison_client_unknown_entity_is_dropped(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(
        client, "learner-token", OBJECTIVE_COMP_ID,
        extra={
            "entities": [
                {"id": "c-forged", "label": "Forged concept"},
                {"id": CONCEPT_PHOTO, "label": "whatever"},
                {"id": CONCEPT_RESP, "label": "whatever"},
                {"id": CONCEPT_COMB, "label": "whatever"},
            ]
        },
    )
    assert response.status_code == 200, response.text
    entity_ids = {e["id"] for e in response.json()["visual"]["entities"]}
    assert "c-forged" not in entity_ids
    assert entity_ids == {CONCEPT_PHOTO, CONCEPT_RESP, CONCEPT_COMB}
    #: Server uses course labels, not client-supplied labels.
    labels = {e["id"]: e["label"] for e in response.json()["visual"]["entities"]}
    assert labels[CONCEPT_PHOTO] == "Photosynthesis"
    assert labels[CONCEPT_RESP] == "Cellular Respiration"
    assert labels[CONCEPT_COMB] == "Combustion"


# ---- Cross-user / revision guards ------------------------------------------

def test_comparison_cross_user_is_forbidden(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "other-token", OBJECTIVE_COMP_ID)
    assert response.status_code == 404, response.text


def test_comparison_stale_revision_is_refused(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_COMP_ID, extra={"revision_id": "999"})
    assert response.status_code == 422, response.text


# ---- Read-only learner state -----------------------------------------------

def test_comparison_grounding_leaves_learner_state_untouched(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
        before = _snapshot()

    _post_visual(client, "learner-token", OBJECTIVE_COMP_ID)

    with as_user(users["learner"]["id"]):
        after = _snapshot()

    assert json.dumps(after, sort_keys=True) == json.dumps(before, sort_keys=True)


# ---- Process Flow: Scenario H (ordered vs empty) --------------------------

def test_process_flow_ordered_steps_from_lesson(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_FLOW_ID, visual_type="process_flow")
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "process_flow"
    labels = [s for s in visual["steps"]]
    assert labels == ["Light requirement", "Energy product", "Location",
                      "Chemical formula", "Historical origin"], labels
    #: Stable step ids in source-declared order; evidence stays on its step.
    ids = [n["id"] for n in visual["nodes"]]
    assert ids == ["step_0", "step_1", "step_2", "step_3", "step_4"], ids
    edges = [(e["source"], e["target"]) for e in visual["edges"]]
    assert edges == [("step_0", "step_1"), ("step_1", "step_2"),
                     ("step_2", "step_3"), ("step_3", "step_4")], edges


def test_process_flow_without_lesson_is_honestly_empty(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_EMPTY_ID, visual_type="process_flow")
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "process_flow"
    assert visual["steps"] == []
    assert visual["nodes"] == []
    assert visual["edges"] == []


# ---- Concept Map grounding -------------------------------------------------

def test_concept_map_concepts_authorized_and_cited(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _seed_course_ground()
    response = _post_visual(client, "learner-token", OBJECTIVE_MAP_ID, visual_type="concept_map")
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    assert visual["visual_type"] == "concept_map"
    concept_ids = {n["id"] for n in visual["nodes"]}
    assert concept_ids == {CONCEPT_PHOTO, CONCEPT_RESP, CONCEPT_COMB}, concept_ids
    #: Every node's citation (when present) resolves to a real chunk of this course.
    all_chunks = {
        CHUNK_PHOTO_LIGHT, CHUNK_PHOTO_LIGHT2, CHUNK_PHOTO_ENERGY,
        CHUNK_PHOTO_FORMULA, CHUNK_PHOTO_FAME, CHUNK_RESP_LIGHT,
        CHUNK_RESP_ENERGY, CHUNK_RESP_LOCATION_MITO, CHUNK_RESP_LOCATION_CYTO,
        CHUNK_COMB_NOTE, CHUNK_CHEM_NOTE,
    }
    for node in visual["nodes"]:
        if node.get("citation"):
            assert node["citation"]["chunk_id"] in all_chunks, node


def test_concept_map_rejects_unaccepted_model_suggested_edges(mu_isolated_root, monkeypatch, as_user):
    """Edges come only from accepted source_sequence/owner_edited suggestions.

    An accepted model_suggestion and a merely-suggested source_sequence must
    never become visual edges; an accepted source_sequence edge must.
    """
    client, users = _client(mu_isolated_root, monkeypatch)

    from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION as CV
    from deeptutor.learning.course_factory.models import PrerequisiteSuggestion
    from deeptutor.learning.course_factory.store import CourseStore

    with as_user(users["learner"]["id"]):
        _seed_course_ground()
        store = CourseStore()
        course = store.load(COURSE_GROUND)
        revision = course.revision(1)
        revision.outline.prerequisites = [
            #: accepted + source_sequence -> becomes an edge.
            PrerequisiteSuggestion(
                id="pr-ok", prerequisite_concept_id=CONCEPT_PHOTO,
                dependent_concept_id=CONCEPT_RESP, rationale="page 2",
                basis="source_sequence", status="accepted",
                evidence_ids=[CHUNK_PHOTO_LIGHT],
            ),
            #: accepted + model_suggestion -> must NOT become an edge.
            PrerequisiteSuggestion(
                id="pr-model", prerequisite_concept_id=CONCEPT_PHOTO,
                dependent_concept_id=CONCEPT_COMB, rationale="model said so",
                basis="model_suggestion", status="accepted",
            ),
            #: source_sequence + merely suggested -> must NOT become an edge.
            PrerequisiteSuggestion(
                id="pr-sugg", prerequisite_concept_id=CONCEPT_RESP,
                dependent_concept_id=CONCEPT_COMB, rationale="suggested",
                basis="source_sequence", status="suggested",
            ),
        ]
        store.save(course, expected_version=course.version)

    response = _post_visual(client, "learner-token", OBJECTIVE_MAP_ID, visual_type="concept_map")
    assert response.status_code == 200, response.text
    visual = response.json()["visual"]
    edges = [(e["source"], e["target"], e["relation"]) for e in visual["edges"]]
    assert ("c_photo", "c_resp", "source_sequence") in edges, edges
    assert not any(s == CONCEPT_PHOTO and t == CONCEPT_COMB for s, t, _ in edges), edges
    assert not any(s == CONCEPT_RESP and t == CONCEPT_COMB for s, t, _ in edges), edges
