"""Live E2E fixture: a learner who can practise every Visual Tutor element.

Extends the multi-element fixture (same course, same lesson, same concepts) with
a learning path whose Knowledge Points are named exactly like the elements the
browser can select, and with one published authored question per Knowledge
Point. The questions are ordinary ``PracticeItem`` records on the path
aggregate, so the practice bank admits them through the production code path —
nothing here writes the question bank or bypasses grading.

Run with an isolated ``DEEPTUTOR_HOME``::

    DEEPTUTOR_HOME=.tmp-e2e-home python -m tests.e2e_fixtures.tutor_practice_fixture seed
    DEEPTUTOR_HOME=.tmp-e2e-home python -m tests.e2e_fixtures.tutor_practice_fixture snapshot --username e2e_multi_a
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

from tests.e2e_fixtures.tutor_multi_element_fixture import (
    CONCEPT_CHLORO,
    CONCEPT_PHOTO,
    CONCEPT_SUGAR,
    COURSE_C,
    LEARNER_A,
    LEARNER_B,
    OBJECTIVE_FLOW_ID,
    OBJECTIVE_FLOW_TEXT,
    OBJECTIVE_MAP_ID,
    OBJECTIVE_MAP_TEXT,
    PASSWORD,
    PATH_ID,
    _identity,
    _seed_accounts,
    _seed_course,
    enable_auth,
    snapshot as _multi_snapshot,
)

#: Knowledge Point names are the authoritative element identities: a concept
#: resolves by concept id → concept name, a step by its lesson-block label.
KP_PHOTO = "kp-photo"
KP_CHLORO = "kp-chloro"
KP_SUGAR = "kp-sugar"
KP_ABSORB = "kp-absorb"
KP_CONVERT = "kp-convert"

#: The one correct option body per element. Options are reshuffled server side,
#: so the browser test selects by body, never by label.
CORRECT_BODY = {
    "Photosynthesis": "Chlorophyll captures light energy and stores it as glucose.",
    "Chlorophyll": "Chlorophyll is the pigment that absorbs incoming light.",
    "Glucose": "Glucose is the sugar the plant stores after photosynthesis.",
    "Absorb light": "Chlorophyll absorbs incoming light.",
    "Convert energy": "Light energy is converted into chemical energy.",
}

_OPTIONS = {
    "Photosynthesis": [
        "Chlorophyll captures light energy and stores it as glucose.",
        "Photosynthesis happens only in the roots at night.",
        "Photosynthesis produces oxygen from soil minerals.",
    ],
    "Chlorophyll": [
        "Chlorophyll is the pigment that absorbs incoming light.",
        "Chlorophyll is the sugar stored in the fruit.",
        "Chlorophyll is the gas released by the leaf.",
    ],
    "Glucose": [
        "Glucose is the sugar the plant stores after photosynthesis.",
        "Glucose is the pigment that colours the leaf green.",
        "Glucose is the mineral drawn up by the roots.",
    ],
    "Absorb light": [
        "Chlorophyll absorbs incoming light.",
        "The plant absorbs sugar from the soil.",
        "The leaf releases chlorophyll into the air.",
    ],
    "Convert energy": [
        "Light energy is converted into chemical energy.",
        "Chemical energy is converted into light by the leaf.",
        "Energy is not converted at this step.",
    ],
}

_EXPLANATION = {
    "Photosynthesis": "Light is captured by chlorophyll and fixed as sugar.",
    "Chlorophyll": "The pigment absorbs photons so the leaf can fix carbon.",
    "Glucose": "The stored sugar is the product of the light reactions.",
    "Absorb light": "This is the first step of the flow described in the lesson.",
    "Convert energy": "This is the second step of the flow described in the lesson.",
}


def _practice_path(path_id: str) -> None:
    from deeptutor.learning.models import (
        KnowledgePoint,
        LearningModule,
        LearningProgress,
        PendingOption,
        PracticeItem,
        RepetitionState,
        ReviewTask,
    )
    from deeptutor.learning.storage import LearningStore

    names = {
        KP_PHOTO: "Photosynthesis",
        KP_CHLORO: "Chlorophyll",
        KP_SUGAR: "Glucose",
        KP_ABSORB: "Absorb light",
        KP_CONVERT: "Convert energy",
    }
    now = time.time()
    # Stable course-concept identity for the three concept Knowledge Points.
    # Process-flow step KPs (Absorb light, Convert energy) stay unbound and
    # resolve through the controlled legacy name path.
    _concept_ref = {
        KP_PHOTO: CONCEPT_PHOTO,
        KP_CHLORO: CONCEPT_CHLORO,
        KP_SUGAR: CONCEPT_SUGAR,
    }
    kps = []
    for kp_id, name in names.items():
        ref_kw = {}
        if kp_id in _concept_ref:
            ref_kw = dict(
                course_id=COURSE_C,
                course_module_id="m1",
                course_concept_id=_concept_ref[kp_id],
            )
        kps.append(
            KnowledgePoint(id=kp_id, name=name, type="memory", module_id="m1", **ref_kw)
        )
    items = []
    for kp_id, name in names.items():
        bodies = _OPTIONS[name]
        items.append(
            PracticeItem(
                item_id=f"item-{kp_id}",
                knowledge_point_id=kp_id,
                prompt=f"Which statement about {name.lower()} is correct?",
                options=[
                    PendingOption(label=chr(ord("A") + index), body=body)
                    for index, body in enumerate(bodies)
                ],
                expected_label="A",
                explanation=_EXPLANATION[name],
                difficulty="easy",
            )
        )
    state = RepetitionState(next_review_at=now + 86_400, interval_index=2)
    progress = LearningProgress(
        book_id=path_id,
        name="Plant biology goal",
        modules=[LearningModule(id="m1", name="Plant biology", order=0, knowledge_points=kps)],
        current_module_id="m1",
        mastery_levels={kp_id: 0.4 for kp_id in names},
        repetition_states={kp_id: state for kp_id in names},
        review_queue=[
            ReviewTask(
                id=f"review-{kp_id}",
                knowledge_point_id=kp_id,
                knowledge_type="memory",
                due_at=now + 86_400,
                priority=0,
                state=state,
            )
            for kp_id in names
        ],
        practice_items=items,
    )
    store = LearningStore()
    existing = store.load(path_id)
    if existing is not None:
        # Idempotent re-seed; ``save`` is compare-and-swap on the revision.
        progress.version = existing.version
    store.save(progress)


def seed() -> dict[str, Any]:
    enable_auth()
    _seed_accounts()

    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(LEARNER_A)):
        _seed_course(COURSE_C, "Plant biology")
        _practice_path(PATH_ID)

    with user_context(_identity(LEARNER_A)):
        from deeptutor.learning.course_factory.retrieval import retrieve
        from deeptutor.learning.course_factory.store import CourseStore

        course = CourseStore().load(COURSE_C)
        sections = [section for section in course.sections if section.review != "excluded"]
        pack = retrieve(
            CourseStore(),
            pins=course.sources,
            sections=sections,
            query=f"{OBJECTIVE_MAP_TEXT} photosynthesis chlorophyll glucose",
        )
    if not pack.chunk_ids:
        raise SystemExit("practice fixture: objective has no retrievable evidence")

    return {
        "learner_a": {"username": LEARNER_A, "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "password": PASSWORD},
        "course_c": COURSE_C,
        "revision": 1,
        "objective_map_id": OBJECTIVE_MAP_ID,
        "objective_map_text": OBJECTIVE_MAP_TEXT,
        "objective_flow_id": OBJECTIVE_FLOW_ID,
        "objective_flow_text": OBJECTIVE_FLOW_TEXT,
        "path_id": PATH_ID,
        "concept_id": CONCEPT_PHOTO,
        "concept_name": "Photosynthesis",
        "other_concept_id": CONCEPT_CHLORO,
        "third_concept_id": CONCEPT_SUGAR,
        "entity_name": "Chlorophyll",
        "step_name": "Absorb light",
        "second_step_name": "Convert energy",
        "correct_body": CORRECT_BODY,
        "kps": {
            "photosynthesis": KP_PHOTO,
            "chlorophyll": KP_CHLORO,
            "glucose": KP_SUGAR,
            "absorb": KP_ABSORB,
            "convert": KP_CONVERT,
        },
    }


def clear_interactions() -> None:
    """Abandon all active interactions on the E2E path so each journey starts clean.

    Previous journeys may leave an unfinished practice interaction that would
    trigger ``pending_elsewhere`` and block a new start.  Abandoning (not
    deleting) preserves the interaction record while clearing the active slot.
    """
    from deeptutor.multi_user.paths import user_context
    from deeptutor.learning.storage import LearningStore

    with user_context(_identity(LEARNER_A)):
        store = LearningStore()
        store.mutate(PATH_ID, lambda tx: tx.abandon_active_interactions(), create=True)


def snapshot(username: str) -> dict[str, Any]:
    return _multi_snapshot(username)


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
