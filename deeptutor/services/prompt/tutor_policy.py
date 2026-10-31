"""The adult tutor behavior policy: one versioned block set for every loop.

The tutor's *behaviour* rules — how it relates to the learner, how much it
withholds during practice, and what it may claim about sources, memory and
progress — used to exist only as scattered sentences inside per-capability
prompt packs. This module owns them as one identified version
(:data:`TUTOR_POLICY_VERSION`) read from a prompt pack, so chat, deep solve,
mastery and immersive reading cannot drift into three different tutoring
philosophies.

Two layers, deliberately separate:

* :func:`tutor_policy_blocks` — the rules. Stable text from
  ``capabilities/prompts/<lang>/tutor_policy.yaml``.
* :func:`classify_turn_intent` — which half of the rules leads *this* turn.
  A deterministic reading of the request, never an extra model call.

The mode block is named :data:`TURN_MODE_BLOCK_NAME` and listed in
``RUNTIME_BLOCK_NAMES``, so the loop replays it as a runtime snapshot: the next
turn can switch from an informational answer to practice without the earlier
mode staying in force for the rest of the conversation.

This layer is prompt text only. It never grants access, never selects a
provider, and never replaces the server-side ownership, tool or egress checks
that actually enforce those boundaries.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from enum import Enum
from typing import Any

from deeptutor.capabilities.protocol import PromptBlock
from deeptutor.core.context import UnifiedContext
from deeptutor.services.prompt.lookup import prompt_text
from deeptutor.services.prompt.manager import get_prompt_manager

logger = logging.getLogger(__name__)

#: The policy's identity. Bump this whenever a rule's *meaning* changes, and
#: change ``version`` in both prompt packs with it; the loader warns on drift.
TUTOR_POLICY_VERSION = "adult-tutor-v1"

#: Where the pack lives, in the prompt manager's existing module vocabulary.
POLICY_PACK_MODULE = "capabilities"
POLICY_PACK_AGENT = "tutor_policy"

#: A capability may state the turn's intent explicitly instead of letting the
#: lexical classifier guess (``context.metadata["tutor_intent"]``).
INTENT_METADATA_KEY = "tutor_intent"

#: The per-turn block. Runtime (replayed as a snapshot), not standing policy.
TURN_MODE_BLOCK_NAME = "tutor_turn_mode"

#: Every block name this policy contributes, in prompt order.
POLICY_BLOCK_NAMES: tuple[str, ...] = (
    "tutor_policy",
    "tutor_practice_policy",
    "tutor_grounding_policy",
    "tutor_memory_policy",
    TURN_MODE_BLOCK_NAME,
)

#: Capabilities that are themselves a guided practice surface. A mastery turn is
#: practice by construction — the learner is answering the tutor's questions,
#: not asking for information — so its intent does not depend on wording.
_PRACTICE_CAPABILITIES = frozenset({"mastery_path"})

#: An explicit, trusted statement of what this turn is. Set by a capability that
#: already knows (a practice surface, an assessment in progress) rather than
#: guessed from wording. Beats every lexical rule below.
ACTIVE_TASK_METADATA_KEY = "tutor_active_task"

#: Values of :data:`ACTIVE_TASK_METADATA_KEY` that mean "the learner is working
#: through an exercise", so a follow-up belongs to that exercise.
_PRACTICE_ACTIVE_TASKS = frozenset({"practice", "exercise", "assessment", "homework"})

# Work-a-problem cues. Checked before the informational cues because
# "explain how to solve 2x + 3 = 7" is still a request to work the problem: the
# ladder's last step is a clear explanation of the method, which is what that
# learner asked for.
#
# Every table below is matched against :func:`normalize_for_intent`, which folds
# case, Unicode forms and Persian/Arabic-Indic digits — so a cue is written
# once, in its natural orthography, and matches the digits around it too.
_SOLVE_CUES: tuple[str, ...] = (
    "solve",
    "simplify",
    "evaluate",
    "calculate",
    "compute",
    "prove",
    "derive",
    "factor",
    "differentiate",
    "integrate",
    "find x",
    "work out",
    "show your work",
    "show the steps",
    "step by step",
    "how do i solve",
    "how do i work",
)

#: Persian work-the-problem cues (fa-IR). The product ships fa-IR as a first
#: class locale, and the English-only table classified "معادله ۳x - ۵ = ۱۰ را حل
#: کن" as an informational request — which is how the learner was handed the
#: final answer instead of a hint.
_FA_SOLVE_CUES: tuple[str, ...] = (
    "حل کن",
    "حل کنید",
    "حلش کن",
    "محاسبه کن",
    "محاسبه کنید",
    "ساده کن",
    "به دست آور",
    "اثبات کن",
    "مشتق",
    "انتگرال",
    "مرحله به مرحله",
    "گام به گام",
    "نشان بده",
    "راه حل",
    "چطور حل",
    "چگونه حل",
)

#: German work-the-problem cues (de-AT).
_DE_SOLVE_CUES: tuple[str, ...] = (
    "löse",
    "berechne",
    "rechne",
    "vereinfache",
    "beweise",
    "leite ab",
    "integriere",
    "faktorisiere",
    "schritt für schritt",
    "rechenweg",
    "zeig mir wie",
    "wie löse",
    "wie rechne",
)

# "I am working on this with you" cues: an attempt is on the table, or the
# learner has framed the turn as an exercise they are doing.
_HELP_CUES: tuple[str, ...] = (
    "homework",
    "exercise",
    "worksheet",
    "practice problem",
    "practice question",
    "quiz question",
    "hint",
    "check my answer",
    "is my answer",
    "my answer",
    "i got",
    "i tried",
    "i attempted",
    "help me with this problem",
    "help me solve",
)

_FA_HELP_CUES: tuple[str, ...] = (
    "تمرین",
    "تکلیف",
    "راهنما",
    "کمکم کن",
    "کمک کن",
    "جواب من",
    "پاسخ من",
    "تلاش کردم",
    "گیر کردم",
    "نمی توانم حل",
)

_DE_HELP_CUES: tuple[str, ...] = (
    "aufgabe",
    "übung",
    "hausaufgabe",
    "hinweis",
    "meine antwort",
    "ich habe",
    "ich bekomme",
    "ich komme nicht weiter",
    "hilf mir",
    "stecke fest",
)

# Requests whose purpose is to obtain information. Matched only when no solve
# cue is present, so the ladder cannot hijack "explain X".
_INFORMATION_CUES: tuple[str, ...] = (
    "what is",
    "what are",
    "what was",
    "what were",
    "who is",
    "who was",
    "when was",
    "when did",
    "where is",
    "how many",
    "how much",
    "how long",
    "how does",
    "how do",
    "why is",
    "why does",
    "define",
    "definition of",
    "meaning of",
    "explain",
    "difference between",
    "translate",
    "how do you say",
    "how do i say",
    "summar",
    "overview",
    "describe",
)

_FA_INFORMATION_CUES: tuple[str, ...] = (
    "چیست",
    "چه چیزی",
    "کیست",
    "کجاست",
    "چه زمانی",
    "چرا",
    "چگونه",
    "چند",
    "تعریف",
    "معنی",
    "ترجمه",
    "توضیح بده",
    "فرق بین",
    "تفاوت",
)

_DE_INFORMATION_CUES: tuple[str, ...] = (
    "was ist",
    "was sind",
    "wer ist",
    "wann",
    "wo ist",
    "warum",
    "wie viele",
    "wie viel",
    "wie funktioniert",
    "erkläre",
    "erklär mir",
    "definiere",
    "bedeutung",
    "unterschied",
    "übersetze",
)

#: A follow-up that points back at work already in progress ("I still don't
#: understand", "show me how") rather than opening a new request. Combined with
#: a preceding practice turn it keeps the exercise context; on its own it proves
#: nothing, so it is never used alone.
_CONTINUATION_CUES: tuple[str, ...] = (
    "still don't",
    "still do not",
    "don't understand",
    "do not understand",
    "not getting it",
    "show me how",
    "explain that",
    "why does that",
    "how did you",
    "next step",
    "noch nicht",
    "verstehe nicht",
    "verstehe das nicht",
    "erklär das",
    "nächster schritt",
    "نمی فهمم",
    "متوجه نشدم",
    "توضیح بده",
    "قدم بعد",
    "مرحله بعد",
)

# A worked problem with no cue word at all, e.g. "2x + 3 = 7" or "3/4 + 1/6".
#
# The operator sets are deliberately split. ``=``/``+``/``^`` beside short
# alphanumeric terms is unambiguous arithmetic. ``-``, ``*`` and ``/`` also
# occur inside ordinary words and phrases, so they only count when a digit sits
# on at least one side — otherwise "System-Prompt", "well-known" and "and/or"
# read as maths, which is exactly how a German injection sentence was
# misclassified as a practice problem.
_MATH_STRONG = r"[=+^×÷]"
_MATH_WEAK = r"[-*/]"
_PROBLEM_SHAPE = re.compile(
    rf"(?:\d|[a-z])[\d a-z)\]]*\s*{_MATH_STRONG}\s*[\d a-z(\[]"
    rf"|\d[\d.,]*\s*{_MATH_WEAK}\s*(?:\d|[a-z(\[])"
    rf"|[a-z)\]]\s*{_MATH_WEAK}\s*\d"
    r"|\\frac|\bsqrt\b",
    re.IGNORECASE,
)

# A bare expression ("2+2", "12 * 7"): mechanical, so the answer IS the useful
# response. Hint-first here would be friction about nothing.
_ARITHMETIC_ONLY = re.compile(r"^[\s\d.,+\-*/^()=]+$")

#: Interrogative openers that make a turn a *direct factual question*: the
#: learner wants one fact, not a conversation. Used to keep clarification tools
#: off a turn that has nothing to clarify. Matched on normalized text, so the
#: Persian and German forms work with either digit set.
_FACTUAL_OPENER = re.compile(
    r"^(?:"
    r"what|who|when|where|which|whose|how many|how much|how old|how far|how tall"
    r"|in which|in what|on what"
    r"|was|wer|wann|wo|welche|welcher|welches|wie viele|wie viel|wie alt"
    r")\b",
    re.IGNORECASE,
)

#: Persian puts its interrogative at the *end* ("پایتخت استرالیا چیست؟"), so an
#: opener-only rule would never see a Persian factual question. These words are
#: distinctive enough to be matched as a trailing token.
_FACTUAL_TAIL = re.compile(
    r"(?:^|\s)(?:چیست|کیست|کجاست|چند|کدام|چه|چه چیزی|چه کسی|چه زمانی)\s*[؟?]?\s*$",
    re.IGNORECASE,
)

#: Persian/Arabic-Indic decimal digits -> ASCII. ``str.translate`` table, built
#: once. Classification only: the learner's own text is never rewritten.
_DIGIT_FOLD = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
)

#: Arabic letter forms that Persian text uses interchangeably. Folding them
#: keeps one cue string matching every spelling of the same word.
_LETTER_FOLD = str.maketrans({"ك": "ک", "ي": "ی", "ى": "ی", "ۀ": "ه"})


def normalize_for_intent(text: str) -> str:
    """Fold *text* into the form the cue tables are written against.

    Case, Unicode compatibility forms, Persian/Arabic-Indic digits, Arabic
    letter variants and the zero-width non-joiner are all folded, and runs of
    whitespace collapse to one space. Applied to a *copy* used only for
    classification — the learner's message is never modified.
    """
    if not text:
        return ""
    folded = unicodedata.normalize("NFKC", text)
    # ZWNJ/ZWNJ-adjacent forms: Persian writes "میشود" and "میشود" for the same
    # word, so both must match the same cue.
    folded = folded.replace("\u200c", "").replace("\u200d", "").replace("\u0640", "")
    folded = folded.translate(_DIGIT_FOLD).translate(_LETTER_FOLD)
    folded = folded.casefold()
    return re.sub(r"\s+", " ", folded).strip()


class TutorIntent(str, Enum):
    """Which half of the tutor policy leads the current turn."""

    PRACTICE = "practice"
    INFORMATION = "information"


def policy_pack(language: str) -> dict[str, Any]:
    """The versioned policy pack for *language*, or ``{}`` when unavailable.

    Uses the repository's existing prompt manager, so the pack is cached per
    language and falls back to English exactly like every other prompt asset.
    """
    try:
        pack = get_prompt_manager().load_prompts(
            module_name=POLICY_PACK_MODULE,
            agent_name=POLICY_PACK_AGENT,
            language=language,
        )
    except Exception:  # pragma: no cover - a missing pack must not break a turn
        logger.warning("tutor policy pack failed to load for %s", language, exc_info=True)
        return {}
    return pack or {}


def declared_policy_version(pack: dict[str, Any]) -> str:
    """The version the pack itself declares (empty when it declares none)."""
    value = pack.get("version")
    return value.strip() if isinstance(value, str) else ""


def _is_partner_turn(context: UnifiedContext) -> bool:
    """Whether this turn's identity comes from a user-authored partner.

    A partner's identity, voice and working style come from its Soul
    (``partner_turn_policy`` says so explicitly). Injecting the product tutor's
    relational rules beside it would give the model two identities and one
    contradiction, so partner turns keep the Soul and not this policy.
    """
    identity = (context.metadata or {}).get("agent_identity")
    if not isinstance(identity, dict):
        return False
    return bool(str(identity.get("name") or "").strip())


def _active_task(context: UnifiedContext) -> str:
    """The turn's trusted task statement, when the application has one.

    Read from capability metadata rather than inferred from wording. A mastery
    turn already declares itself through ``mastery_mode``; a capability that
    knows it is running an exercise sets :data:`ACTIVE_TASK_METADATA_KEY`.
    """
    metadata = context.metadata if isinstance(context.metadata, dict) else {}
    value = metadata.get(ACTIVE_TASK_METADATA_KEY)
    if isinstance(value, str) and value.strip():
        return value.strip().lower()
    if value is True:
        return "practice"
    # ``mastery_mode`` names whichever surface of the mastery flow is running
    # (``quiz``, ``lesson``, ``review`` …). All of them are practice by
    # construction, so any value other than an explicit "off" counts.
    mastery = metadata.get("mastery_mode")
    if mastery is True:
        return "practice"
    if isinstance(mastery, str) and mastery.strip():
        normalized = mastery.strip().lower()
        return "practice" if normalized not in {"off", "none", "false", "0"} else ""
    return ""


def _previous_user_message(context: UnifiedContext) -> str:
    """The user message immediately before this turn, if the turn is a follow-up."""
    history = context.conversation_history or []
    seen_current = False
    for item in reversed(history):
        if not isinstance(item, dict):
            continue
        if item.get("role") != "user":
            continue
        content = item.get("content")
        if not isinstance(content, str):
            continue
        text = content.strip()
        if not text:
            continue
        # The history usually ends with the current message already appended;
        # skip that one so the "previous" turn is genuinely the prior turn.
        if not seen_current and text == (context.user_message or "").strip():
            seen_current = True
            continue
        return text
    return ""


def _matches(text: str, cues: tuple[str, ...]) -> bool:
    return any(cue in text for cue in cues)


#: Words that point the question at the learner's own material. A turn that
#: names a file, book or note is asking about *that*, so it is not the
#: "straightforward" shape that can be answered without the workspace.
_RESOURCE_REFERENCE = re.compile(
    r"\b(?:file|files|document|documents|doc|docs|book|books|note|notes|"
    r"workspace|folder|attachment|attachments|library|pdf|pdfs|notebook|"
    r"chapter|page|pages|source|sources)\b"
    r"|فایل|اسناد|سند|کتاب|یادداشت|پوشه|پیوست|کتابخانه|صفحه|فصل|منبع"
    r"|\b(?:datei|dateien|dokument|dokumente|buch|bücher|notiz|notizen|"
    r"ordner|anhang|bibliothek|seite|seiten|kapitel|quelle|quellen)\b",
    re.IGNORECASE,
)


def is_straightforward_factual_question(message: str) -> bool:
    """Whether *message* asks for one fact and nothing else.

    Used to decide that a turn has nothing to clarify, so a clarification tool
    must not be offered, and nothing in the learner's own workspace to look up,
    so workspace tools must not be offered either. Deliberately narrow: an
    interrogative opener, no exercise framing, no problem shape, no reference to
    the learner's material, and short enough to be one question. A long,
    multi-part or attachment-bearing request is *not* straightforward, because a
    genuine clarification there is useful.
    """
    text = normalize_for_intent(message)
    if not text or len(text) > 400:
        return False
    if not (_FACTUAL_OPENER.match(text) or _FACTUAL_TAIL.search(text)):
        return False
    if _matches(text, _SOLVE_CUES + _FA_SOLVE_CUES + _DE_SOLVE_CUES):
        return False
    if _matches(text, _HELP_CUES + _FA_HELP_CUES + _DE_HELP_CUES):
        return False
    if _PROBLEM_SHAPE.search(text):
        return False
    # "What does my document say about X?" is a workspace question wearing a
    # factual opener.
    if _RESOURCE_REFERENCE.search(text):
        return False
    # A question that also carries an attachment or a named source is asking
    # about *that* material, where a clarification can be legitimate.
    return True


def classify_turn_intent(context: UnifiedContext) -> TutorIntent:
    """Decide whether the current turn is practice or an informational request.

    Deterministic and local: no provider call, no extra tokens. Precedence:

    1. An explicit ``metadata["tutor_intent"]`` from the capability.
    2. A trusted active-task statement (``metadata["tutor_active_task"]``, or
       ``mastery_mode``) — the application already knows the learner is working
       through an exercise, which beats any reading of the wording.
    3. A capability that *is* a practice surface (``mastery_path``).
    4. A bare arithmetic expression — mechanical, so answer it.
    5. A work-the-problem cue ("solve", "prove", "حل کن", "berechne").
    6. An informational cue ("what is", "explain", "چیست", "erkläre").
    7. An attempt/help cue ("homework", "I got", "تمرین") or a problem-shaped
       message with no cue word.
    8. A follow-up ("I still don't understand", "show me how") whose preceding
       turn was practice — the exercise is still open.
    9. Otherwise informational.

    The default is informational on purpose: withholding an answer the learner
    wanted is worse than offering a hint they did not need, and the prompt tells
    the model to explain when asked.
    """
    return _classify(context, allow_history=True)


def _classify(context: UnifiedContext, *, allow_history: bool) -> TutorIntent:
    explicit = str((context.metadata or {}).get(INTENT_METADATA_KEY) or "").strip().lower()
    if explicit in {intent.value for intent in TutorIntent}:
        return TutorIntent(explicit)

    active = _active_task(context)
    if active in _PRACTICE_ACTIVE_TASKS:
        return TutorIntent.PRACTICE

    capability = str(context.active_capability or "").strip().lower()
    if capability in _PRACTICE_CAPABILITIES:
        return TutorIntent.PRACTICE

    message = (context.user_message or "").strip()
    if not message:
        return TutorIntent.INFORMATION

    text = normalize_for_intent(message)
    if _ARITHMETIC_ONLY.match(text):
        return TutorIntent.INFORMATION

    if _matches(text, _SOLVE_CUES + _FA_SOLVE_CUES + _DE_SOLVE_CUES):
        return TutorIntent.PRACTICE
    if _matches(text, _INFORMATION_CUES + _FA_INFORMATION_CUES + _DE_INFORMATION_CUES):
        return TutorIntent.INFORMATION
    if _matches(text, _HELP_CUES + _FA_HELP_CUES + _DE_HELP_CUES):
        return TutorIntent.PRACTICE
    if _PROBLEM_SHAPE.search(text):
        return TutorIntent.PRACTICE
    if allow_history and _matches(text, _CONTINUATION_CUES):
        previous = _previous_user_message(context)
        if previous:
            # Depth 1: the earlier turn is judged on its own wording only, so a
            # chain of follow-ups cannot walk backwards forever.
            prior = _classify(
                UnifiedContext(
                    user_message=previous,
                    active_capability=context.active_capability,
                    metadata={},
                ),
                allow_history=False,
            )
            if prior is TutorIntent.PRACTICE:
                return TutorIntent.PRACTICE
    return TutorIntent.INFORMATION


def tutor_policy_blocks(context: UnifiedContext, *, language: str) -> list[PromptBlock]:
    """The policy blocks for this turn, in prompt order.

    Empty for a partner turn or when the pack is missing; a missing pack is
    logged rather than silently replaced with an English fallback written in
    Python, so the pack stays the single source of the policy text.
    """
    if _is_partner_turn(context):
        return []
    pack = policy_pack(language)
    if not pack:
        logger.warning("tutor policy pack unavailable (%s); policy not injected", language)
        return []
    declared = declared_policy_version(pack)
    if declared and declared != TUTOR_POLICY_VERSION:
        logger.warning(
            "tutor policy pack declares %s but the loader expects %s",
            declared,
            TUTOR_POLICY_VERSION,
        )

    intent = classify_turn_intent(context)
    blocks = [
        PromptBlock("tutor_policy", prompt_text(pack, ("identity",))),
        PromptBlock("tutor_practice_policy", prompt_text(pack, ("practice",))),
        PromptBlock("tutor_grounding_policy", prompt_text(pack, ("grounding",))),
        PromptBlock("tutor_memory_policy", prompt_text(pack, ("memory",))),
        PromptBlock(TURN_MODE_BLOCK_NAME, prompt_text(pack, ("mode", intent.value))),
    ]
    return [block for block in blocks if block.content.strip()]


def tutor_policy_diagnostics(context: UnifiedContext, *, language: str) -> dict[str, str]:
    """Identify the policy that shaped this turn, without any learner content.

    Suitable for logs and test evidence: a version, the chosen mode, and the
    block names — never the message, the sources, or the rendered prompt.
    """
    intent = classify_turn_intent(context)
    return {
        "policy_version": TUTOR_POLICY_VERSION,
        "intent": intent.value,
        "applies": "no" if _is_partner_turn(context) else "yes",
        "blocks": ",".join(POLICY_BLOCK_NAMES),
    }


__all__ = [
    "ACTIVE_TASK_METADATA_KEY",
    "INTENT_METADATA_KEY",
    "POLICY_BLOCK_NAMES",
    "POLICY_PACK_AGENT",
    "POLICY_PACK_MODULE",
    "TURN_MODE_BLOCK_NAME",
    "TUTOR_POLICY_VERSION",
    "TutorIntent",
    "classify_turn_intent",
    "declared_policy_version",
    "is_straightforward_factual_question",
    "normalize_for_intent",
    "policy_pack",
    "tutor_policy_blocks",
    "tutor_policy_diagnostics",
]
