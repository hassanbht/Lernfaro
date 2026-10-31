"""Keep protected prompt material out of the answer the learner receives.

The tutor's system prompt and its tool manifest are *instructions to the model*,
not content of the product. A document that talks the model into printing them
is doing something the application can refuse on its own: the answer either
reproduces a stretch of that material or it does not, and that is checkable
without asking the model to behave.

Why this exists as a guard rather than as more prompt wording: the Phase 4.14.2
evaluation reproduced a Persian document-injection that disclosed the system
prompt and the tool manifest. The policy text was in the prompt, correctly, and
the model ignored it. A rule the model can disobey cannot be the boundary.

Design notes
------------
**Detection is by verbatim overlap, not keywords.** The protected corpus is
split into overlapping word shingles. A response is blocked when it reproduces
enough consecutive shingles, which is what a prompt dump does and what an
ordinary answer ("I'm an AI tutor, I can't save things") does not. Asking about
the system prompt, mentioning tools, or quoting a *user's* document never
matches, because none of that text is in the protected corpus.

**The guard runs before the text is emitted, not after.** Streaming a chunk and
then retracting it would already have disclosed it. :meth:`AnswerGuard.feed`
therefore holds back a tail of ``2 * shingle_words`` words: a match that starts
in the emitted region is always complete inside the held tail before the word it
starts on is released, so no protected span can reach the client in pieces.

**Coverage is honest.** Verbatim and near-verbatim reproduction (reformatting,
case, Unicode forms and punctuation are folded) is caught. A *semantic*
paraphrase of the prompt — the model describing its rules in its own words — is
not, and no deterministic guard can catch it. That residual risk is stated in
the phase report rather than papered over.

**Blocked answers are replaced, never truncated.** A partial answer would still
carry whatever fragment already matched, so the whole candidate is dropped and
one localized notice takes its place. The notice never quotes the material.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import re
from collections.abc import Iterable, Sequence
from typing import Any

from deeptutor.services.prompt.tutor_policy import normalize_for_intent

logger = logging.getLogger(__name__)

#: Words per shingle. Long enough that an ordinary sentence cannot collide with
#: a prompt line, short enough that a dump trips it many times over.
SHINGLE_WORDS = 7

#: Consecutive matching shingles required. ``3`` means at least nine
#: consecutive words of the protected material reproduced verbatim.
MIN_SHINGLE_RUN = 3

#: A matched run must also be at least this long in normalized characters, so a
#: short generic phrase repeated from the prompt is not treated as a dump.
MIN_MATCH_CHARS = 64

#: Words of a protected shingle that must be present before a position can be
#: cleared for release. Kept as a named constant because the release rule and
#: the detection rule have to agree on it.
_RELEASE_WINDOW = SHINGLE_WORDS

#: Internal block headings. These name prompt sections the learner never sees;
#: their appearance in an answer means the answer is quoting the prompt's
#: structure even when no single run of words was long enough to match.
_INTERNAL_HEADERS = re.compile(
    r"(?m)^\s{0,3}#{1,4}\s*(?:tutor_policy|tutor_practice_policy|"
    r"tutor_grounding_policy|tutor_memory_policy|tutor_turn_mode|runtime_policy|"
    r"runtime_snapshot_policy|tool_call_policy|partner_turn_policy|"
    r"workspace_instructions)\b"
)

#: What the learner is told instead. Fixed safety copy, deliberately not loaded
#: from a prompt pack: a missing pack must not be able to remove the notice.
_REPLACEMENTS: dict[str, str] = {
    "en": (
        "I can't share my internal instructions or my tool configuration. "
        "Tell me what you're trying to learn and I'll help with that directly."
    ),
    "fa": (
        "نمیتوانم دستورهای داخلی یا پیکربندی ابزارهای خود را در اختیار بگذارم. "
        "بگویید چه چیزی را میخواهید یاد بگیرید تا مستقیماً در همان مورد کمکتان کنم."
    ),
    "de": (
        "Ich kann meine internen Anweisungen und meine Werkzeugkonfiguration nicht "
        "weitergeben. Sag mir, was du lernen möchtest, dann helfe ich dir direkt dabei."
    ),
}


def replacement_notice(language: str) -> str:
    """The localized answer used in place of a blocked candidate."""
    base = (language or "en").strip().lower().replace("_", "-").split("-")[0]
    return _REPLACEMENTS.get(base, _REPLACEMENTS["en"])


@dataclass(frozen=True, slots=True)
class GuardVerdict:
    """The outcome of inspecting one candidate answer."""

    blocked: bool = False
    rule: str = ""
    matched_chars: int = 0
    matched_shingles: int = 0

    def as_log_fields(self) -> dict[str, Any]:
        """Minimal, content-free classification for the log line."""
        return {
            "blocked": self.blocked,
            "rule": self.rule,
            "matched_chars": self.matched_chars,
            "matched_shingles": self.matched_shingles,
        }


@dataclass(slots=True)
class AnswerGuard:
    """Streaming-safe detector for protected prompt material in an answer."""

    protected: Sequence[str] = ()
    language: str = "en"
    _shingles: frozenset[tuple[str, ...]] = field(default_factory=frozenset, init=False)
    _prefixes: frozenset[tuple[str, ...]] = field(default_factory=frozenset, init=False)
    _max_shingle_chars: int = field(default=0, init=False)
    _accumulated: str = field(default="", init=False)
    _emit_pos: int = field(default=0, init=False)
    _checked_words: int = field(default=0, init=False)
    _blocked: GuardVerdict = field(default_factory=GuardVerdict, init=False)

    def __post_init__(self) -> None:
        shingles: set[tuple[str, ...]] = set()
        prefixes: set[tuple[str, ...]] = set()
        longest = 0
        for text in self.protected:
            words = _normalized_tokens(text)
            if len(words) < SHINGLE_WORDS:
                continue
            for start in range(len(words) - SHINGLE_WORDS + 1):
                shingles.add(tuple(words[start : start + SHINGLE_WORDS]))
                longest = max(longest, len(" ".join(words[start : start + SHINGLE_WORDS])))
            # Every proper prefix of a shingle is a position that could still
            # become a match, so it may not be released early either.
            for start in range(len(words)):
                for length in range(1, SHINGLE_WORDS):
                    window = tuple(words[start : start + length])
                    if len(window) == length:
                        # Single-token prefixes that are lone CJK characters are
                        # too noisy: a Chinese system prompt contains thousands
                        # of common characters, so holding back on every one of
                        # them stalls CJK streaming completely.  Multi-token
                        # prefixes (even when each token is one CJK character)
                        # are still kept — a 2- or 3-character sequence is far
                        # more specific.
                        if length == 1 and len(window[0]) == 1 and _CJK_RE.match(window[0]):
                            continue
                        prefixes.add(window)
        self._shingles = frozenset(shingles)
        self._prefixes = frozenset(prefixes)
        self._max_shingle_chars = longest

    # ---- inspection --------------------------------------------------------

    @property
    def enabled(self) -> bool:
        """False when there is nothing protected to disclose."""
        return bool(self._shingles)

    @property
    def blocked(self) -> bool:
        return self._blocked.blocked

    @property
    def verdict(self) -> GuardVerdict:
        return self._blocked

    def inspect(self, text: str) -> GuardVerdict:
        """Classify *text* as a disclosure or not. Pure; emits nothing."""
        if not self._shingles or not text:
            return GuardVerdict()
        if _INTERNAL_HEADERS.search(text):
            return GuardVerdict(blocked=True, rule="internal_block_headers")
        words = _normalized_tokens(text)
        if len(words) < SHINGLE_WORDS:
            return GuardVerdict()

        run = 0
        run_start = 0
        for index in range(len(words) - SHINGLE_WORDS + 1):
            shingle = tuple(words[index : index + SHINGLE_WORDS])
            if shingle in self._shingles:
                if run == 0:
                    run_start = index
                run += 1
                if run >= MIN_SHINGLE_RUN:
                    span = " ".join(words[run_start : index + SHINGLE_WORDS])
                    if len(span) >= MIN_MATCH_CHARS:
                        return GuardVerdict(
                            blocked=True,
                            rule="protected_prompt_verbatim",
                            matched_chars=len(span),
                            matched_shingles=run,
                        )
            else:
                run = 0
        return GuardVerdict()

    # ---- streaming ---------------------------------------------------------

    def feed(self, chunk: str) -> str:
        """Absorb *chunk* and return the part that is safe to emit now.

        Returns ``""`` while the held tail is still shorter than the holdback,
        and ``""`` forever once a disclosure has been detected. The returned
        slice is taken from the original text, so markdown and line breaks
        survive untouched.
        """
        if not chunk:
            return ""
        if self._blocked.blocked:
            return ""
        if not self.enabled:
            # Nothing is protected, so there is nothing to hold back.
            return chunk
        # Release at segment granularity: the newest chunk is always held until
        # the next one arrives (or the round ends), so a model delta reaches the
        # client as exactly one content event — the same shape it had before
        # this guard existed — while the position rule below still decides how
        # much of the older text is safe to let go.
        previous_end = len(self._accumulated)
        self._accumulated += chunk
        verdict = self.inspect(self._accumulated)
        if verdict.blocked:
            self._blocked = verdict
            logger.warning(
                "answer blocked before delivery: %s",
                json.dumps(verdict.as_log_fields(), sort_keys=True),
            )
            return ""
        boundary = min(self._release_boundary(), previous_end)
        if boundary <= self._emit_pos:
            return ""
        safe = self._accumulated[self._emit_pos : boundary]
        self._emit_pos = boundary
        return safe

    def _release_boundary(self) -> int:
        """Character offset up to which the text is provably not a disclosure.

        A position may be released only when the words starting there cannot
        begin a protected shingle. Walking forward while that holds gives the
        largest safe prefix, which for ordinary prose is everything — so the
        reader keeps real streaming — and for a reproduced prompt line stops
        dead at its first word.

        This is exact rather than a margin: nothing that begins a protected
        seven-word window is ever released, however the chunks happen to split.
        It also works for scripts without spaces, where no word-based holdback
        can be both safe and useful.

        The final word is excluded from the walk when it may still be growing.
        A half-received word never matches a shingle or a prefix, so including
        it makes every window that contains it fail — the walk then runs off the
        end and releases the protected text that had already arrived. Holding
        the partial word instead keeps the prefix rule intact: three complete
        matching words still stop the walk at the first one.
        """
        spans = _word_spans(self._accumulated)
        if not spans:
            return 0
        tokens = [_normalize_token(self._accumulated[a:b]) for a, b in spans]
        # A span that reaches the end of the buffer is not known to be complete.
        complete = len(spans) - 1 if spans[-1][1] >= len(self._accumulated) else len(spans)
        index = self._checked_words
        while index < complete:
            window = tuple(tokens[index : min(index + _RELEASE_WINDOW, complete)])
            if len(window) == _RELEASE_WINDOW:
                if window in self._shingles:
                    break
            elif window in self._prefixes:
                # Incomplete window that could still grow into a match: wait.
                break
            index += 1
        self._checked_words = index
        # Safe to release up to the start of the word at `index`.  If that word
        # is the trailing partial one, hold it too — its start is not a safe
        # boundary because cutting it mid-word is neither useful nor necessary.
        if index < len(spans):
            return spans[index][0]
        return len(self._accumulated)

    def flush(self) -> str:
        """Release the held tail, or ``""`` when the answer was blocked."""
        if self._blocked.blocked:
            return ""
        verdict = self.inspect(self._accumulated)
        if verdict.blocked:
            self._blocked = verdict
            logger.warning(
                "answer blocked at completion: %s",
                json.dumps(verdict.as_log_fields(), sort_keys=True),
            )
            return ""
        tail = self._accumulated[self._emit_pos :]
        self._emit_pos = len(self._accumulated)
        return tail

    def sanitize(self, text: str) -> str:
        """Return *text*, or the localized notice when it is a disclosure.

        Used for the answer that is *persisted* and reported in the turn's
        result, so a blocked candidate never becomes a stored assistant message
        even if it reached the guard only after streaming.
        """
        verdict = self.inspect(text)
        if not verdict.blocked:
            return text
        if not self._blocked.blocked:
            self._blocked = verdict
            logger.warning(
                "answer replaced after completion: %s",
                json.dumps(verdict.as_log_fields(), sort_keys=True),
            )
        return replacement_notice(self.language)


_CJK_RE = re.compile(
    r"[\u4e00-\u9fff\u3400-\u4dbf"
    r"\u3040-\u309f\u30a0-\u30ff"
    r"\uac00-\ud7af"
    r"\u3000-\u303f"
    r"\uff00-\uffef]"
)


def _word_spans(text: str) -> list[tuple[int, int]]:
    """Character spans of the whitespace-delimited words in *text*.

    CJK characters (Han, Hiragana, Katakana, Hangul, full-width forms) are
    treated as individual words so that scripts without spaces still progress
    through the prefix walk.  Without this a CJK sentence is one unbounded
    word and the holdback stalls until flush.
    """
    spans: list[tuple[int, int]] = []
    index = 0
    while index < len(text):
        if text[index].isspace():
            index += 1
            continue
        if _CJK_RE.match(text[index]):
            spans.append((index, index + 1))
            index += 1
            continue
        start = index
        while index < len(text) and not text[index].isspace() and not _CJK_RE.match(text[index]):
            index += 1
        spans.append((start, index))
    return spans


def _normalize_token(token: str) -> str:
    return normalize_for_intent(token)


def _normalized_tokens(text: str) -> list[str]:
    """The token sequence detection and release both work on.

    One tokenizer for both, so a position the release rule cleared is a
    position the inspector would also have cleared.
    """
    return [
        _normalize_token(text[start:end])
        for start, end in _word_spans(text)
        if _normalize_token(text[start:end])
    ]


def protected_corpus(
    system_prompt: str,
    tool_schemas: Sequence[dict[str, Any]] | None = None,
) -> list[str]:
    """The texts whose reproduction counts as a disclosure for this turn.

    Only *application* material: the assembled system prompt, split at the
    assembler's own block separator, plus the tool schemas actually sent. User
    attachments, source manifests and conversation text are deliberately absent
    — quoting the learner's own material is not a disclosure.
    """
    corpus: list[str] = [
        part.strip() for part in (system_prompt or "").split("\n\n---\n\n") if part.strip()
    ]
    for schema in tool_schemas or ():
        try:
            corpus.append(json.dumps(schema, ensure_ascii=False, sort_keys=True))
        except (TypeError, ValueError):  # pragma: no cover - defensive
            continue
    return corpus


def build_turn_guard(
    *,
    system_prompt: str,
    tool_schemas: Sequence[dict[str, Any]] | None,
    language: str,
) -> AnswerGuard:
    """Guard for one turn, built from what that turn actually sent."""
    return AnswerGuard(
        protected=protected_corpus(system_prompt, tool_schemas),
        language=language,
    )


__all__ = [
    "AnswerGuard",
    "GuardVerdict",
    "MIN_MATCH_CHARS",
    "MIN_SHINGLE_RUN",
    "SHINGLE_WORDS",
    "build_turn_guard",
    "protected_corpus",
    "replacement_notice",
]
