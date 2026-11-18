"""Live E2E fixture for the persisted Chat Practice card (Phase 4.43.6).

Seeds *published* courses in which one concept is assessed by exactly one
objective and carries exactly one published practice item on the canonical
``course-<course_id>`` learning path — the shape the Chat attach endpoint
resolves. Accounts are provisioned through the product's own account and
audience calls; every course, path and item is written through the product's
stores (``CourseStore``, ``LearningStore``). Nothing is mocked and no SQLite
row is written directly.

Every browser scenario gets its own course on purpose: a Chat card resolves the
*newest* practice session for its objective, so sharing one course would make a
later scenario open already-graded instead of fresh.

The fixture is idempotent. Re-running it re-provisions accounts and ensures the
course/path/item exist, but it never rewrites sealed practice state (attempts,
mastery, review scheduling) that a previous browser journey produced.

Run with an isolated ``DEEPTUTOR_HOME``::

    DEEPTUTOR_HOME=<run>/homes/chat-practice \\
        python -m tests.e2e_fixtures.chat_practice_fixture seed
    DEEPTUTOR_HOME=<build home> \\
        python -m tests.e2e_fixtures.chat_practice_fixture snapshot --username e2e_multi_a
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from tests.e2e_fixtures.tutor_multi_element_fixture import (
    CONCEPT_CHLORO,
    LEARNER_A,
    LEARNER_B,
    OBJECTIVE_MAP_ID,
    PASSWORD,
    _identity,
    _seed_accounts,
    _seed_course,
    enable_auth,
    snapshot as _multi_snapshot,
)

MODULE_ID = "m1"
REVISION = 1
#: A concept assessed by exactly one objective in the seeded course. The seeded
#: published objective ``o_multi_map`` names all three concepts, while
#: ``o_multi_flow`` names only photosynthesis — so chlorophyll (and glucose)
#: resolve to one objective, and photosynthesis deliberately does not.
CONCEPT = CONCEPT_CHLORO
CONCEPT_NAME = "Chlorophyll"
PROMPT = "Which statement about chlorophyll is correct?"
CORRECT_BODY = "Chlorophyll is the pigment that absorbs incoming light."
WRONG_BODY = "Chlorophyll is the sugar stored in the fruit."
THIRD_BODY = "Chlorophyll is the gas released by the leaf."
EXPLANATION = "The pigment absorbs photons so the leaf can fix carbon."
ORIGIN = "learner_approved_ai_draft"
KB_REF = "kb-multi"
DOCUMENT_KEY = "biology.pdf"
SOURCE_DIGEST = "c" * 64
EVIDENCE_IDS = ["ev-chloro"]

#: One published course per browser scenario.
COURSES: dict[str, tuple[str, str]] = {
    "primary": ("e2e-chat-course-primary", "Plant biology"),
    "restart": ("e2e-chat-course-restart", "Plant biology restart"),
    "en": ("e2e-chat-course-en", "Plant biology English"),
    "de-AT": ("e2e-chat-course-de", "Plant biology German"),
    "fa-IR": ("e2e-chat-course-fa", "Plant biology Persian"),
    "zh": ("e2e-chat-course-zh", "Plant biology Chinese"),
}

LOCALE_SCENARIOS = ("en", "de-AT", "fa-IR", "zh")

#: A credential-free catalog entry plus the grant that points at it. The Chat
#: surface is gated on having *an assigned* LLM for the account
#: (``RequireCapability``); a fresh adult account has none, so Chat renders its
#: "Feature locked" notice and never mounts ``ChatWorkspace`` — the real reason
#: the Phase 4.43.5 browser probe sat on ``/chat`` forever. Nothing here adds a
#: production provider: the profile is inert, never called, and lives only in
#: this isolated test home. Chat Practice itself needs no LLM turn.
MODEL_PROFILE_ID = "e2e-chat-practice-profile"
MODEL_ID = "e2e-chat-practice-model"


def _ensure_model_grant(learner_id: str) -> None:
    """Admin-assign an inert LLM to the learner, through the product's own stores.

    The catalog entry is written with ``ModelCatalogService`` and the assignment
    with ``save_grant`` — the same calls the admin settings surfaces use. The
    grant carries no credential (``validate_grant`` rejects secret fields).
    """
    from deeptutor.multi_user.grants import load_grant, save_grant
    from deeptutor.multi_user.model_access import admin_catalog_service

    service = admin_catalog_service()
    catalog = service.load()
    llm = catalog.setdefault("services", {}).setdefault("llm", {})
    profiles = llm.setdefault("profiles", [])
    profile = next(
        (item for item in profiles if str(item.get("id")) == MODEL_PROFILE_ID), None
    )
    if profile is not None:
        # The catalog normalises every profile, so an empty credential field is
        # expected; a *non-empty* one means this test profile is not inert.
        leaked = [
            key
            for key in ("api_key", "api_secret", "token", "access_token")
            if str(profile.get(key) or "").strip()
        ]
        if leaked:
            raise RuntimeError(
                "the E2E chat capability profile must carry no credential; found "
                + ", ".join(leaked)
            )
    if profile is None:
        profile = {
            "id": MODEL_PROFILE_ID,
            "name": "E2E Chat Practice (inert)",
            "binding": "custom",
            "provider": "custom",
            "base_url": "http://127.0.0.1:9/v1",
            "models": [],
        }
        profiles.append(profile)
    models = profile.setdefault("models", [])
    if not any(str(item.get("id")) == MODEL_ID for item in models):
        models.append(
            {
                "id": MODEL_ID,
                "name": "E2E Chat Practice (inert)",
                "model": "e2e-inert",
            }
        )
    service.save(catalog)

    grant = load_grant(learner_id)
    assigned = grant.setdefault("models", {}).setdefault("llm", [])
    if not any(str(item.get("profile_id")) == MODEL_PROFILE_ID for item in assigned):
        assigned.append({"profile_id": MODEL_PROFILE_ID, "model_ids": [MODEL_ID]})
        save_grant(learner_id, grant)


def _slug(value: str) -> str:
    return value.replace("-", "-").replace("_", "-")


def _course_context(course_id: str, course_title: str, path_id: str, kp_id: str) -> dict[str, Any]:
    """The full Course Factory provenance the card is pinned to."""
    return {
        "course_id": course_id,
        "course_title": course_title,
        "course_revision": REVISION,
        # The Chat attach resolver reads the short form (``module_id`` /
        # ``concept_id``); the long form is the Course Factory provenance. Both
        # are written so the pin survives either reader.
        "module_id": MODULE_ID,
        "concept_id": CONCEPT,
        "course_module_id": MODULE_ID,
        "course_module_title": "Plant biology",
        "course_concept_id": CONCEPT,
        "course_concept_name": CONCEPT_NAME,
        "objective_ids": [OBJECTIVE_MAP_ID],
        "kb_ref": KB_REF,
        "document_key": DOCUMENT_KEY,
        "source_digest": SOURCE_DIGEST,
        "evidence_ids": EVIDENCE_IDS,
        "pages": [3],
        "omitted_pages": [],
        "knowledge_point_id": kp_id,
        "path_id": path_id,
    }


def _ensure_course(course_id: str, title: str) -> None:
    from deeptutor.learning.course_factory.store import CourseNotFound, CourseStore

    try:
        CourseStore().load(course_id)
        return
    except CourseNotFound:
        pass
    _seed_course(course_id, title)


def _practice_item(
    item_id: str, kp_id: str, context: dict[str, Any]
) -> Any:
    from deeptutor.learning.models import PendingOption, PracticeItem

    return PracticeItem(
        item_id=item_id,
        knowledge_point_id=kp_id,
        prompt=PROMPT,
        options=[
            PendingOption(label="A", body=CORRECT_BODY),
            PendingOption(label="B", body=WRONG_BODY),
            PendingOption(label="C", body=THIRD_BODY),
        ],
        expected_label="A",
        explanation=EXPLANATION,
        difficulty="easy",
        origin=ORIGIN,
        course_context=context,
        status="published",
        draft_id=f"draft-{item_id}",
    )


def _ensure_path(
    course_id: str,
    course_title: str,
    path_id: str,
    kp_id: str,
    item_id: str,
) -> None:
    """Ensure the course path, its course-bound KP and the published item.

    An existing path is *augmented* only when the seeded objective or item is
    missing; a path that already carries them is left exactly as it is, so a
    later run cannot erase graded attempts, mastery or review scheduling.
    """
    from deeptutor.learning.models import LearningModule
    from deeptutor.learning.service import LearningService
    from deeptutor.learning.storage import LearningStore

    context = _course_context(course_id, course_title, path_id, kp_id)
    store = LearningStore()
    service = LearningService(store)
    module = LearningModule(
        id=MODULE_ID,
        name="Plant biology",
        order=0,
        knowledge_points=[_knowledge_point(course_id, kp_id)],
    )
    existing = store.load(path_id)
    if existing is not None:
        has_kp = any(
            kp.id == kp_id for module in existing.modules for kp in module.knowledge_points
        )
        if has_kp and existing.knowledge_types.get(kp_id) is not None:
            _bind_course(store, path_id, course_id)
            _ensure_item(store, path_id, item_id, kp_id, context)
            return
        # Enrolling a course is ``replace_modules_for_path``: it is the product
        # path that writes ``knowledge_types`` from the objective's own type,
        # the state the SRS scheduler reads. Writing a ``LearningProgress``
        # straight to the store (what this fixture used to do) skipped that
        # step, so grading recorded an attempt but scheduled no review.
        service.replace_modules_for_path(path_id, [module])
        _bind_course(store, path_id, course_id)
        _ensure_item(store, path_id, item_id, kp_id, context)
        return

    service.replace_modules_for_path(path_id, [module], name="Plant biology goal")
    _bind_course(store, path_id, course_id)
    _ensure_item(store, path_id, item_id, kp_id, context)


def _bind_course(store: Any, path_id: str, course_id: str) -> None:
    """Point the path at its source course — the binding ``practice.start`` checks.

    ``replace_modules_for_path`` installs the outline and its knowledge types;
    course enrollment writes the two provenance fields in the same aggregate
    (``course_factory.service.ensure_learning_path``). This fixture hand-builds
    a deterministic single-objective path, so it performs the same binding step
    itself, inside a store transaction rather than by rewriting SQLite.
    """

    def bind(tx: Any) -> None:
        if (
            tx.progress.source_course_id == course_id
            and tx.progress.source_course_revision == REVISION
        ):
            return
        tx.progress.source_course_id = course_id
        tx.progress.source_course_revision = REVISION
        tx.touch()

    store.mutate(path_id, bind)


def _ensure_item(
    store: Any, path_id: str, item_id: str, kp_id: str, context: dict[str, Any]
) -> None:
    """Publish the scenario's item through the authoring rule set."""
    from deeptutor.learning.practice_authoring import add_item_in_tx

    progress = store.load(path_id)
    if progress is None:
        raise RuntimeError(f"learning path {path_id!r} was not created")
    if any(item.item_id == item_id for item in progress.practice_items):
        return
    item = _practice_item(item_id, kp_id, context)
    store.mutate(path_id, lambda tx: add_item_in_tx(tx, item))


def _knowledge_point(course_id: str, kp_id: str) -> Any:
    from deeptutor.learning.models import KnowledgePoint

    return KnowledgePoint(
        id=kp_id,
        name=CONCEPT_NAME,
        type="memory",
        module_id=MODULE_ID,
        course_id=course_id,
        course_module_id=MODULE_ID,
        course_concept_id=CONCEPT,
    )


def _scenario(slug: str, course_id: str, course_title: str) -> dict[str, Any]:
    return {
        "slug": slug,
        "course_id": course_id,
        "course_title": course_title,
        "course_revision": REVISION,
        "module_id": MODULE_ID,
        "concept_id": CONCEPT,
        "concept_name": CONCEPT_NAME,
        "objective_id": OBJECTIVE_MAP_ID,
        "learning_path_id": f"course-{course_id}",
        "knowledge_point_id": f"kp-chat-{_slug(slug)}",
        "item_id": f"item-chat-{_slug(slug)}",
        "prompt": PROMPT,
        "correct_body": CORRECT_BODY,
        "wrong_body": WRONG_BODY,
        "explanation": EXPLANATION,
    }


def _require_isolated_home() -> None:
    """Refuse to seed anything but a provably isolated E2E home.

    The catalog profile and capability grant below are test-only. If this
    process is not pointed at a home inside the E2E test root, fail closed
    *before* writing the profile, so the fixture can never grant Chat to a real
    installation.
    """
    import os

    from tests.e2e_fixtures import paths

    configured = (os.environ.get("DEEPTUTOR_HOME") or "").strip()
    if not configured:
        raise SystemExit(
            "chat_practice_fixture: DEEPTUTOR_HOME is required; refusing to seed the "
            "developer's real application home"
        )
    home = paths.resolve_home(configured, suite="chat-practice")
    if not home.is_dir():
        raise SystemExit(f"chat_practice_fixture: isolated home is missing: {home}")


def seed() -> dict[str, Any]:
    _require_isolated_home()
    enable_auth()
    _seed_accounts()
    _ensure_model_grant(_identity(LEARNER_A).id)

    from deeptutor.multi_user.paths import user_context

    scenarios: dict[str, Any] = {}
    with user_context(_identity(LEARNER_A)):
        for slug, (course_id, title) in COURSES.items():
            scenario = _scenario(slug, course_id, title)
            _ensure_course(course_id, title)
            _ensure_path(
                course_id,
                title,
                str(scenario["learning_path_id"]),
                str(scenario["knowledge_point_id"]),
                str(scenario["item_id"]),
            )
            scenarios[slug] = scenario

    return {
        "learner": {"username": LEARNER_A, "password": PASSWORD},
        "learner_b": {"username": LEARNER_B, "password": PASSWORD},
        "granted_model": {"profile_id": MODEL_PROFILE_ID, "model_id": MODEL_ID},
        "primary": scenarios["primary"],
        "restart": scenarios["restart"],
        "locales": {slug: scenarios[slug] for slug in LOCALE_SCENARIOS},
    }


def snapshot(username: str) -> dict[str, Any]:
    """The account's persisted learning state (paths, attempts, mastery, SRS)."""
    return _multi_snapshot(username)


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
