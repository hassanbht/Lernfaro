"""The fixed Persian voice-evaluation corpus.

Twenty synthetic sentences that exercise the places a Persian TTS voice usually
breaks: decimals read with the Persian separator, a date in the Solar Hijri
calendar, a clock time, spoken mathematics, Latin acronyms inside Persian
grammar, parentheses, an abbreviation, and two longer explanations where
prosody has room to fail.

Rules this corpus keeps:

* **Synthetic.** Nobody's lesson, book, name or record appears here. There is no
  personal data to leak because there is no person in it.
* **Fixed.** The list does not change between runs, so two voices are compared
  on identical input and a regression is visible.
* **Categorised.** Each sentence names the behaviour it probes, so the human
  review can be reported per behaviour rather than as one vague impression.

The corpus is data, not a fixture: the pilot script and the tests both import
it, so there is exactly one definition of "the twenty sentences".
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterator

#: Categories, in the order they are reported.
CATEGORIES: tuple[str, ...] = (
    "instruction",
    "terminology",
    "numbers",
    "decimals",
    "date",
    "time",
    "mathematics",
    "latin",
    "punctuation",
    "abbreviation",
    "explanation",
)

#: Upper bound for one sentence. The real-time endpoint allows more, but a
#: longer line makes a listening comparison unwieldy.
MAX_SENTENCE_CHARS = 400

#: A BCP-47-shaped language tag. Deliberately loose: the corpus needs to catch a
#: mistyped sample key, not to be the authority on language subtags.
_LOCALE_ID = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


@dataclass(frozen=True, slots=True)
class Sentence:
    """One evaluation sentence."""

    sentence_id: str
    category: str
    text: str
    probes: str

    @property
    def characters(self) -> int:
        return len(" ".join(self.text.split()))


SENTENCES: tuple[Sentence, ...] = (
    Sentence(
        "fa-01",
        "instruction",
        "در این درس، مفهوم کسر را با یک مثال ساده بررسی می‌کنیم.",
        "Ordinary instructional Persian; the baseline the others are judged against.",
    ),
    Sentence(
        "fa-02",
        "instruction",
        "ابتدا شکل را به قسمت‌های مساوی تقسیم کنید، سپس تعداد قسمت‌های رنگ‌شده را بشمارید.",
        "An imperative instruction with two clauses and a comma pause.",
    ),
    Sentence(
        "fa-03",
        "terminology",
        "مخرج، تعداد کل قسمت‌های مساوی را نشان می‌دهد و صورت، تعداد قسمت‌های انتخاب‌شده را.",
        "Subject-specific vocabulary: مخرج and صورت.",
    ),
    Sentence(
        "fa-04",
        "terminology",
        "برای مقایسهٔ دو کسر با مخرج‌های نابرابر، ابتدا آن‌ها را هم‌مخرج می‌کنیم.",
        "An ezafe construction and a compound verb.",
    ),
    Sentence(
        "fa-05",
        "numbers",
        "عدد سه و نیم را می‌توان به صورت کسر هفت دوم نوشت.",
        "A mixed number spoken as words, not digits.",
    ),
    Sentence(
        "fa-06",
        "decimals",
        "نقطهٔ اعشار در عدد ۰٫۲۵ یعنی بیست و پنج صدم.",
        "A Persian decimal separator and Persian digits.",
    ),
    Sentence(
        "fa-07",
        "numbers",
        "اگر ۱۲۵ گرم شکر را بین ۵ نفر تقسیم کنیم، به هر نفر ۲۵ گرم می‌رسد.",
        "Digits inside a sentence, with a conditional clause.",
    ),
    Sentence(
        "fa-08",
        "date",
        "این آزمایش در تاریخ ۱۴۰۵/۰۳/۱۲ انجام شد.",
        "A Solar Hijri date with slashes; should not be read as a fraction.",
    ),
    Sentence(
        "fa-09",
        "time",
        "کلاس از ساعت ۸:۳۰ آغاز می‌شود و تا ساعت ۱۰:۱۵ ادامه دارد.",
        "Two clock times with a colon.",
    ),
    Sentence(
        "fa-10",
        "mathematics",
        "مساحت دایره برابر است با پی ضربدر شعاع به توان دو.",
        "A formula spoken in Persian words.",
    ),
    Sentence(
        "fa-11",
        "mathematics",
        "حاصل دو سوم به‌علاوهٔ یک چهارم، یازده دوازدهم است.",
        "Fraction arithmetic spoken as a sentence.",
    ),
    Sentence(
        "fa-12",
        "mathematics",
        "برای محاسبهٔ محیط مربع، اندازهٔ یک ضلع را در چهار ضرب می‌کنیم.",
        "A procedure described in prose rather than symbols.",
    ),
    Sentence(
        "fa-13",
        "latin",
        "فرمت تصویر را با کدک VP9 و صدای Opus در ظرف WebM ذخیره می‌کنیم.",
        "Latin technical names inside Persian grammar.",
    ),
    Sentence(
        "fa-14",
        "latin",
        "الگوریتم جستجوی دودویی یا Binary Search، هر بار فضای جستجو را نصف می‌کند.",
        "An English term glossed after its Persian equivalent.",
    ),
    Sentence(
        "fa-15",
        "latin",
        "واحد اندازه‌گیری حافظه، مگابایت یا MB است.",
        "A two-letter acronym at the end of a clause.",
    ),
    Sentence(
        "fa-16",
        "punctuation",
        "چگالی آب (یک گرم بر سانتی‌متر مکعب) در محاسبات استفاده می‌شود.",
        "A parenthetical aside; tests whether the pause is audible.",
    ),
    Sentence(
        "fa-17",
        "punctuation",
        "سه مرحله داریم: اول مشاهده، دوم فرضیه، و سوم آزمایش.",
        "A colon and a list separated by commas.",
    ),
    Sentence(
        "fa-18",
        "abbreviation",
        "برای نمونه، به‌طور مثال (مثلاً) یک کسر ساده را در نظر بگیرید.",
        "An abbreviation in parentheses after its expanded form.",
    ),
    Sentence(
        "fa-19",
        "explanation",
        "وقتی دو کسر را جمع می‌کنیم، اگر مخرج‌ها یکی باشند تنها صورت‌ها را جمع می‌کنیم؛ "
        "اما اگر مخرج‌ها متفاوت باشند، ابتدا کوچک‌ترین مضرب مشترک را پیدا می‌کنیم، "
        "هر دو کسر را به آن مخرج می‌بریم و سپس صورت‌ها را با هم جمع می‌کنیم.",
        "A longer explanation with a semicolon and three dependent clauses.",
    ),
    Sentence(
        "fa-20",
        "explanation",
        "در چرخهٔ آب، نور خورشید آب دریاها را تبخیر می‌کند، بخار بالا می‌رود و سرد می‌شود، "
        "قطره‌های ریز ابر می‌سازند و در نهایت باران یا برف به زمین برمی‌گردد.",
        "A process explanation in one long sentence; tests sustained prosody.",
    ),
)

#: Three short samples per additional narration locale.
#:
#: The Persian corpus answers "which Persian voice ships?" and needs twenty
#: adversarial sentences. These samples answer a smaller question — "does the
#: recorded default voice for this locale exist on this resource, and does it
#: come back as audio?" — so three plain sentences each are enough, and they
#: keep the comparison inside the pilot's spending ceiling.
#:
#: Each sample is domain text of the kind a lesson would actually narrate, so a
#: listener also hears whether the voice can read a number and a unit. None of it
#: comes from a book, a learner, or a customer.
LOCALE_SAMPLES: dict[str, tuple[Sentence, ...]] = {
    "de-AT": (
        Sentence(
            "de-at-01",
            "instruction",
            "In dieser Lektion teilen wir eine Strecke in gleich große Abschnitte.",
            "Plain Austrian German instruction; the baseline for this locale.",
        ),
        Sentence(
            "de-at-02",
            "numbers",
            "Der Bruch drei Viertel bedeutet drei von vier gleich großen Teilen.",
            "A fraction spoken as words.",
        ),
        Sentence(
            "de-at-03",
            "latin",
            "Die Geschwindigkeit wird in Meter pro Sekunde gemessen, also in m pro s.",
            "A unit with a Latin abbreviation at the end.",
        ),
    ),
    "en-US": (
        Sentence(
            "en-us-01",
            "instruction",
            "In this lesson we divide a line into equal parts.",
            "Plain American English instruction; the baseline for this locale.",
        ),
        Sentence(
            "en-us-02",
            "numbers",
            "The fraction three quarters means three of four equal parts.",
            "A fraction spoken as words.",
        ),
        Sentence(
            "en-us-03",
            "latin",
            "Speed is measured in meters per second, written as m per s.",
            "A unit with a Latin abbreviation at the end.",
        ),
    ),
}

#: Every sentence this module defines, keyed by id, for the comparison page.
ALL_SENTENCES: dict[str, Sentence] = {
    **{sentence.sentence_id: sentence for sentence in SENTENCES},
    **{
        sentence.sentence_id: sentence
        for samples in LOCALE_SAMPLES.values()
        for sentence in samples
    },
}

#: Patterns that would indicate real personal data crept into the corpus.
_FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("an email address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("a phone number", re.compile(r"(?<!\d)(?:\+?\d[\d\s\-]{8,}\d)(?!\d)")),
    ("a URL", re.compile(r"https?://", re.IGNORECASE)),
)


class CorpusIntegrityError(AssertionError):
    """The corpus was edited into something it must not be."""


def iter_sentences() -> Iterator[Sentence]:
    return iter(SENTENCES)


def total_characters() -> int:
    return sum(sentence.characters for sentence in SENTENCES)


def sample_characters(locale: str) -> int:
    """Characters the locale samples for one locale would send."""

    return sum(sentence.characters for sentence in LOCALE_SAMPLES.get(locale, ()))


def check_sample_integrity() -> dict[str, object]:
    """Validate the per-locale samples; raise on any problem.

    Kept separate from :func:`check_integrity` because the Persian corpus has a
    stricter contract (exactly twenty sentences, every category present) that
    would be meaningless for three samples.
    """

    report: dict[str, object] = {}
    for locale, samples in LOCALE_SAMPLES.items():
        if len(samples) != 3:
            raise CorpusIntegrityError(
                f"{locale} must have three samples, not {len(samples)}."
            )
        ids = [sentence.sentence_id for sentence in samples]
        if len(set(ids)) != len(ids):
            raise CorpusIntegrityError(f"{locale} has two samples with the same id.")
        for sentence in samples:
            text = " ".join(sentence.text.split())
            if not text:
                raise CorpusIntegrityError(f"{sentence.sentence_id} is empty.")
            if len(text) > MAX_SENTENCE_CHARS:
                raise CorpusIntegrityError(f"{sentence.sentence_id} is too long to review.")
            for label, pattern in _FORBIDDEN_PATTERNS:
                if pattern.search(text):
                    raise CorpusIntegrityError(
                        f"{sentence.sentence_id} appears to contain {label}; "
                        "the samples must stay synthetic."
                    )
        if not _LOCALE_ID.match(locale):
            raise CorpusIntegrityError(f"{locale} is not a valid locale identifier.")
        report[locale] = {
            "samples": len(samples),
            "characters": sum(sentence.characters for sentence in samples),
        }
    return report


def check_integrity() -> dict[str, object]:
    """Validate the corpus; raise :class:`CorpusIntegrityError` on any problem.

    Returns a small report so a pilot run can record what it used.
    """

    if len(SENTENCES) != 20:
        raise CorpusIntegrityError(f"The corpus must contain 20 sentences, not {len(SENTENCES)}.")
    ids = [sentence.sentence_id for sentence in SENTENCES]
    if len(set(ids)) != len(ids):
        raise CorpusIntegrityError("Two corpus sentences share an identifier.")
    present = {sentence.category for sentence in SENTENCES}
    missing = set(CATEGORIES) - present
    if missing:
        raise CorpusIntegrityError(f"The corpus is missing categories: {sorted(missing)}.")
    for sentence in SENTENCES:
        text = " ".join(sentence.text.split())
        if not text:
            raise CorpusIntegrityError(f"{sentence.sentence_id} is empty.")
        if len(text) > MAX_SENTENCE_CHARS:
            raise CorpusIntegrityError(f"{sentence.sentence_id} is too long to review.")
        if sentence.category not in CATEGORIES:
            raise CorpusIntegrityError(f"{sentence.sentence_id} has an unknown category.")
        for label, pattern in _FORBIDDEN_PATTERNS:
            if pattern.search(text):
                raise CorpusIntegrityError(
                    f"{sentence.sentence_id} appears to contain {label}; the corpus must stay synthetic."
                )
    explanations = [s for s in SENTENCES if s.category == "explanation"]
    if not explanations:
        raise CorpusIntegrityError("The corpus needs at least one longer explanation.")
    return {
        "sentences": len(SENTENCES),
        "categories": sorted(present),
        "characters": total_characters(),
        "longest_sentence": max(sentence.characters for sentence in SENTENCES),
        "has_latin_terms": any(sentence.category == "latin" for sentence in SENTENCES),
        "has_decimals": any(sentence.category == "decimals" for sentence in SENTENCES),
        "has_dates": any(sentence.category == "date" for sentence in SENTENCES),
    }


__all__ = [
    "ALL_SENTENCES",
    "CATEGORIES",
    "LOCALE_SAMPLES",
    "MAX_SENTENCE_CHARS",
    "SENTENCES",
    "CorpusIntegrityError",
    "Sentence",
    "check_integrity",
    "check_sample_integrity",
    "iter_sentences",
    "sample_characters",
    "total_characters",
]
