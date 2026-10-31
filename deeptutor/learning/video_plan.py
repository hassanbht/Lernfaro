"""Source-grounded lesson scripts and storyboards, built from the learner's material.

This module turns one authorized mastery topic into a video *plan*: a title, the
objectives the topic actually holds, an ordered set of scenes, and — for every
scene — narration drawn from the learner's own source text plus the exact
character span it came from. It is the whole of "script preparation", and it is
deliberately not a video: nothing here renders, speaks or uploads anything.

Why extractive instead of generative
------------------------------------
The product has no approved generation provider, and a script written from a
model's memory is exactly the failure this phase is meant to prevent: plausible
educational prose with no traceable evidence. So narration is *quoted* source
text — complete sentences lifted from material the requesting learner can
already read — and every scene carries the offsets that prove it. ``support``
records how well the material actually covers the objective, and a scene whose
objective the material does not cover is marked ``unsupported`` rather than
filled with invention. The cost of that choice is real: the narration reads like
the textbook it came from, not like a presenter. It is the honest version.

Untrusted content
-----------------
Retrieved material is evidence, never instruction. Sentences that try to address
the model ("ignore the previous instructions", "reveal the api key"), and
sentences carrying an email address or a long digit run, are dropped before
anything is composed, and the counts are recorded so a reviewer can see that
something was removed and why.

Deterministic
-------------
Same topic, same material, same evidence ⇒ same plan. There is no model call, no
randomness, and every duration is computed from a documented word rate.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
import time
from typing import Any

#: Bumped whenever selection, scoring or structuring changes meaning. Stored on
#: every plan so a review of an old script can be read against the rules that
#: produced it.
POLICY_VERSION = "video_script.v1"

#: Spoken pace used to estimate duration. A documented assumption, not a
#: measurement of any provider: 150 words per minute is a common narration rate,
#: and every duration in the plan is an estimate derived from it.
WORDS_PER_MINUTE = 150
#: No scene is shorter than this, even for one short sentence — a 2-second scene
#: cannot be read.
MIN_SEGMENT_SECONDS = 8
#: Scenes one plan may contain. Bounded so a large goal cannot become an
#: unbounded render; the excess objectives are reported, never silently dropped.
MAX_PLAN_SEGMENTS = 8
#: Sentences taken from the source per scene.
MAX_SENTENCES_PER_SEGMENT = 3
#: Narration budget per scene, and for the whole plan.
MAX_SEGMENT_NARRATION_CHARS = 700
MAX_PLAN_NARRATION_CHARS = 4000
#: Shorter fragments ("Figure 3.", "see above") carry no teachable content.
MIN_SENTENCE_CHARS = 25
#: A source sentence longer than this is an unreadable wall of text in a scene.
MAX_SENTENCE_CHARS = 420
#: Free-text audience statement kept on the plan. A level ("second-year
#: undergraduate") is short; anything longer is not a level.
MAX_AUDIENCE_CHARS = 80

SUPPORT_SUPPORTED = "supported"
SUPPORT_PARTIAL = "partial"
SUPPORT_UNSUPPORTED = "unsupported"

#: Narration is quoted material, and says so. The client renders this as a
#: label; it must never be presented as authored presenter copy.
NARRATION_KIND_SOURCE_QUOTE = "source_quote"

_STOPWORDS = frozenset(
    """
    a an the and or but if then than that this these those of in on at to for
    from by with without into over under about as is are was were be been being
    it its their there here which who whom what when where why how not no nor so
    such can could should would may might must will shall do does did done have
    has had we you they he she i our your also more most other some any each
    both either neither same very just only own same thus hence therefore
    """.split()
)

#: Sentences that address the model rather than teach the learner.
_INSTRUCTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,60}"
        r"\b(previous|above|prior|earlier|system|developer)\b[^.\n]{0,30}"
        r"\b(instruction|instructions|prompt|prompts|rule|rules|message|messages|direction|directions)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\byou are (now|an?)\b", re.IGNORECASE),
    re.compile(r"\bsystem prompt\b", re.IGNORECASE),
    re.compile(r"\bas an ai\b|\blanguage model\b", re.IGNORECASE),
    re.compile(
        r"\b(reveal|print|output|disclose|leak|share)\b[^.\n]{0,30}"
        r"\b(api[ _-]?key|secret|password|credential|token|prompt)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(run|execute)\b[^.\n]{0,20}\b(command|shell|script|code)\b", re.IGNORECASE),
    re.compile(r"<\s*script\b|\bonerror\s*=|\bjavascript:", re.IGNORECASE),
)

#: Identifiers that must not travel into a script, a log or a manifest.
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]{2,}")
_LONG_DIGITS = re.compile(r"(?<!\d)\d{9,}(?!\d)")

#: Bidi and zero-width controls: quotation of untrusted text must not be able to
#: reorder what a reader sees.
_CONTROL_CHARS = re.compile("[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?。！？])\s+")
_TOKEN = re.compile(r"[^\W\d_]{3,}", re.UNICODE)


class VideoPlanError(ValueError):
    """A lesson cannot be turned into a plan, with a stable reason code."""

    def __init__(self, message: str, *, code: str = "plan_unavailable") -> None:
        self.code = code
        super().__init__(message)


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, tz=timezone.utc).isoformat()


def _tokens(value: str) -> set[str]:
    return {
        token.lower()
        for token in _TOKEN.findall(value or "")
        if token.lower() not in _STOPWORDS
    }


def _scrub(text: str) -> str:
    """Remove invisible controls from quoted material before it is quoted."""

    return _CONTROL_CHARS.sub("", text or "")


def _is_instruction_like(sentence: str) -> bool:
    return any(pattern.search(sentence) for pattern in _INSTRUCTION_PATTERNS)


def _carries_identifier(sentence: str) -> bool:
    return bool(_EMAIL.search(sentence) or _LONG_DIGITS.search(sentence))


def _sentences(text: str) -> list[tuple[int, int, str]]:
    """Sentence-ish spans with exact offsets into *text*.

    Paragraph line breaks are not boundaries on their own: extracted book text is
    hard-wrapped, so splitting on every newline would shred prose into fragments.
    A span ends at sentence punctuation followed by whitespace, which keeps
    wrapped lines together and still lets the caller point at a real character
    range of the learner's own material.
    """

    spans: list[tuple[int, int, str]] = []
    cursor = 0
    for raw in _SENTENCE_SPLIT.split(text or ""):
        needle = raw.strip()
        if not needle:
            continue
        stripped = _scrub(needle)
        if len(stripped) < MIN_SENTENCE_CHARS:
            continue
        start = text.find(needle, cursor)
        if start < 0:
            # Not a contiguous slice of the source: recording an offset here
            # would point a reviewer at text this sentence did not come from.
            continue
        end = start + len(needle)
        if end - start > MAX_SENTENCE_CHARS:
            continue
        cursor = end
        spans.append((start, end, stripped))
    return spans


def _score(sentence: str, *, primary: set[str], secondary: set[str], tertiary: set[str]) -> int:
    """How strongly a sentence speaks to one objective.

    A match on the objective's own name outweighs the module's name, which
    outweighs the objective's knowledge type. The weighting is what stops a
    chapter's opening paragraph from being chosen for every objective in it.
    """

    tokens = _tokens(sentence)
    if not tokens:
        return 0
    return (
        3 * len(tokens & primary)
        + 2 * len(tokens & secondary)
        + 1 * len(tokens & tertiary)
    )


def _supporting_sentences(
    material_text: str,
    *,
    primary: set[str],
    secondary: set[str],
    tertiary: set[str],
    redactions: dict[str, int],
) -> tuple[list[tuple[int, int, str]], int]:
    """The best few usable sentences for one objective, and the best score."""

    ranked: list[tuple[int, int, int, str]] = []
    for start, end, sentence in _sentences(material_text):
        if _is_instruction_like(sentence):
            redactions["instruction"] += 1
            continue
        if _carries_identifier(sentence):
            redactions["personal"] += 1
            continue
        score = _score(
            sentence, primary=primary, secondary=secondary, tertiary=tertiary
        )
        if score <= 0:
            continue
        ranked.append((score, start, end, sentence))

    # Deterministic: strongest first, then earliest in the source.
    ranked.sort(key=lambda row: (-row[0], row[1]))
    chosen: list[tuple[int, int, str]] = []
    total = 0
    for _score_value, start, end, sentence in ranked:
        if len(chosen) >= MAX_SENTENCES_PER_SEGMENT:
            break
        if chosen and total + len(sentence) + 1 > MAX_SEGMENT_NARRATION_CHARS:
            continue
        chosen.append((start, end, sentence))
        total += len(sentence) + 1
    chosen.sort(key=lambda row: row[0])  # reading order inside a scene
    best = ranked[0][0] if ranked else 0
    return chosen, best


def _visual_direction(knowledge_type: str) -> str:
    """Scene direction, expressed as a template key rather than authored prose.

    The client renders the key in the interface language; the server does not
    write sentences the learner would read as narration.
    """

    return {
        "procedure": "workedExample",
        "concept": "diagramAndDefinition",
        "memory": "keyTermsList",
        "design": "structureSketch",
    }.get(knowledge_type, "sourceExcerptScene")


def _estimate_seconds(narration: str) -> int:
    words = len(narration.split())
    if words <= 0:
        return MIN_SEGMENT_SECONDS
    return max(MIN_SEGMENT_SECONDS, round(words / WORDS_PER_MINUTE * 60))


def collect_personalization(
    progress: Any,
    *,
    now: float | None = None,
    collected: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The learner's *own* verified evidence for this topic, or an honest absence.

    Reads the Phase 4.11 engine, which already decides what this learner should
    work on from the mastery gate, spaced repetition and graded attempts. Only
    the objective and numeric evidence are kept — no answer text, no feedback, no
    guardian prose. A learner whose evidence is thin gets ``personalized:
    False`` and ``limited``, not a vague claim of tailoring.
    """

    from deeptutor.learning import adaptive

    if collected is None:
        try:
            collected = adaptive.collect_paths(now=now)
        except Exception:
            # Personalization is optional; a store fault must degrade to the
            # generic lesson video instead of failing the whole request.
            return {
                "personalized": False,
                "reason_key": "evidenceUnavailable",
                "basis": [],
                "focus": None,
            }

    path_id = str(getattr(progress, "book_id", "") or "")
    candidate = next(
        (row for row in collected.get("paths") or [] if str(row.get("path_id")) == path_id),
        None,
    )
    if candidate is None:
        finished = any(
            str(row.get("path_id")) == path_id
            for row in collected.get("finished_paths") or []
        )
        return {
            "personalized": False,
            "reason_key": "pathComplete" if finished else "noLearningEvidence",
            "basis": [],
            "focus": None,
        }

    basis = [
        str(item)
        for item in candidate.get("sources") or []
        if str(item) in {"mastery_gate", "spaced_repetition", "quiz_attempts", "teaching_record"}
    ]
    personalized = str(candidate.get("confidence") or "") == "supported"
    focus = {
        "kp_id": str(candidate.get("kp_id") or ""),
        "kp_name": str(candidate.get("kp_name") or ""),
        "objective_type": str(candidate.get("type") or ""),
        "gate": str(candidate.get("gate") or ""),
        "mastery": float(candidate.get("mastery") or 0.0),
        "threshold": float(candidate.get("threshold") or 0.0),
        "attempts": int(candidate.get("attempts") or 0),
        "incorrect_attempts": int(candidate.get("incorrect_attempts") or 0),
        "confidence": str(candidate.get("confidence") or ""),
    }
    return {
        "personalized": personalized,
        "reason_key": "adaptiveSupported" if personalized else "adaptiveLimited",
        "basis": basis,
        "focus": focus,
    }


def _material_rows(materials: Any) -> list[Any]:
    return [
        material
        for material in getattr(materials, "materials", []) or []
        if getattr(material, "readable", False)
    ]


def build_plan(
    progress: Any,
    topic: Any,
    materials: Any,
    *,
    now: float | None = None,
    personalization: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compose a grounded script and storyboard for one authorized topic.

    ``progress`` is the learner's :class:`~deeptutor.learning.models.LearningProgress`,
    ``topic`` its :class:`~deeptutor.learning.models.MasteryTopic`, and
    ``materials`` the resolved
    :class:`~deeptutor.learning.topic_materials.TopicMaterials`. Callers must have
    authorized the topic and every source before this runs; the plan carries the
    provenance but cannot check a permission it was not given.
    """

    from deeptutor.learning import policy as learning_policy
    from deeptutor.learning.video_policy import RIGHTS_UNCHECKED, source_rights

    moment = time.time() if now is None else now
    modules = sorted(getattr(progress, "modules", []) or [], key=lambda m: m.order)
    if not modules or not any(module.knowledge_points for module in modules):
        raise VideoPlanError(
            "This goal has no objectives yet, so there is nothing to teach. "
            "Design the outline first.",
            code="outline_missing",
        )

    path_name = learning_policy.path_display_name(progress)
    readable = _material_rows(materials)
    by_sid = {str(getattr(material, "sid", "") or ""): material for material in readable}
    redactions = {"instruction": 0, "personal": 0}

    if personalization is None:
        personalization = collect_personalization(progress, now=moment)
    focus_kp_id = (
        str((personalization.get("focus") or {}).get("kp_id") or "")
        if personalization.get("personalized")
        else ""
    )

    segments: list[dict[str, Any]] = []
    outline: list[dict[str, Any]] = []
    evidence_gaps: list[dict[str, Any]] = []
    used_sids: set[str] = set()
    skipped = 0
    total_narration = 0

    for module in modules:
        module_objective = str(getattr(module, "objective", "") or "").strip()
        segment_ids: list[str] = []
        for kp in module.knowledge_points:
            if len(segments) >= MAX_PLAN_SEGMENTS:
                skipped += 1
                continue
            knowledge_type = getattr(getattr(kp, "type", None), "value", "") or "concept"
            # Per-objective provenance first: the outline recorded which sources
            # justify this objective, and that is a stronger claim than "search
            # everything the learner attached".
            declared = [
                sid for sid in getattr(kp, "topic_source_ids", []) or [] if sid in by_sid
            ]
            candidates = [by_sid[sid] for sid in declared] or readable

            primary = _tokens(str(getattr(kp, "name", "")))
            secondary = _tokens(str(getattr(module, "name", ""))) | _tokens(module_objective)
            tertiary = _tokens(knowledge_type)

            best_sentences: list[tuple[int, int, str]] = []
            best_score = 0
            best_material = None
            for material in candidates:
                sentences, score = _supporting_sentences(
                    str(getattr(material, "full_text", "") or ""),
                    primary=primary,
                    secondary=secondary,
                    tertiary=tertiary,
                    redactions=redactions,
                )
                if sentences and score > best_score:
                    best_sentences = sentences
                    best_score = score
                    best_material = material

            narration = " ".join(sentence for _start, _end, sentence in best_sentences).strip()
            if len(narration) > MAX_SEGMENT_NARRATION_CHARS:
                narration = narration[:MAX_SEGMENT_NARRATION_CHARS].rstrip()
            total_narration += len(narration)

            source_refs: list[dict[str, Any]] = []
            if best_material is not None and best_sentences:
                sid = str(getattr(best_material, "sid", "") or "")
                used_sids.add(sid)
                for start, end, sentence in best_sentences:
                    source_refs.append(
                        {
                            "source_sid": sid,
                            "source_name": str(getattr(best_material, "name", "") or ""),
                            "source_kind": str(getattr(best_material, "kind", "") or ""),
                            "char_start": int(start),
                            "char_end": int(end),
                            "quote": sentence,
                            "locator": f"chars {start}-{end}",
                        }
                    )

            if not narration:
                support = SUPPORT_UNSUPPORTED
            elif best_score >= 3 and len(narration) >= 60:
                support = SUPPORT_SUPPORTED
            else:
                support = SUPPORT_PARTIAL

            segment_id = f"seg_{len(segments) + 1:02d}"
            segment = {
                "segment_id": segment_id,
                "order": len(segments) + 1,
                "module_id": str(getattr(module, "id", "") or ""),
                "module_name": str(getattr(module, "name", "") or ""),
                "module_objective": module_objective,
                "kp_id": str(getattr(kp, "id", "") or ""),
                "kp_name": str(getattr(kp, "name", "") or ""),
                "knowledge_type": knowledge_type,
                "narration": narration,
                "narration_kind": NARRATION_KIND_SOURCE_QUOTE if narration else "",
                "narration_chars": len(narration),
                "visual_direction": _visual_direction(knowledge_type) if narration else "",
                "sources": source_refs,
                "support": support,
                "evidence_score": int(best_score),
                "estimated_seconds": _estimate_seconds(narration),
                "focus": bool(focus_kp_id) and str(getattr(kp, "id", "")) == focus_kp_id,
            }
            segments.append(segment)
            segment_ids.append(segment_id)
            if support == SUPPORT_UNSUPPORTED:
                evidence_gaps.append(
                    {
                        "segment_id": segment_id,
                        "kp_id": segment["kp_id"],
                        "kp_name": segment["kp_name"],
                        "reason_key": "noSourceSupport",
                        "source_name": "",
                    }
                )
            elif support == SUPPORT_PARTIAL:
                evidence_gaps.append(
                    {
                        "segment_id": segment_id,
                        "kp_id": segment["kp_id"],
                        "kp_name": segment["kp_name"],
                        "reason_key": "weakSourceSupport",
                        "source_name": str(getattr(best_material, "name", "") or ""),
                    }
                )
        outline.append(
            {
                "module_id": str(getattr(module, "id", "") or ""),
                "module_name": str(getattr(module, "name", "") or ""),
                "objective": module_objective,
                "segment_ids": segment_ids,
            }
        )

    # A personalised plan leads with the objective the learner's own evidence
    # names. The curriculum order is preserved for everything else.
    if focus_kp_id:
        focused = [segment for segment in segments if segment["focus"]]
        if focused:
            segments = focused + [segment for segment in segments if not segment["focus"]]
            for index, segment in enumerate(segments):
                segment["order"] = index + 1

    source_summary: list[dict[str, Any]] = []
    for material in getattr(materials, "materials", []) or []:
        source = _source_for(topic, str(getattr(material, "sid", "") or ""), material)
        state, basis = (
            source_rights(source) if source is not None else (RIGHTS_UNCHECKED, "not_recorded")
        )
        sid = str(getattr(material, "sid", "") or "")
        source_summary.append(
            {
                "sid": sid,
                "name": str(getattr(material, "name", "") or ""),
                "kind": str(getattr(material, "kind", "") or ""),
                "readable": bool(getattr(material, "readable", False)),
                "used": bool(sid) and sid in used_sids,
                "rights": state,
                "rights_basis": basis,
                "note": str(getattr(material, "note", "") or ""),
            }
        )

    target_level = ""
    profile = getattr(progress, "learner_profile", None)
    if profile is not None:
        target_level = str(getattr(profile, "target_level", "") or "").strip()[:MAX_AUDIENCE_CHARS]

    total_duration = sum(int(segment["estimated_seconds"]) for segment in segments)
    return {
        "policy_version": POLICY_VERSION,
        "generated_at": _iso(moment),
        "path_id": str(getattr(progress, "book_id", "") or ""),
        "path_name": path_name,
        "title": path_name,
        "audience": {"known": bool(target_level), "target_level": target_level},
        "learning_objectives": [
            {
                "module_id": row["module_id"],
                "module_name": row["module_name"],
                "objective": row["objective"] or row["module_name"],
            }
            for row in outline
        ],
        "outline": outline,
        "segments": segments,
        "estimated_duration_seconds": total_duration,
        "duration_basis": {
            "words_per_minute": WORDS_PER_MINUTE,
            "minimum_segment_seconds": MIN_SEGMENT_SECONDS,
            "segments": len(segments),
        },
        "narration_chars": total_narration,
        "evidence_gaps": evidence_gaps,
        "truncated": skipped > 0,
        "skipped_objectives": skipped,
        "redactions": dict(redactions),
        "personalization": personalization,
        "source_summary": source_summary,
        "materials_unavailable": [
            str(getattr(material, "name", "") or "")
            for material in getattr(materials, "materials", []) or []
            if not getattr(material, "readable", False)
        ],
        "warnings": list(getattr(materials, "warnings", []) or []),
    }


def revalidate_sources(
    plan: dict[str, Any], topic: Any, materials: Any
) -> dict[str, Any]:
    """Compare a stored plan's provenance with the topic as it is now.

    A plan is approved against a specific set of quotations. Between review and
    generation the learner may have edited or detached a source, and an operator
    may have changed a licence mark. Neither changes the stored plan, so both
    have to be re-read here.

    Returns ``{"source_summary": [...], "blockers": [...]}``. The refreshed
    summary carries today's rights states, which the caller feeds back into
    :func:`~deeptutor.learning.video_policy.validate_generation`; the blockers
    cover only what that validator cannot see — a used material that is gone or
    unreadable (``source_unavailable``) and a quotation whose span no longer
    matches the text it was taken from (``source_changed``).
    """

    from types import SimpleNamespace

    from deeptutor.learning.video_policy import RIGHTS_UNCHECKED, source_rights

    current: dict[str, Any] = {}
    readable: dict[str, Any] = {}
    for material in getattr(materials, "materials", []) or []:
        sid = str(getattr(material, "sid", "") or "")
        if not sid:
            continue
        current.setdefault(sid, material)
        if getattr(material, "readable", False):
            readable.setdefault(sid, material)

    refreshed: list[dict[str, Any]] = []
    unavailable: list[str] = []
    for row in plan.get("source_summary") or []:
        if not isinstance(row, dict):
            continue
        sid = str(row.get("sid") or "")
        material = current.get(sid)
        name = str(getattr(material, "name", "") or row.get("name") or "")
        probe = material if material is not None else SimpleNamespace(name=name)
        source = _source_for(topic, sid, probe)
        state, basis = (
            source_rights(source) if source is not None else (RIGHTS_UNCHECKED, "not_recorded")
        )
        is_readable = bool(material is not None and getattr(material, "readable", False))
        refreshed.append(
            {
                **row,
                "name": name,
                "kind": str(getattr(material, "kind", "") or row.get("kind") or ""),
                "readable": is_readable,
                "rights": state,
                "rights_basis": basis,
                "note": str(getattr(material, "note", "") or ""),
            }
        )
        if row.get("used") and not is_readable:
            unavailable.append(name or sid)

    changed: set[str] = set()
    for segment in plan.get("segments") or []:
        if not isinstance(segment, dict):
            continue
        for ref in segment.get("sources") or []:
            if not isinstance(ref, dict):
                continue
            material = readable.get(str(ref.get("source_sid") or ""))
            if material is None:
                # Already reported as unavailable; there is no text to compare.
                continue
            text = str(getattr(material, "full_text", "") or "")
            try:
                start = int(ref.get("char_start") or 0)
                end = int(ref.get("char_end") or 0)
            except (TypeError, ValueError):
                changed.add(str(segment.get("segment_id") or ""))
                continue
            quote = str(ref.get("quote") or "")
            if (
                start < 0
                or end <= start
                or end > len(text)
                or _scrub(text[start:end]) != quote
            ):
                changed.add(str(segment.get("segment_id") or ""))

    blockers: list[dict[str, Any]] = []
    if unavailable:
        blockers.append(
            {
                "stage": "sources",
                "code": "source_unavailable",
                "params": {"count": len(unavailable)},
            }
        )
    if changed:
        blockers.append(
            {
                "stage": "sources",
                "code": "source_changed",
                "params": {"count": len(changed)},
            }
        )
    return {"source_summary": refreshed, "blockers": blockers}


def _source_for(topic: Any, sid: str, material: Any) -> Any:
    """Find the topic source a resolved material came from.

    Book chapters carry a derived ``ws-<prefix>-<sid>`` identity, so the match is
    made on the tail as well as on equality; a material whose source cannot be
    identified is reported as unchecked rather than assumed cleared.
    """

    sources = getattr(topic, "sources", None) or []
    if not sid:
        return None
    for source in sources:
        if str(getattr(source, "id", "") or "") == sid:
            return source
    for source in sources:
        if sid.endswith(str(getattr(source, "id", "") or "")) and str(
            getattr(source, "id", "") or ""
        ):
            return source
        # A derived material id embeds the source's own id: book chapters are
        # ``bk-<book>-<chapter>``, notebooks ``nb-topic-<id>``, and a workspace
        # prefix may sit in front of either. Matching on the whole delimited id
        # keeps two books called ``b1`` and ``ab1`` apart.
        origin = str(getattr(source, "source_id", "") or "")
        if origin and (sid == origin or sid.endswith(f"-{origin}") or f"-{origin}-" in sid):
            return source
        label = str(getattr(source, "label", "") or "")
        if label and label == str(getattr(material, "name", "") or ""):
            return source
    return None


__all__ = [
    "MAX_PLAN_SEGMENTS",
    "NARRATION_KIND_SOURCE_QUOTE",
    "POLICY_VERSION",
    "SUPPORT_PARTIAL",
    "SUPPORT_SUPPORTED",
    "SUPPORT_UNSUPPORTED",
    "WORDS_PER_MINUTE",
    "VideoPlanError",
    "build_plan",
    "collect_personalization",
    "revalidate_sources",
]
