"""The Phase 4.12.12 mixed-language corpus: five synthetic sentences.

This is a *different* corpus from :mod:`deeptutor.services.narration.corpus`. The
twenty-sentence corpus answers "which Persian voice ships?" by attacking
pronunciation broadly — decimals, dates, clock times, mathematics, abbreviations.
This one answers two narrower questions the owner raised after listening:

1. does a Latin-script technical term inside Persian grammar survive contact with
   the voice, and
2. does the same sentence read better when the term is spoken by an English voice
   instead?

Five sentences is enough for that because each one isolates a different shape of
the problem: a glossed English term after its Persian equivalent (A), a
Persian-only control with Persian digits (B), three short terms in one line (C),
an embedded term in an imperative instruction (D), and a two-word Latin phrase
written as words rather than symbols (E). B is the control: it must not split at
all, so a change in its audio can only be the provider or the model, never the
segmentation.

Rules this corpus keeps, the same two as the other one:

* **Synthetic.** No person, book, learner or customer appears in it. There is no
  personal data to leak because there is no person in it.
* **Fixed.** The text does not change between runs, so every variant of the
  comparison speaks the identical sentence and a difference in the audio is a
  difference in the voice.
* **Verbatim.** The text is copied exactly as the owner wrote it, including the
  zero-width non-joiner inside Persian words. Normalising it away would change the
  word, so nothing here rewrites the strings — the integrity check only reads them.

The literal text of every case is asserted again in
``tests/services/test_narration_mixed_language.py``, so an accidental edit fails a
test instead of quietly changing what the owner listens to.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from deeptutor.services.narration import codemix

#: Upper bound for one case. A longer line makes a listening comparison unwieldy
#: and would push a single request towards the adapter's own limits.
MAX_CASE_CHARS = 400

#: The locale the Persian spans are spoken in. English spans are spoken in the
#: locale :mod:`deeptutor.services.narration.codemix` records for Latin script.
PERSIAN_LOCALE = "fa-IR"


@dataclass(frozen=True, slots=True)
class Case:
    """One comparison sentence."""

    case_id: str
    title: str
    text: str
    probes: str
    #: True when the sentence is expected to contain English technical terms. B is
    #: the control and is deliberately False.
    expects_latin: bool

    @property
    def characters(self) -> int:
        """Characters that will be sent, counted after whitespace normalisation."""

        return len(" ".join(self.text.split()))

    @property
    def spans(self) -> tuple[codemix.Span, ...]:
        return codemix.spans(self.text)

    @property
    def latin_terms(self) -> tuple[str, ...]:
        return codemix.latin_terms(self.text)

    @property
    def is_mixed(self) -> bool:
        return not codemix.is_monolingual(self.text)

    def as_dict(self) -> dict[str, object]:
        return {
            "case_id": self.case_id,
            "title": self.title,
            "text": self.text,
            "characters": self.characters,
            "expects_latin": self.expects_latin,
            "mixed": self.is_mixed,
            "latin_terms": list(self.latin_terms),
            "spans": [span.as_dict() for span in self.spans],
        }


#: The five cases, in report order.
CASES: tuple[Case, ...] = (
    Case(
        case_id="A",
        title="Persian with an English technical term",
        text="الگوریتم جستجوی دودویی یا Binary Search، هر بار فضای جستجو را نصف می‌کند.",
        probes="An English term glossed after its Persian equivalent, mid-sentence.",
        expects_latin=True,
    ),
    Case(
        case_id="B",
        title="Persian-only control with numbers",
        text="اگر ۱۲۵ گرم شکر را بین ۵ نفر تقسیم کنیم، به هر نفر ۲۵ گرم می‌رسد.",
        probes=(
            "Persian digits and no Latin script at all — the control. It must not "
            "split, so its audio can only differ by provider or model."
        ),
        expects_latin=False,
    ),
    Case(
        case_id="C",
        title="Persian with common technical terms",
        text="در Flutter، مقدار را از API دریافت می‌کنیم و نتیجه را در قالب JSON نمایش می‌دهیم.",
        probes="Three single-token Latin names in one sentence, with an Arabic comma.",
        expects_latin=True,
    ),
    Case(
        case_id="D",
        title="English phrase embedded in a Persian instruction",
        text="برای پیدا کردن مقدار، ابتدا Binary Search را اجرا کن؛ سپس نتیجه را از API دریافت کن.",
        probes="A two-word English term inside an imperative sentence with a semicolon.",
        expects_latin=True,
    ),
    Case(
        case_id="E",
        title="A second technical-English pronunciation control",
        text="در این مثال، Big O یا O of n، پیچیدگی زمانی الگوریتم را توصیف می‌کند.",
        probes="Latin words written as words rather than notation, with a Latin 'O'.",
        expects_latin=True,
    ),
)

#: Every case keyed by id, for lookup by the runner and the page.
BY_ID: dict[str, Case] = {case.case_id: case for case in CASES}

#: Patterns that would indicate something private crept into the corpus.
_FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("an email address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("a phone number", re.compile(r"(?<!\d)(?:\+?\d[\d\s\-]{8,}\d)(?!\d)")),
    ("a URL", re.compile(r"https?://", re.IGNORECASE)),
)


class CorpusIntegrityError(AssertionError):
    """The corpus was edited into something it must not be."""


def case(case_id: str) -> Case:
    """One case by id. Raises :class:`CorpusIntegrityError` for an unknown id."""

    found = BY_ID.get(str(case_id or "").strip().upper())
    if found is None:
        raise CorpusIntegrityError(
            f"{case_id!r} is not one of the {len(CASES)} cases in this corpus."
        )
    return found


def iter_cases() -> tuple[Case, ...]:
    return CASES


def total_characters() -> int:
    return sum(item.characters for item in CASES)


def joined_text(separator: str = " ") -> str:
    return separator.join(item.text for item in CASES)


def check_integrity() -> dict[str, object]:
    """Validate the corpus; raise :class:`CorpusIntegrityError` on any problem.

    Returns a small report so a run can record what it used. The check verifies
    the *contract* — shape, size, script expectations, privacy markers — and never
    rewrites a case, so it cannot be the thing that changes the text.
    """

    expected_ids = tuple("ABCDE")
    ids = tuple(item.case_id for item in CASES)
    if ids != expected_ids:
        raise CorpusIntegrityError(
            f"The corpus must contain cases {expected_ids}, not {ids}."
        )
    if len(BY_ID) != len(CASES):
        raise CorpusIntegrityError("Two cases share an identifier.")

    mixed = 0
    for item in CASES:
        text = " ".join(item.text.split())
        if not text:
            raise CorpusIntegrityError(f"Case {item.case_id} is empty.")
        if len(text) > MAX_CASE_CHARS:
            raise CorpusIntegrityError(f"Case {item.case_id} is too long to review.")
        for label, pattern in _FORBIDDEN_PATTERNS:
            if pattern.search(item.text):
                raise CorpusIntegrityError(
                    f"Case {item.case_id} appears to contain {label}; the corpus must "
                    "stay synthetic."
                )
        # The split is part of the contract: a case that cannot be segmented is not
        # usable by the segmented variant at all, so it fails here rather than at
        # request time.
        spans = item.spans
        if "".join(span.text for span in spans) != item.text:
            raise CorpusIntegrityError(
                f"Case {item.case_id} does not survive segmentation unchanged."
            )
        has_latin = any(span.script == codemix.LATIN for span in spans)
        if has_latin != item.expects_latin:
            raise CorpusIntegrityError(
                f"Case {item.case_id} was recorded as "
                f"{'containing' if item.expects_latin else 'not containing'} Latin "
                f"script, but the split disagrees."
            )
        if not any(span.script == codemix.ARABIC for span in spans):
            raise CorpusIntegrityError(
                f"Case {item.case_id} has no Persian span, so the Persian voice would "
                "never be exercised."
            )
        if item.expects_latin:
            mixed += 1

    if mixed != len(CASES) - 1:
        raise CorpusIntegrityError(
            "Exactly one case is expected to be the Persian-only control."
        )
    control = next((item for item in CASES if not item.expects_latin), None)
    if control is None or control.is_mixed:
        raise CorpusIntegrityError("The control case splits, so it is not a control.")

    return {
        "cases": len(CASES),
        "case_ids": list(ids),
        "characters": total_characters(),
        "mixed_cases": mixed,
        "control_case": control.case_id if control else "",
        "longest_case": max(item.characters for item in CASES),
        "latin_terms": sorted({term for item in CASES for term in item.latin_terms}),
        "segmentation_version": codemix.SEGMENTATION_VERSION,
    }


def span_plan() -> list[dict[str, object]]:
    """Every case's split as data, for a manifest or a comparison page."""

    return [item.as_dict() for item in CASES]


__all__ = [
    "BY_ID",
    "CASES",
    "MAX_CASE_CHARS",
    "PERSIAN_LOCALE",
    "Case",
    "CorpusIntegrityError",
    "case",
    "check_integrity",
    "iter_cases",
    "joined_text",
    "span_plan",
    "total_characters",
]
