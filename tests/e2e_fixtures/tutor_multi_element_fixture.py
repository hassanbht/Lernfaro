"""Deterministic multi-element fixture for Phase 4.21 Visual Tutor generation.

Seeds a published course whose authorised learning materials genuinely support:

* a Concept Map with three distinct concepts and two accepted, source-grounded
  prerequisite relationships; and
* a Process Flow with three explicitly ordered lesson-block steps.

All data is persisted through the product's own stores
(``CourseStore``, ``put_chunks``) so the live backend reads exactly these
files. Nothing is mocked and nothing is injected as a prebuilt VisualSpec.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

LEARNER_A = "e2e_multi_a"
LEARNER_B = "e2e_multi_b"
PATH_ID = "e2e-multi-path-a"
PASSWORD = "E2e-Passw0rd!46"

DIGEST_C = "c" * 64
DIGEST_C2 = "d" * 64
DOCUMENT_C = "Biology Basics"
DOCUMENT_C2 = "Chemistry Primer"
SECTION_CELLS = "s-cells"
SECTION_PROCESSES = "s-processes"
SECTION_C2 = "s-reactions"

COURSE_C = "e2e-multi-course-c"

OBJECTIVE_MAP_ID = "o_multi_map"
OBJECTIVE_MAP_TEXT = "Explain how photosynthesis converts light to stored energy"
OBJECTIVE_FLOW_ID = "o_multi_flow"
OBJECTIVE_FLOW_TEXT = "Describe the ordered steps of photosynthesis"

#: Concepts authored in the module outline.
CONCEPT_PHOTO = "c_photo"
CONCEPT_CHLORO = "c_chloro"
CONCEPT_SUGAR = "c_sugar"

#: Persisted chunks, one per concept, each grounding its own citation.
CHUNK_PHOTO = "chunk:e2e-multi-photo-0"
CHUNK_CHLORO = "chunk:e2e-multi-chloro-0"
CHUNK_SUGAR = "chunk:e2e-multi-sugar-0"
CHUNK_C2_SUGAR = "chunk:e2e-multi-c2-sugar-0"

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
    from tests.e2e_fixtures.accounts import provision_account

    provision_account("e2e_multi_admin", PASSWORD, role="admin", preset="standard")
    provision_account(LEARNER_A, PASSWORD, role="user")
    provision_account(LEARNER_B, PASSWORD, role="user")


def _section(section_id: str, title: str, start: int, end: int, *, kb_ref, document_key, source_digest):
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
    """A published, multi-source course with a concept map and a process flow."""
    from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION as CV
    from deeptutor.learning.course_factory.models import (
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
        id=course_id,
        title=title,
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
            _section(SECTION_CELLS, "Cells and pigments", 1, 5,
                     kb_ref="kb-multi", document_key="biology.pdf", source_digest=DIGEST_C),
            _section(SECTION_PROCESSES, "Energy processes", 6, 10,
                     kb_ref="kb-multi", document_key="biology.pdf", source_digest=DIGEST_C),
            _section(SECTION_C2, "Carbohydrate reactions", 1, 4,
                     kb_ref="kb-multi", document_key="chemistry.pdf", source_digest=DIGEST_C2),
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
                                    text=OBJECTIVE_MAP_TEXT,
                                    concept_ids=[
                                        CONCEPT_PHOTO,
                                        CONCEPT_CHLORO,
                                        CONCEPT_SUGAR,
                                    ],
                                ),
                                OutlineObjective(
                                    id=OBJECTIVE_FLOW_ID,
                                    text=OBJECTIVE_FLOW_TEXT,
                                    concept_ids=[CONCEPT_PHOTO],
                                ),
                            ],
                        )
                    ],
                    prerequisites=[
                        # Chlorophyll is a prerequisite of photosynthesis.
                        PrerequisiteSuggestion(
                            id="pre chloro->photo",
                            prerequisite_concept_id=CONCEPT_CHLORO,
                            dependent_concept_id=CONCEPT_PHOTO,
                            rationale="Chlorophyll absorbs the light photosynthesis needs.",
                            basis="source_sequence",
                            status="accepted",
                            evidence_ids=[CHUNK_CHLORO],
                        ),
                        # Photosynthesis is a prerequisite of glucose production.
                        PrerequisiteSuggestion(
                            id="pre photo->sugar",
                            prerequisite_concept_id=CONCEPT_PHOTO,
                            dependent_concept_id=CONCEPT_SUGAR,
                            rationale="Photosynthesis produces the glucose the plant stores.",
                            basis="source_sequence",
                            status="accepted",
                            evidence_ids=[CHUNK_PHOTO],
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
        chunker_version=CV,
        extraction_fingerprint="e2e-multi-fp",
        structure_revision=1,
    )


def seed() -> dict[str, Any]:
    enable_auth()
    _seed_accounts()

    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(LEARNER_A)):
        _seed_course(COURSE_C, "Plant biology")
        _seed_learning_state(PATH_ID)

    # Prove production retrieval can see the seeded evidence for both objectives.
    with user_context(_identity(LEARNER_A)):
        from deeptutor.learning.course_factory.retrieval import retrieve
        from deeptutor.learning.course_factory.store import CourseStore

        course = CourseStore().load(COURSE_C)
        sections = [section for section in course.sections if section.review != "excluded"]
        pack_map = retrieve(
            CourseStore(),
            pins=course.sources,
            sections=sections,
            query=f"{OBJECTIVE_MAP_TEXT} photosynthesis chlorophyll glucose",
        )
        pack_flow = retrieve(
            CourseStore(),
            pins=course.sources,
            sections=sections,
            query=f"{OBJECTIVE_FLOW_TEXT} photosynthesis",
        )
    if CHUNK_PHOTO not in pack_map.chunk_ids:
        raise SystemExit(
            "multi-element fixture: map retrieval returned no evidence "
            f"hits={pack_map.chunk_ids!r}"
        )
    if CHUNK_CHLORO not in pack_flow.chunk_ids:
        raise SystemExit(
            "multi-element fixture: flow retrieval returned no evidence "
            f"hits={pack_flow.chunk_ids!r}"
        )

    return {
        "learner_a": {"username": LEARNER_A, "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "password": PASSWORD},
        "course_c": COURSE_C,
        "revision": 1,
        "objective_map_id": OBJECTIVE_MAP_ID,
        "objective_map_text": OBJECTIVE_MAP_TEXT,
        "objective_flow_id": OBJECTIVE_FLOW_ID,
        "objective_flow_text": OBJECTIVE_FLOW_TEXT,
        "document_c": DOCUMENT_C,
        "document_c2": DOCUMENT_C2,
        "digest_c": DIGEST_C,
        "digest_c2": DIGEST_C2,
        "chunk_photo": CHUNK_PHOTO,
        "chunk_chloro": CHUNK_CHLORO,
        "chunk_sugar": CHUNK_SUGAR,
        "chunk_c2_sugar": CHUNK_C2_SUGAR,
        "section_cells": SECTION_CELLS,
        "section_processes": SECTION_PROCESSES,
        "learning_path": PATH_ID,
    }


def _seed_learning_state(path_id: str) -> None:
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
        name="Plant biology goal",
        modules=[
            LearningModule(
                id="m1",
                name="Plant biology",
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
    store = LearningStore()
    existing = store.load(path_id)
    if existing is not None:
        progress.version = existing.version
    store.save(progress)


def snapshot(username: str) -> dict[str, Any]:
    """Canonical authoritative learner state for one account."""
    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(username)):
        from deeptutor.learning.course_factory.store import CourseStore
        from deeptutor.learning.storage import LearningStore

        learning = LearningStore()
        paths: dict[str, Any] = {}
        for path_id in learning.list_all():
            progress = learning.load(path_id)
            if progress is None:
                continue
            paths[path_id] = json.loads(progress.model_dump_json())
        courses = CourseStore().list_courses()
        chunks = 0
        for course in courses:
            for pin in course.sources:
                try:
                    chunks += len(
                        CourseStore().chunks_for_source(
                            kb_ref=pin.kb_ref,
                            document_key=pin.document_key,
                            source_digest=pin.source_digest,
                        )
                    )
                except Exception:
                    continue
        return {
            "username": username,
            "paths": paths,
            "courses": {
                course.id: {
                    "version": course.version,
                    "sections": len(course.sections),
                    "sources": len(course.sources),
                }
                for course in courses
            },
            "chunk_count": chunks,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["seed", "snapshot"])
    parser.add_argument("--username", default=LEARNER_A)
    args = parser.parse_args()
    if args.command == "seed":
        print(json.dumps(seed(), sort_keys=True))
    elif args.command == "snapshot":
        print(json.dumps(snapshot(args.username), sort_keys=True))


if __name__ == "__main__":
    main()
