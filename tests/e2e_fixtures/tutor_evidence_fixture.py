"""Deterministic live-E2E fixture for the Adaptive -> Visual Tutor journey.

The live suite drives a real backend and a real frontend, so it needs real
persisted data rather than an intercepted response. This module seeds that data
through the product's own services:

* two learner accounts (``save_user``), so cross-user isolation can be tested
  with two independently authenticated sessions instead of one cookie;
* one published course per learner with a pinned source digest, two book
  sections, two authored objectives/concepts and source chunks persisted via
  ``CourseStore.put_chunks`` — the store production retrieval reads;
* one mastery path with mastery, a quiz attempt, repetition state and a review
  queue, so "the Visual Tutor did not change the learner" is a claim about real
  records rather than about empty documents.

Nothing here is mocked and nothing is written into a second store: the backend
process running against the same ``DEEPTUTOR_HOME`` reads exactly these files.

Usage::

    python -m tests.e2e_fixtures.tutor_evidence_fixture seed
    python -m tests.e2e_fixtures.tutor_evidence_fixture snapshot --username x
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

LEARNER_A = "e2e_tutor_a"
LEARNER_B = "e2e_tutor_b"
PASSWORD = "E2e-Passw0rd!46"
ADMIN = "e2e_admin"

DIGEST_A = "b" * 64
DOCUMENT_A = "Plant Energy Systems"
SECTION_A = "Light Reactions"
CHUNK_A = "chunk:e2e-light-0"
CHUNK_A_TEXT = (
    "Photosynthesis converts light energy into chemical energy. Chlorophyll "
    "absorbs light, and the plant stores the resulting energy as sugar."
)
APPENDIX_CHUNK_A = "chunk:e2e-appendix-0"
APPENDIX_CHUNK_A_TEXT = "Appendix: printing history and cover design notes."

COURSE_A = "e2e-tutor-course-a"
COURSE_B = "e2e-tutor-course-b"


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
    """Turn auth on in this runtime home so the live backend enforces sessions."""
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

    # The first account becomes the admin, as it does in a real deployment.
    save_user(ADMIN, hash_password(PASSWORD), role="admin")
    save_user(LEARNER_A, hash_password(PASSWORD), role="user", preset="learner")
    save_user(LEARNER_B, hash_password(PASSWORD), role="user", preset="learner")


def _section(
    section_id: str, title: str, start: int, end: int, *, confidence: str = "high"
):
    from deeptutor.learning.course_factory.models import BookSection

    return BookSection(
        id=section_id,
        kb_ref="kb-e2e",
        document_key="plants.pdf",
        source_digest=DIGEST_A,
        title=title,
        level=1,
        start_page=start,
        end_page=end,
        confidence=confidence,
        structure_revision=1,
    )


def _seed_course(course_id: str, title: str, *, suffix: str = "") -> None:
    """A published course whose objective ``o1`` has retrievable evidence.

    ``suffix`` keeps the two learners' chunk ids distinct, so a test can hand
    learner A a chunk id that belongs to learner B's course and require it not
    to resolve.
    """
    from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION
    from deeptutor.learning.course_factory.models import (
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
        title=title,
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-e2e",
                document_key="plants.pdf",
                title=DOCUMENT_A,
                source_digest=DIGEST_A,
                page_count=12,
            )
        ],
        sections=[
            _section("s-light", SECTION_A, 1, 6),
            _section("s-appendix", "Appendix", 7, 12, confidence="low"),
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
    try:
        store.delete(course_id)
    except Exception:
        pass
    store.create(course)
    light_chunk_id = f"chunk:e2e-{suffix}light-0"
    appendix_chunk_id = f"chunk:e2e-{suffix}appendix-0"
    store.put_chunks(
        [
            SourceChunk(
                id=light_chunk_id,
                kb_ref="kb-e2e",
                document_key="plants.pdf",
                source_digest=DIGEST_A,
                section_id="s-light",
                ordinal=0,
                pages=[2, 3],
                spans=[
                    PageSpan(page=2, start=0, end=70),
                    PageSpan(page=3, start=70, end=len(CHUNK_A_TEXT)),
                ],
                chars=len(CHUNK_A_TEXT),
                text=CHUNK_A_TEXT,
            ),
            SourceChunk(
                id=appendix_chunk_id,
                kb_ref="kb-e2e",
                document_key="plants.pdf",
                source_digest=DIGEST_A,
                section_id="s-appendix",
                ordinal=0,
                pages=[9],
                spans=[PageSpan(page=9, start=0, end=len(APPENDIX_CHUNK_A_TEXT))],
                chars=len(APPENDIX_CHUNK_A_TEXT),
                text=APPENDIX_CHUNK_A_TEXT,
            ),
        ],
        chunker_version=CHUNKER_VERSION,
        extraction_fingerprint="e2e-fp",
        structure_revision=1,
    )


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
    store = LearningStore()
    existing = store.load(path_id)
    if existing is not None:
        # Idempotent re-seed: save() is compare-and-swap on the aggregate
        # revision, so a second run states the revision it is replacing.
        progress.version = existing.version
    store.save(progress)


def seed() -> dict[str, Any]:
    from deeptutor.multi_user.paths import user_context

    enable_auth()
    _seed_accounts()

    with user_context(_identity(LEARNER_A)):
        _seed_course(COURSE_A, "Plant Energy")
        _seed_learning_state("e2e-path-a")
    with user_context(_identity(LEARNER_B)):
        _seed_course(COURSE_B, "Plant Energy B", suffix="b-")

    # Prove the fixture is what production retrieval reads: this is the same
    # call the tutor makes, from the same account.
    with user_context(_identity(LEARNER_A)):
        from deeptutor.learning.course_factory.retrieval import retrieve
        from deeptutor.learning.course_factory.store import CourseStore

        course = CourseStore().load(COURSE_A)
        pack = retrieve(
            CourseStore(),
            pins=course.sources,
            sections=[section for section in course.sections if section.id == "s-light"],
            query="Explain how photosynthesis stores light energy",
        )
    if CHUNK_A not in pack.chunk_ids:
        raise SystemExit(
            "fixture retrieval returned no evidence for the seeded objective: "
            f"hits={pack.chunk_ids!r}"
        )

    return {
        "learner_a": {"username": LEARNER_A, "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "password": PASSWORD},
        "admin": {"username": ADMIN, "password": PASSWORD},
        "course_a": COURSE_A,
        "course_b": COURSE_B,
        "revision": 1,
        "objective_id": "o1",
        "objective_text": "Explain how photosynthesis stores light energy",
        "empty_objective_id": "o2",
        "empty_objective_text": "Describe the history of the printing press",
        "document_title": DOCUMENT_A,
        "section_title": SECTION_A,
        "page": 2,
        "chunk_id": CHUNK_A,
        "chunk_text": CHUNK_A_TEXT,
        "foreign_chunk_id": APPENDIX_CHUNK_A,
        "other_learner_chunk_id": "chunk:e2e-b-light-0",
        "learning_path": "e2e-path-a",
    }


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
    payload = seed() if args.command == "seed" else snapshot(args.username)
    print(json.dumps(payload, sort_keys=True))


if __name__ == "__main__":
    main()
