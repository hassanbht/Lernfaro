"""Deterministic evidence-evaluation fixture for Phase 4.23.

Seeds a published, multi-source course whose authorised learning materials
deliberately exercise every grounding scenario required by Phase 4.23:

* Scenario A - clearly supported information (explicit fact + citation).
* Scenario B - entity mentioned without the requested property (missing cell).
* Scenario C - same entity + attribute in several passages; the value matches
  the exact cited passage; an unrelated sentence naming the entity is not
  substituted.
* Scenario D - negation preserved ("does not need light"), never reversed.
* Scenario E - conflicting sources (mitochondria vs cytoplasm for the same
  entity x dimension) -> explicit conflict state, both identities preserved.
* Scenario F - weak lexical match (query terms present, no fact) -> missing.
* Scenario G - repeated identifiers across documents (same page, same section
  id, different digest/chunk) -> citations stay document-scoped.
* Scenario H - ordered lesson blocks become a Process Flow; a lesson-less
  objective stays honestly empty.

Everything is persisted through the product's own stores (``CourseStore``,
``put_chunks``) so production retrieval reads SQLite, exactly as in Phase 4.22.
Nothing is mocked and nothing is injected as a prebuilt VisualSpec.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

LEARNER_A = "e2e_ground_a"
LEARNER_B = "e2e_ground_b"
PATH_ID = "e2e-ground-path-a"
PASSWORD = "E2e-Passw0rd!46"

DIGEST_A = "d" * 64
DIGEST_B = "e" * 64
DOCUMENT_A = "Energy Sources"
DOCUMENT_B = "Cell Chemistry"

SECTION_ENERGY_A = "s-energy"
SECTION_ENERGY_B = "s-energy"  # same section id, different digest -> Scenario G

COURSE_GROUND = "e2e-ground-course"
OBJECTIVE_COMP_ID = "o_ground_matrix"
OBJECTIVE_FLOW_ID = "o_ground_flow"
OBJECTIVE_MAP_ID = "o_ground_map"
OBJECTIVE_EMPTY_ID = "o_ground_empty"
OBJECTIVE_COMP_TEXT = "Compare photosynthesis, respiration and combustion"
OBJECTIVE_FLOW_TEXT = "Describe the ordered steps of cellular respiration"
OBJECTIVE_MAP_TEXT = "Concepts of cell energy"
OBJECTIVE_EMPTY_TEXT = "A process with no ordered lesson"

CONCEPT_PHOTO = "c_photo"
CONCEPT_RESP = "c_resp"
CONCEPT_COMB = "c_comb"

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

CHUNK_PHOTO_LIGHT_TEXT = "Photosynthesis requires light."
CHUNK_PHOTO_LIGHT2_TEXT = "Photosynthesis requires light."
CHUNK_PHOTO_ENERGY_TEXT = "Photosynthesis stores energy as glucose."
CHUNK_PHOTO_FORMULA_TEXT = "Photosynthesis glucose chemical formula C6H12O6."
#: Names the entity but states no comparison property: never a comparison value.
CHUNK_PHOTO_FAME_TEXT = "Photosynthesis is a famous biological process."
CHUNK_RESP_LIGHT_TEXT = "Cellular respiration does not need light."
CHUNK_RESP_ENERGY_TEXT = "Cellular respiration releases energy as ATP."
CHUNK_RESP_LOCATION_MITO_TEXT = "Cellular respiration location is the mitochondria."
CHUNK_RESP_LOCATION_CYTO_TEXT = "Cellular respiration location is the cytoplasm."
CHUNK_COMB_NOTE_TEXT = "Combustion is a rapid oxidation reaction."
CHUNK_CHEM_NOTE_TEXT = "The chemical process is complex."

CHUNKER_VERSION = 1


def _identity(username: str):
    from deeptutor.multi_user.identity import get_user
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user

    record = get_user(username)
    if record is None:
        raise SystemExit(f"unknown fixture account: {username}")
    return CurrentUser(
        id=str(record["id"]),
        username=username,
        role=str(record.get("role") or "user"),
        scope=scope_for_user(str(record["id"]), is_admin=record.get("role") == "admin"),
    )


def enable_auth() -> None:
    from deeptutor.services.config.runtime_settings import (
        get_runtime_settings_service,
        load_auth_settings,
    )

    settings = load_auth_settings()
    settings["enabled"] = True
    get_runtime_settings_service().save_auth(settings)


def _seed_accounts() -> None:
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import hash_password

    save_user("e2e_ground_admin", hash_password(PASSWORD), role="admin")
    save_user(LEARNER_A, hash_password(PASSWORD), role="user", preset="learner")
    save_user(LEARNER_B, hash_password(PASSWORD), role="user", preset="learner")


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


def _seed_course(course_id: str, title: str) -> None:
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
        id=course_id,
        title=title,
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
            _section(SECTION_ENERGY_A, "Energy", 1, 6,
                     kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A),
            _section(SECTION_ENERGY_B, "Energy", 1, 4,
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
                    title=title,
                    modules=[
                        OutlineModule(
                            id="m1",
                            title="Cell energy",
                            order=0,
                            section_ids=[SECTION_ENERGY_A, SECTION_ENERGY_B],
                            concepts=[
                                OutlineConcept(id=CONCEPT_PHOTO, name="Photosynthesis"),
                                OutlineConcept(id=CONCEPT_RESP, name="Cellular Respiration"),
                                OutlineConcept(id=CONCEPT_COMB, name="Combustion"),
                            ],
                            objectives=[
                                OutlineObjective(
                                    id=OBJECTIVE_COMP_ID,
                                    text=OBJECTIVE_COMP_TEXT,
                                    concept_ids=[CONCEPT_PHOTO, CONCEPT_RESP, CONCEPT_COMB],
                                ),
                                OutlineObjective(
                                    id=OBJECTIVE_FLOW_ID,
                                    text=OBJECTIVE_FLOW_TEXT,
                                    concept_ids=[CONCEPT_RESP],
                                ),
                                OutlineObjective(
                                    id=OBJECTIVE_MAP_ID,
                                    text=OBJECTIVE_MAP_TEXT,
                                    concept_ids=[CONCEPT_PHOTO, CONCEPT_RESP, CONCEPT_COMB],
                                ),
                            ],
                        ),
                        #: Module m2 has NO lesson: used to prove a process flow
                        #: without ordered lesson material is honestly empty.
                        OutlineModule(
                            id="m2",
                            title="Unordered facts",
                            order=1,
                            section_ids=[SECTION_ENERGY_A],
                            concepts=[OutlineConcept(id=CONCEPT_COMB, name="Combustion")],
                            objectives=[
                                OutlineObjective(
                                    id=OBJECTIVE_EMPTY_ID,
                                    text=OBJECTIVE_EMPTY_TEXT,
                                    concept_ids=[CONCEPT_COMB],
                                )
                            ],
                        ),
                    ],
                ),
                lessons=[
                    #: The single lesson of m1 supplies BOTH comparison
                    #: dimensions and the ordered process-flow steps.  Block
                    #: order is the source-declared sequence (Scenario H).
                    Lesson(
                        id="l1",
                        module_id="m1",
                        title="Cell energy",
                        objectives=[OBJECTIVE_FLOW_ID],
                        blocks=[
                            LessonBlock(
                                id="b_light",
                                heading="Light requirement",
                                body="Whether the process needs light.",
                                evidence_ids=[CHUNK_PHOTO_LIGHT],
                            ),
                            LessonBlock(
                                id="b_energy",
                                heading="Energy product",
                                body="What energy carrier the process yields.",
                                evidence_ids=[CHUNK_PHOTO_ENERGY],
                            ),
                            LessonBlock(
                                id="b_location",
                                heading="Location",
                                body="Where in the cell the process occurs.",
                                evidence_ids=[CHUNK_RESP_LOCATION_MITO],
                            ),
                            LessonBlock(
                                id="b_formula",
                                heading="Chemical formula",
                                body="The chemical formula involved.",
                                evidence_ids=[CHUNK_PHOTO_FORMULA],
                            ),
                            #: No source states a historical origin: this
                            #: dimension fails eligibility and is dropped.
                            LessonBlock(
                                id="b_origin",
                                heading="Historical origin",
                                body="When the process was first described.",
                                evidence_ids=[],
                            ),
                        ],
                    ),
                ],
                evidence=[
                    Evidence(id="ev-a", kb_ref="kb-ground", document_key="energy-sources.pdf", page=1,
                             quote=CHUNK_PHOTO_LIGHT_TEXT[:120], verified=True),
                    Evidence(id="ev-b", kb_ref="kb-ground", document_key="cell-chemistry.pdf", page=3,
                             quote=CHUNK_CHEM_NOTE_TEXT[:120], verified=True),
                ],
            )
        ],
    )
    store = CourseStore()
    try:
        store.delete(course_id)
    except Exception:
        pass
    store.create(course)
    store.put_chunks(
        [
            #: Scenario A - clearly supported: Photosynthesis x Light requirement.
            SourceChunk(
                id=CHUNK_PHOTO_LIGHT,
                kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A,
                section_id=SECTION_ENERGY_A, ordinal=0, pages=[1],
                spans=[PageSpan(page=1, start=0, end=len(CHUNK_PHOTO_LIGHT_TEXT))],
                chars=len(CHUNK_PHOTO_LIGHT_TEXT), text=CHUNK_PHOTO_LIGHT_TEXT,
            ),
            #: Scenario C - second independent passage with the SAME value;
            #: deduplicated to one supported cell, never a false conflict.
            SourceChunk(
                id=CHUNK_PHOTO_LIGHT2,
                kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A,
                section_id=SECTION_ENERGY_A, ordinal=1, pages=[6],
                spans=[PageSpan(page=6, start=0, end=len(CHUNK_PHOTO_LIGHT2_TEXT))],
                chars=len(CHUNK_PHOTO_LIGHT2_TEXT), text=CHUNK_PHOTO_LIGHT2_TEXT,
            ),
            #: Scenario A - clearly supported: Photosynthesis x Energy product.
            SourceChunk(
                id=CHUNK_PHOTO_ENERGY,
                kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A,
                section_id=SECTION_ENERGY_A, ordinal=2, pages=[2],
                spans=[PageSpan(page=2, start=0, end=len(CHUNK_PHOTO_ENERGY_TEXT))],
                chars=len(CHUNK_PHOTO_ENERGY_TEXT), text=CHUNK_PHOTO_ENERGY_TEXT,
            ),
            #: Scenario A - supported multi-source cell: Photosynthesis x Chemical formula.
            SourceChunk(
                id=CHUNK_PHOTO_FORMULA,
                kb_ref="kb-ground", document_key="cell-chemistry.pdf", source_digest=DIGEST_B,
                section_id=SECTION_ENERGY_B, ordinal=0, pages=[2],
                spans=[PageSpan(page=2, start=0, end=len(CHUNK_PHOTO_FORMULA_TEXT))],
                chars=len(CHUNK_PHOTO_FORMULA_TEXT), text=CHUNK_PHOTO_FORMULA_TEXT,
            ),
            #: Scenario C negative control - names the entity, no dimension keyword.
            SourceChunk(
                id=CHUNK_PHOTO_FAME,
                kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A,
                section_id=SECTION_ENERGY_A, ordinal=3, pages=[6],
                spans=[PageSpan(page=6, start=0, end=len(CHUNK_PHOTO_FAME_TEXT))],
                chars=len(CHUNK_PHOTO_FAME_TEXT), text=CHUNK_PHOTO_FAME_TEXT,
            ),
            #: Scenario D - negation preserved: Cellular Respiration x Light requirement.
            SourceChunk(
                id=CHUNK_RESP_LIGHT,
                kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A,
                section_id=SECTION_ENERGY_A, ordinal=4, pages=[3],
                spans=[PageSpan(page=3, start=0, end=len(CHUNK_RESP_LIGHT_TEXT))],
                chars=len(CHUNK_RESP_LIGHT_TEXT), text=CHUNK_RESP_LIGHT_TEXT,
            ),
            #: Scenario A - supported: Cellular Respiration x Energy product.
            SourceChunk(
                id=CHUNK_RESP_ENERGY,
                kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A,
                section_id=SECTION_ENERGY_A, ordinal=5, pages=[4],
                spans=[PageSpan(page=4, start=0, end=len(CHUNK_RESP_ENERGY_TEXT))],
                chars=len(CHUNK_RESP_ENERGY_TEXT), text=CHUNK_RESP_ENERGY_TEXT,
            ),
            #: Scenario E + G part 1 - conflict: mitochondria (doc A, page 3).
            SourceChunk(
                id=CHUNK_RESP_LOCATION_MITO,
                kb_ref="kb-ground", document_key="energy-sources.pdf", source_digest=DIGEST_A,
                section_id=SECTION_ENERGY_A, ordinal=6, pages=[3],
                spans=[PageSpan(page=3, start=0, end=len(CHUNK_RESP_LOCATION_MITO_TEXT))],
                chars=len(CHUNK_RESP_LOCATION_MITO_TEXT), text=CHUNK_RESP_LOCATION_MITO_TEXT,
            ),
            #: Scenario E + G part 2 - conflict: cytoplasm (doc B, page 3 -> same
            #: page number and section id as part 1, different digest/chunk).
            SourceChunk(
                id=CHUNK_RESP_LOCATION_CYTO,
                kb_ref="kb-ground", document_key="cell-chemistry.pdf", source_digest=DIGEST_B,
                section_id=SECTION_ENERGY_B, ordinal=1, pages=[3],
                spans=[PageSpan(page=3, start=0, end=len(CHUNK_RESP_LOCATION_CYTO_TEXT))],
                chars=len(CHUNK_RESP_LOCATION_CYTO_TEXT), text=CHUNK_RESP_LOCATION_CYTO_TEXT,
            ),
            #: Scenario B - entity mentioned without requested property: Combustion
            #: is named but no location/energy property is stated anywhere.
            SourceChunk(
                id=CHUNK_COMB_NOTE,
                kb_ref="kb-ground", document_key="cell-chemistry.pdf", source_digest=DIGEST_B,
                section_id=SECTION_ENERGY_B, ordinal=2, pages=[1],
                spans=[PageSpan(page=1, start=0, end=len(CHUNK_COMB_NOTE_TEXT))],
                chars=len(CHUNK_COMB_NOTE_TEXT), text=CHUNK_COMB_NOTE_TEXT,
            ),
            #: Scenario F - weak lexical match: "chemical" present, no formula fact.
            SourceChunk(
                id=CHUNK_CHEM_NOTE,
                kb_ref="kb-ground", document_key="cell-chemistry.pdf", source_digest=DIGEST_B,
                section_id=SECTION_ENERGY_B, ordinal=3, pages=[4],
                spans=[PageSpan(page=4, start=0, end=len(CHUNK_CHEM_NOTE_TEXT))],
                chars=len(CHUNK_CHEM_NOTE_TEXT), text=CHUNK_CHEM_NOTE_TEXT,
            ),
        ],
        chunker_version=CV,
        extraction_fingerprint="e2e-ground-fp",
        structure_revision=1,
    )


def seed() -> dict[str, Any]:
    enable_auth()
    _seed_accounts()

    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(LEARNER_A)):
        _seed_course(COURSE_GROUND, "Cell energy grounding")

    # Prove production retrieval can see the seeded evidence.
    with user_context(_identity(LEARNER_A)):
        from deeptutor.learning.course_factory.retrieval import retrieve
        from deeptutor.learning.course_factory.store import CourseStore

        course = CourseStore().load(COURSE_GROUND)
        sections = [section for section in course.sections if section.review != "excluded"]
        pack = retrieve(
            CourseStore(),
            pins=course.sources,
            sections=sections,
            query=f"{OBJECTIVE_COMP_TEXT} photosynthesis respiration combustion light energy",
        )
    if not pack.chunk_ids:
        raise SystemExit(
            "grounding fixture: retrieval returned no evidence "
            f"hits={pack.chunk_ids!r}"
        )

    return {
        "learner_a": {"username": LEARNER_A, "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "password": PASSWORD},
        "course_ground": COURSE_GROUND,
        "revision": 1,
        "objective_comp_id": OBJECTIVE_COMP_ID,
        "objective_flow_id": OBJECTIVE_FLOW_ID,
        "objective_map_id": OBJECTIVE_MAP_ID,
        "objective_empty_id": OBJECTIVE_EMPTY_ID,
        "objective_comp_text": OBJECTIVE_COMP_TEXT,
        "objective_flow_text": OBJECTIVE_FLOW_TEXT,
        "objective_map_text": OBJECTIVE_MAP_TEXT,
        "objective_empty_text": OBJECTIVE_EMPTY_TEXT,
        "document_a": DOCUMENT_A,
        "document_b": DOCUMENT_B,
        "digest_a": DIGEST_A,
        "digest_b": DIGEST_B,
        "chunk_photo_light": CHUNK_PHOTO_LIGHT,
        "chunk_photo_light2": CHUNK_PHOTO_LIGHT2,
        "chunk_photo_energy": CHUNK_PHOTO_ENERGY,
        "chunk_photo_formula": CHUNK_PHOTO_FORMULA,
        "chunk_photo_fame": CHUNK_PHOTO_FAME,
        "chunk_resp_light": CHUNK_RESP_LIGHT,
        "chunk_resp_energy": CHUNK_RESP_ENERGY,
        "chunk_resp_location_mito": CHUNK_RESP_LOCATION_MITO,
        "chunk_resp_location_cyto": CHUNK_RESP_LOCATION_CYTO,
        "chunk_comb_note": CHUNK_COMB_NOTE,
        "chunk_chem_note": CHUNK_CHEM_NOTE,
        "section_energy_a": SECTION_ENERGY_A,
        "section_energy_b": SECTION_ENERGY_B,
        "concept_photo": CONCEPT_PHOTO,
        "concept_resp": CONCEPT_RESP,
        "concept_comb": CONCEPT_COMB,
        "learning_path": PATH_ID,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["seed"])
    args = parser.parse_args()
    if args.command == "seed":
        print(json.dumps(seed(), sort_keys=True))


if __name__ == "__main__":
    main()
