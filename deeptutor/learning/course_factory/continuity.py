"""Objective continuity across published course revisions.

A revision's objective ids are positional (``m1o1`` — module id plus objective
order), so an edit that reorders, inserts, or moves an objective changes what
an id points at. Identity therefore never rests on the id alone, and it never
rests on a fuzzy text match either: this module transfers a learner's prior
evidence only when the *same id* still carries the *same statement* over the
*same required knowledge*, and refuses everything ambiguous as
``review_required`` instead of guessing.

Two pure functions, no I/O and no persistence of their own:

* :func:`map_revisions` — the objective-level verdict between two revisions.
  ``publish()`` computes it once and stores it on the new revision, which is
  why nothing here needs its own store: the revision document is already the
  durable, immutable record.
* :func:`project_progress` — how an objective-keyed progress snapshot from the
  previous revision reads against the new one. Carries evidence forward only
  where the mapping allows it, keeps removed objectives' history, and names
  every reset or refusal so a consumer never has to infer one.

Honest scope: nothing in this product keys learner progress to a course
today (``LearningProgress`` is path-scoped; no enrolment exists). The mapping
is the contract such a consumer needs, and it is the smallest thing the data
model justifies — no progress store, no migration, no new authority.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from deeptutor.learning.course_factory.models import (
    ContinuityMapping,
    CourseOutline,
    CourseRevision,
    ObjectiveContinuity,
    OutlineObjective,
)

#: Bumped only when a classification rule changes. Stored on every mapping so
#: a reader can tell which rules produced a verdict it is looking at.
CONTINUITY_POLICY_VERSION = "continuity.v1"

# Stable note codes. Never free text: the UI localizes these, and a note must
# not carry source content (objective statements are owner-authored text).
NOTE_MODULE_CHANGED = "module_changed"
NOTE_GROUNDING_CHANGED = "grounding_changed"
NOTE_DEPENDENCIES_CHANGED = "dependencies_changed"
NOTE_STATEMENT_CHANGED = "statement_changed"
NOTE_CONCEPT_CHANGED = "concept_changed"
NOTE_REIDENTIFICATION = "possible_reidentification"


def _normalize(text: str) -> str:
    """Whitespace-collapsed statement identity.

    Case and wording are *not* normalized away: a changed word is a changed
    statement, and the conservative direction is to refuse a carry-over, not
    to invent one.
    """

    return " ".join(str(text or "").split())


def _objectives_by_id(outline: CourseOutline) -> dict[str, OutlineObjective]:
    found: dict[str, OutlineObjective] = {}
    for module in outline.modules:
        for objective in module.objectives:
            # Duplicate ids inside one revision are a data fault; the first
            # wins and the id is never treated as identity by itself anyway.
            found.setdefault(objective.id, objective)
    return found


def _module_of(outline: CourseOutline, objective_id: str) -> str:
    for module in outline.modules:
        if any(item.id == objective_id for item in module.objectives):
            return module.id
    return ""


def _text_index(outline: CourseOutline) -> dict[str, list[str]]:
    """Normalized statement → the objective ids that hold it, in this revision."""

    index: dict[str, list[str]] = {}
    for module in outline.modules:
        for objective in module.objectives:
            index.setdefault(_normalize(objective.text), []).append(objective.id)
    return index


def _accepted_dependency_edges(outline: CourseOutline) -> set[tuple[str, str]]:
    """Accepted prerequisite edges as (prerequisite, dependent) concept pairs."""

    return {
        (edge.prerequisite_concept_id, edge.dependent_concept_id)
        for edge in outline.prerequisites
        if edge.status == "accepted"
        and edge.prerequisite_concept_id
        and edge.dependent_concept_id
    }


def _dependencies_changed(
    concepts: Iterable[str],
    previous_edges: set[tuple[str, str]],
    current_edges: set[tuple[str, str]],
) -> bool:
    """Whether the accepted graph around these concepts moved between revisions."""

    concept_set = {item for item in concepts if item}
    if not concept_set:
        return False

    def touching(edges: set[tuple[str, str]]) -> set[tuple[str, str]]:
        return {
            edge
            for edge in edges
            if edge[0] in concept_set or edge[1] in concept_set
        }

    return touching(previous_edges) != touching(current_edges)


def map_revisions(previous: CourseRevision, current: CourseRevision) -> ContinuityMapping:
    """Classify every objective of both revisions across the boundary.

    Deterministic and order-independent: the verdict for an id depends only on
    the two revisions' contents, never on how either was built.
    """

    prev_by_id = _objectives_by_id(previous.outline)
    curr_by_id = _objectives_by_id(current.outline)
    prev_texts = _text_index(previous.outline)
    curr_texts = _text_index(current.outline)
    prev_edges = _accepted_dependency_edges(previous.outline)
    curr_edges = _accepted_dependency_edges(current.outline)

    entries: list[ObjectiveContinuity] = []
    for objective_id in sorted(set(prev_by_id) | set(curr_by_id)):
        old = prev_by_id.get(objective_id)
        new = curr_by_id.get(objective_id)
        old_text = _normalize(old.text) if old is not None else ""
        new_text = _normalize(new.text) if new is not None else ""
        old_module = _module_of(previous.outline, objective_id)
        new_module = _module_of(current.outline, objective_id)

        if old is not None and new is not None:
            other_ids_new = [i for i in curr_texts.get(old_text, []) if i != objective_id]
            other_ids_old = [i for i in prev_texts.get(new_text, []) if i != objective_id]
            if old_text == new_text:
                if set(old.concept_ids or ()) != set(new.concept_ids or ()):
                    # Same wording, different required knowledge: the mastery
                    # that was proven does not certify what is now asked.
                    entries.append(
                        ObjectiveContinuity(
                            objective_id=objective_id,
                            kind="materially_changed",
                            transfer=False,
                            previous_text=old.text,
                            current_text=new.text,
                            previous_module_id=old_module,
                            current_module_id=new_module,
                            notes=[NOTE_CONCEPT_CHANGED],
                        )
                    )
                    continue
                notes: list[str] = []
                if old_module != new_module:
                    notes.append(NOTE_MODULE_CHANGED)
                if list(old.evidence_ids or ()) != list(new.evidence_ids or ()):
                    notes.append(NOTE_GROUNDING_CHANGED)
                if _dependencies_changed(
                    new.concept_ids or (), prev_edges, curr_edges
                ):
                    notes.append(NOTE_DEPENDENCIES_CHANGED)
                entries.append(
                    ObjectiveContinuity(
                        objective_id=objective_id,
                        kind="unchanged" if not notes else "compatible",
                        transfer=True,
                        previous_text=old.text,
                        current_text=new.text,
                        previous_module_id=old_module,
                        current_module_id=new_module,
                        notes=notes,
                    )
                )
                continue
            if other_ids_new or other_ids_old:
                # The statement still exists, but under another id: it may
                # have been re-identified, or may be a coincidence. Text
                # identity across ids is exactly the match that must never
                # transfer automatically.
                entries.append(
                    ObjectiveContinuity(
                        objective_id=objective_id,
                        kind="review_required",
                        transfer=False,
                        previous_text=old.text,
                        current_text=new.text,
                        previous_module_id=old_module,
                        current_module_id=new_module,
                        notes=[NOTE_REIDENTIFICATION],
                    )
                )
                continue
            entries.append(
                ObjectiveContinuity(
                    objective_id=objective_id,
                    kind="materially_changed",
                    transfer=False,
                    previous_text=old.text,
                    current_text=new.text,
                    previous_module_id=old_module,
                    current_module_id=new_module,
                    notes=[NOTE_STATEMENT_CHANGED],
                )
            )
        elif old is not None:
            if old_text in curr_texts:
                entries.append(
                    ObjectiveContinuity(
                        objective_id=objective_id,
                        kind="review_required",
                        transfer=False,
                        previous_text=old.text,
                        previous_module_id=old_module,
                        current_module_id=new_module,
                        notes=[NOTE_REIDENTIFICATION],
                    )
                )
            else:
                entries.append(
                    ObjectiveContinuity(
                        objective_id=objective_id,
                        kind="removed",
                        transfer=False,
                        previous_text=old.text,
                        previous_module_id=old_module,
                        notes=[],
                    )
                )
        else:
            assert new is not None
            if new_text in prev_texts:
                entries.append(
                    ObjectiveContinuity(
                        objective_id=objective_id,
                        kind="review_required",
                        transfer=False,
                        current_text=new.text,
                        previous_module_id=old_module,
                        current_module_id=new_module,
                        notes=[NOTE_REIDENTIFICATION],
                    )
                )
            else:
                entries.append(
                    ObjectiveContinuity(
                        objective_id=objective_id,
                        kind="new",
                        transfer=False,
                        current_text=new.text,
                        current_module_id=new_module,
                        notes=[],
                    )
                )

    return ContinuityMapping(
        policy_version=CONTINUITY_POLICY_VERSION,
        from_revision=previous.number,
        to_revision=current.number,
        objectives=entries,
    )


def project_progress(
    mapping: ContinuityMapping, progress: Mapping[str, str]
) -> dict[str, Any]:
    """Read an objective-keyed progress snapshot against the new revision.

    ``progress`` maps *previous*-revision objective ids to an opaque state
    string (whatever the caller's authority calls it — this function never
    invents, scores, or rewrites one).

    Returns::

        {
          "objectives": {current_id: {"state", "origin", "previous_state",
                                       "kind"}},
          "removed_history": {previous_id: state},   # preserved, not current
        }

    ``origin`` is one of ``carried`` / ``not_started`` / ``reset`` / ``review``.
    ``state`` is the carried state, or ``not_started`` for a fresh start, or
    ``None`` when the mapping refused to decide (``origin == "review"``) —
    an ambiguous objective gets no inherited mastery, ever.
    """

    carried: dict[str, str] = {}
    objectives: dict[str, dict[str, Any]] = {}
    removed_history: dict[str, str] = {}

    snapshot = {str(key): str(value) for key, value in progress.items()}

    for entry in mapping.objectives:
        previous_state = snapshot.get(entry.objective_id)
        if entry.kind == "removed":
            if previous_state is not None:
                removed_history[entry.objective_id] = previous_state
            continue
        if entry.transfer:
            if previous_state is not None:
                carried[entry.objective_id] = previous_state
                objectives[entry.objective_id] = {
                    "state": previous_state,
                    "origin": "carried",
                    "previous_state": previous_state,
                    "kind": entry.kind,
                }
            else:
                objectives[entry.objective_id] = {
                    "state": "not_started",
                    "origin": "not_started",
                    "previous_state": None,
                    "kind": entry.kind,
                }
            continue
        if entry.kind == "review_required":
            objectives[entry.objective_id] = {
                "state": None,
                "origin": "review",
                "previous_state": previous_state,
                "kind": entry.kind,
            }
            continue
        # materially_changed / new: prior evidence never certifies this slot.
        objectives[entry.objective_id] = {
            "state": "not_started",
            "origin": "reset" if previous_state is not None else "not_started",
            "previous_state": previous_state,
            "kind": entry.kind,
        }

    return {
        "policy_version": mapping.policy_version,
        "objectives": objectives,
        "removed_history": removed_history,
        "carried": carried,
    }


__all__ = [
    "CONTINUITY_POLICY_VERSION",
    "NOTE_CONCEPT_CHANGED",
    "NOTE_DEPENDENCIES_CHANGED",
    "NOTE_GROUNDING_CHANGED",
    "NOTE_MODULE_CHANGED",
    "NOTE_REIDENTIFICATION",
    "NOTE_STATEMENT_CHANGED",
    "map_revisions",
    "project_progress",
]
