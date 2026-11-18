"""Course-aware practice cards for the learner's Chat surface.

The card is a *view* of the same practice session the Guided Practice panel
uses. Nothing here creates a question, starts an interaction, grades an answer
or touches mastery: resolution is read-only, and the learner's explicit
"Start practice"/"Submit" actions go through the existing
``POST /api/tutor/practice/start`` and
``POST /api/mastery-paths/practice/sessions/{path}/{session}/answer`` routes.

What is server-authoritative:

* the course is loaded from the caller's own ``CourseStore`` (another account's
  course is absent, not denied);
* the concept is looked up in the course's *published* revision and must be
  unique — a duplicated concept id is refused rather than guessed;
* the knowledge point is matched by the complete ``CourseConceptRef``
  ``(course_id, course_module_id, course_concept_id)``, never by display name;
* the card is projected from the persisted practice session, so the answer key,
  expected answer and explanation never reach the browser before submission.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from deeptutor.learning import practice
from deeptutor.learning.course_factory.models import (
    Course,
    CourseRevision,
    OutlineConcept,
    OutlineModule,
)
from deeptutor.learning.course_factory.store import CourseNotFound, CourseStore
from deeptutor.learning.models import LearningProgress, PracticeItem
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore


class ChatPracticeError(RuntimeError):
    """A refusal the HTTP boundary turns into a stable code and status."""

    status = 404
    code = "unavailable"

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ChatPracticeNotFound(ChatPracticeError):
    status = 404


class ChatPracticeConflict(ChatPracticeError):
    status = 409


def course_path_id(course_id: str) -> str:
    """The single learning path a course's practice items live on."""

    return f"course-{course_id}"


def select_concept(
    revision: CourseRevision, concept_id: str
) -> tuple[OutlineModule, OutlineConcept]:
    """The one module/concept carrying this stable id, or a refusal."""

    found = [
        (module, concept)
        for module in revision.outline.modules
        for concept in module.concepts
        if concept.id == concept_id
    ]
    if not found:
        raise ChatPracticeNotFound("concept_not_found", "That concept was not found.")
    if len(found) > 1:
        raise ChatPracticeConflict(
            "ambiguous_concept",
            "This concept is not unique in the published revision, so it cannot be practised.",
        )
    return found[0]


def match_knowledge_points(
    progress: LearningProgress, ref: tuple[str, str, str]
) -> list[Any]:
    """Knowledge points whose *complete* course-concept ref equals ``ref``."""

    course_id, module_id, concept_id = ref
    if not (course_id and module_id and concept_id):
        return []
    matched = []
    for module in progress.modules:
        for knowledge_point in module.knowledge_points:
            stable = getattr(knowledge_point, "course_concept_ref", None)
            have = (
                getattr(stable, "course_id", "") if stable is not None else "",
                getattr(stable, "course_module_id", "") if stable is not None else "",
                getattr(stable, "course_concept_id", "") if stable is not None else "",
            )
            if not any(have):
                have = (
                    getattr(knowledge_point, "course_id", "") or "",
                    getattr(knowledge_point, "course_module_id", "") or "",
                    getattr(knowledge_point, "course_concept_id", "") or "",
                )
            if have == (course_id, module_id, concept_id):
                matched.append(knowledge_point)
    return matched


def objective_for(module: OutlineModule, concept_id: str) -> Any | None:
    """The module objective that assesses this concept, when there is exactly one."""

    matches = [item for item in module.objectives if concept_id in item.concept_ids]
    return matches[0] if len(matches) == 1 else None


def _open_session(
    service: LearningService, progress: LearningProgress, path_id: str, kp_id: str
) -> dict[str, Any] | None:
    """The learner's live or last graded session for this objective, if any.

    Read-only: sessions are listed and loaded, never created or advanced.
    """

    candidates = []
    for interaction in service.store.list_interactions(path_id, limit=200):
        question = getattr(interaction, "question", None)
        if question is None:
            continue
        if question.knowledge_point_id != kp_id:
            continue
        if question.practice_item_id and not _is_course_item(progress, question.practice_item_id):
            continue
        candidates.append(interaction)
    if not candidates:
        return None
    candidates.sort(key=lambda item: getattr(item, "updated_at", 0.0), reverse=True)
    newest = candidates[0]
    try:
        return practice.get_session(service, path_id, newest.interaction_id)
    except practice.PracticeError:
        return None


def _is_course_item(progress: LearningProgress, item_id: str) -> bool:
    for item in progress.practice_items:
        if item.item_id == item_id:
            return bool(item.course_context)
    return False


def resolve_card(*, course_id: str, concept_id: str) -> dict[str, Any]:
    """The learner's card for one published course concept.

    Returns the safe context plus the canonical session payload (or ``None``
    when the learner has not started this objective yet). Every refusal is a
    stable code the UI can localize.
    """

    try:
        course: Course = CourseStore().load(course_id)
    except CourseNotFound:
        raise ChatPracticeNotFound("course_not_found", "Course not found.") from None
    revision = course.published()
    if revision is None:
        raise ChatPracticeConflict("not_published", "This course is not published.")

    module, concept = select_concept(revision, concept_id)
    path_id = course_path_id(course.id)
    progress = LearningStore().load(path_id)
    if progress is None:
        raise ChatPracticeNotFound(
            "not_enrolled", "You are not enrolled in this course yet."
        )

    matched = match_knowledge_points(
        progress, (course.id, module.id, concept.id)
    )
    if not matched:
        raise ChatPracticeNotFound(
            "not_learnable",
            "This concept has no learning objective on your path, so it cannot be practised.",
        )
    if len(matched) > 1:
        raise ChatPracticeConflict(
            "ambiguous_concept",
            "This concept matches more than one objective on your path.",
        )
    knowledge_point = matched[0]
    objective = objective_for(module, concept.id)

    service = LearningService(LearningStore())
    session = _open_session(service, progress, path_id, knowledge_point.id)

    return {
        "context": {
            "course_id": course.id,
            "course_title": course.title,
            "course_revision": revision.number,
            "module_id": module.id,
            "module_title": module.title,
            "concept_id": concept.id,
            "concept_name": concept.name,
            "objective_id": objective.id if objective is not None else knowledge_point.id,
            "objective_name": objective.text if objective is not None else knowledge_point.name,
        },
        "session": session,
        # A concept the revision does not assess through exactly one objective
        # is reported as unavailable instead of silently picking one.
        "available": objective is not None or session is not None,
    }


def resolve_practice_item(
    progress: LearningProgress,
    knowledge_point: Any,
    course: Course,
    revision: CourseRevision,
    module: OutlineModule,
    concept: OutlineConcept,
) -> PracticeItem | None:
    """The valid current published PracticeItem for this course concept.

    A course-factory item is pinned to the revision it was drafted from via
    ``course_context``; only an item whose context matches this course,
    revision, module and concept is eligible. Nothing client-supplied is
    trusted: the item must live on the learner's own path and be published.
    """
    for item in progress.practice_items:
        if item.status != "published":
            continue
        if item.knowledge_point_id != knowledge_point.id:
            continue
        context = item.course_context or {}
        try:
            revision_match = int(context.get("course_revision") or 0) == revision.number
        except (TypeError, ValueError):
            revision_match = False
        if (
            context.get("course_id") == course.id
            and revision_match
            and context.get("module_id") == module.id
            and context.get("concept_id") == concept.id
        ):
            return item
    return None


def build_course_practice_event(
    card_id: str,
    course: Course,
    revision: CourseRevision,
    module: OutlineModule,
    concept: OutlineConcept,
    objective_id: str,
    knowledge_point: Any,
    practice_item: PracticeItem | None,
    path_id: str,
    practice_session_id: str | None = None,
) -> dict[str, Any]:
    """A server-originated course_practice event carrying safe identifiers only.

    No question text, answer key, choice map, explanation or grading data
    travels here — the card is a reference, not a copy of the PracticeItem.
    """
    return {
        "type": "course_practice",
        "source": "server",
        "stage": "",
        "content": "",
        "metadata": {
            "course_practice": {
                "card_type": "course_practice",
                "schema_version": 1,
                "card_id": card_id,
                "course_id": course.id,
                "course_title": course.title,
                "course_revision": revision.number,
                "module_id": module.id,
                "module_title": module.title,
                "concept_id": concept.id,
                "concept_name": concept.name,
                "objective_id": objective_id,
                "objective_name": knowledge_point.name,
                "practice_item_id": practice_item.item_id if practice_item else "",
                "learning_path_id": path_id,
                "knowledge_point_id": knowledge_point.id,
                "practice_session_id": practice_session_id or "",
                "origin": "server",
            }
        },
        "timestamp": time.time(),
        "seq": 1,
    }
