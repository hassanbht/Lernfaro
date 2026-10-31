"""Which voice speaks which language, in one place.

Before this module the answer lived in two half-answers: a tuple of Persian voice
identifiers in the Azure adapter, and an environment variable that had to be set
by hand. That worked for a one-language pilot and fails as soon as a lesson can be
in German or English, because "the voice for this text" has to be derivable from
the *text*, not from whatever an operator last exported.

Three rules shape the table below.

* **A default is a product decision, recorded once.** These are explicit,
  owner-approved voices chosen for locale compatibility and a female narration
  voice. They are *not* a claim about popularity: no verified public ranking of
  Azure voice usage exists, and none is implied here.
* **Lookup, never position.** A voice is found by a dictionary key. Nothing in
  this module returns ``tuple[0]``, so adding a voice to a list can never change
  which voice a lesson ships in.
* **Fail closed.** An unknown locale resolves to no voice, and a voice from a
  different language is refused rather than replaced by a nearby one. Mapping
  Austrian German onto standard German, or English onto Persian, would produce
  audio in a language the learner did not ask for — which is worse than silence,
  because it looks like success.

Nothing here performs I/O or reads the environment. The environment override is
resolved by :func:`~deeptutor.services.narration.azure_speech.selected_voice` and
passed in, so this module stays a pure function of its arguments.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

#: The owner-approved default voice per narration locale.
#:
#: ``en`` and ``en-US`` both resolve to the same American English voice on
#: purpose: a caller that says ``en`` has not expressed a regional preference, so
#: it gets the recorded default rather than a guess from a list of English voices.
#: ``de`` is deliberately *absent*. Standard German and Austrian German are
#: different locales with different voices, and no ``de-DE`` voice has been
#: chosen; conflating them would silently speak Austrian German to a learner who
#: asked for German. German narration therefore reports ``voiceNotSelected``
#: until someone records a ``de`` default.
DEFAULT_VOICES: dict[str, str] = {
    "fa-IR": "fa-IR-DilaraNeural",
    "de-AT": "de-AT-IngridNeural",
    "en": "en-US-JennyNeural",
    "en-US": "en-US-JennyNeural",
}

#: Why each default exists, for documentation and readiness output.
VOICE_RATIONALE: dict[str, str] = {
    "fa-IR-DilaraNeural": (
        "Explicitly selected by the owner as the Persian narrator. Pronunciation "
        "quality remains technically unassessed until the owner listens to the "
        "pilot samples."
    ),
    "de-AT-IngridNeural": (
        "Proposed Austrian German (de-AT) female default. Chosen for locale "
        "compatibility, not for measured popularity."
    ),
    "en-US-JennyNeural": (
        "Proposed American English (en-US) female default. Chosen for locale "
        "compatibility, not for measured popularity."
    ),
}

#: Locales a caller may ask for that have no voice yet, with the reason. These
#: fail closed instead of borrowing a neighbouring locale's voice.
UNMAPPED_LOCALES: dict[str, str] = {
    "de": (
        "Standard German (de) has no voice recorded. Austrian German "
        "(de-AT-IngridNeural) is a different locale and is not substituted."
    ),
}

#: Languages this product narrates lessons in. A voice outside these is not a
#: narration voice for this deployment, however valid it is to Azure.
SUPPORTED_LANGUAGES: tuple[str, ...] = ("fa", "de", "en")

#: ``fa-IR-DilaraNeural`` -> ``fa-IR``: the language tag is the voice's own name
#: prefix, so a voice can always be attributed to exactly one locale.
_VOICE_ID = re.compile(r"^(?P<locale>[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?)-[A-Za-z0-9]{2,32}Neural$")
_LOCALE_ID = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


class VoiceMappingError(ValueError):
    """A voice or locale that cannot be resolved without guessing."""


@dataclass(frozen=True, slots=True)
class VoiceSelection:
    """The answer to "which voice speaks this locale?", with its provenance."""

    locale: str
    voice: str = ""
    #: ``"default"`` (from the table), ``"override"`` (operator setting), or
    #: ``""`` when nothing was resolved.
    source: str = ""
    #: Stable reason code; ``""`` means resolved.
    reason_key: str = ""
    detail: str = ""

    @property
    def resolved(self) -> bool:
        return bool(self.voice)

    def as_dict(self) -> dict[str, object]:
        return {
            "locale": self.locale,
            "voice": self.voice,
            "source": self.source,
            "reason_key": self.reason_key,
            "resolved": self.resolved,
        }


def canonical_locale(locale: str) -> str:
    """``fa-ir`` / ``FA-IR`` -> ``fa-IR``; ``""`` for anything malformed.

    Case is normalised because environment variables and HTTP headers disagree
    about it, while Azure's voice list does not.
    """

    raw = str(locale or "").strip()
    if not _LOCALE_ID.match(raw.lower()):
        return ""
    parts = raw.split("-")
    return "-".join([parts[0].lower(), *[part.upper() for part in parts[1:]]])


def locale_of_voice(voice: str) -> str:
    """The locale a voice identifier belongs to, or ``""`` if it is not a voice."""

    match = _VOICE_ID.match(str(voice or "").strip())
    if not match:
        return ""
    return canonical_locale(match.group("locale"))


def has_default(locale: str) -> bool:
    return canonical_locale(locale) in DEFAULT_VOICES


def default_voice(locale: str) -> str:
    """The recorded default voice for a locale; ``""`` when none is recorded."""

    return DEFAULT_VOICES.get(canonical_locale(locale), "")


def resolve(locale: str, *, override: str = "") -> VoiceSelection:
    """Resolve the voice for one locale, or explain why nothing was resolved.

    ``override`` is an operator setting (from the environment). It is honoured
    only when it belongs to the locale being spoken: an English voice configured
    globally must not become the Persian narrator, and that refusal is reported
    rather than silently substituted with the Persian default — a wrong setting
    that appears to work is the failure mode this function exists to prevent.
    """

    canonical = canonical_locale(locale)
    if not canonical:
        return VoiceSelection(
            locale=str(locale or ""),
            reason_key="voiceNotSelected",
            detail="The narration locale is not a valid language tag.",
        )

    requested = str(override or "").strip()
    if requested:
        voice_locale = locale_of_voice(requested)
        if not voice_locale:
            return VoiceSelection(
                locale=canonical,
                reason_key="voiceNotSelected",
                detail="The configured voice is not a valid Azure neural voice identifier.",
            )
        if not _same_language(voice_locale, canonical):
            return VoiceSelection(
                locale=canonical,
                reason_key="voiceNotSelected",
                detail=(
                    f"The configured voice {requested} speaks {voice_locale}, not {canonical}."
                ),
            )
        return VoiceSelection(locale=canonical, voice=requested, source="override")

    recorded = DEFAULT_VOICES.get(canonical, "")
    if recorded:
        return VoiceSelection(locale=canonical, voice=recorded, source="default")

    return VoiceSelection(
        locale=canonical,
        reason_key="voiceNotSelected",
        detail=UNMAPPED_LOCALES.get(
            canonical,
            f"No voice has been recorded for {canonical}.",
        ),
    )


def _same_language(voice_locale: str, requested_locale: str) -> bool:
    """Whether a voice may speak a requested locale.

    Exact match, plus the one deliberate alias: ``en`` is the unspecified
    English locale and the recorded English voice is American. ``de`` and
    ``de-AT`` are *not* aliases of each other.
    """

    if voice_locale == requested_locale:
        return True
    if requested_locale == "en" and voice_locale.startswith("en-"):
        return True
    return False


def voice_matches_locale(locale: str, voice: str) -> bool:
    """Whether this adapter should ask Azure for this voice in this locale."""

    voice_locale = locale_of_voice(voice)
    if not voice_locale:
        return False
    canonical = canonical_locale(locale)
    return bool(canonical) and _same_language(voice_locale, canonical)


def known_voices() -> tuple[str, ...]:
    """Every voice this deployment has recorded, in a stable order."""

    seen: list[str] = []
    for locale in sorted(DEFAULT_VOICES):
        voice = DEFAULT_VOICES[locale]
        if voice not in seen:
            seen.append(voice)
    return tuple(seen)


def table() -> list[dict[str, str]]:
    """The mapping as data, for readiness output and documentation."""

    return [
        {
            "locale": locale,
            "voice": voice,
            "rationale": VOICE_RATIONALE.get(voice, ""),
        }
        for locale, voice in sorted(DEFAULT_VOICES.items())
    ]


def unresolved_locales(locales: list[str] | tuple[str, ...]) -> list[dict[str, str]]:
    """Which of these locales have no voice, and why. Used by readiness."""

    problems: list[dict[str, str]] = []
    for locale in locales:
        selection = resolve(locale)
        if not selection.resolved:
            problems.append(
                {
                    "locale": selection.locale,
                    "reason_key": selection.reason_key,
                    "detail": selection.detail,
                }
            )
    return problems


__all__ = [
    "DEFAULT_VOICES",
    "UNMAPPED_LOCALES",
    "VOICE_RATIONALE",
    "VoiceMappingError",
    "VoiceSelection",
    "canonical_locale",
    "default_voice",
    "has_default",
    "known_voices",
    "locale_of_voice",
    "resolve",
    "table",
    "unresolved_locales",
    "voice_matches_locale",
]
