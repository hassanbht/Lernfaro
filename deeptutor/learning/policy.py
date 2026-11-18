"""Mastery Path policy — pure decisions over a :class:`LearningProgress`.

No LLM calls, no I/O. This is the engine the chat-loop tutor consults each
turn. It answers three questions:

* **is this objective mastered?** (:func:`is_mastered` — a HARD, per-type gate)
* **what should the learner work on next?** (:func:`next_objective`)
* **what does the whole map look like?** (:func:`map_summary`)

The gate is the heart of mastery-based learning. An objective only counts as
mastered when the evidence clears its threshold, and :func:`next_objective`
keeps returning the same objective until it does — advancement is *computed
from what is mastered*, never tracked by a stage counter. Objective ordering
follows module order then knowledge-point order; an objective the learner has
already proven is skipped (the "test out" / compression path) because the gate
reads proven mastery, not a fixed sequence of stages.
"""

from __future__ import annotations

from dataclasses import dataclass
import time

from deeptutor.learning.mastery import compute_mastery
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningProgress,
    RepetitionState,
    ReviewTask,
)
from deeptutor.learning.pending import PublicPendingQuestion, public_pending_question

# Quantitative gate for objective knowledge types: the learner must reach this
# mastery (recency-weighted accuracy; see ``mastery.compute_mastery``) before
# the objective unlocks. ~0.9 mirrors Alpha School's "90% before you advance".
QUANTITATIVE_GATE: dict[KnowledgeType, float] = {
    KnowledgeType.MEMORY: 0.9,
    KnowledgeType.PROCEDURE: 0.9,
}

# CONCEPT / DESIGN are gated qualitatively — a Feynman-style explanation judged
# by the tutor via ``mastery_assess`` — rather than by string-graded accuracy,
# because there is rarely a single canonical right answer to match against.
QUALITATIVE_TYPES: frozenset[KnowledgeType] = frozenset(
    {KnowledgeType.CONCEPT, KnowledgeType.DESIGN}
)

# Display mastery a qualitative pass maps to, so the map's colours agree with
# the gate even though qualitative mastery is a boolean, not a score. (The
# fail-side display is handled in ``LearningService.record_qualitative``.)
_QUALITATIVE_PASS_DISPLAY = 1.0


def path_display_name(progress: LearningProgress) -> str:
    """What to call this path, everywhere it is named.

    A path's own :attr:`~deeptutor.learning.models.LearningProgress.name` wins.
    Without one the first module's name stands in, and failing that the storage
    id — the behaviour every surface implemented separately before this
    function existed, which is why rebuilding a map used to rename the path
    (``mastery_build`` replaces module one) and why three surfaces could
    disagree about the same path.

    Derivation is the fallback, never the record: a named path keeps its name
    across every rebuild.
    """
    named = str(progress.name or "").strip()
    if named:
        return named
    first_module = progress.modules[0].name.strip() if progress.modules else ""
    return first_module or progress.book_id


def gate_threshold(kp_type: KnowledgeType) -> float:
    """The quantitative mastery bar for *kp_type* (qualitative types report
    their pass-display value so callers have a single number to show)."""
    if kp_type in QUALITATIVE_TYPES:
        return _QUALITATIVE_PASS_DISPLAY
    return QUANTITATIVE_GATE.get(kp_type, 0.9)


def is_assessed_mastered(progress: LearningProgress, kp: KnowledgePoint) -> bool:
    """Whether ``kp`` clears its mastery gate.

    * MEMORY / PROCEDURE: recency-weighted accuracy ≥ the type's threshold.
    * CONCEPT / DESIGN: a recorded qualitative pass (``mastery_assess``).
    """
    if not set(kp.required_visual_tasks).issubset(visual_achievements(progress, kp.id)):
        return False
    if kp.type in QUALITATIVE_TYPES:
        return bool(progress.qualitative_mastery.get(kp.id, False))
    return progress.mastery_levels.get(kp.id, 0.0) >= gate_threshold(kp.type)


def visual_achievements(progress: LearningProgress, kp_id: str) -> list[str]:
    """Independent source-verified visual tasks, separate from generic text scores."""
    return sorted(
        {
            event.visual_context["task"]
            for event in progress.learning_evidence
            if event.knowledge_point_id == kp_id
            and event.result == "correct"
            and event.visual_context.get("task")
            and event.visual_context.get("key_status") == "verified"
            and not event.hints_used
        }
    )


def learning_stage(progress: LearningProgress, kp_id: str) -> str:
    attempts = [
        item
        for item in progress.quiz_attempts
        if item.knowledge_point_id == kp_id and not item.voided
    ]
    evidence = [item for item in progress.learning_evidence if item.knowledge_point_id == kp_id]
    if any(item.independent and item.is_correct for item in attempts) or any(
        item.assessment_type == "qualitative" and item.result == "correct" and not item.hints_used
        for item in evidence
    ):
        return "independently_demonstrated"
    if any(not item.independent for item in attempts) or any(item.hints_used for item in evidence):
        return "practiced_with_help"
    if attempts or evidence:
        return "practiced_not_demonstrated"
    explained = progress.explained_objectives.get(kp_id)
    if not explained:
        return "not_yet_covered"
    if (
        explained.get("coverage") == "partial"
        and explained.get("explanation_quote")
        and explained.get("delivery", {}).get("turn_id")
    ):
        return "partially_explained"
    # Keep historical notes, but do not invent proof of published teaching or
    # imply that a summary covered every part of a composite objective.
    return "teaching_record_unverified"


def mastery_source(progress: LearningProgress, kp: KnowledgePoint) -> str:
    """Return ``system`` or ``learner`` provenance for a cleared waypoint."""

    if is_assessed_mastered(progress, kp):
        return "system"
    if kp.id in progress.learner_mastery_overrides:
        return "learner"
    return ""


def is_mastered(progress: LearningProgress, kp: KnowledgePoint) -> bool:
    """Whether the route may advance past ``kp``.

    The deterministic assessed gate remains available through
    :func:`is_assessed_mastered`.  An explicit learner claim may advance the
    route, but every public report exposes that different provenance.
    """

    return bool(mastery_source(progress, kp))


def display_mastery(progress: LearningProgress, kp: KnowledgePoint) -> float:
    """A 0..1 number for the map UI. Qualitatively-mastered points show full;
    otherwise the recency-weighted accuracy stands in."""
    if kp.type in QUALITATIVE_TYPES and progress.qualitative_mastery.get(kp.id):
        return _QUALITATIVE_PASS_DISPLAY
    return float(progress.mastery_levels.get(kp.id, 0.0))


def objective_status(progress: LearningProgress, kp: KnowledgePoint) -> str:
    """``"mastered"`` | ``"learning"`` | ``"new"`` for one knowledge point."""
    if is_mastered(progress, kp):
        return "mastered"
    seen = any(a.knowledge_point_id == kp.id for a in progress.quiz_attempts) or (
        kp.id in progress.qualitative_mastery
    )
    return "learning" if seen else "new"


# ---------------------------------------------------------------------------
# Adaptive Learning 2.0 — richer mastery states and evidence quality
# ---------------------------------------------------------------------------

#: The adaptive learning states the UI and recommendation engine understand.
#: These are *derived* from the existing evidence, never stored independently:
#: they are a projection of ``mastery_levels``, ``quiz_attempts``,
#: ``learning_evidence``, ``explained_objectives`` and ``review_queue``, so they
#: cannot drift from the authoritative records.
ADAPTIVE_STATES = (
    "not_started",
    "introduced",
    "learning",
    "developing",
    "proficient",
    "mastered",
    "needs_review",
)


def adaptive_state(progress: LearningProgress, kp: KnowledgePoint) -> str:
    """A richer status than :func:`objective_status`, for the adaptive dashboard.

    The states are derived, not stored:

    * ``not_started`` — no evidence, no teaching record.
    * ``introduced`` — teaching was recorded but no practice attempt exists.
    * ``learning`` — one or two independent attempts, below the gate.
    * ``developing`` — three or more attempts, mastery rising but below gate.
    * ``proficient`` — mastery clears the gate but review is due or recency
      is low enough that retention is at risk.
    * ``mastered`` — clears the gate, review not due, retention healthy.
    * ``needs_review`` — was mastered (or proficient) but a review is overdue.

    A single correct answer does not establish durable mastery (the confidence
    cap in ``compute_mastery`` already prevents that). A single wrong answer
    does not erase established mastery (the recency-weighted average absorbs
    it). Both are visible in the evidence summary below.
    """

    if is_mastered(progress, kp):
        # Distinguish "mastered and current" from "mastered but review due".
        due = any(
            task.knowledge_point_id == kp.id
            and task.due_at <= (time.time() if not progress.quiz_attempts else max(a.timestamp for a in progress.quiz_attempts))
            for task in progress.review_queue
        )
        return "needs_review" if due else "mastered"

    attempts = [
        a for a in progress.quiz_attempts
        if a.knowledge_point_id == kp.id and not a.voided and a.independent
    ]
    if not attempts:
        explained = progress.explained_objectives.get(kp.id)
        return "introduced" if explained else "not_started"

    level = display_mastery(progress, kp)
    threshold = gate_threshold(kp.type)
    if level >= threshold:
        # Should not normally reach here (is_mastered would have caught it),
        # but a learner override could create this state.
        return "proficient"

    if len(attempts) >= 3:
        return "developing"
    return "learning"


def evidence_summary(progress: LearningProgress, kp: KnowledgePoint) -> dict:
    """Explain *why* a mastery estimate is what it is.

    Returns a dict the dashboard renders next to the mastery number. Every
    field is derived from the authoritative records, so the summary can never
    disagree with the mastery value the gate uses.
    """

    attempts = [
        a for a in progress.quiz_attempts
        if a.knowledge_point_id == kp.id and not a.voided and a.independent
    ]
    evidence_items = [
        e for e in progress.learning_evidence if e.knowledge_point_id == kp.id
    ]
    total = len(attempts)
    correct = sum(1 for a in attempts if a.is_correct)
    accuracy = (correct / total) if total else 0.0
    level = display_mastery(progress, kp)
    threshold = gate_threshold(kp.type)
    state = adaptive_state(progress, kp)

    #: The last attempt's outcome — "correct", "partial", or "incorrect".
    #: Empty when no attempts exist.
    last_result = attempts[-1].result if attempts else ""

    #: Recency: how stale the newest evidence is, in days. None when no
    #: evidence exists. The review scheduler owns the authoritative recency
    #: calculation; this is a human-readable approximation for the dashboard.
    last_time = max((a.timestamp for a in attempts), default=0.0) if attempts else 0.0
    recency_days = ((time.time() - last_time) / 86400.0) if last_time else None

    #: Consistency: what fraction of the last 5 attempts were correct.
    #: Low consistency with high accuracy means the learner is getting it
    #: right more often than not but still misses sometimes.
    recent = attempts[-5:]
    consistency = (sum(1 for a in recent if a.is_correct) / len(recent)) if recent else 0.0

    #: Confidence in the mastery estimate. Mirrors the ``compute_mastery``
    #: confidence cap: 1-2 attempts → "low", 3-4 → "medium", 5+ → "high".
    #: This is not a probability — it is an evidence-volume label.
    if total <= 1:
        confidence = "low"
    elif total <= 2:
        confidence = "medium"
    else:
        confidence = "high"

    #: The gap to the gate, in percentage points. Negative means below gate.
    gap_pct = round((level - threshold) * 100)

    return {
        "state": state,
        "total_attempts": total,
        "correct_attempts": correct,
        "accuracy": round(accuracy, 3),
        "mastery": round(level, 3),
        "threshold": round(threshold, 3),
        "gap_pct": gap_pct,
        "last_result": last_result,
        "recency_days": round(recency_days, 1) if recency_days is not None else None,
        "consistency": round(consistency, 3),
        "confidence": confidence,
        "evidence_count": len(evidence_items),
        "needs_review": state == "needs_review",
        "explanation": _state_explanation(state, level, threshold, total, accuracy),
    }


def _state_explanation(state: str, mastery: float, threshold: float, attempts: int, accuracy: float) -> str:
    """A concise, human-readable reason for the current state."""

    if state == "not_started":
        return "No learning evidence yet — start by reading the lesson."
    if state == "introduced":
        return "The lesson was shown but no practice has been recorded yet."
    if state == "learning":
        return f"Early practice ({attempts} attempt{'s' if attempts != 1 else ''}, {int(accuracy * 100)}% accuracy) — keep going."
    if state == "developing":
        gap = int((threshold - mastery) * 100)
        return f"Making progress ({attempts} attempts, {int(accuracy * 100)}% accuracy) — {gap} percentage points to the gate."
    if state == "proficient":
        return "Above the mastery gate — review is due to maintain retention."
    if state == "mastered":
        return "Mastered and retention is current."
    if state == "needs_review":
        return "Previously mastered but a review is overdue — practice to restore retention."
    return ""


#: The state-derivation policy these transitions were computed under. Bumped
#: only when a rule in this module changes how a state is derived, so a stored
#: history entry can always say which rules produced it.
ADAPTIVE_STATE_POLICY_VERSION = "adaptive.v2"

#: Coarse rank over ``ADAPTIVE_STATES`` for transition classification.
#: ``needs_review`` ranks with ``proficient``: both mean the gate question is
#: settled, and a review flipping due is a retention warning, not a loss of
#: mastery (the state strings on the entry show the flip itself).
_STATE_RANK = {
    "not_started": 0,
    "introduced": 1,
    "learning": 2,
    "developing": 3,
    "proficient": 4,
    "needs_review": 4,
    "mastered": 5,
}


def mastery_transition_history(
    progress: LearningProgress,
    *,
    learner_id: str = "",
    course_id: str = "",
    revision_id: str = "",
) -> list[dict]:
    """Derive the mastery-state history of one path from accepted evidence.

    Deterministic and side-effect free: the authoritative records go in, a
    replay of what the learner actually did comes out, and calling it twice
    over the same ``progress`` returns the same list without touching it. No
    second store exists to drift — every entry is reproducible from
    ``quiz_attempts``, ``learning_evidence`` and ``learner_mastery_overrides``.

    The replay walks three event streams merged by timestamp (ties broken
    stream-order: attempts, then qualitative assessments, then learner
    claims) and recomputes each step the way the live service does:
    mastery after an attempt is ``mastery.compute_mastery`` over that point's
    accepted attempts — the same function ``LearningService.calculate_mastery``
    calls — never a running-average approximation.

    Each entry carries:

    * ``learner_id`` / ``course_id`` / ``revision_id`` — the account and, when
      the evidence is course-linked, the course and revision it belongs to.
      Path-level evidence carries empty course/revision: nothing in this
      product keys a path to a course today, and inventing a link would be a
      false claim of provenance.
    * ``trigger`` — what the event was: ``quiz_attempt``,
      ``qualitative_assessment`` or ``learner_claim``.
    * ``previous_state`` / ``adaptive_state_after`` / ``transition_kind`` —
      the transition itself: ``onset`` (first evidence), ``advance``,
      ``stable``, ``regress``, ``review_due`` (mastered → needs_review) or
      ``restored`` (needs_review → mastered).
    * ``mastery_after`` — the authoritative display value at that point.
    * ``policy_version`` — ``ADAPTIVE_STATE_POLICY_VERSION``.

    Known limits, stated rather than hidden: teaching records
    (``explained_objectives``), visual-task achievements and the review
    schedule are not timestamped per state change, so they are read at their
    final state during the replay; linked external assessments that moved
    mastery outside this path's attempts are not re-derivable and appear only
    in live state.
    """

    import copy

    attempts = sorted(
        [a for a in progress.quiz_attempts if not a.voided],
        key=lambda a: float(a.timestamp or 0.0),
    )
    qualitative = sorted(
        [
            e
            for e in progress.learning_evidence
            if e.assessment_type == "qualitative"
        ],
        key=lambda e: float(e.timestamp or 0.0),
    )
    overrides = sorted(
        list(progress.learner_mastery_overrides.values()),
        key=lambda o: float(o.created_at or 0.0),
    )

    # (timestamp, stream index, position) — deterministic across calls and
    # independent of dict iteration order.
    events: list[tuple[float, int, int, str, object]] = []
    events.extend(
        (float(a.timestamp or 0.0), 0, index, "quiz_attempt", a)
        for index, a in enumerate(attempts)
    )
    events.extend(
        (float(e.timestamp or 0.0), 1, index, "qualitative_assessment", e)
        for index, e in enumerate(qualitative)
    )
    events.extend(
        (float(o.created_at or 0.0), 2, index, "learner_claim", o)
        for index, o in enumerate(overrides)
    )
    events.sort(key=lambda item: (item[0], item[1], item[2]))

    # The replay owns the fields it mutates; everything else (review queue,
    # teaching records, visual evidence) is read at its stored state, which
    # is exactly what the live derivation reads.
    working = copy.copy(progress)
    working.quiz_attempts = []
    working.mastery_levels = {}
    working.qualitative_mastery = {}
    working.learner_mastery_overrides = {}

    history: list[dict] = []
    last_state: dict[str, str | None] = {}
    correctness: dict[str, list[bool | float]] = {}

    for moment, _stream, _position, trigger, event in events:
        if trigger == "quiz_attempt":
            kp_id = event.knowledge_point_id
            working.quiz_attempts.append(event)
            if event.independent:
                correctness.setdefault(kp_id, []).append(
                    0.5 if event.result == "partial" else bool(event.is_correct)
                )
                # The authoritative computation, in the same shape the
                # service persists it after every graded answer.
                working.mastery_levels[kp_id] = round(
                    compute_mastery(correctness[kp_id]), 3
                )
            result = event.result or ("correct" if event.is_correct else "incorrect")
            independent = bool(event.independent)
        elif trigger == "qualitative_assessment":
            kp_id = event.knowledge_point_id
            passed = event.result == "correct"
            working.qualitative_mastery[kp_id] = passed
            current_level = working.mastery_levels.get(kp_id, 0.0)
            working.mastery_levels[kp_id] = (
                max(current_level, 1.0) if passed else min(current_level, 0.4)
            )
            result = event.result
            independent = True
        else:  # learner_claim
            kp_id = event.knowledge_point_id
            working.learner_mastery_overrides[kp_id] = event
            result = "claimed"
            independent = True

        kp, _module_id, _module_name = find_knowledge_point(progress, kp_id)
        if kp is None:
            # Evidence for a point no longer on the path cannot be placed on
            # the map; it stays in the authoritative records untouched.
            continue
        state = adaptive_state(working, kp)
        previous = last_state.get(kp_id)
        if previous is None:
            kind = "onset"
        elif state == previous:
            kind = "stable"
        elif previous == "mastered" and state == "needs_review":
            kind = "review_due"
        elif previous == "needs_review" and state == "mastered":
            kind = "restored"
        elif _STATE_RANK.get(state, 0) > _STATE_RANK.get(previous, 0):
            kind = "advance"
        else:
            kind = "regress"
        last_state[kp_id] = state

        history.append(
            {
                "learner_id": learner_id,
                "course_id": course_id,
                "revision_id": revision_id,
                "path_id": progress.book_id,
                "timestamp": moment,
                "knowledge_point_id": kp_id,
                "knowledge_point_name": kp.name,
                "trigger": trigger,
                "result": result,
                "independent": independent,
                "mastery_after": round(display_mastery(working, kp), 3),
                "previous_state": previous,
                "adaptive_state_after": state,
                "transition_kind": kind,
                "policy_version": ADAPTIVE_STATE_POLICY_VERSION,
            }
        )
    return history


def knowledge_gaps(progress: LearningProgress) -> list[dict]:
    """Objectives where the learner has evidence but has not cleared the gate.

    Each entry carries the evidence summary so the recommendation engine and
    the dashboard can explain *what* is weak and *why*.
    """

    gaps: list[dict] = []
    for module in sorted(progress.modules, key=lambda m: m.order):
        for kp in module.knowledge_points:
            state = adaptive_state(progress, kp)
            if state in ("not_started", "mastered", "introduced"):
                continue
            summary = evidence_summary(progress, kp)
            gaps.append({
                "module_id": module.id,
                "module_name": module.name,
                "knowledge_point_id": kp.id,
                "knowledge_point_name": kp.name,
                "state": state,
                **summary,
            })
    return gaps


def reviewable_tasks(progress: LearningProgress) -> list[ReviewTask]:
    """Scheduled items for objectives that have cleared the mastery gate.

    Failed attempts can also carry retry schedules, but review mode is limited
    to work the learner has already mastered.
    """
    mastered_ids = {
        kp.id
        for module in progress.modules
        for kp in module.knowledge_points
        if is_mastered(progress, kp)
    }
    return [task for task in progress.review_queue if task.knowledge_point_id in mastered_ids]


def due_reviews(progress: LearningProgress, *, now: float | None = None) -> list[ReviewTask]:
    """Mastered spaced-repetition tasks whose ``due_at`` has passed, highest forgetting
    risk first. Pure read over ``progress.review_queue`` (built by the scheduler)."""
    from deeptutor.learning.scheduler import review_sort_key

    moment = time.time() if now is None else now
    due = [task for task in reviewable_tasks(progress) if task.due_at <= moment]
    due.sort(key=lambda task: review_sort_key(task, now=moment))
    return due


@dataclass(frozen=True)
class NextStep:
    """What the tutor should do next, decided by the gate — not a stage cursor.

    ``action`` is advisory for the model's pedagogy; the binding fact is the
    objective and whether it is mastered. Values:

    * ``answer_pending`` — a posed question awaits the learner's answer.
    * ``review`` — a spaced-repetition item is due.
    * ``probe`` — an untouched objective; test out before teaching.
    * ``teach`` — teach an untouched objective before assessing it, by request.
    * ``practice`` — a quantitative objective below its gate.
    * ``assess`` — a qualitative objective awaiting a Feynman-style check.
    * ``complete`` — every objective mastered, nothing due.
    """

    action: str
    module_id: str = ""
    module_name: str = ""
    knowledge_point_id: str = ""
    knowledge_point_name: str = ""
    knowledge_point_type: str = ""
    status: str = ""
    gate: str = ""
    mastery: float = 0.0
    threshold: float = 0.0
    reason: str = ""
    forgetting_risk: float = 0.0
    pending_prompt: str = ""
    pending_question: PublicPendingQuestion | None = None
    session_id: str = ""
    #: Name of the objective this step is a *prerequisite for*, when the gate
    #: routed here instead of to the objective the learner would otherwise
    #: have reached. Empty when the step is the objective itself.
    prerequisite_for: str = ""

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "module_id": self.module_id,
            "module_name": self.module_name,
            "knowledge_point_id": self.knowledge_point_id,
            "knowledge_point_name": self.knowledge_point_name,
            "knowledge_point_type": self.knowledge_point_type,
            "status": self.status,
            "gate": self.gate,
            "mastery": round(self.mastery, 3),
            "threshold": round(self.threshold, 3),
            "reason": self.reason,
            "forgetting_risk": round(self.forgetting_risk, 3),
            "pending_prompt": self.pending_prompt,
            "pending_question": (
                self.pending_question.to_dict() if self.pending_question is not None else None
            ),
            "session_id": self.session_id,
            "prerequisite_for": self.prerequisite_for,
        }


def find_knowledge_point(
    progress: LearningProgress, kp_id: str
) -> tuple[KnowledgePoint | None, str, str]:
    """Return ``(kp, module_id, module_name)`` for *kp_id*, or ``(None, "", "")``."""
    for module in progress.modules:
        for kp in module.knowledge_points:
            if kp.id == kp_id:
                return kp, module.id, module.name
    return None, "", ""


#: How many prerequisite edges a single routing decision follows before it
#: stops. The graph is validated on write (``objective_relations``), but stored
#: paths can predate that validator or be hand-edited, so the bound turns
#: malformed data into "no further prerequisite" instead of a hang or a
#: RecursionError. No real outline nests this deep.
MAX_PREREQUISITE_DEPTH = 8


def prerequisite_index(progress: LearningProgress) -> dict[str, KnowledgePoint]:
    """Every objective in the path, by id — the graph the gate walks."""

    return {kp.id: kp for module in progress.modules for kp in module.knowledge_points}


def _deepest_unmet_prerequisite(
    progress: LearningProgress,
    kp: KnowledgePoint,
    index: dict[str, KnowledgePoint],
    *,
    visiting: frozenset[str],
    depth: int,
) -> KnowledgePoint | None:
    """The foundation ``kp`` should be worked on instead of itself, or ``None``.

    Walks each declared prerequisite in order and descends *into* an unmastered
    one before naming it, so the learner is sent to the gap that actually
    blocks them rather than to an intermediate objective that is itself
    blocked. Only unmet edges are followed: a cleared prerequisite establishes
    nothing about its own prerequisites, which may since have lapsed into
    review.

    Three inputs are treated as "no prerequisite", never as an error:

    * an id that names no objective in this path (dangling reference);
    * an edge back into the current walk (a cycle the validator should have
      rejected);
    * a walk deeper than :data:`MAX_PREREQUISITE_DEPTH`.
    """

    if depth >= MAX_PREREQUISITE_DEPTH:
        return None
    for prerequisite_id in kp.prerequisite_ids:
        if prerequisite_id in visiting:
            continue
        prerequisite = index.get(prerequisite_id)
        if prerequisite is None or is_mastered(progress, prerequisite):
            continue
        deeper = _deepest_unmet_prerequisite(
            progress,
            prerequisite,
            index,
            visiting=visiting | {prerequisite.id},
            depth=depth + 1,
        )
        return deeper if deeper is not None else prerequisite
    return None


def unmet_prerequisite(
    progress: LearningProgress, kp: KnowledgePoint, *, index: dict[str, KnowledgePoint] | None = None
) -> KnowledgePoint | None:
    """The deepest unmastered objective that gates ``kp``, or ``None`` if ready.

    "Ready" includes every path whose objectives declare no prerequisites, so
    legacy outlines route exactly as they did before this function existed.
    """

    if not kp.prerequisite_ids:
        return None
    graph = prerequisite_index(progress) if index is None else index
    return _deepest_unmet_prerequisite(
        progress, kp, graph, visiting=frozenset({kp.id}), depth=0
    )


def unmet_prerequisites(
    progress: LearningProgress, kp: KnowledgePoint, *, index: dict[str, KnowledgePoint] | None = None
) -> list[KnowledgePoint]:
    """Every unmastered prerequisite of ``kp``, unmet first, for reporting only.

    Routing uses :func:`unmet_prerequisite` (one target). This list is what a
    progress view shows under "still required": the learner's own map should
    name every missing requirement, not just the one the gate picks first.
    """

    if not kp.prerequisite_ids:
        return []
    graph = prerequisite_index(progress) if index is None else index
    pending: list[KnowledgePoint] = []
    seen: set[str] = {kp.id}
    frontier = [ref for ref in kp.prerequisite_ids if ref not in seen]
    depth = 0
    while frontier and depth < MAX_PREREQUISITE_DEPTH:
        following: list[str] = []
        for prerequisite_id in frontier:
            if prerequisite_id in seen:
                continue
            seen.add(prerequisite_id)
            prerequisite = graph.get(prerequisite_id)
            if prerequisite is None:
                continue
            if not is_mastered(progress, prerequisite):
                pending.append(prerequisite)
                following.extend(ref for ref in prerequisite.prerequisite_ids if ref not in seen)
        frontier = following
        depth += 1
    return pending


def gate_kind(kp: KnowledgePoint) -> str:
    """Which gate ``kp`` has to clear — ``qualitative`` or ``quantitative``.

    Public because the tutor's tools report it too: a quiz attempt on a
    qualitative objective moves ``mastery_levels`` without moving the gate,
    so every surface that shows a mastery number has to be able to say which
    kind of gate that number is being read against.
    """
    return "qualitative" if kp.type in QUALITATIVE_TYPES else "quantitative"


def next_objective(
    progress: LearningProgress,
    *,
    now: float | None = None,
    pending_session_id: str = "",
) -> NextStep:
    """Decide the next thing to work on. Order of precedence:

    1. an outstanding posed question (grade it before moving on);
    2. a due spaced-repetition review (don't let mastered ground decay);
    3. the first not-yet-mastered objective in module/KP order (the gate IS
       the cursor — mastered objectives are skipped);
    4. otherwise the path is complete.
    """
    pending = progress.pending_question
    if pending is not None:
        kp, module_id, module_name = find_knowledge_point(progress, pending.knowledge_point_id)
        return NextStep(
            action="answer_pending",
            module_id=module_id or pending.module_id,
            module_name=module_name,
            knowledge_point_id=pending.knowledge_point_id,
            knowledge_point_name=kp.name if kp else "",
            knowledge_point_type=kp.type.value if kp else "",
            status=objective_status(progress, kp) if kp else "learning",
            gate=gate_kind(kp) if kp else "",
            mastery=display_mastery(progress, kp) if kp else 0.0,
            threshold=gate_threshold(kp.type) if kp else 0.0,
            reason="A posed question is awaiting the learner's answer; grade it with mastery_grade.",
            pending_prompt=pending.prompt,
            pending_question=public_pending_question(pending),
            session_id=str(pending_session_id or ""),
        )

    deferred_ids = set(progress.deferred_objectives)
    due = [
        task
        for task in due_reviews(progress, now=now)
        if task.knowledge_point_id not in deferred_ids
    ]
    if due:
        kp, module_id, module_name = find_knowledge_point(progress, due[0].knowledge_point_id)
        if kp is not None:
            task = due[0]
            return NextStep(
                action="review",
                module_id=module_id,
                module_name=module_name,
                knowledge_point_id=kp.id,
                knowledge_point_name=kp.name,
                knowledge_point_type=kp.type.value,
                status=objective_status(progress, kp),
                gate=gate_kind(kp),
                mastery=display_mastery(progress, kp),
                threshold=gate_threshold(kp.type),
                reason=(task.reason or "This objective is due for spaced-repetition review."),
                forgetting_risk=task.forgetting_risk,
            )

    deferred_fallback: NextStep | None = None
    for module in sorted(progress.modules, key=lambda m: m.order):
        for kp in module.knowledge_points:
            if is_mastered(progress, kp):
                continue
            # The gate is prerequisite-aware: an objective whose declared
            # prerequisite is still below its own gate cannot be handed to the
            # learner yet, because the work that would clear it depends on that
            # foundation. The step names the *prerequisite* instead, and says
            # which objective it is holding back. A deferred prerequisite is
            # not forced — the learner asked to skip it, and the objective is
            # then offered as it was before, so deferral can never deadlock the
            # path.
            target = kp
            prerequisite_for = ""
            blocker = unmet_prerequisite(progress, kp)
            if blocker is not None and blocker.id not in deferred_ids:
                target = blocker
                prerequisite_for = kp.name

            status = objective_status(progress, target)
            gate = gate_kind(target)
            if status == "new":
                action = (
                    "teach"
                    if progress.learner_profile is not None
                    and progress.learner_profile.teaching_strategy == "teach_first"
                    else "probe"
                )
            elif gate == "qualitative":
                action = "assess"
            else:
                action = "practice"
            if prerequisite_for:
                reason = (
                    f"{prerequisite_for} is gated on this objective, so it comes first. "
                    + (
                        "It has not been worked on yet — probe it to let the learner test out."
                        if status == "new"
                        else "It is below its mastery gate; keep working it until it clears."
                    )
                )
            else:
                reason = (
                    (
                        "Untouched objective — teach before assessing, as the learner requested."
                        if action == "teach"
                        else "Untouched objective — probe first to let the learner test out."
                    )
                    if status == "new"
                    else "Objective is below its mastery gate; keep working it until it clears."
                )
            step = NextStep(
                action=action,
                module_id=module.id,
                module_name=module.name,
                knowledge_point_id=target.id,
                knowledge_point_name=target.name,
                knowledge_point_type=target.type.value,
                status=status,
                gate=gate,
                mastery=display_mastery(progress, target),
                threshold=gate_threshold(target.type),
                reason=reason,
                prerequisite_for=prerequisite_for,
            )
            if kp.id in deferred_ids:
                if deferred_fallback is None:
                    deferred_fallback = step
                continue
            return step

    if deferred_fallback is not None:
        return deferred_fallback

    return NextStep(action="complete", reason="All objectives are mastered and no reviews are due.")


def map_summary(progress: LearningProgress, *, now: float | None = None) -> dict:
    """A compact, render-ready snapshot of the whole path for the tutor's
    ``mastery_status`` tool and the dashboard."""
    counts = {"mastered": 0, "learning": 0, "new": 0, "total": 0}
    modules_out: list[dict] = []
    index = prerequisite_index(progress)
    for module in sorted(progress.modules, key=lambda m: m.order):
        kps_out: list[dict] = []
        mastered = 0
        for kp in module.knowledge_points:
            status = objective_status(progress, kp)
            counts[status] += 1
            counts["total"] += 1
            if status == "mastered":
                mastered += 1
            kps_out.append(
                {
                    "id": kp.id,
                    "name": kp.name,
                    "type": kp.type.value,
                    "prerequisite_ids": list(kp.prerequisite_ids),
                    # What still stands between this objective and the
                    # learner, transitively. Empty for a ready objective and
                    # for every outline that declares no prerequisites.
                    "unmet_prerequisite_ids": [
                        point.id for point in unmet_prerequisites(progress, kp, index=index)
                    ],
                    "topic_source_ids": list(kp.topic_source_ids),
                    "status": status,
                    "mastery": round(display_mastery(progress, kp), 3),
                    "mastery_source": mastery_source(progress, kp),
                    "override_note": (
                        progress.learner_mastery_overrides[kp.id].note
                        if kp.id in progress.learner_mastery_overrides
                        else ""
                    ),
                    "deferred": kp.id in progress.deferred_objectives,
                    # Adaptive Learning 2.0: richer derived state and evidence
                    # summary so the dashboard can show *why* mastery is what
                    # it is, not just a number.
                    "adaptive_state": adaptive_state(progress, kp),
                    "evidence_summary": evidence_summary(progress, kp),
                }
            )
        modules_out.append(
            {
                "id": module.id,
                "name": module.name,
                # What the module is for. Empty on outlines built before the
                # field existed; every reader falls back to the name.
                "objective": module.objective,
                "order": module.order,
                "mastered": mastered,
                "total": len(module.knowledge_points),
                "knowledge_points": kps_out,
            }
        )
    return {
        "name": path_display_name(progress),
        "counts": counts,
        "due_reviews": len(due_reviews(progress, now=now)),
        "complete": counts["total"] > 0 and counts["mastered"] == counts["total"],
        "knowledge_gaps": knowledge_gaps(progress),
        "modules": modules_out,
    }


def _review_report(
    progress: LearningProgress,
    kp_id: str,
    state: RepetitionState | None,
    due_at: float | None,
    *,
    now: float,
) -> dict | None:
    if state is None:
        return None
    task = next((item for item in progress.review_queue if item.knowledge_point_id == kp_id), None)
    from deeptutor.learning.review_strategy import scheduler_for_progress

    scheduler = scheduler_for_progress(progress)
    recall = scheduler.retrievability(state, now=now)
    risk = (
        task.forgetting_risk
        if task is not None
        else scheduler.forgetting_risk(state, progress, kp_id, now=now)
    )
    reason = (
        task.reason
        if task is not None
        else scheduler.review_reason(state, progress, kp_id, now=now)
    )
    return {
        "due_at": due_at,
        "interval_index": state.interval_index,
        "consecutive_correct": state.consecutive_correct,
        "consecutive_wrong": state.consecutive_wrong,
        "stability": round(state.stability, 3),
        "retrievability": round(recall, 3),
        "desired_retention": state.desired_retention,
        "lapse_count": state.lapse_count,
        "forgetting_risk": round(risk, 3),
        "reason": reason,
        "recent_failure": bool(
            state.consecutive_wrong
            or any(
                record.knowledge_point_id == kp_id and record.status in ("active", "retrying")
                for record in progress.error_records
            )
        ),
    }


def objective_report(
    progress: LearningProgress, kp_id: str, *, now: float | None = None
) -> dict | None:
    """Everything the engine knows about one objective, for review.

    ``map_summary`` stays deliberately thin because the tutor reads it on every
    turn; this is the opposite trade — the whole evidence trail behind a single
    objective, read only when someone opens it. ``None`` when *kp_id* is not on
    the path.
    """
    kp, module_id, module_name = find_knowledge_point(progress, kp_id)
    if kp is None:
        return None

    attempts = [
        {
            "question_id": attempt.question_id,
            "is_correct": attempt.is_correct,
            "independent": attempt.independent,
            "answer": str(attempt.user_answer or ""),
            "error_type": attempt.error_type.value if attempt.error_type else "",
            "at": attempt.timestamp,
        }
        for attempt in progress.quiz_attempts
        if attempt.knowledge_point_id == kp_id
    ]
    state = progress.repetition_states.get(kp_id)
    due_at = next(
        (task.due_at for task in progress.review_queue if task.knowledge_point_id == kp_id),
        None,
    )
    moment = time.time() if now is None else now
    return {
        "id": kp.id,
        "name": kp.name,
        "type": kp.type.value,
        "module_id": module_id,
        "module_name": module_name,
        "status": objective_status(progress, kp),
        "gate": gate_kind(kp),
        "mastered": is_mastered(progress, kp),
        "assessed_mastered": is_assessed_mastered(progress, kp),
        "mastery_source": mastery_source(progress, kp),
        "override_note": (
            progress.learner_mastery_overrides[kp_id].note
            if kp_id in progress.learner_mastery_overrides
            else ""
        ),
        "mastery": round(display_mastery(progress, kp), 3),
        "threshold": round(gate_threshold(kp.type), 3),
        "attempts": attempts,
        "correct_count": sum(1 for attempt in attempts if attempt["is_correct"]),
        # The learner's own words, kept as the evidence behind a qualitative pass.
        "explanation": progress.feynman_explanations.get(kp_id, ""),
        "explained": progress.explained_objectives.get(kp_id),
        "required_visual_tasks": kp.required_visual_tasks,
        "demonstrated_visual_tasks": visual_achievements(progress, kp_id),
        "review": _review_report(progress, kp_id, state, due_at, now=moment),
        "errors": [
            {
                "id": record.id,
                "error_type": record.error_type.value,
                "status": record.status,
                "self_attribution": record.self_attribution,
                "retries": len(record.retry_history),
                "created_at": record.created_at,
            }
            for record in progress.error_records
            if record.knowledge_point_id == kp_id
        ],
    }


__all__ = [
    "QUANTITATIVE_GATE",
    "QUALITATIVE_TYPES",
    "NextStep",
    "gate_kind",
    "gate_threshold",
    "is_assessed_mastered",
    "is_mastered",
    "mastery_source",
    "display_mastery",
    "objective_status",
    "objective_report",
    "due_reviews",
    "find_knowledge_point",
    "next_objective",
    "map_summary",
    "path_display_name",
    "MAX_PREREQUISITE_DEPTH",
    "prerequisite_index",
    "unmet_prerequisite",
    "unmet_prerequisites",
    "ADAPTIVE_STATES",
    "ADAPTIVE_STATE_POLICY_VERSION",
    "adaptive_state",
    "evidence_summary",
    "knowledge_gaps",
    "mastery_transition_history",
]
