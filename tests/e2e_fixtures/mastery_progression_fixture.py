"""Live fixture for the mastery-gate progression scenario (Phase 4.41).

One learner, one published course, one learning path with two objectives:

* ``prog_kp_photo`` — "Photosynthesis", bound to the course concept ``c_photo``
  and carrying three published practice questions;
* ``prog_kp_chloro`` — "Chlorophyll", bound to ``c_chloro``, the objective the
  gate should unlock once the first one is mastered.

Mastery starts empty: every value the progression suite observes comes from
submissions it makes through the browser, graded by the canonical
``grade_interaction`` path. The questions are published through the product's
own authoring rules (``practice_authoring.validate_item`` + ``create_item``),
not written into the question bank by hand.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

from tests.e2e_fixtures.accounts import audience_mode, provision_account
from tests.e2e_fixtures.tutor_multi_element_fixture import (
    CONCEPT_CHLORO,
    CONCEPT_PHOTO,
    COURSE_C,
    _identity,
    _seed_course,
    enable_auth,
)

ADMIN = "e2e_progress_admin"
LEARNER_A = "e2e_progress_a"
LEARNER_B = "e2e_progress_b"
PASSWORD = "E2e-Progres5!41"
PATH_ID = "e2e-progression-path"

KP_PHOTO = "prog_kp_photo"
KP_CHLORO = "prog_kp_chloro"

#: (prompt, correct body, two incorrect bodies, explanation) per authored item.
#: The first objective gets three questions so three graded attempts are possible
#: without inventing a question or reusing one answer as another attempt.
_ITEMS: dict[str, list[tuple[str, str, list[str], str]]] = {
    KP_PHOTO: [
        (
            "Which pigment captures the light photosynthesis needs?",
            "Chlorophyll captures the light used to fix carbon.",
            [
                "Glucose captures the light used to fix carbon.",
                "Water captures the light used to fix carbon.",
            ],
            "Chlorophyll is the pigment that absorbs incoming light.",
        ),
        (
            "What does photosynthesis store the captured light energy as?",
            "The captured energy is stored as glucose.",
            [
                "The captured energy is stored as chlorophyll.",
                "The captured energy is stored as oxygen gas.",
            ],
            "The light reactions fix carbon into glucose, the stored fuel.",
        ),
        (
            "Which molecule does the plant keep as fuel after photosynthesis?",
            "Glucose is the sugar the plant keeps as fuel.",
            [
                "Chlorophyll is the sugar the plant keeps as fuel.",
                "Carbon dioxide is the sugar the plant keeps as fuel.",
            ],
            "Glucose is the sugar produced and stored by the plant.",
        ),
    ],
    KP_CHLORO: [
        (
            "What is chlorophyll?",
            "Chlorophyll is the green pigment that absorbs light.",
            [
                "Chlorophyll is the sugar stored in the leaf.",
                "Chlorophyll is the gas released by the leaf.",
            ],
            "Chlorophyll is the pigment inside the chloroplast.",
        ),
    ],
}


def _seed_learning_path(path_id: str) -> None:
    from deeptutor.learning.models import KnowledgePoint, LearningModule, LearningProgress
    from deeptutor.learning.practice_authoring import create_item, validate_item
    from deeptutor.learning.service import LearningService
    from deeptutor.learning.storage import LearningStore

    progress = LearningProgress(
        book_id=path_id,
        name="Photosynthesis progression",
        modules=[
            LearningModule(
                id="m1",
                name="Plant biology",
                order=0,
                knowledge_points=[
                    KnowledgePoint(
                        id=KP_PHOTO,
                        name="Photosynthesis",
                        type="memory",
                        module_id="m1",
                        course_id=COURSE_C,
                        course_module_id="m1",
                        course_concept_id=CONCEPT_PHOTO,
                    ),
                    KnowledgePoint(
                        id=KP_CHLORO,
                        name="Chlorophyll",
                        type="memory",
                        module_id="m1",
                        course_id=COURSE_C,
                        course_module_id="m1",
                        course_concept_id=CONCEPT_CHLORO,
                    ),
                ],
            )
        ],
        current_module_id="m1",
        # Deliberately empty: no seeded mastery, no seeded attempts, no seeded
        # review state. Everything the suite reads afterwards was produced by a
        # graded submission.
        mastery_levels={},
    )
    store = LearningStore()
    existing = store.load(path_id)
    if existing is not None:
        progress.version = existing.version
    store.save(progress)

    service = LearningService(store)
    published: dict[str, list[dict[str, str]]] = {}
    for objective_id, entries in _ITEMS.items():
        for prompt, correct, wrongs, explanation in entries:
            item = validate_item(
                prompt=prompt,
                options=[(correct, True), *[(body, False) for body in wrongs]],
                explanation=explanation,
                hints=[],
                difficulty="easy",
            )
            created = create_item(
                service,
                path_id=path_id,
                objective_id=objective_id,
                item=item,
            )
            published.setdefault(objective_id, []).append(
                {"item_id": created.item_id, "prompt": created.prompt, "correct_body": correct}
            )
    _ = time.time()
    return published  # type: ignore[return-value]


def seed() -> dict[str, Any]:
    enable_auth()
    # The first account in an empty store is promoted to admin by the product's
    # own bootstrap rule, which would silently make the "learner" an admin. A
    # dedicated admin is created first so both journey accounts stay role=user.
    provision_account(ADMIN, PASSWORD, role="admin", preset="standard")
    # Standard adult accounts, not the managed learner preset (see
    # tests/e2e_fixtures/accounts.py): this deployment is adults-only.
    provision_account(LEARNER_A, PASSWORD, role="user")
    provision_account(LEARNER_B, PASSWORD, role="user")

    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(LEARNER_A)):
        _seed_course(COURSE_C, "Photosynthesis progression")
        items = _seed_learning_path(PATH_ID)

    with user_context(_identity(LEARNER_A)):
        from deeptutor.learning.course_factory.retrieval import retrieve
        from deeptutor.learning.course_factory.store import CourseStore

        course = CourseStore().load(COURSE_C)
        sections = [section for section in course.sections if section.review != "excluded"]
        pack = retrieve(
            CourseStore(),
            pins=course.sources,
            sections=sections,
            query="photosynthesis chlorophyll glucose light",
        )
    if not pack.chunk_ids:
        raise SystemExit("progression fixture: objective has no retrievable evidence")

    return {
        "audience": audience_mode(),
        "learner_a": {"username": LEARNER_A, "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "password": PASSWORD},
        "course_id": COURSE_C,
        "revision": 1,
        "path_id": PATH_ID,
        "objectives": {
            "photosynthesis": {
                "knowledge_point_id": KP_PHOTO,
                "name": "Photosynthesis",
                "concept_id": CONCEPT_PHOTO,
                "items": items.get(KP_PHOTO, []),
            },
            "chlorophyll": {
                "knowledge_point_id": KP_CHLORO,
                "name": "Chlorophyll",
                "concept_id": CONCEPT_CHLORO,
                "items": items.get(KP_CHLORO, []),
            },
        },
    }


def snapshot(username: str) -> dict[str, Any]:
    from tests.e2e_fixtures.tutor_multi_element_fixture import snapshot as _snapshot

    return _snapshot(username)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["seed", "snapshot"])
    parser.add_argument("--username", default=LEARNER_A)
    args = parser.parse_args()
    if args.command == "seed":
        payload: dict[str, Any] = seed()
    else:
        payload = snapshot(args.username)
    print(json.dumps(payload, sort_keys=True))


if __name__ == "__main__":
    main()
