"""Deterministic multi-source fixture for Phase 4.22 Comparison Matrix.

Seeds a published course whose authorised learning materials genuinely support:

* two comparable entities (Photosynthesis, Cellular Respiration);
* five comparison dimensions, four grounded in the sources and one
  (Historical origin) that no source covers, so missing cells stay missing;
* several populated cells, including a multi-source cell whose citation resolves
  to the chemistry document; and
* at least one intentionally unsupported cell.

All data is persisted through the product's own stores (``CourseStore``,
``put_chunks``) so the live backend reads exactly these files. Nothing is
mocked and nothing is injected as a prebuilt VisualSpec.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

LEARNER_A = "e2e_comp_a"
LEARNER_B = "e2e_comp_b"
PATH_ID = "e2e-comp-path-a"
PASSWORD = "E2e-Passw0rd!46"

DIGEST_BIO = "b" * 64
DIGEST_CHEM = "c" * 64
DOCUMENT_BIO = "Biology Basics"
DOCUMENT_CHEM = "Chemistry Primer"
SECTION_ENERGY = "s-energy"
SECTION_CHEM = "s-chem"

COURSE_COMP = "e2e-comp-course"
OBJECTIVE_COMP_ID = "o_comp_matrix"
OBJECTIVE_COMP_TEXT = "Compare photosynthesis and cellular respiration"

CONCEPT_PHOTO = "c_photo"
CONCEPT_RESPIRATION = "c_respiration"

CHUNK_PHOTO_LIGHT = "chunk:comp-photo-light-0"
CHUNK_PHOTO_ENERGY = "chunk:comp-photo-energy-0"
CHUNK_PHOTO_LOCATION = "chunk:comp-photo-location-0"
CHUNK_RESP_LIGHT = "chunk:comp-resp-light-0"
CHUNK_RESP_ENERGY = "chunk:comp-resp-energy-0"
CHUNK_RESP_LOCATION = "chunk:comp-resp-location-0"
CHUNK_CHEM_SUGAR = "chunk:comp-chem-sugar-0"

CHUNK_PHOTO_LIGHT_TEXT = "Photosynthesis requires light."
CHUNK_PHOTO_ENERGY_TEXT = "Photosynthesis stores energy as glucose."
CHUNK_PHOTO_LOCATION_TEXT = "Photosynthesis location is the chloroplasts."
CHUNK_RESP_LIGHT_TEXT = "Cellular respiration does not need light."
CHUNK_RESP_ENERGY_TEXT = "Cellular respiration releases energy as ATP."
CHUNK_RESP_LOCATION_TEXT = "Cellular respiration location is the mitochondria."
#: The chemistry source is short so it wins the lexical contest for the shared
#: "Photosynthesis" term on the chemistry dimension.  It deliberately contains
#: no respiration term, so the respiration cell on this dimension stays missing.
CHUNK_CHEM_SUGAR_TEXT = "Photosynthesis glucose chemical formula C6H12O6."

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

    save_user("e2e_comp_admin", hash_password(PASSWORD), role="admin")
    save_user(LEARNER_A, hash_password(PASSWORD), role="user", preset="learner")
    save_user(LEARNER_B, hash_password(PASSWORD), role="user", preset="learner")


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
    """A published, multi-source course backing a comparison matrix."""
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
            _section(SECTION_ENERGY, "Energy", 1, 6,
                     kb_ref="kb-comp", document_key="biology.pdf", source_digest=DIGEST_BIO),
            _section(SECTION_CHEM, "Chemistry", 1, 2,
                     kb_ref="kb-comp", document_key="chemistry.pdf", source_digest=DIGEST_CHEM),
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
                            section_ids=[SECTION_ENERGY, SECTION_CHEM],
                            concepts=[
                                OutlineConcept(id=CONCEPT_PHOTO, name="Photosynthesis"),
                                OutlineConcept(id=CONCEPT_RESPIRATION, name="Cellular Respiration"),
                            ],
                            objectives=[
                                OutlineObjective(
                                    id=OBJECTIVE_COMP_ID,
                                    text=OBJECTIVE_COMP_TEXT,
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
                            LessonBlock(
                                id="d_light",
                                heading="Light requirement",
                                body="Whether the process needs light.",
                                evidence_ids=[],
                            ),
                            LessonBlock(
                                id="d_energy",
                                heading="Energy product",
                                body="What energy carrier the process yields.",
                                evidence_ids=[],
                            ),
                            LessonBlock(
                                id="d_location",
                                heading="Location",
                                body="Where in the cell the process occurs.",
                                evidence_ids=[],
                            ),
                            LessonBlock(
                                id="d_chemistry",
                                heading="Chemical formula",
                                body="The chemical formula involved.",
                                evidence_ids=[],
                            ),
                            #: No source covers history, so every cell on this
                            #: dimension must stay missing.
                            LessonBlock(
                                id="d_history",
                                heading="Historical origin",
                                body="When the process was first described.",
                                evidence_ids=[],
                            ),
                        ],
                    )
                ],
                evidence=[
                    Evidence(
                        id="ev-bio",
                        kb_ref="kb-comp",
                        document_key="biology.pdf",
                        page=2,
                        quote=CHUNK_PHOTO_LIGHT_TEXT[:120],
                        verified=True,
                    ),
                    Evidence(
                        id="ev-chem",
                        kb_ref="kb-comp",
                        document_key="chemistry.pdf",
                        page=2,
                        quote=CHUNK_CHEM_SUGAR_TEXT[:120],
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
                id=CHUNK_PHOTO_LIGHT,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=0,
                pages=[1],
                spans=[PageSpan(page=1, start=0, end=len(CHUNK_PHOTO_LIGHT_TEXT))],
                chars=len(CHUNK_PHOTO_LIGHT_TEXT),
                text=CHUNK_PHOTO_LIGHT_TEXT,
            ),
            SourceChunk(
                id=CHUNK_PHOTO_ENERGY,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=1,
                pages=[2],
                spans=[PageSpan(page=2, start=0, end=len(CHUNK_PHOTO_ENERGY_TEXT))],
                chars=len(CHUNK_PHOTO_ENERGY_TEXT),
                text=CHUNK_PHOTO_ENERGY_TEXT,
            ),
            SourceChunk(
                id=CHUNK_PHOTO_LOCATION,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=2,
                pages=[3],
                spans=[PageSpan(page=3, start=0, end=len(CHUNK_PHOTO_LOCATION_TEXT))],
                chars=len(CHUNK_PHOTO_LOCATION_TEXT),
                text=CHUNK_PHOTO_LOCATION_TEXT,
            ),
            SourceChunk(
                id=CHUNK_RESP_LIGHT,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=3,
                pages=[4],
                spans=[PageSpan(page=4, start=0, end=len(CHUNK_RESP_LIGHT_TEXT))],
                chars=len(CHUNK_RESP_LIGHT_TEXT),
                text=CHUNK_RESP_LIGHT_TEXT,
            ),
            SourceChunk(
                id=CHUNK_RESP_ENERGY,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=4,
                pages=[5],
                spans=[PageSpan(page=5, start=0, end=len(CHUNK_RESP_ENERGY_TEXT))],
                chars=len(CHUNK_RESP_ENERGY_TEXT),
                text=CHUNK_RESP_ENERGY_TEXT,
            ),
            SourceChunk(
                id=CHUNK_RESP_LOCATION,
                kb_ref="kb-comp",
                document_key="biology.pdf",
                source_digest=DIGEST_BIO,
                section_id=SECTION_ENERGY,
                ordinal=5,
                pages=[6],
                spans=[PageSpan(page=6, start=0, end=len(CHUNK_RESP_LOCATION_TEXT))],
                chars=len(CHUNK_RESP_LOCATION_TEXT),
                text=CHUNK_RESP_LOCATION_TEXT,
            ),
            SourceChunk(
                id=CHUNK_CHEM_SUGAR,
                kb_ref="kb-comp",
                document_key="chemistry.pdf",
                source_digest=DIGEST_CHEM,
                section_id=SECTION_CHEM,
                ordinal=0,
                pages=[2],
                spans=[PageSpan(page=2, start=0, end=len(CHUNK_CHEM_SUGAR_TEXT))],
                chars=len(CHUNK_CHEM_SUGAR_TEXT),
                text=CHUNK_CHEM_SUGAR_TEXT,
            ),
        ],
        chunker_version=CV,
        extraction_fingerprint="e2e-comp-fp",
        structure_revision=1,
    )


def seed() -> dict[str, Any]:
    enable_auth()
    _seed_accounts()

    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(LEARNER_A)):
        _seed_course(COURSE_COMP, "Cell energy")
        _seed_learning_state(PATH_ID)

    # Prove production retrieval can see the seeded evidence.
    with user_context(_identity(LEARNER_A)):
        from deeptutor.learning.course_factory.retrieval import retrieve
        from deeptutor.learning.course_factory.store import CourseStore

        course = CourseStore().load(COURSE_COMP)
        sections = [section for section in course.sections if section.review != "excluded"]
        pack = retrieve(
            CourseStore(),
            pins=course.sources,
            sections=sections,
            query=f"{OBJECTIVE_COMP_TEXT} photosynthesis cellular respiration",
        )
    if not pack.chunk_ids:
        raise SystemExit(
            "comparison fixture: retrieval returned no evidence "
            f"hits={pack.chunk_ids!r}"
        )

    return {
        "learner_a": {"username": LEARNER_A, "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "password": PASSWORD},
        "course_comp": COURSE_COMP,
        "revision": 1,
        "objective_comp_id": OBJECTIVE_COMP_ID,
        "objective_comp_text": OBJECTIVE_COMP_TEXT,
        "document_bio": DOCUMENT_BIO,
        "document_chem": DOCUMENT_CHEM,
        "digest_bio": DIGEST_BIO,
        "digest_chem": DIGEST_CHEM,
        "chunk_photo_light": CHUNK_PHOTO_LIGHT,
        "chunk_photo_energy": CHUNK_PHOTO_ENERGY,
        "chunk_photo_location": CHUNK_PHOTO_LOCATION,
        "chunk_resp_light": CHUNK_RESP_LIGHT,
        "chunk_resp_energy": CHUNK_RESP_ENERGY,
        "chunk_resp_location": CHUNK_RESP_LOCATION,
        "chunk_chem_sugar": CHUNK_CHEM_SUGAR,
        "section_energy": SECTION_ENERGY,
        "section_chem": SECTION_CHEM,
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
    from deeptutor.learning.models import PendingOption, PracticeItem

    progress = LearningProgress(
        book_id=path_id,
        name="Cell energy goal",
        modules=[
            LearningModule(
                id="m1",
                name="Cell energy",
                order=0,
                knowledge_points=[
                    KnowledgePoint(
                        id="kp1",
                        name="Photosynthesis",
                        type="memory",
                        module_id="m1",
                        course_id=COURSE_COMP,
                        course_module_id="m1",
                        course_concept_id=CONCEPT_PHOTO,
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
        practice_items=[
            PracticeItem(
                item_id="item-kp1",
                knowledge_point_id="kp1",
                prompt="Which statement about photosynthesis is correct?",
                options=[
                    PendingOption(label="A", body="Photosynthesis converts light energy into chemical energy."),
                    PendingOption(label="B", body="Photosynthesis happens only at night."),
                    PendingOption(label="C", body="Photosynthesis produces carbon dioxide as fuel."),
                ],
                expected_label="A",
                explanation="Photosynthesis converts light energy into stored chemical energy.",
                difficulty="easy",
            )
        ],
    )
    store = LearningStore()
    existing = store.load(path_id)
    if existing is not None:
        progress.version = existing.version
    store.save(progress)


def clear_interactions() -> None:
    """Abandon all active interactions on the comparison E2E path so each journey
    starts from a clean path.  Previous journeys may leave an unfinished practice
    interaction that would trigger ``pending_elsewhere`` and block a new start.
    Abandoning (not deleting) preserves the interaction record while clearing the
    active slot.  This is test-only infrastructure; it is never exposed through a
    production-facing API endpoint."""
    from deeptutor.multi_user.paths import user_context
    from deeptutor.learning.storage import LearningStore

    with user_context(_identity(LEARNER_A)):
        store = LearningStore()
        store.mutate(PATH_ID, lambda tx: tx.abandon_active_interactions(), create=True)


def snapshot(username: str) -> dict[str, Any]:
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
    parser.add_argument("command", choices=["seed", "snapshot", "clear_interactions"])
    parser.add_argument("--username", default=LEARNER_A)
    args = parser.parse_args()
    if args.command == "seed":
        payload = seed()
    elif args.command == "snapshot":
        payload = snapshot(args.username)
    elif args.command == "clear_interactions":
        clear_interactions()
        payload = {"status": "cleared", "path_id": PATH_ID}
    print(json.dumps(payload, sort_keys=True))


if __name__ == "__main__":
    main()
