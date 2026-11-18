"""Learner-confirmed course-revision updates for a course-linked learning path.

A published course keeps evolving; a learner's path does not follow it on its
own. This module is the explicit middle step: it *previews* what an update to
the currently published revision would do to one learner's path, and it applies
that preview only after the learner confirms it.

Three authorities stay where they already were, and this module adds none of
its own:

* identity and mastery transfer are decided by the existing revision-continuity
  classifier (:func:`deeptutor.learning.course_factory.continuity.map_revisions`)
  and applied by the existing identity engine
  (:meth:`LearningService._replace_module_set` with ``identity_mode="explicit"``),
* every write happens inside one :class:`LearningStore` transaction, so a failed
  update leaves the path exactly as it was,
* grading, mastery policy, spaced repetition and assessment history are never
  touched here — only which objectives exist and which of them keep their state.

Why the mapping is computed over *concepts*: a course-linked path holds one
knowledge point per course concept (that is what ``start_course_learning``
builds, and the concept reference is the durable identity it persists). The
continuity classifier is objective-shaped, so each concept is presented to it as
an objective whose id is the same ``(module, concept)`` pair the path already
stores. Nothing is invented: no stable concept id scheme is introduced, and two
concepts that merely share a display name never become the same objective.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from deeptutor.learning.course_factory import continuity
from deeptutor.learning.course_factory.models import (
    ContinuityMapping,
    Course,
    CourseOutline,
    CourseRevision,
    OutlineModule,
    OutlineObjective,
)
from deeptutor.learning.models import (
    KnowledgePoint,
    LearningModule,
    LearningProgress,
    RevisionUpdateRecord,
)
from deeptutor.learning.service import LearningService

#: The continuity rules that produced a plan. Stored with every applied update.
POLICY_VERSION = continuity.CONTINUITY_POLICY_VERSION

#: What happens to one objective across the update.
OUTCOME_RETAINED = "retained"
OUTCOME_RESET = "reset"
OUTCOME_ADDED = "added"
OUTCOME_REMOVED = "removed"
OUTCOME_UNRESOLVED = "unresolved"
Outcome = Literal["retained", "reset", "added", "removed", "unresolved"]

#: Stable blocker codes. The UI localizes these; they never carry source text.
BLOCK_PATH_NOT_LINKED = "path_not_linked_to_course"
BLOCK_NO_PUBLISHED_REVISION = "no_published_revision"
BLOCK_SOURCE_REVISION_MISSING = "source_revision_missing"
BLOCK_UNKNOWN_SOURCE_REVISION = "unknown_source_revision"
BLOCK_TARGET_MISSING = "target_revision_missing"
BLOCK_TARGET_NOT_PUBLISHED = "target_revision_not_published"
BLOCK_TARGET_OLDER = "target_revision_not_newer"
BLOCK_TARGET_CHANGED = "published_revision_changed"
BLOCK_AMBIGUOUS = "ambiguous_continuity"
BLOCK_MISSING_IDENTITY = "objective_without_course_identity"
BLOCK_DUPLICATE_IDENTITY = "duplicate_course_identity"
BLOCK_ACTIVE_INTERACTION = "active_interaction"
BLOCK_PENDING_QUESTION = "pending_question"
BLOCK_STALE_PREVIEW = "stale_preview"
BLOCK_IDENTITY_CONFLICT = "identity_conflict"
BLOCK_COURSE_NOT_FOUND = "course_not_found"
BLOCK_PATH_NOT_FOUND = "path_not_found"
BLOCK_NOT_LINKED = "not_a_course_path"


class RevisionUpdateError(RuntimeError):
    """A refusal that the HTTP boundary turns into a stable code + status."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        self.code = code
        self.status = status
        super().__init__(message)


class PlannedObjective(BaseModel):
    """One objective's fate in a proposed update. Never authoritative alone."""

    model_config = ConfigDict(extra="forbid")

    #: Set explicitly by the planner; the default is the fail-closed verdict.
    outcome: Outcome = OUTCOME_UNRESOLVED
    #: The knowledge-point id this objective has after the update. For a removed
    #: objective it is the id it had before (its history stays attributable).
    objective_id: str = ""
    previous_objective_id: str = ""
    name: str = ""
    previous_name: str = ""
    module_id: str = ""
    module_title: str = ""
    previous_module_id: str = ""
    course_module_id: str = ""
    course_concept_id: str = ""
    #: A stable continuity note code (``statement_changed`` and friends).
    note: str = ""


class RevisionUpdatePlan(BaseModel):
    """A deterministic description of one proposed update. No side effects."""

    model_config = ConfigDict(extra="forbid")

    path_id: str
    course_id: str
    from_revision: int = 0
    to_revision: int = 0
    policy_version: str = POLICY_VERSION
    #: ``current`` = nothing to do, ``update_available`` = confirmable,
    #: ``update_blocked`` = refuse and explain. ``update_in_progress`` is a
    #: request-scoped state (the confirm request itself), never persisted: the
    #: whole update is one transaction, so there is no durable half-done state.
    state: Literal["current", "update_available", "update_blocked"] = "current"
    #: Persisted path revision the plan was computed against.
    base_revision: int = 0
    objectives: list[PlannedObjective] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    blockers: list[str] = Field(default_factory=list)
    #: Digest of the plan; the confirm step recomputes it and refuses a mismatch.
    preview_token: str = ""


def course_path_id(course_id: str) -> str:
    """The one path id a course maps to for a learner (same rule as "start")."""

    return f"course-{course_id}"


def concept_key(course_module_id: str, course_concept_id: str) -> str:
    """The durable ``(module, concept)`` identity a knowledge point already stores.

    The module prefix is what keeps two modules' ``c1`` apart, which positional
    concept ids make a real possibility.
    """

    return f"{course_module_id}::{course_concept_id}"


def _concept_outline(revision: CourseRevision) -> CourseOutline:
    """Present a revision's concepts as objectives for the continuity classifier."""

    seen: set[str] = set()
    modules: list[OutlineModule] = []
    for module in revision.outline.modules:
        objectives: list[OutlineObjective] = []
        for concept in module.concepts:
            if not concept.id:
                continue
            key = concept_key(module.id, concept.id)
            # Duplicate ids inside one revision are a data fault. The first wins
            # here, exactly as the classifier's own index does.
            if key in seen:
                continue
            seen.add(key)
            objectives.append(
                OutlineObjective(
                    id=key,
                    text=concept.name,
                    evidence_ids=list(concept.evidence_ids),
                )
            )
        modules.append(
            OutlineModule(
                id=module.id,
                title=module.title or module.id,
                order=module.order,
                objectives=objectives,
            )
        )
    return CourseOutline(
        title=revision.outline.title,
        description=revision.outline.description,
        level=revision.outline.level,
        modules=modules,
    )


def map_concept_continuity(
    previous: CourseRevision, current: CourseRevision
) -> ContinuityMapping:
    """The existing continuity verdicts, read over course concepts."""

    return continuity.map_revisions(
        CourseRevision(
            number=previous.number,
            state="published",
            outline=_concept_outline(previous),
        ),
        CourseRevision(
            number=current.number,
            state="published",
            outline=_concept_outline(current),
        ),
    )


def _token(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _counts(objectives: list[PlannedObjective]) -> dict[str, int]:
    tally = {
        OUTCOME_RETAINED: 0,
        OUTCOME_RESET: 0,
        OUTCOME_ADDED: 0,
        OUTCOME_REMOVED: 0,
        OUTCOME_UNRESOLVED: 0,
    }
    for objective in objectives:
        tally[objective.outcome] = tally.get(objective.outcome, 0) + 1
    return tally


def _finalize(plan: RevisionUpdatePlan) -> RevisionUpdatePlan:
    plan.counts = _counts(plan.objectives)
    plan.blockers = list(dict.fromkeys(plan.blockers))
    if plan.blockers:
        plan.state = "update_blocked"
    elif plan.to_revision and plan.from_revision != plan.to_revision:
        plan.state = "update_available"
    else:
        plan.state = "current"
    plan.preview_token = _token(
        {
            "path_id": plan.path_id,
            "course_id": plan.course_id,
            "from_revision": plan.from_revision,
            "to_revision": plan.to_revision,
            "policy_version": plan.policy_version,
            "base_revision": plan.base_revision,
            "blockers": sorted(plan.blockers),
            "objectives": [
                {
                    "outcome": item.outcome,
                    "objective_id": item.objective_id,
                    "previous_objective_id": item.previous_objective_id,
                    "name": item.name,
                    "module_id": item.module_id,
                    "course_module_id": item.course_module_id,
                    "course_concept_id": item.course_concept_id,
                    "note": item.note,
                }
                for item in plan.objectives
            ],
        }
    )
    return plan


def _adaptive_module_id(course_id: str, index: int) -> str:
    """Adaptive module ids, matching what "start learning" already created."""

    return f"{course_id}_m{index}"


def _replacement_objective_id(
    module_id: str, index: int, to_revision: int, generation: int
) -> str:
    """A deterministic id for an objective that must NOT inherit old state.

    Deterministic because the preview token is a digest of the plan: a random id
    would make the same proposal hash differently on every read. The ``_g``
    generation is what keeps a second update from reusing an id it minted before.
    """

    return f"{module_id}_kp{index}_rev{to_revision}_g{generation}"


def build_plan(
    progress: LearningProgress,
    course: Course,
    *,
    target_revision: int | None = None,
    active_interaction: bool = False,
) -> RevisionUpdatePlan:
    """Describe what updating this path to the published revision would do.

    Pure: it reads the aggregate and the course and returns a plan. Nothing is
    written, so a preview cannot create, reset or grade anything.
    """

    plan = RevisionUpdatePlan(
        path_id=progress.book_id,
        course_id=course.id,
        from_revision=int(progress.source_course_revision or 0),
        base_revision=int(progress.version),
    )

    if not progress.source_course_id or progress.source_course_id != course.id:
        plan.blockers.append(BLOCK_PATH_NOT_LINKED)
        return _finalize(plan)

    published = course.published()
    published_number = int(course.published_revision or 0)
    if published is None or published_number < 1:
        plan.blockers.append(BLOCK_NO_PUBLISHED_REVISION)
        return _finalize(plan)

    if target_revision is not None and int(target_revision) != published_number:
        try:
            course.revision(int(target_revision))
        except KeyError:
            plan.blockers.append(BLOCK_TARGET_MISSING)
        else:
            # A draft, approved-but-unpublished or superseded revision may never
            # be the target: learners only ever follow published content.
            plan.blockers.append(BLOCK_TARGET_NOT_PUBLISHED)
        return _finalize(plan)

    plan.to_revision = published_number
    if plan.from_revision < 1:
        plan.blockers.append(BLOCK_UNKNOWN_SOURCE_REVISION)
        return _finalize(plan)
    if plan.from_revision == published_number:
        plan.state = "current"
        return _finalize(plan)
    if plan.from_revision > published_number:
        plan.blockers.append(BLOCK_TARGET_OLDER)
        return _finalize(plan)

    try:
        previous = course.revision(plan.from_revision)
    except KeyError:
        plan.blockers.append(BLOCK_SOURCE_REVISION_MISSING)
        return _finalize(plan)

    if progress.pending_question is not None:
        plan.blockers.append(BLOCK_PENDING_QUESTION)
    if active_interaction:
        plan.blockers.append(BLOCK_ACTIVE_INTERACTION)

    # ---- the path's existing objectives, keyed by durable course identity ----
    old_points: dict[str, KnowledgePoint] = {}
    for module in progress.modules:
        for kp in module.knowledge_points:
            if (
                kp.course_id != course.id
                or not kp.course_module_id
                or not kp.course_concept_id
            ):
                # No durable identity: the update cannot say what this
                # objective corresponds to, so it refuses instead of guessing.
                plan.blockers.append(BLOCK_MISSING_IDENTITY)
                plan.objectives.append(
                    PlannedObjective(
                        outcome=OUTCOME_UNRESOLVED,
                        objective_id=kp.id,
                        name=kp.name,
                        module_id=module.id,
                        module_title=module.name,
                    )
                )
                continue
            key = concept_key(kp.course_module_id, kp.course_concept_id)
            if key in old_points:
                plan.blockers.append(BLOCK_DUPLICATE_IDENTITY)
                plan.objectives.append(
                    PlannedObjective(
                        outcome=OUTCOME_UNRESOLVED,
                        objective_id=kp.id,
                        name=kp.name,
                        module_id=module.id,
                        module_title=module.name,
                        course_module_id=kp.course_module_id,
                        course_concept_id=kp.course_concept_id,
                    )
                )
                continue
            old_points[key] = kp

    try:
        mapping = map_concept_continuity(previous, published)
    except ValueError:
        # A revision that cannot even be presented for classification is not
        # something to migrate a learner's history across.
        plan.blockers.append(BLOCK_AMBIGUOUS)
        return _finalize(plan)
    verdicts = {entry.objective_id: entry for entry in mapping.objectives}
    policy_version = mapping.policy_version
    plan.policy_version = policy_version

    generation = len(progress.revision_updates) + 1
    seen_new: set[str] = set()
    planned_ids: set[str] = set()

    # ---- every objective the target revision asks for, in course order ----
    for module_index, module in enumerate(published.outline.modules):
        adaptive_module_id = _adaptive_module_id(course.id, module_index)
        module_title = module.title or f"Module {module_index + 1}"
        concept_seen: set[str] = set()
        for concept_index, concept in enumerate(module.concepts):
            if not concept.id or concept.id in concept_seen:
                continue
            concept_seen.add(concept.id)
            key = concept_key(module.id, concept.id)
            if key in seen_new:
                continue
            seen_new.add(key)
            verdict = verdicts.get(key)
            old = old_points.get(key)

            planned = PlannedObjective(
                name=concept.name,
                module_id=adaptive_module_id,
                module_title=module_title,
                course_module_id=module.id,
                course_concept_id=concept.id,
            )
            if old is not None:
                planned.previous_objective_id = old.id
                planned.previous_name = old.name
                planned.previous_module_id = _module_id_of(progress, old.id)

            if verdict is None:
                planned.outcome = OUTCOME_UNRESOLVED
                plan.blockers.append(BLOCK_AMBIGUOUS)
                planned.objective_id = old.id if old is not None else ""
            elif verdict.kind == "review_required":
                planned.outcome = OUTCOME_UNRESOLVED
                planned.note = _first_note(verdict.notes)
                plan.blockers.append(BLOCK_AMBIGUOUS)
                planned.objective_id = old.id if old is not None else ""
            elif verdict.kind in ("unchanged", "compatible") and verdict.transfer:
                if old is None:
                    # The classifier knows the slot, but the path has no
                    # objective there to carry anything from.
                    planned.outcome = OUTCOME_ADDED
                    planned.objective_id = _replacement_objective_id(
                        adaptive_module_id, concept_index, plan.to_revision, generation
                    )
                else:
                    planned.outcome = OUTCOME_RETAINED
                    # The learner-facing name is kept, not replaced: the
                    # objective is unchanged, so its identity must not move.
                    planned.name = old.name
                    planned.objective_id = old.id
                    planned.note = _first_note(verdict.notes)
            elif old is not None:
                # materially changed: same id, different statement or different
                # required knowledge. Prior evidence does not certify this slot.
                planned.outcome = OUTCOME_RESET
                planned.note = _first_note(verdict.notes)
                planned.objective_id = _replacement_objective_id(
                    adaptive_module_id, concept_index, plan.to_revision, generation
                )
            else:
                planned.outcome = OUTCOME_ADDED
                planned.objective_id = _replacement_objective_id(
                    adaptive_module_id, concept_index, plan.to_revision, generation
                )

            if planned.objective_id:
                if planned.objective_id in planned_ids:
                    plan.blockers.append(BLOCK_DUPLICATE_IDENTITY)
                planned_ids.add(planned.objective_id)
            plan.objectives.append(planned)

    # ---- objectives the target revision no longer asks for ----
    for key in sorted(old_points):
        if key in seen_new:
            continue
        kp = old_points[key]
        verdict = verdicts.get(key)
        planned = PlannedObjective(
            objective_id=kp.id,
            previous_objective_id=kp.id,
            name=kp.name,
            previous_name=kp.name,
            module_id=kp.module_id,
            module_title=_module_name_of(progress, kp.module_id),
            previous_module_id=kp.module_id,
            course_module_id=kp.course_module_id,
            course_concept_id=kp.course_concept_id,
        )
        if verdict is not None and verdict.kind == "removed":
            planned.outcome = OUTCOME_REMOVED
        else:
            planned.outcome = OUTCOME_UNRESOLVED
            planned.note = _first_note(verdict.notes) if verdict is not None else ""
            plan.blockers.append(BLOCK_AMBIGUOUS)
        plan.objectives.append(planned)

    return _finalize(plan)


def _first_note(notes: list[str]) -> str:
    return notes[0] if notes else ""


def _module_id_of(progress: LearningProgress, objective_id: str) -> str:
    for module in progress.modules:
        if any(kp.id == objective_id for kp in module.knowledge_points):
            return module.id
    return ""


def _module_name_of(progress: LearningProgress, module_id: str) -> str:
    for module in progress.modules:
        if module.id == module_id:
            return module.name
    return ""


def module_set(
    plan: RevisionUpdatePlan,
    progress: LearningProgress,
    target: CourseRevision,
) -> list[LearningModule]:
    """Build the module set the plan describes, ready for the identity engine.

    Retained objectives are copied from the path (so prerequisites, source
    provenance and the learner-facing name survive); reset and added objectives
    are built fresh with no history behind them.
    """

    old_by_id = {
        kp.id: kp for module in progress.modules for kp in module.knowledge_points
    }
    previous_by_key = {}
    for module in progress.modules:
        for kp in module.knowledge_points:
            if kp.course_module_id and kp.course_concept_id:
                previous_by_key.setdefault(
                    concept_key(kp.course_module_id, kp.course_concept_id), kp
                )

    concepts = {}
    titles: dict[str, str] = {}
    orders: dict[str, int] = {}
    for module_index, module in enumerate(target.outline.modules):
        adaptive_module_id = _adaptive_module_id(plan.course_id, module_index)
        titles[adaptive_module_id] = module.title or f"Module {module_index + 1}"
        orders[adaptive_module_id] = module.order
        for concept in module.concepts:
            if not concept.id:
                continue
            concepts.setdefault(
                concept_key(module.id, concept.id),
                (adaptive_module_id, module.id, concept),
            )

    modules: list[LearningModule] = []
    by_adaptive: dict[str, list[KnowledgePoint]] = {}
    for planned in plan.objectives:
        if planned.outcome in (OUTCOME_REMOVED, OUTCOME_UNRESOLVED):
            continue
        adaptive_module_id = planned.module_id
        key = concept_key(planned.course_module_id, planned.course_concept_id)
        entry = concepts.get(key)
        concept = entry[2] if entry is not None else None
        if planned.outcome == OUTCOME_RETAINED:
            old = old_by_id.get(planned.objective_id)
            if old is None:
                raise RevisionUpdateError(
                    BLOCK_IDENTITY_CONFLICT,
                    "A retained objective is missing from the stored path.",
                )
            kp = old.model_copy(deep=True)
            kp.module_id = adaptive_module_id
        else:
            if concept is None:
                raise RevisionUpdateError(
                    BLOCK_IDENTITY_CONFLICT,
                    "The plan refers to a concept the target revision does not have.",
                )
            kp = KnowledgePoint(
                id=planned.objective_id,
                name=concept.name,
                type="concept",
                module_id=adaptive_module_id,
                course_id=plan.course_id,
                course_module_id=planned.course_module_id,
                course_concept_id=planned.course_concept_id,
            )
        by_adaptive.setdefault(adaptive_module_id, []).append(kp)

    for module_index in range(len(target.outline.modules)):
        adaptive_module_id = _adaptive_module_id(plan.course_id, module_index)
        points = by_adaptive.get(adaptive_module_id) or []
        if not points:
            continue
        modules.append(
            LearningModule(
                id=adaptive_module_id,
                name=titles[adaptive_module_id],
                order=orders[adaptive_module_id],
                pass_threshold=0.7,
                knowledge_points=points,
            )
        )

    # A path always teaches something; an empty target would silently erase the
    # curriculum instead of reporting that the revision has no usable concepts.
    if not modules:
        raise RevisionUpdateError(
            BLOCK_TARGET_NOT_PUBLISHED,
            "The target revision has no learnable concepts.",
        )
    return modules


class RevisionUpdateService:
    """Preview and confirm one learner's path against a published revision.

    Both methods take a path id that was resolved inside the caller's
    authenticated workspace, so ownership is the store's, never a client field.
    """

    def __init__(self, store, course_store) -> None:
        self._store = store
        self._course_store = course_store
        self._learning = LearningService(store)

    # ---- reads -----------------------------------------------------------
    def _course(self, course_id: str) -> Course:
        from deeptutor.learning.course_factory.store import CourseNotFound

        try:
            return self._course_store.load(course_id)
        except CourseNotFound:
            raise RevisionUpdateError(
                BLOCK_COURSE_NOT_FOUND, "Course not found.", 404
            ) from None

    def _progress(self, path_id: str) -> LearningProgress:
        progress = self._store.load(path_id)
        if progress is None:
            raise RevisionUpdateError(BLOCK_PATH_NOT_FOUND, "Learning path not found.", 404)
        return progress

    def preview(self, course_id: str, path_id: str) -> RevisionUpdatePlan:
        """Read-only: computes the plan, writes nothing anywhere."""

        course = self._course(course_id)
        progress = self._progress(path_id)
        active = self._store.get_active_interaction(path_id) is not None
        return build_plan(progress, course, active_interaction=active)

    # ---- write -----------------------------------------------------------
    def confirm(
        self,
        course_id: str,
        path_id: str,
        *,
        target_revision: int,
        preview_token: str,
        update_id: str,
    ) -> tuple[LearningProgress, dict[str, Any]]:
        """Apply a previewed update atomically, or refuse and change nothing."""

        course = self._course(course_id)
        with self._store.transaction(path_id) as tx:
            progress = tx.progress
            if progress.source_course_id != course.id:
                raise RevisionUpdateError(
                    BLOCK_PATH_NOT_LINKED,
                    "This learning path is not linked to that course.",
                )
            if int(progress.source_course_revision or 0) == int(target_revision):
                # A repeated confirmation (a double click, a retried request)
                # is a no-op, not a second migration.
                return progress, {
                    "applied": False,
                    "reason": "already_current",
                    "path_id": path_id,
                    "source_course_revision": int(progress.source_course_revision or 0),
                    "path_revision": int(progress.version),
                }

            plan = build_plan(
                progress,
                course,
                target_revision=target_revision,
                active_interaction=tx.active_interaction() is not None,
            )
            if plan.state == "current":
                return progress, {
                    "applied": False,
                    "reason": "already_current",
                    "path_id": path_id,
                    "source_course_revision": int(progress.source_course_revision or 0),
                    "path_revision": int(progress.version),
                }
            if plan.blockers:
                raise RevisionUpdateError(
                    plan.blockers[0],
                    "This update cannot be applied safely right now.",
                )
            # The token is a digest of the freshly recomputed plan. A preview
            # taken against different state, or against a different published
            # revision, no longer matches and is refused as stale.
            if not preview_token or plan.preview_token != preview_token:
                raise RevisionUpdateError(
                    BLOCK_STALE_PREVIEW,
                    "The proposed update changed. Review the update again.",
                )

            target = course.revision(plan.to_revision)
            modules = module_set(plan, progress, target)
            retained_ids = {
                item.objective_id
                for item in plan.objectives
                if item.outcome == OUTCOME_RETAINED
            }
            removed_ids = {
                item.objective_id
                for item in plan.objectives
                if item.outcome == OUTCOME_REMOVED
            }
            # A reset objective's history is historical assessment record too:
            # the objective it certified no longer exists, but what the learner
            # actually did stays attributable to the id it was recorded under.
            archived_ids = removed_ids | {
                item.previous_objective_id
                for item in plan.objectives
                if item.outcome == OUTCOME_RESET and item.previous_objective_id
            }
            before_attempts = _history_counts(progress, archived_ids)

            effects = self._learning._replace_module_set(
                tx,
                modules,
                identity_mode="explicit",
                preserve_history_ids=archived_ids,
                event_type="path.revision_updated",
            )

            preserved = set(effects["identity_map"]["preserved"])
            if preserved != retained_ids:
                # The identity engine refused to keep an id the continuity
                # policy said was transferable. Applying that would either
                # fabricate state or drop it silently, so the whole update
                # rolls back instead.
                raise RevisionUpdateError(
                    BLOCK_IDENTITY_CONFLICT,
                    "Stored objectives no longer match their course identity.",
                )
            if _history_counts(tx.progress, archived_ids) != before_attempts:
                raise RevisionUpdateError(
                    BLOCK_IDENTITY_CONFLICT,
                    "Removed objectives lost their recorded history.",
                )

            record = RevisionUpdateRecord(
                update_id=update_id,
                course_id=course.id,
                from_revision=plan.from_revision,
                to_revision=plan.to_revision,
                continuity_policy_version=plan.policy_version,
                preview_token=plan.preview_token,
                retained=sorted(retained_ids),
                reset=sorted(
                    item.objective_id
                    for item in plan.objectives
                    if item.outcome == OUTCOME_RESET
                ),
                added=sorted(
                    item.objective_id
                    for item in plan.objectives
                    if item.outcome == OUTCOME_ADDED
                ),
                removed=[
                    {
                        "knowledge_point_id": item.objective_id,
                        "name": item.name,
                        "module_id": item.module_id,
                        "course_module_id": item.course_module_id,
                        "course_concept_id": item.course_concept_id,
                    }
                    for item in plan.objectives
                    if item.outcome == OUTCOME_REMOVED
                ],
            )
            tx.progress.source_course_id = course.id
            tx.progress.source_course_revision = plan.to_revision
            tx.progress.revision_updates.append(record)
            tx.touch()
            tx.emit(
                "path.revision_update_confirmed",
                {
                    "update_id": update_id,
                    "from_revision": plan.from_revision,
                    "to_revision": plan.to_revision,
                    "counts": plan.counts,
                    "policy_version": plan.policy_version,
                },
            )

        return tx.progress, {
            "applied": True,
            "reason": "",
            "path_id": path_id,
            "source_course_revision": int(tx.progress.source_course_revision or 0),
            "path_revision": int(tx.progress.version),
            "update_id": update_id,
            "plan": plan.model_dump(mode="json"),
        }


def _history_counts(progress: LearningProgress, objective_ids: set[str]) -> dict[str, int]:
    """How many recorded assessments exist for the given objectives."""

    if not objective_ids:
        return {}
    return {
        "quiz_attempts": sum(
            1 for item in progress.quiz_attempts if item.knowledge_point_id in objective_ids
        ),
        "learning_evidence": sum(
            1
            for item in progress.learning_evidence
            if item.knowledge_point_id in objective_ids
        ),
        "error_records": sum(
            1
            for item in progress.error_records
            if item.knowledge_point_id in objective_ids
        ),
    }


__all__ = [
    "BLOCK_ACTIVE_INTERACTION",
    "BLOCK_AMBIGUOUS",
    "BLOCK_DUPLICATE_IDENTITY",
    "BLOCK_IDENTITY_CONFLICT",
    "BLOCK_MISSING_IDENTITY",
    "BLOCK_NO_PUBLISHED_REVISION",
    "BLOCK_PATH_NOT_LINKED",
    "BLOCK_PENDING_QUESTION",
    "BLOCK_STALE_PREVIEW",
    "BLOCK_TARGET_MISSING",
    "BLOCK_TARGET_NOT_PUBLISHED",
    "BLOCK_TARGET_OLDER",
    "OUTCOME_ADDED",
    "OUTCOME_REMOVED",
    "OUTCOME_RESET",
    "OUTCOME_RETAINED",
    "OUTCOME_UNRESOLVED",
    "POLICY_VERSION",
    "PlannedObjective",
    "RevisionUpdateError",
    "RevisionUpdatePlan",
    "RevisionUpdateService",
    "build_plan",
    "concept_key",
    "course_path_id",
    "map_concept_continuity",
    "module_set",
]
