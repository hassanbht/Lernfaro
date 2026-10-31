"""Persian (fa-IR) and Austrian German (de-AT) are wired through every seam.

Mirrors ``test_german_locale.py``: each assertion pins one of the places that
independently decide which interface languages exist, so dropping a locale from
any of them fails here instead of silently serving English.

Persian is additionally checked for *actual* translation: the catalog must not
be a copy of the English one, because a seeded copy passes every key-count
check while rendering an English UI.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from deeptutor.api.routers import settings as settings_router
from deeptutor.core.response_languages import (
    SUPPORTED_RESPONSE_LANGUAGES,
    validate_reply_language_override,
)
from deeptutor.services.prompt.language import language_directive, language_label
from deeptutor.services.settings.interface_settings import _normalize_language

WEB = pathlib.Path(__file__).resolve().parents[2] / "web"

PERSIAN = re.compile(r"[\u0600-\u06FF]")
PLACEHOLDER = re.compile(r"\{\{[^}]+\}\}")


def _catalog(locale: str) -> dict[str, str]:
    return json.loads((WEB / f"locales/{locale}/app.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("raw", ["fa", "FA", " fa ", "fa-IR", "fa_IR", "persian", "Farsi"])
def test_normalizer_accepts_persian_spellings(raw: str) -> None:
    assert _normalize_language(raw) == "fa-IR"


@pytest.mark.parametrize("raw", ["de-AT", "de_AT", "de-at", "austrian"])
def test_normalizer_keeps_austrian_german_distinct(raw: str) -> None:
    assert _normalize_language(raw) == "de-AT"


@pytest.mark.parametrize("raw", ["de", "de-DE", "german", "deutsch"])
def test_normalizer_still_maps_plain_german(raw: str) -> None:
    assert _normalize_language(raw) == "de"


def test_unknown_locale_falls_back_to_english() -> None:
    assert _normalize_language("klingon") == "en"


@pytest.mark.parametrize("locale", ["fa-IR", "de-AT"])
def test_ui_settings_model_accepts_the_locale(locale: str) -> None:
    """The PUT /api/settings/ui body validates against a Literal.

    A locale offered by the web picker but missing here is rejected with a 422,
    so the preference silently stops persisting.
    """

    assert settings_router.UISettingsUpdate(language=locale).language == locale
    assert settings_router.LanguageUpdate(language=locale).language == locale


def test_persian_is_a_supported_answer_language() -> None:
    """Answer language is independent of the interface locale."""

    assert "fa" in SUPPORTED_RESPONSE_LANGUAGES
    assert validate_reply_language_override("fa") == "fa"
    assert language_label("fa") == "فارسی"
    assert "فارسی" in language_directive("fa")


def test_austrian_catalog_uses_the_austrian_school_term() -> None:
    """Austria says „Schulstufe“, Germany says „Klassenstufe“.

    This is the one catalog value where the two differ: de-AT deliberately stays
    standard German, which is correct for Austrian readers, and only the
    educational term that genuinely differs is adapted. Month names such as
    „Jänner“ come from Intl via the ``de-AT`` tag, not from the catalog.
    """

    assert _catalog("de-AT")["Grade level"] == "Schulstufe"
    assert _catalog("de")["Grade level"] == "Klassenstufe"


def test_web_locale_covers_every_english_key() -> None:
    english = set(_catalog("en"))
    assert english == set(_catalog("fa-IR"))
    assert english == set(_catalog("de-AT"))


def test_web_locale_keeps_interpolation_placeholders() -> None:
    en = _catalog("en")
    for locale in ("fa-IR", "de-AT"):
        localized = _catalog(locale)
        mismatches = [
            key
            for key in en
            if set(PLACEHOLDER.findall(en[key])) != set(PLACEHOLDER.findall(localized[key]))
        ]
        assert mismatches == [], f"{locale} lost placeholders in {mismatches[:5]}"


def test_persian_catalog_is_actually_translated() -> None:
    """A byte-identical copy of English would pass every key-count assertion."""

    en = _catalog("en")
    fa = _catalog("fa-IR")
    translated = [key for key, value in fa.items() if value != en[key]]
    assert len(translated) >= 1400, "Persian coverage regressed"
    persian_values = [value for value in fa.values() if PERSIAN.search(value)]
    assert len(persian_values) >= 1400
    # The four journeys this phase finished must stay fully translated; a
    # partially translated screen is what the previous phase reported as
    # "file exists" rather than "screen localized".
    for journey, keys in {
        "chat": ("How can I help you today?", "Stop generating", "Attachments", "Sources"),
        "reading": ("Start reading", "Reading companion", "Annotations", "Transcript"),
        "learning": ("Today's review", "Practice", "Outline", "Flash Cards"),
        "courses": ("My courses", "Syllabus", "Check Answer", "Difficulty"),
    }.items():
        for key in keys:
            assert PERSIAN.search(fa[key]), f"{journey}: {key} is not Persian"
            assert fa[key] != en[key], f"{journey}: {key} is still the English copy"
    # The critical journeys are the ones that must never fall back to English.
    for key in (
        "Sign in",
        "Sign in to your account",
        "Email or username",
        "Password",
        "Sign out",
        "Settings",
        "Interface language",
        "Model output language",
        "Knowledge bases",
        "Continue learning",
        "Retry",
    ):
        assert PERSIAN.search(fa[key]), f"{key} is not translated"


def test_persian_does_not_use_the_upstream_brand() -> None:
    """Customer-facing identity is SmartBookTutor where a sentence names it."""

    fa = _catalog("fa-IR")
    assert "SmartBookTutor" in fa["settings.agentSetup.description"]
    assert "DeepTutor" in fa["settings.agentSetup.prompt"]  # upstream URL/source stays
    assert "https://github.com/HKUDS/DeepTutor" in fa["settings.agentSetup.prompt"]


@pytest.mark.parametrize("locale", ["en", "de", "de-AT", "fa-IR", "zh", "fr", "uk", "pl"])
def test_every_locale_can_name_the_new_languages(locale: str) -> None:
    catalog = _catalog(locale)
    assert "language.persian" in catalog
    assert "language.germanAustrian" in catalog


def test_frontend_registers_both_locales() -> None:
    languages = (WEB / "i18n/languages.ts").read_text(encoding="utf-8")
    assert '{ code: "fa-IR", labelKey: "language.persian" }' in languages
    assert '{ code: "de-AT", labelKey: "language.germanAustrian" }' in languages
    # The previously shipped locales stay registered: dropping one would reset
    # those readers to English without notice.
    for code, label in (
        ("zh", "language.chinese"),
        ("fr", "language.french"),
        ("de", "language.german"),
        ("uk", "language.ukrainian"),
        ("pl", "language.polish"),
    ):
        assert f'{{ code: "{code}", labelKey: "{label}" }}' in languages
    init = (WEB / "i18n/init.ts").read_text(encoding="utf-8")
    assert "@/locales/fa-IR/app.json" in init
    assert "@/locales/de-AT/app.json" in init
    assert 'fallbackLng: "en"' in init


def test_retired_brand_key_is_gone_everywhere() -> None:
    for locale in ("en", "de", "de-AT", "fa-IR", "zh", "fr", "uk", "pl"):
        assert "DeepTutor · Agent-Native Learning" not in _catalog(locale)
