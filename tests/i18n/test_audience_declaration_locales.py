"""The age declaration has to be readable in every language the product ships.

The declaration is the one piece of text in the interface whose meaning is
load-bearing: it is the promise an account makes, and the record names a
*version* of it, not the words that were on screen. Two failures follow from
that, and neither is visible from a green parity check.

* A locale that has not translated it shows the English sentence above buttons
  in the reader's language — a person agreeing, in effect, to text they were not
  given in their own language.
* A translation that drifts in meaning (a weaker claim, a different age, a
  dropped "not age verification") would record consent to something the version
  does not describe.

These tests pin the first, and pin the parts of the second a machine can check:
the age placeholder, the fixed phrases, and the absence of a silent English
fallback. Nothing here claims a translation is legally equivalent to the English
text — that is a review question, recorded in
``docs-for-user/PERSONALIZED_VIDEO_GENERATION.md``.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from deeptutor.multi_user import audience

WEB = pathlib.Path(__file__).resolve().parents[2] / "web"
LOCALES = WEB / "locales"

#: Every locale the interface ships a bundle for. Read from disk rather than
#: listed, so adding a locale without translating the declaration fails here.
SHIPPED = tuple(sorted(entry.name for entry in LOCALES.iterdir() if entry.is_dir()))


def _catalog(locale: str) -> dict[str, str]:
    return json.loads((LOCALES / locale / "app.json").read_text(encoding="utf-8"))


def test_the_shipped_locale_set_is_what_we_think_it_is() -> None:
    assert SHIPPED == ("de", "de-AT", "en", "fa-IR", "fr", "pl", "uk", "zh")


@pytest.mark.parametrize("locale", SHIPPED)
def test_every_locale_carries_the_declaration_and_its_own_two_lines(locale: str) -> None:
    catalog = _catalog(locale)
    for key in (
        audience.DECLARATION_KEY,
        "This installation is offered to adults aged {{age}} and over. It needs to "
        "confirm this before it can be used.",
        "Declaration version {{version}}",
    ):
        assert key in catalog, f"{locale} is missing {key[:48]!r}"
        assert catalog[key].strip(), f"{locale} left {key[:48]!r} empty"


@pytest.mark.parametrize("locale", [name for name in SHIPPED if name != "en"])
def test_no_locale_falls_back_to_the_english_declaration(locale: str) -> None:
    """A catalog entry equal to the English key is not a translation.

    Checked for the declaration only: elsewhere this project deliberately allows
    a term to stay in English (``Redis``, ``MB``), but a sentence a person is
    asked to agree to is not one of those.
    """

    catalog = _catalog(locale)
    assert catalog[audience.DECLARATION_KEY] != audience.DECLARATION_KEY


@pytest.mark.parametrize("locale", SHIPPED)
def test_the_declaration_keeps_the_age_placeholder(locale: str) -> None:
    """A translation that hard-codes 18 would outlive a change to the minimum."""

    value = _catalog(locale)[audience.DECLARATION_KEY]
    assert "{{age}}" in value
    assert set(re.findall(r"\{\{[^}]+\}\}", value)) == {"{{age}}"}
    # The used placeholders are the only ones i18next will be given.
    rendered = value.replace("{{age}}", "18")
    assert "18" in rendered


@pytest.mark.parametrize("locale", SHIPPED)
def test_the_declaration_still_says_what_it_is_not(locale: str) -> None:
    """The attestation-not-verification sentence must survive translation.

    Each locale's own words for "not age verification", pinned explicitly: the
    failure this catches is a translator quietly dropping the disclaimer, which
    would turn a declaration into an implied check.
    """

    disclaimers = {
        "en": "not age verification",
        "de": "keine Altersverifizierung",
        "de-AT": "keine Altersverifizierung",
        "fa-IR": "احراز سن نیست",
        "fr": "vérification d'âge",
        "pl": "nie jest to weryfikacja wieku",
        "uk": "не перевірка віку",
        "zh": "不是年龄验证",
    }
    value = _catalog(locale)[audience.DECLARATION_KEY]
    assert disclaimers[locale] in value, f"{locale} lost its disclaimer"


@pytest.mark.parametrize("locale", SHIPPED)
def test_the_declaration_states_the_minimum_age_through_the_placeholder(locale: str) -> None:
    value = _catalog(locale)[audience.DECLARATION_KEY]
    # The sentence must reference the age exactly once; twice would render "18" twice.
    assert value.count("{{age}}") == 1


def test_the_local_install_line_is_translated_where_the_declaration_is() -> None:
    """The single-user install sees its own sentence, so it needs the same cover."""

    key = (
        "This installation is offered to adults aged {{age}} and over. It needs to "
        "confirm this before it can be used."
    )
    for locale in SHIPPED:
        catalog = _catalog(locale)
        assert "{{age}}" in catalog[key]
        if locale != "en":
            assert catalog[key] != key, f"{locale} left the install line in English"


#: Every catalog key the gate (``web/components/auth/AudienceGate.tsx``) and its
#: acknowledgement error (``web/lib/audience.ts``) render. Six catalogs once lost
#: all of them at the same time while ``de-AT`` and ``fa-IR`` kept theirs, so the
#: whole screen is pinned here, not only the declaration sentence.
GATE_KEYS = (
    "Adults only",
    "This installation is offered to adults aged {{age}} and over. It needs to "
    "confirm this before it can be used.",
    "This deployment is offered to adults aged {{age}} and over. Your account needs "
    "to confirm this before you can continue.",
    audience.DECLARATION_KEY,
    "This is a declaration, not age verification. Nothing else is collected to check it.",
    "Declaration version {{version}}",
    "I am {{age}} or older",
    "Sign out",
    "The declaration could not be saved because the server's record is unreadable. "
    "An operator has to repair it.",
)


@pytest.mark.parametrize("locale", SHIPPED)
def test_every_gate_line_is_present_translated_and_keeps_its_placeholders(locale: str) -> None:
    catalog = _catalog(locale)
    for key in GATE_KEYS:
        assert key in catalog, f"{locale} is missing {key[:48]!r}"
        value = catalog[key]
        assert value.strip(), f"{locale} left {key[:48]!r} empty"
        assert set(re.findall(r"\{\{[^}]+\}\}", value)) == set(re.findall(r"\{\{[^}]+\}\}", key)), (
            f"{locale} changed the placeholders of {key[:48]!r}"
        )
        if locale != "en":
            assert value != key, f"{locale} shows {key[:48]!r} in English"


def test_the_declaration_text_is_the_key_with_the_age_substituted() -> None:
    """What the server records and what the catalogs translate are one sentence."""

    assert audience.declaration_text(18) == audience.DECLARATION_KEY.replace("{{age}}", "18")
    assert audience.declaration_text(21).endswith("to be used.")
    assert "21" in audience.declaration_text(21)
    payload = audience.state({audience.AUDIENCE_ENV: audience.MODE_ADULTS_ONLY})
    assert payload["declaration_key"] == audience.DECLARATION_KEY


def test_adding_a_translation_does_not_invalidate_recorded_acceptances() -> None:
    """Translating is rendering the same statement, so the version must not move.

    If this constant changes, every account on record is asked again — which is
    correct for new words and wrong for new languages.
    """

    assert audience.POLICY_VERSION == "2026-10-adults-only"
