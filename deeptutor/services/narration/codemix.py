"""Which language is each span of a mixed-script sentence spoken in?

A Persian lesson does not stay inside one script. A line like
«الگوریتم جستجوی دودویی یا Binary Search، ...» is Persian grammar with an English
technical term inside it, and a single Persian voice asked to read the whole line
pronounces the English term in Persian phonetics — the owner's second reported
weakness. Splitting the line is the only way to *ask* for each part in the
language it belongs to, and a split is only usable if it is deterministic, exact
and reviewable, because the audio that comes back is judged against the text that
went out.

Three rules shape this module.

* **Exactly the original text.** Concatenating the spans returns the input
  character-for-character. Nothing is dropped, normalised, reordered or invented,
  so every variant of the comparison speaks the same sentence and a difference in
  the audio is a difference in the voice, not in the words.
* **Script decides, position does not.** A run is Persian because its characters
  are Arabic-script and English because they are Latin — never because of where it
  sits, how long it is or what it looks like. The same text therefore always
  splits the same way, and a reviewer can check the split by eye.
* **Neutral runs join a neighbour, and an unknown script fails closed.**
  Whitespace, punctuation, digits and the zero-width joiners belong to no script;
  they attach to the preceding run, or to the following one when they open the
  sentence, so a term keeps its trailing punctuation (and its pause) while a
  leading `(` does not become a one-character utterance. A letter in a script this
  product does not narrate is **not** quietly absorbed into the nearest span: it
  raises, because guessing there would send text to a voice that cannot read it.

Nothing here performs I/O or reads the environment; it is a pure function of the
text it is given.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

#: The two scripts this product narrates in, plus the "no script" bucket.
ARABIC = "arabic"
LATIN = "latin"
NEUTRAL = "neutral"
OTHER = "other"

#: The locale each script is spoken in. Recorded here rather than passed in, so
#: the split and the voice lookup cannot disagree about what language a span is.
SCRIPT_LOCALES: dict[str, str] = {
    ARABIC: "fa-IR",
    LATIN: "en-US",
}

#: Which script wins when a sentence gives no script evidence at all (for
#: instance a line of bare digits). Persian, because that is the lesson language
#: this split exists to serve.
DEFAULT_SCRIPT = ARABIC

#: Zero-width joiners. They are `Cf` (format) characters with no script name, and
#: in Persian they sit *inside* a word — «می‌کند» is one word — so they must not
#: break a run or start one.
_JOINERS = frozenset({"\u200c", "\u200d", "\ufeff"})


class SegmentationError(ValueError):
    """The text could not be split without guessing at its language."""


@dataclass(frozen=True, slots=True)
class Span:
    """One script run of a sentence, with the language it must be spoken in."""

    index: int
    script: str
    text: str

    @property
    def locale(self) -> str:
        return SCRIPT_LOCALES.get(self.script, "")

    @property
    def characters(self) -> int:
        """Characters that will actually be spoken (whitespace stripped)."""

        return len(self.text.strip())

    def as_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "script": self.script,
            "locale": self.locale,
            "text": self.text,
            "characters": self.characters,
        }


def classify_char(char: str) -> str:
    """Which script one character belongs to.

    Letters are attributed by Unicode name, so a Latin letter with a diacritic is
    still Latin and an Arabic combining mark (a harakat, category ``Mn``) stays
    with the letter it modifies instead of splitting the word. Everything else —
    whitespace, digits, punctuation, symbols — is :data:`NEUTRAL`.
    """

    if char in _JOINERS:
        return NEUTRAL
    category = unicodedata.category(char)
    if category[0] != "L" and category != "Mn":
        return NEUTRAL
    name = unicodedata.name(char, "")
    if name.startswith("ARABIC"):
        return ARABIC
    if name.startswith("LATIN"):
        return LATIN
    return OTHER


def _runs(text: str) -> list[tuple[str, str]]:
    """Maximal same-script runs, in order, covering ``text`` exactly."""

    runs: list[tuple[str, str]] = []
    for char in text:
        script = classify_char(char)
        if runs and runs[-1][0] == script:
            runs[-1] = (script, runs[-1][1] + char)
        else:
            runs.append((script, char))
    return runs


def spans(text: str) -> tuple[Span, ...]:
    """Split ``text`` into spoken spans, in order, covering it exactly.

    Raises :class:`SegmentationError` when the text contains a letter in a script
    this product does not narrate, or when the fold reconstructed something other
    than the input. The second check is defensive: it can only fire if this
    module is edited into losing text, which is precisely the mistake that would
    go unnoticed in a listening test.
    """

    raw = str(text or "")
    if not raw.strip():
        raise SegmentationError("There is no text to split.")

    runs = _runs(raw)
    unsupported = "".join(chunk for script, chunk in runs if script == OTHER)
    if unsupported:
        raise SegmentationError(
            "The text contains "
            + repr(unsupported)
            + ", which is neither Persian nor English text; no span was assigned to a "
            "voice that cannot read it."
        )

    # Step one: absorb every neutral run into a neighbour. Trailing punctuation
    # and the space around it stay with the run that precedes them, which is what
    # puts the switch pause on the correct side of the language boundary, and a
    # neutral run that opens the sentence waits for the first spoken one.
    absorbed: list[list[str]] = []
    pending = ""
    for script, chunk in runs:
        if script == NEUTRAL:
            if absorbed:
                absorbed[-1][1] += chunk
            else:
                pending += chunk
            continue
        absorbed.append([script, pending + chunk])
        pending = ""
    if pending:
        if absorbed:
            absorbed[-1][1] += pending
        else:
            # The text is neutral throughout (bare digits, say); it is attributed
            # to the lesson language rather than to no voice at all.
            absorbed.append([DEFAULT_SCRIPT, pending])

    # Step two: join the atoms that ended up in the same language. This is what
    # makes "Binary Search" one English span rather than two, and what keeps a
    # Persian-only sentence one span rather than one per word — a split that ran
    # per word would turn one sentence into dozens of billable requests and a
    # stream of unnatural pauses.
    merged: list[list[str]] = []
    for script, chunk in absorbed:
        if merged and merged[-1][0] == script:
            merged[-1][1] += chunk
        else:
            merged.append([script, chunk])

    spans_out = tuple(
        Span(index=index, script=script, text=chunk)
        for index, (script, chunk) in enumerate(merged)
    )

    rebuilt = "".join(span.text for span in spans_out)
    if rebuilt != raw:
        raise SegmentationError(
            "The split did not reproduce the input text; no audio will be requested "
            "for a sentence that was altered in the process."
        )
    return spans_out


def is_monolingual(text: str) -> bool:
    """Whether every spoken span is in one language (nothing to switch between)."""

    return len({span.script for span in spans(text)}) <= 1


def latin_terms(text: str) -> tuple[str, ...]:
    """The English spans of a sentence, whitespace-trimmed, in order."""

    return tuple(
        span.text.strip() for span in spans(text) if span.script == LATIN and span.text.strip()
    )


def persian_terms(text: str) -> tuple[str, ...]:
    """The Persian spans of a sentence, whitespace-trimmed, in order."""

    return tuple(
        span.text.strip() for span in spans(text) if span.script == ARABIC and span.text.strip()
    )


def span_summary(text: str) -> list[dict[str, object]]:
    """The split as plain data, for a manifest or a comparison page."""

    return [span.as_dict() for span in spans(text)]


#: Bumped when the folding rules change. A manifest records it, so a comparison
#: produced under older rules is never read as one produced under these.
SEGMENTATION_VERSION = "codemix.v1"

_LOCALE_ID = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


def locale_is_supported(locale: str) -> bool:
    """Whether a locale is one this split can name."""

    text = str(locale or "")
    return bool(_LOCALE_ID.match(text)) and text in frozenset(SCRIPT_LOCALES.values())


__all__ = [
    "ARABIC",
    "DEFAULT_SCRIPT",
    "LATIN",
    "NEUTRAL",
    "OTHER",
    "SCRIPT_LOCALES",
    "SEGMENTATION_VERSION",
    "SegmentationError",
    "Span",
    "classify_char",
    "is_monolingual",
    "latin_terms",
    "locale_is_supported",
    "persian_terms",
    "span_summary",
    "spans",
]
