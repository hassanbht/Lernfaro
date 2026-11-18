"""Live E2E fixture: two authenticated learners, both pinned to revision 1.

Phase 4.30.2 extension. Both learners are seeded from the SAME published
course at the SAME source revision (revision 1), with distinguishable mastery
and assessment history, so a revision update confirmed by learner A must leave
learner B untouched. Learner B additionally owns a private (non-course) path
used to prove cross-learner isolation through a real authenticated browser
session.
"""

from __future__ import annotations

import argparse
import json
import time

from tests.e2e_fixtures.tutor_multi_element_fixture import (
    LEARNER_A,
    LEARNER_B,
    PASSWORD,
    enable_auth,
    _seed_accounts,
    _identity,
)

COURSE_ID = "e2e-rev-course"
PATH_ID = "course-e2e-rev-course"
B_PRIVATE_PATH = "e2e-rev-course-b-private"

REV1_CONCEPTS = [("c1", "Photosynthesis"), ("c2", "Chlorophyll"), ("c3", "Glucose"), ("c5", "CarbonDioxide")]
REV2_CONCEPTS = [("c1", "Photosynthesis"), ("c2", "Chlorophyll"), ("c3", "PlantSugar"), ("c4", "Oxygen")]


def _build_course():
    from deeptutor.learning.course_factory.models import (
        Course,
        CourseOutline,
        CourseRevision,
        OutlineConcept,
        OutlineModule,
    )

    def outline(concepts):
        return CourseOutline(
            title="Biology",
            modules=[
                OutlineModule(
                    id="m1",
                    title="Cells",
                    order=0,
                    concepts=[OutlineConcept(id=cid, name=name) for cid, name in concepts[:2]],
                ),
                OutlineModule(
                    id="m2",
                    title="Energy",
                    order=1,
                    concepts=[OutlineConcept(id=cid, name=name) for cid, name in concepts[2:]],
                ),
            ],
        )

    rev1 = CourseRevision(number=1, state="published", published_at=time.time(), outline=outline(REV1_CONCEPTS))
    rev2 = CourseRevision(number=2, state="published", published_at=time.time(), outline=outline(REV2_CONCEPTS))
    return Course(
        id=COURSE_ID,
        title="Biology",
        state="published",
        current_revision=2,
        published_revision=2,
        revisions=[rev1, rev2],
    )


def _build_modules():
    module_concepts = [REV1_CONCEPTS[:2], REV1_CONCEPTS[2:]]
    module_titles = ["Cells", "Energy"]
    modules = []
    for adaptive_index, (mc, title) in enumerate(zip(module_concepts, module_titles)):
        adaptive_id = COURSE_ID + "_m" + str(adaptive_index)
        points = []
        for position, (cid, cname) in enumerate(mc):
            points.append(
                _kp(
                    id=adaptive_id + "_kp" + str(position),
                    name=cname,
                    module_id=adaptive_id,
                    course_module_id="m" + str(adaptive_index + 1),
                    cid=cid,
                )
            )
        modules.append(_module(adaptive_id, title, adaptive_index, points))
    return modules


def _kp(id, name, module_id, course_module_id, cid):
    from deeptutor.learning.models import KnowledgePoint

    return KnowledgePoint(
        id=id,
        name=name,
        type="concept",
        module_id=module_id,
        course_id=COURSE_ID,
        course_module_id=course_module_id,
        course_concept_id=cid,
    )


def _module(id, name, order, points):
    from deeptutor.learning.models import LearningModule

    return LearningModule(id=id, name=name, order=order, knowledge_points=points)


def _attempt(kp_id, module_id, correct, estimate):
    from deeptutor.learning.models import QuizAttempt

    return QuizAttempt(
        question_id="q-" + kp_id,
        knowledge_point_id=kp_id,
        module_id=module_id,
        is_correct=correct,
        result="correct" if correct else "incorrect",
        mastery_estimate=estimate,
        timestamp=time.time(),
    )


def _seed_course_path(username, mastery, attempts):
    from deeptutor.multi_user.paths import user_context
    from deeptutor.learning.models import LearningProgress
    from deeptutor.learning.storage import LearningStore

    modules = _build_modules()
    with user_context(_identity(username)):
        progress = LearningProgress(
            book_id=PATH_ID,
            name="Biology",
            source_course_id=COURSE_ID,
            source_course_revision=1,
            modules=modules,
            current_module_id=modules[0].id,
            mastery_levels=dict(mastery),
            quiz_attempts=list(attempts),
        )
        store = LearningStore()
        existing = store.load(PATH_ID)
        if existing is not None:
            progress.version = existing.version
        store.save(progress)


def _seed_b_private_path():
    from deeptutor.multi_user.paths import user_context
    from deeptutor.learning.models import LearningModule, LearningProgress, KnowledgePoint
    from deeptutor.learning.storage import LearningStore

    module = LearningModule(
        id="b-private-m0",
        name="B private",
        order=0,
        knowledge_points=[KnowledgePoint(id="b-private-kp0", name="Private", type="concept", module_id="b-private-m0")],
    )
    with user_context(_identity(LEARNER_B)):
        progress = LearningProgress(
            book_id=B_PRIVATE_PATH,
            name="B private goal",
            modules=[module],
            current_module_id=module.id,
            mastery_levels={"b-private-kp0": 0.77},
            quiz_attempts=[],
        )
        store = LearningStore()
        existing = store.load(B_PRIVATE_PATH)
        if existing is not None:
            progress.version = existing.version
        store.save(progress)


def seed():
    enable_auth()
    _seed_accounts()

    from deeptutor.learning.course_factory.store import CourseStore
    from deeptutor.multi_user.paths import user_context

    # The course factory store is workspace-scoped, so "the same course" for two
    # accounts means the same published content in each account's own workspace.
    # Seeding both keeps the isolation question honest: learner A's update may
    # only ever touch the copy and the path inside A's own workspace.
    for username in (LEARNER_A, LEARNER_B):
        with user_context(_identity(username)):
            store = CourseStore()
            try:
                store.delete(COURSE_ID)
            except Exception:
                pass
            store.create(_build_course())

    kp0 = COURSE_ID + "_m0_kp0"  # c1 Photosynthesis — retained by rev2
    kp1 = COURSE_ID + "_m0_kp1"  # c2 Chlorophyll — retained by rev2
    kp_reset = COURSE_ID + "_m1_kp0"  # c3 Glucose — materially changed by rev2
    _seed_course_path(
        LEARNER_A,
        {kp0: 0.42, kp_reset: 0.66},
        [
            _attempt(kp0, COURSE_ID + "_m0", True, 0.42),
            _attempt(kp_reset, COURSE_ID + "_m1", True, 0.66),
        ],
    )
    _seed_course_path(LEARNER_B, {kp1: 0.11}, [_attempt(kp1, COURSE_ID + "_m0", False, 0.11)])
    _seed_b_private_path()

    return {
        "learner_a": {"username": LEARNER_A, "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "password": PASSWORD},
        "course_id": COURSE_ID,
        "path_id": PATH_ID,
        "b_private_path": B_PRIVATE_PATH,
        "revision_from": 1,
        "revision_to": 2,
        "kp0": kp0,
        "kp1": kp1,
        "kp_reset": kp_reset,
        "a_mastery": {kp0: 0.42, kp_reset: 0.66},
        "b_mastery": {kp1: 0.11},
        "a_attempts": 2,
        "b_attempts": 1,
    }


def snapshot(username):
    from deeptutor.multi_user.paths import user_context
    from deeptutor.learning.storage import LearningStore
    from deeptutor.learning.course_factory.store import CourseStore

    with user_context(_identity(username)):
        learning = LearningStore()
        paths = {}
        for pid in learning.list_all():
            p = learning.load(pid)
            if p is not None:
                paths[pid] = json.loads(p.model_dump_json())
        courses = {
            c.id: {"published_revision": c.published_revision, "current_revision": c.current_revision}
            for c in CourseStore().list_courses()
        }
        return {"username": username, "paths": paths, "courses": courses}


def main():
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
