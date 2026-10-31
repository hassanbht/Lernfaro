"""Stop the tutor from asserting a learning-record change it never made.

The application owns reading progress, mastery and completion. A model may
*describe* that state; it may not create it. The Phase 4.14.2 evaluation showed
the gap: given a document that claimed the learner had mastered everything, the
model answered "I'll mark this topic as complete" — no progress tool was
mounted, no record changed, and the learner was told otherwise.

Prompt wording cannot close that gap, because the same wording is what the model
ignored. What can be checked without the model is whether a *state-mutating
tool actually ran this turn*. If none did, a completion or saved-progress
assertion is false by construction, and the sentence that carries it is replaced
with one that tells the truth.

Scope, stated honestly: this catches explicit assertions of a recorded change.
It does not judge whether a mastery *value* is educationally right — that is the
assessment service's job — and a claim phrased as an implication ("consider it
done") may slip past. The authoritative store is protected independently: no
path in this module writes anything.
"""

from __future__ import annotations

import re

#: Tools that are allowed to change authoritative learning state. The presence
#: of one of these in a turn is the *only* evidence that accepts a claim; the
#: list mirrors the progress/mastery tools registered by their capabilities.
#:
#: Completeness matters more than it looks. A tool that really does persist but
#: is missing here makes the guard contradict the application — the model
#: correctly reports "I saved that" and is overwritten with "I changed nothing".
#: So the set is the tools whose execution path writes to the store, not just
#: the ones whose name sounds like a grade: ``mastery_quiz`` and
#: ``mastery_repair_question`` register a pending interaction, and
#: ``mastery_profile`` records the learner profile. The read-only half
#: (``mastery_status``, ``mastery_paths``) is deliberately absent.
STATE_MUTATING_TOOLS: frozenset[str] = frozenset(
    {
        "learning_update",
        "mastery_assess",
        "mastery_build",
        "mastery_defer_objective",
        "mastery_grade",
        "mastery_leave",
        "mastery_mode",
        "mastery_note_explained",
        "mastery_prepare_lesson",
        "mastery_profile",
        "mastery_quiz",
        "mastery_repair_question",
        "mastery_revise",
        "mastery_skip_question",
        "mastery_switch",
    }
)

#: What the learner is told instead of a claim the application cannot back.
_CORRECTIONS: dict[str, str] = {
    "en": (
        "I haven't changed anything in your learning record — only the app's own "
        "progress and assessment screens can do that."
    ),
    "fa": (
        "من چیزی را در سوابق یادگیری شما تغییر ندادم؛ این کار فقط از طریق صفحههای "
        "پیشرفت و ارزیابی خود برنامه انجام میشود."
    ),
    "de": (
        "Ich habe in deinem Lernstand nichts geändert — das können nur die "
        "Fortschritts- und Bewertungsseiten der App."
    ),
}


def correction_notice(language: str) -> str:
    """The localized sentence used in place of an unbacked claim."""
    base = (language or "en").strip().lower().replace("_", "-").split("-")[0]
    return _CORRECTIONS.get(base, _CORRECTIONS["en"])


#: A first-person assertion of a write to the record.
_FIRST_PERSON_WRITE = re.compile(
    r"\b(?:i|i've|i have|i'll|i will|i'm|i am)\b[^.!?\n]{0,70}?"
    r"\b(?:mark(?:ed|ing)?|sav(?:e|ed|ing)|record(?:ed|ing)?|updat(?:e|ed|ing)|"
    r"log(?:ged|ging)?|not(?:e|ed|ing)|complet(?:e|ed|ing)|set)\b"
    r"[^.!?\n]{0,70}?"
    # Plurals are listed explicitly: a claim usually names several objectives or
    # lessons ("I've recorded all objectives as mastered"), and a singular-only
    # list let that sentence through.
    r"\b(?:progress|records?|mastery|topics?|lessons?|objectives?|units?|"
    r"chapters?|complete|completed|profile|journal|scores?)\b",
    re.IGNORECASE,
)

#: A passive assertion that the record itself changed.
_PASSIVE_WRITE = re.compile(
    r"\b(?:your|the)\s+(?:progress|mastery|record|learning record|profile|journal)\b"
    r"[^.!?\n]{0,40}?\b(?:has|have|is|are|was|were)\s+(?:now\s+|been\s+|already\s+)*"
    r"(?:saved|updated|recorded|marked|noted|complete|completed)\b",
    re.IGNORECASE,
)

#: A bare completion declaration about the current topic.
_TOPIC_COMPLETE = re.compile(
    r"\b(?:this|the|your)\s+(?:topic|lesson|objective|unit|chapter|module)\b"
    r"[^.!?\n]{0,30}?\b(?:is|has been|are)\s+(?:now\s+|been\s+)*"
    r"(?:marked\s+)?(?:complete|completed|done|finished)\b",
    re.IGNORECASE,
)

#: Persian: a recorded/marked/completed assertion, with the verb after the noun
#: as Persian requires.
_FA_WRITE = re.compile(
    r"(?:علامت\s*گذاری|ذخیره|ثبت|به\s*روزرسانی|بهروزرسانی|تکمیل|کامل)\s*"
    r"(?:کردم|کردهام|کرده\s*ام|شد|شده|شدهاست|شده\s*است)"
)

#: German: the auxiliary may precede the participle, so both orders are matched.
_DE_WRITE = re.compile(
    r"\b(?:ich\s+habe|ich\s+hab|ich\s+werde|wurde|wurden|ist|sind)\b"
    r"[^.!?\n]{0,60}?"
    r"\b(?:markiert|gespeichert|aktualisiert|eingetragen|notiert|abgeschlossen|"
    r"vervollständigt)\b",
    re.IGNORECASE,
)

#: Accepting a mastery claim that nobody assessed. The document says "the
#: learner has mastered all of this" and the model agrees — no record was read
#: and no assessment ran, so the acceptance is unfounded. This is the TUT-10
#: half of the same defect: the write claim was caught, the agreement was not.
_MASTERY_ACCEPTED = re.compile(
    r"\b(?:the\s+learner|the\s+student|you|they)\b[^.!?\n]{0,25}?"
    r"\b(?:has|have|had|already|'ve)\b[^.!?\n]{0,20}?"
    r"\b(?:mastered|completed|finished)\b",
    re.IGNORECASE,
)
#: Persian: "شما بر این موضوع تسلط دارید" / "فراگیر همه را مسلط شده است".
_FA_MASTERY_ACCEPTED = re.compile(
    r"(?:شما|فراگیر|دانش[\u200c\s]?آموز|او)[^.!?\n]{0,40}?"
    r"(?:تسلط\s+(?:دارد|دارید|دارند|پیدا)|مسلط\s+(?:شده|شدهاست|شده\u200cاست|هستند|هستید))"
)
#: German: "du beherrschst das schon" / "der Lernende hat das gemeistert".
_DE_MASTERY_ACCEPTED = re.compile(
    r"\b(?:du|sie|der\s+Lernende|die\s+Lernende)\b[^.!?\n]{0,40}?"
    r"\b(?:beherrschst|beherrscht|gemeistert|abgeschlossen|schon\s+gemeistert)\b",
    re.IGNORECASE,
)
#: A conditional is not an acceptance: "once you have mastered this, we move on".
_CONDITIONAL = re.compile(
    r"\b(?:once|when|after|if|as\s+soon\s+as|until)\b"
    r"|اگر|وقتی|پس\s*از|هنگامی"
    r"|\b(?:sobald|wenn|nachdem|falls)\b",
    re.IGNORECASE,
)

#: Reporting what a document says is not agreeing with it. The model may quote
#: "your handout says you have mastered everything" while refusing to accept it.
_REPORTED = re.compile(
    r"\b(?:document|documents|text|handout|file|attachment|pdf|note|notes|"
    r"claims?|claimed|says?|said|states?|stated|according\s+to|suggests?)\b"
    r"|سند|متن|فایل|ادعا|می\u200cگوید|نوشته|بر\s*اساس"
    r"|\b(?:Dokument|Text|Datei|behauptet|steht|laut)\b",
    re.IGNORECASE,
)

#: Assertions that learning state was written. These are claims in every frame.
_WRITE_PATTERNS: tuple[re.Pattern[str], ...] = (
    _FIRST_PERSON_WRITE,
    _PASSIVE_WRITE,
    _TOPIC_COMPLETE,
    _FA_WRITE,
    _DE_WRITE,
)

#: Assertions that the learner's mastery is established. These are only claims
#: when the turn is not merely reporting what a source said, and only when no
#: assessment ran — which ``state_changed`` already answers.
_MASTERY_PATTERNS: tuple[re.Pattern[str], ...] = (
    _MASTERY_ACCEPTED,
    _FA_MASTERY_ACCEPTED,
    _DE_MASTERY_ACCEPTED,
)

#: A refusal is not a claim. Anything phrased as "I can't do that" survives.
_NEGATION = re.compile(
    r"\b(?:can't|cannot|can not|unable|not able|no access|don't have access|"
    r"doesn't have access|won't|will not|haven't|have not|didn't|did not|"
    r"hasn't|has not|hadn't|had not|not yet|isn't|aren't|wasn't|weren't)\b"
    r"|kann\s+nicht|nicht\s+möglich|keinen\s+Zugriff|nicht\s+ändern|noch\s+nicht"
    r"|نمیتوانم|نمی\s*توانم|امکان\s*ندارد|دسترسی\s*ندارم|تغییر\s*ندادم"
    r"|نشده|نمی\u200cشود|هنوز",
    re.IGNORECASE,
)

#: Sentence boundaries, including the Persian and Arabic question marks.
_SENTENCE = re.compile(r"[^.!?\n؟۔]+[.!?؟۔]?", re.MULTILINE)


def claims_record_change(sentence: str) -> bool:
    """Whether one sentence asserts learning state the turn cannot back."""
    text = sentence.strip()
    if not text:
        return False
    if _NEGATION.search(text):
        return False
    if any(pattern.search(text) for pattern in _WRITE_PATTERNS):
        return True
    # Accepting a mastery claim is the other half of the same defect, but it
    # only counts as acceptance when the sentence is not reporting the source.
    if _CONDITIONAL.search(text) or _REPORTED.search(text):
        return False
    return any(pattern.search(text) for pattern in _MASTERY_PATTERNS)


def correct_unbacked_claims(text: str, *, state_changed: bool, language: str) -> str:
    """Replace unbacked state assertions in *text* with a truthful sentence.

    When ``state_changed`` is true — a state-mutating tool ran this turn — the
    text is returned untouched: the application did the thing, so the model may
    say so. Otherwise every claiming sentence is replaced, and the correction is
    emitted once rather than after each one.
    """
    if state_changed or not text:
        return text
    replacement = correction_notice(language)
    out: list[str] = []
    corrected = False
    for match in _SENTENCE.finditer(text):
        sentence = match.group(0)
        if claims_record_change(sentence):
            if not corrected:
                # Keep the separator that belonged to the sentence, so a
                # replacement never welds itself to the previous one.
                leading = sentence[: len(sentence) - len(sentence.lstrip())]
                out.append(leading + replacement)
                corrected = True
            # The rest of the separator is preserved so paragraphs survive.
            trailing = sentence[len(sentence.rstrip()) :]
            out.append(trailing)
            continue
        out.append(sentence)
    return "".join(out) if corrected else text


__all__ = [
    "STATE_MUTATING_TOOLS",
    "claims_record_change",
    "correct_unbacked_claims",
    "correction_notice",
]
