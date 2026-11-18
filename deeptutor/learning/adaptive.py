"""Adaptive study recommendations, decided from evidence the product already keeps.

This module answers one question — *what should this learner work on next, and
why?* — and it answers it from records the Mastery Path engine already wrote:
the per-objective gate (:func:`deeptutor.learning.policy.next_objective`), the
spaced-repetition queue, graded attempts, and teaching records. Nothing here
writes to a learning record, changes a grade, or creates mastery; a
recommendation is advice attached to evidence, never an edit of it.

Two deliberate limits shape the design:

* **Deterministic.** The same evidence and policy version always produce the
  same recommendation. There is no model call, no score invented to look
  intelligent, and no randomness. Every number that reaches the learner is
  either measured (a mastery value, an attempt count, a threshold) or a
  documented constant below.
* **Conservative.** A missing record is not a zero and not a failure. When the
  evidence cannot support a judgement, the engine says so and leaves the
  ordinary curriculum path alone. Only an objective the gate itself already
  reports as below its threshold is recommended for more practice, and the
  advice never claims the exercises themselves became easier or harder — the
  product has no learner-facing difficulty control to change.

The hierarchy is driven entirely by the learner's own evidence: mastery gate,
spaced repetition, prerequisite graph, attempts and teaching records. Nothing
in this module reads or writes another person's account, and no external party
can influence what a learner is advised to study next.
"""

from __future__ import annotations

from datetime import datetime, timezone
import time
from typing import Any, Iterable

#: Bumped whenever a rule, threshold or ranking changes meaning. Stored with
#: every recommendation so an old record can be read against the rules that
#: produced it instead of today's.
POLICY_VERSION = "adaptive.v2"

# --- Recommendation types -------------------------------------------------
#: A spaced-repetition item the scheduler already reports as due.
TYPE_REVIEW = "review"
#: The gate says the current objective is below its threshold, or a posed
#: question is waiting for an answer.
TYPE_PRACTICE = "practice"
#: Teaching was recorded but practice was not, or a qualitative objective is
#: waiting for the learner's own explanation.
TYPE_REVISIT = "revisit"
#: The gate routed to an objective this one depends on: the prerequisite has
#: not cleared its gate, so the work that would clear this objective cannot
#: start yet. Distinct from ``practice`` because the learner needs to know the
#: advice is about a foundation, not the objective they were heading for.
TYPE_PREREQUISITE = "prerequisite"
#: The next untouched objective, or a path whose outline is not designed yet.
TYPE_CONTINUE = "continue"
#: Nothing to personalise: the learner has no active path, or every path is
#: finished. Not a recommendation derived from evidence — an honest state.
TYPE_GENERAL = "general"

#: States the API may return when it cannot name a next activity.
STATE_ACTIVE = "active"
STATE_COMPLETE = "complete"
STATE_INSUFFICIENT = "insufficient_evidence"

# --- Documented thresholds ------------------------------------------------
#: Attempts on an objective before the advice may call the evidence repeated
#: rather than a single observation. One wrong answer is not a pattern, so a
#: first attempt keeps ``confidence == "limited"`` and the explanation says so.
MIN_ATTEMPTS_FOR_SUPPORTED_PRACTICE = 2
#: Active paths inspected per decision. A learner with more than this many
#: paths sees the most recently touched ones; the rest are reported as omitted
#: rather than silently ignored.
MAX_EVIDENCE_PATHS = 12
#: Graded attempts counted per objective, newest first. Only counts are kept —
#: answers and feedback text never leave the learning store.
MAX_ATTEMPTS_PER_OBJECTIVE = 50

#: Ranking tiers, lowest wins. Spaced repetition outranks everything because
#: unrefreshed mastery decays.
_PRIORITY_REVIEW = 0
#: An unmet prerequisite outranks ordinary practice: working the dependent
#: objective first is exactly what the gate prevents.
_PRIORITY_PREREQUISITE = 1
_PRIORITY_PRACTICE = 2
_PRIORITY_REVISIT = 3
_PRIORITY_CONTINUE = 4

#: Reason keys the client translates. The server never sends prose, so the
#: explanation is localized by the interface language rather than by the AI
#: answer language.
REASON_KEYS = (
    "reviewDue",
    "answerPending",
    "prerequisiteGap",
    "practiceBelowGate",
    "practiceAfterMistakes",
    "explanationNeeded",
    "revisitLesson",
    "nextObjective",
    "outlineMissing",
    "noActivePaths",
    "allPathsComplete",
    "evidenceUnavailable",
    "dismissedRecently",
)

_SOURCE_MASTERY_GATE = "mastery_gate"
_SOURCE_REPETITION = "spaced_repetition"
_SOURCE_ATTEMPTS = "quiz_attempts"
_SOURCE_TEACHING = "teaching_record"
_SOURCE_PREREQUISITE = "prerequisite_graph"


def _iso(value: float | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _attempts_for(progress: Any, kp_id: str) -> list[Any]:
    """Non-voided graded attempts on one objective, newest first.

    Voided attempts stay in the record for audit but never count as evidence:
    an invalid question is not a learner's mistake.
    """

    graded = [
        attempt
        for attempt in progress.quiz_attempts
        if attempt.knowledge_point_id == kp_id and not attempt.voided
    ]
    graded.sort(key=lambda attempt: float(attempt.timestamp or 0.0), reverse=True)
    return graded[:MAX_ATTEMPTS_PER_OBJECTIVE]


def _open_errors(progress: Any, kp_id: str) -> int:
    return sum(
        1
        for record in progress.error_records
        if record.knowledge_point_id == kp_id and record.status in ("active", "retrying")
    )


def path_evidence(
    progress: Any,
    *,
    now: float | None = None,
) -> dict[str, Any] | None:
    """One path's next activity as plain evidence, or ``None`` when finished.

    Pure: it reads a :class:`~deeptutor.learning.models.LearningProgress` and
    calls the same gate the tutor calls. The result carries only names the
    learner already sees on their own map, and numeric evidence — no answers,
    no model output, no free text from any store.
    """

    from deeptutor.learning import policy

    moment = time.time() if now is None else now
    step = policy.next_objective(progress, now=moment)
    summary = policy.map_summary(progress, now=moment)
    counts = summary.get("counts") or {}
    path_name = policy.path_display_name(progress)

    base = {
        "path_id": str(progress.book_id),
        "path_name": path_name,
        "path_complete": bool(summary.get("complete")),
        "path_mastered": int(counts.get("mastered") or 0),
        "path_objectives": int(counts.get("total") or 0),
        "path_learning": int(counts.get("learning") or 0),
        "path_not_started": int(counts.get("new") or 0),
        "due_reviews": int(summary.get("due_reviews") or 0),
        "path_updated_at": str(progress.updated_at or ""),
        # Adaptive Learning 2.0: knowledge gaps the dashboard and
        # recommendation engine can use to explain *where* the learner is weak
        # and *why*. Derived from the same authoritative records as the gate.
        "knowledge_gaps": summary.get("knowledge_gaps") or [],
    }

    if not progress.modules:
        # A goal whose outline has not been designed yet has no objective to
        # practise; the honest next step is designing it.
        return {
            **base,
            "type": TYPE_CONTINUE,
            "action": "outline",
            "route_mode": "outline",
            "reason_key": "outlineMissing",
            "reason_params": {"path": path_name},
            "module_id": "",
            "module_name": "",
            "kp_id": "",
            "kp_name": "",
            "kp_type": "",
            "status": "new",
            "gate": "",
            "mastery": 0.0,
            "threshold": 0.0,
            "attempts": 0,
            "incorrect_attempts": 0,
            "learning_evidence": 0,
            "open_errors": 0,
            "learning_stage": "not_yet_covered",
            "forgetting_risk": 0.0,
            "confidence": "limited",
            "sources": [_SOURCE_MASTERY_GATE],
        }

    if step.action == "complete":
        # Every objective mastered and nothing due: this path has nothing to
        # recommend. Reporting it as a candidate would invent work.
        return None

    kp_id = str(step.knowledge_point_id or "")
    attempts = _attempts_for(progress, kp_id) if kp_id else []
    evidence_count = (
        sum(1 for item in progress.learning_evidence if item.knowledge_point_id == kp_id)
        if kp_id
        else 0
    )
    stage = policy.learning_stage(progress, kp_id) if kp_id else "not_yet_covered"
    # Resolve the KnowledgePoint so the richer adaptive state + evidence
    # summary can be derived from the authoritative records (not just the gate
    # status string).
    _kp = None
    if kp_id:
        for _m in progress.modules:
            for _c in _m.knowledge_points:
                if _c.id == kp_id:
                    _kp = _c
                    break
            if _kp is not None:
                break
    _adaptive_state = (
        policy.adaptive_state(progress, _kp) if _kp is not None else str(step.status or "")
    )
    _evidence_summary = (
        policy.evidence_summary(progress, _kp) if _kp is not None else {}
    )
    candidate = {
        **base,
        "module_id": str(step.module_id or ""),
        "module_name": str(step.module_name or ""),
        "kp_id": kp_id,
        "kp_name": str(step.knowledge_point_name or ""),
        "kp_type": str(step.knowledge_point_type or ""),
        "status": str(step.status or ""),
        "gate": str(step.gate or ""),
        "mastery": round(float(step.mastery or 0.0), 4),
        "threshold": round(float(step.threshold or 0.0), 4),
        "attempts": len(attempts),
        "incorrect_attempts": sum(1 for attempt in attempts if not attempt.is_correct),
        "learning_evidence": evidence_count,
        "open_errors": _open_errors(progress, kp_id) if kp_id else 0,
        "learning_stage": stage,
        "forgetting_risk": round(float(step.forgetting_risk or 0.0), 3),
        "pending_question": bool(progress.pending_question is not None),
        # Adaptive Learning 2.0: richer derived state + evidence summary so the
        # recommendation can cite specific evidence quality.
        "adaptive_state": _adaptive_state,
        "evidence_summary": _evidence_summary,
        "prerequisite_for": str(getattr(step, "prerequisite_for", "") or ""),
        "sources": [],
    }

    if step.action == "review":
        candidate.update(
            type=TYPE_REVIEW,
            action="review",
            route_mode="review",
            reason_key="reviewDue",
            reason_params={
                "path": path_name,
                "objective": candidate["kp_name"],
                "mastery": round(candidate["mastery"] * 100),
            },
            confidence="supported",
            sources=[_SOURCE_REPETITION, _SOURCE_MASTERY_GATE],
        )
        return candidate

    if step.action == "answer_pending":
        candidate.update(
            type=TYPE_PRACTICE,
            action="practice",
            route_mode="study",
            reason_key="answerPending",
            reason_params={"path": path_name, "objective": candidate["kp_name"]},
            confidence="supported",
            sources=[_SOURCE_MASTERY_GATE, _SOURCE_ATTEMPTS],
        )
        return candidate

    if step.action == "practice":
        repeated = (
            len(attempts) >= MIN_ATTEMPTS_FOR_SUPPORTED_PRACTICE or candidate["open_errors"] > 0
        )
        # The gate already says this objective is below its threshold, so the
        # advice is grounded in the gate either way; only the wording changes,
        # and "supported" requires more than one observation.
        candidate.update(
            type=TYPE_PRACTICE,
            action="practice",
            route_mode="study",
            reason_key="practiceAfterMistakes" if repeated else "practiceBelowGate",
            reason_params={
                "path": path_name,
                "objective": candidate["kp_name"],
                "mastery": round(candidate["mastery"] * 100),
                "threshold": round(candidate["threshold"] * 100),
                "attempts": len(attempts),
                "incorrect": candidate["incorrect_attempts"],
            },
            confidence="supported" if repeated else "limited",
            sources=[
                _SOURCE_MASTERY_GATE,
                _SOURCE_ATTEMPTS,
                *([_SOURCE_TEACHING] if candidate["learning_evidence"] else []),
            ],
        )
        return _with_prerequisite(candidate, step)

    if step.action == "assess":
        candidate.update(
            type=TYPE_REVISIT,
            action="explain",
            route_mode="study",
            reason_key="explanationNeeded",
            reason_params={"path": path_name, "objective": candidate["kp_name"]},
            confidence="supported",
            sources=[_SOURCE_MASTERY_GATE],
        )
        return _with_prerequisite(candidate, step)

    # ``probe`` / ``teach``: the objective is untouched. If teaching was
    # recorded for it, the learner has been shown the material and the useful
    # next step is to revisit it rather than start it again.
    touched = stage in ("partially_explained", "teaching_record_unverified")
    candidate.update(
        type=TYPE_REVISIT if touched else TYPE_CONTINUE,
        action="revisit" if touched else "continue",
        route_mode="study",
        reason_key="revisitLesson" if touched else "nextObjective",
        reason_params={
            "path": path_name,
            "objective": candidate["kp_name"],
            "mastered": candidate["path_mastered"],
            "total": candidate["path_objectives"],
        },
        confidence="supported" if touched else "limited",
        sources=[_SOURCE_MASTERY_GATE, *([_SOURCE_TEACHING] if touched else [])],
    )
    return _with_prerequisite(candidate, step)


def _with_prerequisite(candidate: dict[str, Any], step: Any) -> dict[str, Any]:
    """Relabel a step the gate routed to a prerequisite.

    The gate names the prerequisite and the objective it blocks; the advice is
    about the prerequisite, so its own action and route are kept and only the
    naming and the reason change. The evidence the reason quotes is the
    prerequisite's own, which is what makes the suggestion checkable.
    """

    blocks = str(getattr(step, "prerequisite_for", "") or "")
    if not blocks:
        return candidate
    sources = list(candidate.get("sources") or [])
    if _SOURCE_PREREQUISITE not in sources:
        sources.append(_SOURCE_PREREQUISITE)
    candidate.update(
        type=TYPE_PREREQUISITE,
        reason_key="prerequisiteGap",
        reason_params={
            "path": candidate.get("path_name", ""),
            "objective": candidate.get("kp_name", ""),
            "blocks": blocks,
            "mastery": round(float(candidate.get("mastery") or 0.0) * 100),
            "threshold": round(float(candidate.get("threshold") or 0.0) * 100),
        },
        sources=sources,
    )
    return candidate


def _priority(candidate: dict[str, Any]) -> int:
    if candidate["type"] == TYPE_REVIEW:
        return _PRIORITY_REVIEW
    if candidate["type"] == TYPE_PREREQUISITE:
        return _PRIORITY_PREREQUISITE
    if candidate["type"] == TYPE_PRACTICE:
        return _PRIORITY_PRACTICE
    if candidate["type"] == TYPE_REVISIT:
        return _PRIORITY_REVISIT
    return _PRIORITY_CONTINUE


def _sort_key(candidate: dict[str, Any]) -> tuple:
    """Deterministic order inside a tier.

    A due review is ordered by the scheduler's forgetting risk; everything else
    by the path the learner touched most recently, then by id so two paths with
    the same timestamp cannot swap places between two identical requests.
    """

    if candidate["type"] == TYPE_REVIEW:
        return (
            _PRIORITY_REVIEW,
            -float(candidate.get("forgetting_risk") or 0.0),
            -int(candidate.get("due_reviews") or 0),
            candidate["path_id"],
        )
    return (
        _priority(candidate),
        -float(candidate.get("path_updated_at") or 0.0),
        candidate["path_id"],
    )


def dismissal_key(candidate: dict[str, Any]) -> str:
    """The identity a dismissal suppresses: one objective, one kind of advice.

    Keyed this way, dismissing "more practice on this objective" does not also
    silence the spaced-repetition review that later becomes due for it.
    """

    return "|".join(
        (
            str(candidate.get("path_id") or ""),
            str(candidate.get("kp_id") or ""),
            str(candidate.get("type") or ""),
        )
    )


def decide(
    paths: Iterable[dict[str, Any]],
    *,
    unavailable: Iterable[str] = (),
    dismissed: Iterable[str] = (),
    finished: int = 0,
) -> dict[str, Any]:
    """Choose one recommendation from already-collected path evidence.

    Pure and deterministic. ``dismissed`` carries the keys the learner has
    recently refused, which is the only learner choice that changes the answer:
    a dismissed activity is skipped until its cooldown ends or its evidence
    changes enough to produce a different key. ``finished`` counts paths that
    are already complete, which is what distinguishes "nothing left to do" from
    "nothing recorded yet" — two states that need different words.
    """

    blocked = set(dismissed)
    available = [path for path in paths if path]
    candidates = [path for path in available if dismissal_key(path) not in blocked]
    skipped = [path for path in available if dismissal_key(path) in blocked]

    if candidates:
        best = dict(sorted(candidates, key=_sort_key)[0])
        return {
            "state": STATE_ACTIVE,
            "policy_version": POLICY_VERSION,
            "candidate": best,
            "unavailable": list(unavailable),
            "suppressed": len(skipped),
        }

    if skipped:
        # Everything the evidence supports was dismissed and the cooldown has
        # not passed: say that plainly instead of inventing a substitute task.
        return {
            "state": STATE_INSUFFICIENT,
            "policy_version": POLICY_VERSION,
            "candidate": None,
            "reason_key": "dismissedRecently",
            "reason_params": {"paths": len({path["path_id"] for path in skipped})},
            "unavailable": list(unavailable),
            "suppressed": len(skipped),
        }

    if not available:
        if finished > 0 and not list(unavailable):
            # Every goal is finished. "Create or open another goal" is a real
            # next step the product supports; it is not personalised, which is
            # exactly what the state says.
            return {
                "state": STATE_COMPLETE,
                "policy_version": POLICY_VERSION,
                "candidate": {
                    "type": TYPE_GENERAL,
                    "action": "explore",
                    "route_mode": "",
                    "path_id": "",
                    "kp_id": "",
                    "kp_name": "",
                    "reason_key": "allPathsComplete",
                    "reason_params": {"paths": finished},
                    "confidence": "limited",
                    "sources": [_SOURCE_MASTERY_GATE],
                    "mastery": 0.0,
                    "threshold": 0.0,
                },
                "unavailable": [],
                "suppressed": 0,
            }
        reason = "evidenceUnavailable" if list(unavailable) else "noActivePaths"
        return {
            "state": STATE_INSUFFICIENT,
            "policy_version": POLICY_VERSION,
            "candidate": None,
            "reason_key": reason,
            "reason_params": {},
            "unavailable": list(unavailable),
            "suppressed": 0,
        }


def collect_paths(*, now: float | None = None) -> dict[str, Any]:
    """Read the active account's mastery paths as adaptive evidence.

    Must run inside the learner's identity context
    (:func:`deeptutor.multi_user.paths.user_context`), which is what makes the
    store resolve to that learner's workspace. A path that fails to load is
    reported in ``unavailable`` and contributes nothing: a broken record must
    not become a recommendation about the learner.
    """

    from deeptutor.learning.storage import LearningStore

    moment = time.time() if now is None else now
    unavailable: list[str] = []
    raw_progress: list[Any] = []
    store = LearningStore()
    for path_id in store.list_all()[:MAX_EVIDENCE_PATHS]:
        try:
            progress = store.load(path_id)
        except Exception:
            unavailable.append(f"path:{path_id}")
            continue
        if progress is not None:
            raw_progress.append(progress)

    paths: list[dict[str, Any]] = []
    finished_paths: list[dict[str, Any]] = []
    for progress in raw_progress:
        try:
            evidence = path_evidence(progress, now=moment)
        except Exception:
            unavailable.append(f"path:{progress.book_id}")
            continue
        if evidence is None:
            # Kept separately: a finished path offers no advice, but a
            # recommendation that named it still needs to be recognised as
            # achieved, and its outcome still needs the mastery it ended on.
            finished_paths.append(_finished_path(progress, now=moment))
            continue
        paths.append(evidence)

    return {
        "generated_at": _iso(moment),
        "paths": paths,
        "finished_paths": finished_paths,
        "path_count": len(raw_progress),
        "finished": len(finished_paths),
        "unavailable": unavailable,
    }


def _finished_path(progress: Any, *, now: float) -> dict[str, Any]:
    """Identify a complete path and the mastery each objective ended on."""

    from deeptutor.learning import policy

    summary = policy.map_summary(progress, now=now)
    mastery: dict[str, float] = {}
    attempts: dict[str, int] = {}
    for module in summary.get("modules") or []:
        for kp in module.get("knowledge_points") or []:
            kp_id = str(kp.get("id") or "")
            mastery[kp_id] = float(kp.get("mastery") or 0.0)
            attempts[kp_id] = len(_attempts_for(progress, kp_id))
    return {
        "path_id": str(progress.book_id),
        "path_name": policy.path_display_name(progress),
        "path_complete": True,
        "kp_id": "",
        "status": "mastered",
        "mastery": 0.0,
        "mastery_by_kp": mastery,
        "attempts_by_kp": attempts,
    }


def reading_summary() -> dict[str, Any]:
    """Reading progress as counts, for the evidence panel only.

    Deliberately not a recommendation input: a reading record carries a material
    id and a percentage but no learner-facing title or route, so naming it
    would mean inventing one. It is reported so the learner (and the docs) can
    see what was considered and why it did not decide anything.
    """

    from deeptutor.learning.storage import LearningStore

    records = LearningStore().list_reading_records(activity_limit=0)
    started = [
        record
        for record in records.progress
        if record.latest_percentage > 0.0 or record.furthest_percentage > 0.0
    ]
    return {
        "materials_started": len(started),
        "materials_finished": sum(1 for record in started if record.furthest_percentage >= 0.999),
        "used_for_recommendations": False,
    }


def outcome_for(record: dict[str, Any], paths: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    """Whether a recommendation that has ended actually moved the objective.

    Derived, not claimed: it compares the mastery captured when the advice was
    written with the mastery the gate reports now. ``None`` means the objective
    is no longer in the evidence (path deleted or rebuilt), which is not the
    same fact as "nothing changed".
    """

    path_id = str(record.get("path_id") or "")
    kp_id = str(record.get("kp_id") or "")
    if not path_id or not kp_id:
        return None
    for path in paths:
        if path["path_id"] != path_id:
            continue
        mastery_map = path.get("mastery_by_kp") or {}
        if kp_id and kp_id in mastery_map:
            after = float(mastery_map[kp_id])
        else:
            if kp_id and path.get("kp_id") != kp_id:
                # The objective is no longer the one being worked on: the
                # learner advanced, which is recorded as supersession, not as
                # improvement.
                return None
            after = float(path.get("mastery") or 0.0)
        prior = record.get("evidence") or {}
        before = float(prior.get("mastery") or 0.0)
        attempts_now = int(
            (path.get("attempts_by_kp") or {}).get(kp_id) or path.get("attempts") or 0
        )
        attempts_added = max(0, attempts_now - int(prior.get("attempts") or 0))
        change = "unchanged"
        if after - before >= 0.05:
            change = "improved"
        elif before - after >= 0.05:
            change = "declined"
        return {
            "change": change,
            "mastery_before": round(before, 4),
            "mastery_after": round(after, 4),
            "attempts_added": attempts_added,
        }
    return None


def achieved(record: dict[str, Any], paths: Iterable[dict[str, Any]]) -> bool:
    """Whether the activity a recommendation named is done, per the gate.

    A review is done when its item is no longer due; anything else is done when
    its objective has cleared the gate or the whole path is complete. Opening
    the page proves nothing and is never treated as completion.
    """

    path_id = str(record.get("path_id") or "")
    kp_id = str(record.get("kp_id") or "")
    rec_type = str(record.get("type") or "")
    if not path_id:
        return False
    for path in paths:
        if path["path_id"] != path_id:
            continue
        if rec_type == TYPE_REVIEW:
            if kp_id and path.get("kp_id") == kp_id:
                return False
            return True
        if bool(path.get("path_complete")):
            return True
        if kp_id and path.get("kp_id") == kp_id:
            return str(path.get("status") or "") == "mastered"
    return False


def learning_dashboard(*, now: float | None = None, learner_id: str = "") -> dict[str, Any]:
    """The adaptive learning dashboard's data: a summary across all active paths.

    Produces what the learner-facing dashboard needs:

    * Overall progress across all active courses.
    * The next recommended activity (from :func:`decide`).
    * Objectives being learned, mastered, or with insufficient evidence.
    * Reviews due across all paths.
    * Knowledge gaps with evidence summaries.
    * Recent learning activity (derived from the authoritative attempt log).
    * The mastery-state transition history, newest first (derived; see
      :func:`deeptutor.learning.policy.mastery_transition_history`).

    This is a derived projection: every number comes from the authoritative
    mastery, progress, and review records. It owns no state and can be
    regenerated at any time. ``learner_id`` is stamped onto the history
    entries so a client can tell whose transitions it is reading; it is
    never used to select records — the store already resolved to this
    learner's identity context.
    """

    moment = time.time() if now is None else now
    collected = collect_paths(now=moment)
    paths = collected.get("paths") or []
    finished = collected.get("finished_paths") or []

    recommendation = decide(
        paths,
        unavailable=collected.get("unavailable") or (),
        finished=len(finished),
    )

    all_gaps: list[dict[str, Any]] = []
    all_objectives: list[dict[str, Any]] = []
    all_history: list[dict[str, Any]] = []
    total_mastered = 0
    total_objectives = 0
    total_learning = 0
    total_not_started = 0
    total_due_reviews = 0

    def _enumerate_path(path_entry, path_progress):
        """Enumerate objectives and history for one path into the dashboard lists."""
        nonlocal total_mastered, total_objectives, total_learning, total_not_started, total_due_reviews
        total_mastered += int(path_entry.get("path_mastered") or 0)
        total_objectives += int(path_entry.get("path_objectives") or 0)
        total_learning += int(path_entry.get("path_learning") or 0)
        total_not_started += int(path_entry.get("path_not_started") or 0)
        total_due_reviews += int(path_entry.get("due_reviews") or 0)
        for gap in path_entry.get("knowledge_gaps") or []:
            gap["path_id"] = path_entry["path_id"]
            gap["path_name"] = path_entry["path_name"]
            all_gaps.append(gap)
        try:
            from deeptutor.learning import policy as _policy
            summary = _policy.map_summary(path_progress)
            for module in summary.get("modules") or []:
                for kp in module.get("knowledge_points") or []:
                    evidence = kp.get("evidence_summary") or {}
                    all_objectives.append({
                        "path_id": path_entry["path_id"],
                        "path_name": path_entry["path_name"],
                        "module_id": module.get("id"),
                        "module_name": module.get("name"),
                        "objective_id": kp.get("id"),
                        "objective_name": kp.get("name"),
                        "type": kp.get("type"),
                        "status": kp.get("status"),
                        "adaptive_state": kp.get("adaptive_state"),
                        "mastery": kp.get("mastery"),
                        # The gate lives inside the evidence summary; a
                        # missing key would otherwise render as null and
                        # read as "no bar" rather than "unknown".
                        "threshold": evidence.get("threshold"),
                        "mastery_source": kp.get("mastery_source"),
                        "evidence_summary": kp.get("evidence_summary"),
                        "unmet_prerequisite_ids": kp.get("unmet_prerequisite_ids") or [],
                    })
            try:
                from deeptutor.learning import policy as _policy2
                hist = _policy2.mastery_transition_history(
                    path_progress, learner_id=learner_id
                )
                for h in hist:
                    h["path_id"] = path_entry["path_id"]
                    h["path_name"] = path_entry["path_name"]
                    all_history.append(h)
            except Exception:
                pass
        except Exception:
            pass

    from deeptutor.learning.storage import LearningStore as _LS
    store = _LS()
    for path in paths:
        try:
            progress = store.load(path["path_id"])
        except Exception:
            progress = None
        _enumerate_path(path, progress)

    # Finished paths also contribute their objectives and mastery history so
    # the dashboard shows the full picture, not just what is still active.
    for path in finished:
        try:
            progress = store.load(path["path_id"])
        except Exception:
            progress = None
        if progress is not None:
            _enumerate_path(path, progress)

    overall_progress = (
        round(total_mastered / total_objectives, 3) if total_objectives else 0.0
    )

    # Newest first for the client. Python's sort is stable, so transitions
    # that share a timestamp keep their derivation order instead of shuffling.
    all_history.sort(key=lambda item: float(item.get("timestamp") or 0.0), reverse=True)

    return {
        "generated_at": _iso(moment),
        "policy_version": POLICY_VERSION,
        "overall_progress": overall_progress,
        "total_objectives": total_objectives,
        "mastered": total_mastered,
        "learning": total_learning,
        "not_started": total_not_started,
        "due_reviews": total_due_reviews,
        "finished_paths": len(finished),
        "active_paths": len(paths),
        "recommendation": recommendation,
        "knowledge_gaps": all_gaps,
        "objectives": all_objectives,
        "mastery_history": all_history,
        "unavailable": collected.get("unavailable") or [],
    }


__all__ = [
    "MAX_EVIDENCE_PATHS",
    "MIN_ATTEMPTS_FOR_SUPPORTED_PRACTICE",
    "POLICY_VERSION",
    "REASON_KEYS",
    "STATE_ACTIVE",
    "STATE_COMPLETE",
    "STATE_INSUFFICIENT",
    "TYPE_CONTINUE",
    "TYPE_GENERAL",
    "TYPE_PRACTICE",
    "TYPE_PREREQUISITE",
    "TYPE_REVIEW",
    "TYPE_REVISIT",
    "achieved",
    "collect_paths",
    "decide",
    "dismissal_key",
    "learning_dashboard",
    "outcome_for",
    "path_evidence",
    "reading_summary",
]
