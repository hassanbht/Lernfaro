"""Adaptive Practice & Review: retrieval-first practice over the Mastery Path.

This module is an orchestration layer, not a second learning system. It owns no
storage, no scheduler and no grade:

* *what is due* comes from ``progress.review_queue`` (the existing
  :class:`~deeptutor.learning.scheduler.SpacedRepetitionScheduler`);
* *a question* is registered through :meth:`LearningService.register_question`,
  which snapshots and validates source provenance exactly as a tutor turn does;
* *an answer* is recorded and graded through
  :meth:`LearningService.grade_interaction`, the one transaction that appends
  the attempt, recomputes mastery and advances the review schedule;
* *what the learner may be told* before an answer is the public question card;
  the answer key and explanation are released only in the graded result.

What this module adds is deterministic selection (``practice.v1``): which due
or in-progress objective to practise, how hard the next item should be given
the recorded attempts, and whether related objectives may be interleaved.
Model text never enters any of those decisions, and nothing here writes mastery
or schedule state except through ``grade_interaction``.

Limits, stated rather than hidden: items come from questions the Mastery Path
has already posed *and graded* for the objective (their contract is the
persisted question, shuffled afresh), plus the learner's own published items
(:mod:`deeptutor.learning.practice_authoring`). An objective with neither cannot
be practised here. Only choice questions are used, because only they are graded
deterministically without a model.
"""

from __future__ import annotations

from dataclasses import dataclass
import random
import time
from typing import Any
import uuid

from deeptutor.learning.models import (
    InteractionStatus,
    KnowledgePoint,
    LearningProgress,
    MasteryInteraction,
    PendingOption,
    PendingQuestion,
    PracticeItem,
)
from deeptutor.learning.pending import positional_label, resolve_choice_submission
from deeptutor.learning.policy import (
    display_mastery,
    due_reviews,
    find_knowledge_point,
    gate_threshold,
    is_mastered,
    objective_status,
    path_display_name,
)
from deeptutor.learning.practice_authoring import (
    CITATION_AVAILABLE,
    citation_status,
    public_citation,
)
from deeptutor.learning.question_card import attempt_number, build_question_card
from deeptutor.learning.scheduler import SpacedRepetitionScheduler
from deeptutor.learning.service import LearningService, MasteryInteractionError

RULES_VERSION = "practice.v1"

#: Marks interactions registered by this feature. The practice endpoints only
#: ever grade, resume or replace interactions that carry it, so a question the
#: tutor posed in chat is never silently taken over (or abandoned) by practice.
SESSION_PREFIX = "practice:"
#: Item origins a learner is responsible for (never shown as verified).
_LEARNER_ORIGINS = ("learner_authored", "learner_approved_ai_draft")

TIER_FOUNDATION = "foundation"
TIER_STANDARD = "standard"
TIER_STRETCH = "stretch"
#: Difficulty label a stored question carries for each tier. Unlabelled
#: questions are treated as ``standard`` and reported as ``unlabeled``.
TIER_LABEL = {TIER_FOUNDATION: "easy", TIER_STANDARD: "medium", TIER_STRETCH: "hard"}
_TIER_ORDER = (TIER_FOUNDATION, TIER_STANDARD, TIER_STRETCH)

#: Consecutive independent correct answers that justify a harder item.
STRETCH_STREAK = 2
#: Recent window used to detect repeated errors.
RECENT_WINDOW = 3
#: Errors in the recent window that make a prerequisite check worthwhile.
PREREQUISITE_ERRORS = 2
#: Prior graded attempts an objective needs before it may be interleaved.
INTERLEAVE_MIN_ATTEMPTS = 2
_MAX_BANK_SCAN = 200
#: A hint is offered only while the question is still waiting for an answer.
_HINTABLE = frozenset({InteractionStatus.REGISTERED, InteractionStatus.AWAITING_INPUT})
_MAX_AUTHORABLE = 12

KIND_DUE = "due_review"
KIND_RECOMMENDED = "recommended"
KIND_SELECTED = "selected"
KIND_PREREQUISITE = "prerequisite_review"
KIND_AUTHORABLE = "authorable"

AVAILABLE_READY = "ready"
AVAILABLE_NEEDS_QUESTION = "needs_question"
AVAILABLE_SOURCE_CHANGED = "source_changed"
AVAILABLE_BLOCKED = "blocked"


class PracticeError(RuntimeError):
    """Base for refusals the HTTP boundary maps to a status code."""


class PracticeNotFound(PracticeError):
    pass


class PracticeExpired(PracticeError):
    pass


class PracticeConflict(PracticeError):
    pass


class PracticeUnreadableAnswer(PracticeError):
    pass


class PracticeUnavailable(PracticeError):
    code = "unavailable"


class PracticeNoQuestion(PracticeUnavailable):
    code = "needs_question"


class PracticeSourceChanged(PracticeUnavailable):
    code = "source_changed"


# --------------------------------------------------------------------------
# Evidence and deterministic rules
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ObjectiveEvidence:
    """What the records show for one objective; nothing inferred."""

    attempts: int
    recent: tuple[str, ...]
    independent_streak: int
    lapses: int
    is_due: bool


@dataclass(frozen=True)
class DifficultyPlan:
    tier: str
    reason_key: str


def _graded_attempts(progress: LearningProgress, kp_id: str) -> list[Any]:
    attempts = [
        item
        for item in progress.quiz_attempts
        if item.knowledge_point_id == kp_id and not item.voided
    ]
    attempts.sort(key=lambda item: item.timestamp)
    return attempts


def objective_evidence(
    progress: LearningProgress, kp_id: str, *, due_ids: frozenset[str]
) -> ObjectiveEvidence:
    attempts = _graded_attempts(progress, kp_id)
    streak = 0
    for item in reversed(attempts):
        if item.result == "correct" and item.independent:
            streak += 1
        else:
            break
    state = progress.repetition_states.get(kp_id)
    return ObjectiveEvidence(
        attempts=len(attempts),
        recent=tuple(str(item.result) for item in attempts[-RECENT_WINDOW:]),
        independent_streak=streak,
        lapses=state.lapse_count if state is not None else 0,
        is_due=kp_id in due_ids,
    )


def plan_difficulty(evidence: ObjectiveEvidence) -> DifficultyPlan:
    """Pick a tier from recorded attempts only (rules ``practice.v1``).

    * no recorded attempt: the smallest step; nothing is assumed about the
      learner, and the result is labelled ``noEvidence``;
    * the latest answer was wrong, or two of the last three were: a smaller
      step (``recentErrors``);
    * the objective is due: a retrieval check at normal difficulty. A gap
      since the last success is not evidence of retention, so a due review
      never escalates (``retentionCheck``);
    * two consecutive independent correct answers: a harder item
      (``steadySuccess``);
    * otherwise normal difficulty (``maintain``).
    """

    if evidence.attempts == 0:
        return DifficultyPlan(TIER_FOUNDATION, "noEvidence")
    if (evidence.recent and evidence.recent[-1] == "incorrect") or (
        evidence.recent.count("incorrect") >= PREREQUISITE_ERRORS
    ):
        return DifficultyPlan(TIER_FOUNDATION, "recentErrors")
    if evidence.is_due:
        return DifficultyPlan(TIER_STANDARD, "retentionCheck")
    if evidence.independent_streak >= STRETCH_STREAK:
        return DifficultyPlan(TIER_STRETCH, "steadySuccess")
    return DifficultyPlan(TIER_STANDARD, "maintain")


def evidence_strength(attempts: int) -> str:
    """``limited`` until there is more than one graded attempt to read."""

    return "supported" if attempts >= INTERLEAVE_MIN_ATTEMPTS else "limited"


def interleave_group(
    progress: LearningProgress, candidates: list[str], *, attempts_by_kp: dict[str, int]
) -> list[str]:
    """Objectives that may be mixed with one another, or ``[]``.

    Interleaving is allowed only among objectives that are already familiar
    (``INTERLEAVE_MIN_ATTEMPTS`` graded attempts each) and related: they share
    a module, or one is a declared prerequisite of another. Unrelated topics
    are never mixed for variety, and new material is practised on its own.
    """

    kps: dict[str, tuple[KnowledgePoint, str]] = {}
    for module in progress.modules:
        for kp in module.knowledge_points:
            kps[kp.id] = (kp, module.id)
    familiar = [
        kp_id
        for kp_id in candidates
        if kp_id in kps and attempts_by_kp.get(kp_id, 0) >= INTERLEAVE_MIN_ATTEMPTS
    ]
    best: list[str] = []
    for anchor in familiar:
        anchor_kp, anchor_module = kps[anchor]
        group = [
            kp_id
            for kp_id in familiar
            if kps[kp_id][1] == anchor_module
            or kp_id in anchor_kp.prerequisite_ids
            or anchor in kps[kp_id][0].prerequisite_ids
        ]
        if len(group) > len(best):
            best = group
    return best if len(best) >= 2 else []


# --------------------------------------------------------------------------
# Question bank (persisted, graded questions only)
# --------------------------------------------------------------------------

_BankItem = tuple[PendingQuestion, float]


def _contract(question: PendingQuestion) -> tuple:
    return (
        question.knowledge_point_id,
        question.prompt.strip(),
        tuple(sorted(option.body for option in question.options)),
        question.choice_map.get(question.expected_answer, ""),
    )


def _usable(question: PendingQuestion) -> bool:
    bodies = [option.body.strip() for option in question.options]
    return (
        question.question_type == "choice"
        and not question.questions
        and not question.visual_context
        and len(bodies) >= 2
        and all(bodies)
        and len(set(bodies)) == len(bodies)
        and question.expected_answer in question.choice_map
        and bool(question.prompt.strip())
    )


def _item_template(progress: LearningProgress, item: PracticeItem) -> PendingQuestion:
    """A learner-authored item as a question template (never itself registered)."""

    _kp, module_id, _name = find_knowledge_point(progress, item.knowledge_point_id)
    return PendingQuestion(
        question_id=item.item_id,
        knowledge_point_id=item.knowledge_point_id,
        module_id=module_id or "",
        prompt=item.prompt,
        question_type="choice",
        expected_answer=item.expected_label,
        options=list(item.options),
        explanation=item.explanation,
        difficulty=item.difficulty,
        practice_item_id=item.item_id,
        origin=item.origin,
        hints=list(item.hints),
        citation=dict(item.citation),
    )


def _bank(
    service: LearningService, progress: LearningProgress, path_id: str
) -> tuple[dict[str, list[_BankItem]], set[str]]:
    """``(bank, stale)``: usable choice questions by objective, and objectives
    whose candidates were all dropped because a cited source changed.

    The bank is graded Mastery Path questions plus the learner's published
    authored items. A question that cites a PDF page is usable only while that
    page's document is readable and unchanged.
    """

    voided = {item.question_id for item in progress.quiz_attempts if item.voided}
    retired = {item.item_id for item in progress.practice_items if item.status == "retired"}
    statuses: dict = {}
    stale: set[str] = set()
    seen: dict[tuple, _BankItem] = {}

    def admit(question: PendingQuestion, used: float) -> None:
        if not _usable(question):
            return
        if question.citation:
            if citation_status(question.citation, statuses) != CITATION_AVAILABLE:
                stale.add(question.knowledge_point_id)
                return
        key = _contract(question)
        seen[key] = (question, max(used, seen[key][1] if key in seen else 0.0))

    for interaction in service.store.list_interactions(path_id, limit=_MAX_BANK_SCAN):
        if interaction.status != InteractionStatus.GRADED:
            continue
        if interaction.interaction_id in voided:
            continue
        if interaction.question.practice_item_id in retired:
            continue
        admit(interaction.question, interaction.updated_at)
    for item in progress.practice_items:
        if item.status != "published":
            continue
        # A course-factory item is pinned to the revision it was drafted from.
        # After a revision update it is never silently carried forward: it
        # leaves the bank until its creator reviews it against the new one.
        pinned = int((item.course_context or {}).get("course_revision") or 0)
        if pinned and pinned != int(progress.source_course_revision or 0):
            stale.add(item.knowledge_point_id)
            continue
        admit(_item_template(progress, item), 0.0)
    bank: dict[str, list[_BankItem]] = {}
    for question, used in seen.values():
        bank.setdefault(question.knowledge_point_id, []).append((question, used))
    return bank, stale - set(bank)


def _tier_index(question: PendingQuestion) -> int:
    for index, name in enumerate(_TIER_ORDER):
        if TIER_LABEL[name] == question.difficulty:
            return index
    return _TIER_ORDER.index(TIER_STANDARD)


def _choose_question(
    items: list[_BankItem], tier: str, *, avoid: tuple | None
) -> tuple[PendingQuestion, str]:
    """Closest difficulty to the plan, then least recently used."""

    wanted = _TIER_ORDER.index(tier)
    pool = [item for item in items if avoid is None or _contract(item[0]) != avoid] or items
    question, _used = min(
        pool,
        key=lambda item: (abs(_tier_index(item[0]) - wanted), item[1], item[0].question_id),
    )
    applied = question.difficulty if question.difficulty in TIER_LABEL.values() else "unlabeled"
    return question, applied


def _fresh_pending(source: PendingQuestion, rng: random.Random) -> PendingQuestion:
    """A new question id over the same contract, with options reshuffled."""

    expected_body = source.choice_map[source.expected_answer]
    bodies = [option.body for option in source.options]
    rng.shuffle(bodies)
    options = [
        PendingOption(label=positional_label(index), body=body) for index, body in enumerate(bodies)
    ]
    expected = next(option.label for option in options if option.body == expected_body)
    return PendingQuestion(
        question_id=uuid.uuid4().hex,
        knowledge_point_id=source.knowledge_point_id,
        module_id=source.module_id,
        prompt=source.prompt,
        question_type="choice",
        expected_answer=expected,
        options=options,
        explanation=source.explanation,
        difficulty=source.difficulty,
        practice_item_id=source.practice_item_id,
        origin=source.origin,
        hints=list(source.hints),
        citation=dict(source.citation),
    )


# --------------------------------------------------------------------------
# Targets
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    path_id: str
    path_name: str
    kp_id: str
    kp_name: str
    kind: str
    due_at: float | None
    #: ``ready`` | ``needs_question`` | ``source_changed`` | ``blocked``.
    availability: str

    @property
    def practicable(self) -> bool:
        return self.availability == AVAILABLE_READY


def _availability(kp_id: str, *, blocked: bool, bank: dict, stale: set[str]) -> str:
    if blocked:
        return AVAILABLE_BLOCKED
    if kp_id in bank:
        return AVAILABLE_READY
    return AVAILABLE_SOURCE_CHANGED if kp_id in stale else AVAILABLE_NEEDS_QUESTION


def _lookup(progress: LearningProgress, kp_id: str) -> KnowledgePoint | None:
    kp, _module_id, _module_name = find_knowledge_point(progress, kp_id)
    return kp


def _is_practice(interaction: MasteryInteraction | None) -> bool:
    return interaction is not None and interaction.session_id.startswith(SESSION_PREFIX)


def _close_if_ungradeable(service: LearningService, path_id: str, session_id: str) -> bool:
    """Close an open practice question whose cited source changed or is gone.

    ``submit_answer`` refuses to grade such a question, so resuming it would
    leave the path on a question with no way forward. Closing records nothing:
    no attempt, evidence, mastery or schedule change. The authored item stays
    published and returns to practice once its source is readable again.
    """

    interaction = service.store.get_interaction(path_id, session_id)
    if not _is_practice(interaction):
        return False
    citation = interaction.question.citation
    if not citation or citation_status(citation) == CITATION_AVAILABLE:
        return False

    def close(tx):
        active = tx.active_interaction()
        if active is None or active.interaction_id != session_id:
            return False
        tx.abandon_active_interactions()
        pending = tx.progress.pending_question
        if pending is not None and pending.question_id == active.question.question_id:
            tx.progress.pending_question = None
        tx.touch()
        tx.emit("interaction.abandoned", {"interaction_id": session_id})
        return True

    _progress, closed = service.store.mutate(path_id, close)
    return closed


def collect(
    service: LearningService, *, now: float
) -> tuple[list[Target], list[Target], dict[str, Any]]:
    """``(due, in_progress, meta)`` across the learner's own paths.

    ``due`` lists every review the scheduler reports as due, practicable or
    not, so the count shown to the learner is the real queue. ``meta`` carries
    a resumable practice session and paths blocked by a tutor question.
    """

    due: list[Target] = []
    in_progress: list[Target] = []
    meta: dict[str, Any] = {
        "resumable": None,
        "blocked_paths": [],
        "unavailable": [],
        "authorable": [],
    }
    for path_id in service.store.list_all():
        try:
            progress = service.store.load(path_id)
        except Exception:
            meta["unavailable"].append(path_id)
            continue
        if progress is None:
            continue
        active = service.store.get_active_interaction(path_id)
        blocked = active is not None and not _is_practice(active)
        if blocked:
            meta["blocked_paths"].append(path_id)
        elif active is not None and meta["resumable"] is None:
            meta["resumable"] = {"path_id": path_id, "session_id": active.interaction_id}
        bank, stale = _bank(service, progress, path_id)
        name = path_display_name(progress)
        tasks = due_reviews(progress, now=now)
        due_ids = frozenset(task.knowledge_point_id for task in tasks)

        def state(kp_id: str) -> str:
            return _availability(kp_id, blocked=blocked, bank=bank, stale=stale)

        for task in tasks:
            kp = _lookup(progress, task.knowledge_point_id)
            if kp is None:
                continue
            due.append(Target(path_id, name, kp.id, kp.name, KIND_DUE, task.due_at, state(kp.id)))
        for module in sorted(progress.modules, key=lambda m: m.order):
            for kp in module.knowledge_points:
                if kp.id in due_ids or is_mastered(progress, kp):
                    continue
                availability = state(kp.id)
                if availability != AVAILABLE_READY:
                    # Any open objective can receive a learner-authored question.
                    meta["authorable"].append(
                        Target(path_id, name, kp.id, kp.name, KIND_AUTHORABLE, None, availability)
                    )
                # Untouched objectives join practice only once a question exists.
                if objective_status(progress, kp) != "learning" and kp.id not in bank:
                    continue
                in_progress.append(
                    Target(path_id, name, kp.id, kp.name, KIND_RECOMMENDED, None, availability)
                )
    return due, in_progress, meta


def _target_json(target: Target) -> dict[str, Any]:
    return {
        "path_id": target.path_id,
        "path_name": target.path_name,
        "objective_id": target.kp_id,
        "objective_name": target.kp_name,
        "kind": target.kind,
        "due_at": target.due_at,
        "practicable": target.practicable,
        "availability": target.availability,
    }


def overview(service: LearningService, *, now: float | None = None) -> dict[str, Any]:
    moment = time.time() if now is None else now
    due, in_progress, meta = collect(service, now=moment)
    recommended = next((t for t in in_progress if t.practicable), None)
    # Where a learner can add a question: due reviews without one first, then
    # any other open objective that has none. Never a duplicate of the queue.
    needing = [
        t for t in due if t.availability in (AVAILABLE_NEEDS_QUESTION, AVAILABLE_SOURCE_CHANGED)
    ]
    seen = {(t.path_id, t.kp_id) for t in needing}
    needing += [t for t in meta["authorable"] if (t.path_id, t.kp_id) not in seen]
    return {
        "rules_version": RULES_VERSION,
        "due_count": len(due),
        "due": [_target_json(t) for t in due],
        "authorable": [_target_json(t) for t in needing[:_MAX_AUTHORABLE]],
        "recommended": _target_json(recommended) if recommended else None,
        "resumable": meta["resumable"],
        "blocked_paths": meta["blocked_paths"],
        "unavailable": meta["unavailable"],
    }


# --------------------------------------------------------------------------
# Start
# --------------------------------------------------------------------------


def _interleave(
    pool: list[Target], *, avoid_kp: str, groups: dict[str, list[str]]
) -> tuple[list[Target], bool]:
    """Prefer another member of the eligible group the learner just practised."""

    group = next((g for g in groups.values() if avoid_kp and avoid_kp in g), [])
    others = [t for t in pool if t.kp_id != avoid_kp and t.kp_id in group]
    if not others:
        return pool, False
    return others + [t for t in pool if t not in others], True


def _groups(service: LearningService, pool: list[Target]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for path_id in {t.path_id for t in pool}:
        progress = service.store.load(path_id)
        if progress is None:
            continue
        ids = [t.kp_id for t in pool if t.path_id == path_id]
        counts = {kp_id: len(_graded_attempts(progress, kp_id)) for kp_id in ids}
        group = interleave_group(progress, ids, attempts_by_kp=counts)
        if group:
            groups[path_id] = group
    return groups


def _empty_reason(due: list[Target], in_progress: list[Target], meta: dict[str, Any]) -> str:
    blocked = set(meta["blocked_paths"])
    if any(t.path_id in blocked for t in [*due, *in_progress]):
        return "pendingElsewhere"
    if any(t.availability == AVAILABLE_SOURCE_CHANGED for t in due):
        return "sourceChanged"
    if due:
        return "dueWithoutQuestion"
    if in_progress:
        return "noQuestionYet"
    return "nothingToPractice"


def _prerequisite_gap(
    progress: LearningProgress, target: Target, bank: dict[str, list[_BankItem]]
) -> KnowledgePoint | None:
    """First unmastered prerequisite with a usable question, when the learner
    is repeatedly wrong on the objective itself."""

    kp = _lookup(progress, target.kp_id)
    errors = sum(
        1
        for item in _graded_attempts(progress, target.kp_id)[-RECENT_WINDOW:]
        if item.result == "incorrect"
    )
    if kp is None or errors < PREREQUISITE_ERRORS:
        return None
    for prerequisite_id in kp.prerequisite_ids:
        prerequisite = _lookup(progress, prerequisite_id)
        if (
            prerequisite is not None
            and prerequisite_id in bank
            and not is_mastered(progress, prerequisite)
        ):
            return prerequisite
    return None


def start(
    service: LearningService,
    *,
    path_id: str = "",
    objective_id: str = "",
    previous_path_id: str = "",
    previous_session_id: str = "",
    now: float | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Begin one practice item; ``{"session": None, ...}`` when nothing fits."""

    moment = time.time() if now is None else now
    generator = rng or random.Random()
    due, in_progress, meta = collect(service, now=moment)
    selected = bool(path_id and objective_id)
    while meta["resumable"] is not None and _close_if_ungradeable(
        service, meta["resumable"]["path_id"], meta["resumable"]["session_id"]
    ):
        due, in_progress, meta = collect(service, now=moment)

    resumable = meta["resumable"]
    if resumable is not None and not selected:
        return {"session": _resume_payload(service, resumable["path_id"], resumable["session_id"])}

    avoid_kp = ""
    avoid_contract: tuple | None = None
    if previous_session_id and previous_path_id:
        previous = service.store.get_interaction(previous_path_id, previous_session_id)
        if _is_practice(previous):
            avoid_kp = previous.question.knowledge_point_id
            avoid_contract = _contract(previous.question)

    interleaved = False
    if selected:
        progress = service.store.load(path_id)
        kp = _lookup(progress, objective_id) if progress is not None else None
        if progress is None or kp is None:
            raise PracticeNotFound("That objective was not found.")
        if path_id in meta["blocked_paths"]:
            raise PracticeConflict("A tutor question is waiting on this path; answer it first.")
        target = Target(
            path_id,
            path_display_name(progress),
            kp.id,
            kp.name,
            KIND_SELECTED,
            None,
            AVAILABLE_READY,
        )
    else:
        pool = [t for t in due if t.practicable] or [t for t in in_progress if t.practicable]
        if not pool:
            return {
                "session": None,
                "empty_reason": _empty_reason(due, in_progress, meta),
                "due_count": len(due),
            }
        pool, interleaved = _interleave(pool, avoid_kp=avoid_kp, groups=_groups(service, pool))
        target = pool[0]

    progress = service.store.load(target.path_id)
    if progress is None:
        raise PracticeNotFound("That learning path was not found.")
    bank, stale = _bank(service, progress, target.path_id)
    kind = target.kind
    reason_key = {
        KIND_DUE: "reviewDue",
        KIND_SELECTED: "selectedByLearner",
    }.get(kind, "practiceBelowGate")
    gap = _prerequisite_gap(progress, target, bank)
    if gap is not None:
        target = Target(
            target.path_id,
            target.path_name,
            gap.id,
            gap.name,
            KIND_PREREQUISITE,
            None,
            AVAILABLE_READY,
        )
        kind, reason_key = KIND_PREREQUISITE, "prerequisiteGap"
    open_session = service.store.get_active_interaction(target.path_id)
    if _is_practice(open_session) and not _close_if_ungradeable(
        service, target.path_id, open_session.interaction_id
    ):
        # One open question per path: resume it rather than relabel it.
        return {"session": _resume_payload(service, target.path_id, open_session.interaction_id)}
    items = bank.get(target.kp_id, [])
    if not items:
        if target.kp_id in stale:
            raise PracticeSourceChanged(
                "The source cited by this objective's questions changed or is unavailable."
            )
        raise PracticeNoQuestion("This objective has no practice question yet.")

    due_ids = frozenset(task.knowledge_point_id for task in due_reviews(progress, now=moment))
    evidence = objective_evidence(progress, target.kp_id, due_ids=due_ids)
    plan = plan_difficulty(evidence)
    avoid = avoid_contract if previous_path_id == target.path_id else None
    source, applied = _choose_question(items, plan.tier, avoid=avoid)
    try:
        progress, interaction, _created = service.register_question(
            target.path_id,
            _fresh_pending(source, generator),
            session_id=SESSION_PREFIX + uuid.uuid4().hex,
        )
    except MasteryInteractionError as exc:
        raise PracticeUnavailable(str(exc)) from exc
    return {
        "session": {
            **_session_fields(progress, interaction),
            "kind": kind,
            "reason": {"key": reason_key, "params": {"objective": target.kp_name}},
            "difficulty": {
                "requested": plan.tier,
                "reason_key": plan.reason_key,
                "applied": applied,
            },
            "interleaved": interleaved,
            "evidence": {
                "attempts": evidence.attempts,
                "strength": evidence_strength(evidence.attempts),
            },
            "rules_version": RULES_VERSION,
        }
    }


# --------------------------------------------------------------------------
# Session payloads
# --------------------------------------------------------------------------


def _grounding(question: PendingQuestion) -> dict[str, Any]:
    """Which verified source pages back the question, if any were recorded.

    Taken only from the provenance snapshot ``register_question`` validated;
    a question without one is reported as having no source scope rather than
    being given a citation.
    """

    evidence = question.source_evidence or {}
    sources = []
    for entry in evidence.get("sources", []) or []:
        ref = entry.get("ref", {}) if isinstance(entry, dict) else {}
        document = str(ref.get("document_key") or "")
        if not document:
            continue
        page = str(ref.get("page_label") or "")
        if not page and isinstance(ref.get("page_index"), int):
            page = str(ref["page_index"] + 1)
        sources.append({"document": document, "page": page})
    if evidence.get("status") == "ready" and sources:
        return {"status": "source_verified", "sources": sources[:6]}
    return {"status": "no_source_scope", "sources": []}


def _session_fields(progress: LearningProgress, interaction: MasteryInteraction) -> dict[str, Any]:
    pending = interaction.question
    kp = _lookup(progress, pending.knowledge_point_id)
    name = kp.name if kp else ""
    citation = public_citation(pending.citation)
    if citation and interaction.status != InteractionStatus.GRADED:
        # Open book would defeat retrieval: the page link is released with the
        # graded result, not with the question.
        citation = {k: v for k, v in citation.items() if k not in ("url", "preview_url")}
    return {
        "session_id": interaction.interaction_id,
        "path_id": progress.book_id,
        "path_name": path_display_name(progress),
        "objective": {"id": pending.knowledge_point_id, "name": name},
        "status": "graded" if interaction.status == InteractionStatus.GRADED else "awaiting_answer",
        "question": build_question_card(
            pending,
            objective_name=name,
            attempt=attempt_number(progress, pending.knowledge_point_id),
        ),
        "grounding": _grounding(pending),
        # Honest provenance: a learner-authored question, or an AI draft the
        # learner approved, is never "verified".
        "origin": pending.origin if pending.origin in _LEARNER_ORIGINS else "mastery_path",
        "citation": citation,
        # Counts and already-requested hints only; unrequested hint text and
        # the answer key never travel with a session.
        "hints": {
            "available": len(pending.hints),
            "revealed": pending.hints[: max(0, pending.hints_revealed)],
        },
    }


def _resume_payload(service: LearningService, path_id: str, session_id: str) -> dict[str, Any]:
    progress, interaction = _load_session(service, path_id, session_id)
    return {
        **_session_fields(progress, interaction),
        "resumed": True,
        "rules_version": RULES_VERSION,
    }


def _load_session(
    service: LearningService, path_id: str, session_id: str
) -> tuple[LearningProgress, MasteryInteraction]:
    progress = service.store.load(path_id)
    interaction = service.store.get_interaction(path_id, session_id)
    if progress is None or interaction is None or not _is_practice(interaction):
        raise PracticeNotFound("That practice session was not found.")
    if interaction.status == InteractionStatus.ABANDONED:
        raise PracticeExpired("That practice session is no longer active.")
    return progress, interaction


def get_session(service: LearningService, path_id: str, session_id: str) -> dict[str, Any]:
    progress, interaction = _load_session(service, path_id, session_id)
    payload = _session_fields(progress, interaction)
    if interaction.status == InteractionStatus.GRADED:
        payload["feedback"] = _feedback(progress, interaction, replayed=True)
    return payload


# --------------------------------------------------------------------------
# Answer
# --------------------------------------------------------------------------


def submit_answer(
    service: LearningService, *, path_id: str, session_id: str, answer: str
) -> dict[str, Any]:
    """Grade through the existing transaction and return the verified result."""

    progress, interaction = _load_session(service, path_id, session_id)
    if interaction.status == InteractionStatus.GRADED:
        # Idempotent retry: the stored grade is returned and nothing is appended.
        return {
            **_session_fields(progress, interaction),
            "feedback": _feedback(progress, interaction, replayed=True),
        }
    text = str(answer or "").strip()
    label = resolve_choice_submission(text, interaction.question.choice_map) if text else ""
    if not label:
        raise PracticeUnreadableAnswer("Choose exactly one option. No answer was recorded.")
    owner = interaction.session_id
    if interaction.question.citation and (
        citation_status(interaction.question.citation) != CITATION_AVAILABLE
    ):
        # A changed or removed source must not be graded as if it still held.
        raise PracticeSourceChanged(
            "The cited source changed or is unavailable. No grade was saved."
        )
    try:
        service.record_question_answer(path_id, label, interaction_id=session_id, session_id=owner)
        progress, interaction, replayed = service.grade_interaction(
            path_id,
            answer=label,
            question_id=session_id,
            answer_for_grading=label,
            scheduler=SpacedRepetitionScheduler(),
            session_id=owner,
        )
    except MasteryInteractionError as exc:
        raise PracticeUnavailable(f"{exc} No grade was saved.") from exc
    return {
        **_session_fields(progress, interaction),
        "feedback": _feedback(progress, interaction, replayed=replayed),
    }


def reveal_hint(
    service: LearningService, *, path_id: str, session_id: str, level: int
) -> dict[str, Any]:
    """Reveal one learner-authored hint, in order, on an open question.

    Hints are trusted metadata the learner authored; none is generated. Asking
    for one is not an attempt: no evidence, mastery or schedule record changes.
    The only consequence is the existing exposure flag (``assistance_used``),
    which makes the *eventual* graded attempt non-independent, exactly as any
    other assisted attempt. Requests are idempotent per level.
    """

    _progress, interaction = _load_session(service, path_id, session_id)
    if interaction.status not in _HINTABLE:
        raise PracticeConflict("This question is already answered; hints are no longer offered.")
    question = interaction.question
    if not question.hints:
        raise PracticeNotFound("This question has no hint.")
    if not 1 <= level <= len(question.hints):
        raise PracticeNotFound("That hint level does not exist.")
    if level > question.hints_revealed + 1:
        raise PracticeConflict("Reveal the earlier hint first.")
    if level > question.hints_revealed:

        def mark(tx):
            current = tx.get_interaction(session_id)
            if current is None or current.status not in _HINTABLE:
                raise PracticeConflict("This question is no longer open.")
            if level > current.question.hints_revealed:
                current.question.hints_revealed = level
                current.question.assistance_used = True
                tx.put_interaction(current)
            return current

        try:
            _progress, interaction = service.store.mutate(path_id, mark)
        except KeyError as exc:
            raise PracticeNotFound("That practice session was not found.") from exc
        question = interaction.question
    return {
        "level": level,
        "text": question.hints[level - 1],
        "revealed": question.hints[: question.hints_revealed],
        "remaining": len(question.hints) - question.hints_revealed,
    }


def _feedback(
    progress: LearningProgress, interaction: MasteryInteraction, *, replayed: bool
) -> dict[str, Any]:
    """Deterministic, attempt-specific feedback built only from stored records.

    The answer key and the stored explanation are released here and only here,
    after the grade is committed.
    """

    pending = interaction.question
    is_correct = (interaction.result or {}).get("is_correct")
    outcome = "ungraded" if is_correct is None else ("correct" if is_correct else "incorrect")
    options = pending.choice_map
    learner = resolve_choice_submission(interaction.user_answer, options)
    kp = _lookup(progress, pending.knowledge_point_id)
    attempts = len(_graded_attempts(progress, pending.knowledge_point_id))
    state = progress.repetition_states.get(pending.knowledge_point_id)
    recorded = outcome != "ungraded"
    return {
        "outcome": outcome,
        "replayed": replayed,
        "hints_used": pending.hints_revealed,
        "learner_label": learner,
        "learner_body": options.get(learner, ""),
        "correct_label": pending.expected_answer if recorded else "",
        "correct_body": options.get(pending.expected_answer, "") if recorded else "",
        "explanation": pending.explanation if recorded else "",
        "next_step": {"correct": "continue", "incorrect": "reviewThenRetry"}.get(outcome, "retry"),
        "mastery": {
            "value": round(display_mastery(progress, kp), 3) if kp else None,
            "threshold": round(gate_threshold(kp.type), 3) if kp else None,
            "verified_mastered": bool(kp and is_mastered(progress, kp)),
            "attempts": attempts,
            "strength": evidence_strength(attempts),
        },
        "review": {
            "next_review_at": state.next_review_at if state is not None else None,
            "review_count": state.review_count if state is not None else 0,
        },
    }
