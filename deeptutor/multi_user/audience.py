"""Who this deployment is for, and what an account must declare to use it.

The product decision recorded for this release is that SmartBookTutor serves
**adults only**. That decision has to exist somewhere a request can consult, and
it must not be a checkbox an ordinary account can flip: it is deployment
configuration, read from the process environment, exactly like the narration
egress allowlist it sits beside.

Three properties matter more than the parsing itself.

* **Absent is not adult-only.** An unset, empty, misspelled or unknown value
  resolves to :data:`MODE_UNRESOLVED`. A deployment that forgot to declare its
  audience must not quietly inherit the one mode that unlocks the most.
* **The audience is not a provider approval.** Deciding to serve adults is a
  product decision taken here; it does not by itself resolve a provider's
  contractual eligibility. ``deeptutor.services.narration.eligibility`` reads the
  audience fact recorded below and still requires its own determination — see
  that module for why the two are kept apart.
* **The declaration is an attestation, not verification.** The text below asks a
  person to state that they are 18 or older. Nothing in this module checks age:
  there is no identity document, no date of birth, no card check. That is a
  deliberate scope decision (collecting identity documents from every learner
  would be a larger privacy action than the product requires), and it is
  documented as a limit rather than described as age verification.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any, Mapping

#: The deployment's audience declaration. Read-only: not exposed through, or
#: writable from, the settings interface.
AUDIENCE_ENV = "DEEPTUTOR_PRODUCT_AUDIENCE"

MODE_ADULTS_ONLY = "adults_only"
MODE_UNRESOLVED = "unresolved"

#: The only accepted spellings, mapped to the mode they mean. Matching is
#: case-insensitive and ignores surrounding/repeated separators, so
#: ``Adults-Only`` and ``adults only`` are the same declaration while ``true``,
#: ``1``, ``yes`` and ``minor_supervision`` are not declarations at all.
_ALIASES: dict[str, str] = {
    "adults_only": MODE_ADULTS_ONLY,
    "adult_only": MODE_ADULTS_ONLY,
    "adults": MODE_ADULTS_ONLY,
    "18+": MODE_ADULTS_ONLY,
}

#: Minimum age of the product's intended audience, and therefore the age every
#: account must attest to.
ADULT_MIN_AGE = 18

#: Identifies the declaration text. An acceptance recorded against a different
#: version is stale: changing what someone agreed to must ask them again rather
#: than counting the old answer.
#:
#: Deliberately *not* bumped when translations were added. A translation renders
#: the same versioned statement in another language; the promise a person is
#: making does not change with the language they read it in, so every acceptance
#: already on record still means what it meant. If a translation ever had to
#: alter the meaning — a stronger claim, a narrower one — that is a new version
#: and this constant must change with it.
POLICY_VERSION = "2026-10-adults-only"

#: The declaration an account accepts, as an i18n message key with the minimum
#: age interpolated.
#:
#: It lives here — not in the frontend — for two reasons. The text a person
#: agrees to and the text the server records cannot drift, and the *key* is the
#: English sentence itself, which is how every other message in this product is
#: keyed: a locale that has not translated it falls back to the English words
#: rather than to a dotted identifier nobody can read.
DECLARATION_KEY = (
    "I am {{age}} years of age or older. I understand this product is "
    "offered to adults only, that it is not age verification, and that accounts "
    "must meet the minimum age to be used."
)


def declaration_text(min_age: int = ADULT_MIN_AGE) -> str:
    """The canonical English declaration, with the age substituted.

    This is the text the record asserts was accepted. A localized rendering is a
    translation of it, so anything comparing the two compares this string.
    """

    return DECLARATION_KEY.replace("{{age}}", str(min_age))


#: The canonical English declaration for the product's minimum age.
AGE_DECLARATION = declaration_text()


@dataclass(frozen=True, slots=True)
class AudiencePolicy:
    """The declared audience, and whether the declaration could be read at all."""

    mode: str = MODE_UNRESOLVED
    detail: str = ""
    raw: str = ""

    @property
    def configured(self) -> bool:
        """Whether a mode was declared. ``unresolved`` is never a declaration."""

        return self.mode != MODE_UNRESOLVED

    @property
    def adults_only(self) -> bool:
        """Whether this deployment serves adults only.

        False for an unresolved deployment — which is *not* a claim that minors
        are served, only that nobody has declared anything.
        """

        return self.mode == MODE_ADULTS_ONLY

    @property
    def minors_are_in_audience(self) -> bool:
        """The conservative reading used by provider eligibility.

        An unresolved deployment is treated as *possibly* including minors, so a
        provider restricted for under-18 audiences stays blocked. Only an explicit
        adult-only declaration clears this, and clearing it still does not approve
        the provider.
        """

        return not self.adults_only

    def as_dict(self) -> dict[str, Any]:
        """The audience block a readiness report or status response carries.

        ``declaration`` is the canonical English text and ``declaration_key`` is
        the same sentence with ``{{age}}`` unsubstituted. The interface renders
        the key through its own catalogs so a reader sees the declaration in
        their language, and shows the canonical text if their locale has not
        translated it. Neither field is what the server records — the record
        names ``policy_version``.
        """

        return {
            "mode": self.mode,
            "configured": self.configured,
            "adults_only": self.adults_only,
            "min_age": ADULT_MIN_AGE,
            "policy_version": POLICY_VERSION,
            "declaration": AGE_DECLARATION,
            "declaration_key": DECLARATION_KEY,
            "env": AUDIENCE_ENV,
            "detail": self.detail,
        }


def _normalize(raw: str) -> str:
    """Fold separators and case so a spelling variant is not a failed deployment."""

    return "_".join(
        part for part in str(raw or "").strip().lower().replace("-", " ").split() if part
    )


def resolve(environ: Mapping[str, str] | None = None) -> AudiencePolicy:
    """The declared audience for this deployment. Fails closed to unresolved."""

    source = os.environ if environ is None else environ
    raw = str(source.get(AUDIENCE_ENV, "") or "").strip()
    if not raw:
        return AudiencePolicy(
            mode=MODE_UNRESOLVED,
            raw="",
            detail=(
                f"No product audience is declared. Set {AUDIENCE_ENV}="
                f"{MODE_ADULTS_ONLY} to serve adults only; until then this "
                "deployment is treated as unresolved, which grants nothing."
            ),
        )
    mode = _ALIASES.get(_normalize(raw))
    if mode is None:
        return AudiencePolicy(
            mode=MODE_UNRESOLVED,
            raw=raw,
            detail=(
                f"{AUDIENCE_ENV} reads {raw!r}, which is not a declared audience. "
                f"The only accepted value is {MODE_ADULTS_ONLY!r}."
            ),
        )
    return AudiencePolicy(
        mode=mode,
        raw=raw,
        detail=(
            f"This deployment declares an adult-only audience ({ADULT_MIN_AGE}+). "
            "Accounts must accept the age declaration before normal access, and "
            "guardian/child flows are unavailable."
        ),
    )


def adults_only(environ: Mapping[str, str] | None = None) -> bool:
    """Shorthand for the single question most call sites are asking."""

    return resolve(environ).adults_only


def state(environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The audience block a readiness report or status response carries."""

    return resolve(environ).as_dict()


__all__ = [
    "ADULT_MIN_AGE",
    "AGE_DECLARATION",
    "AUDIENCE_ENV",
    "AudiencePolicy",
    "DECLARATION_KEY",
    "MODE_ADULTS_ONLY",
    "MODE_UNRESOLVED",
    "POLICY_VERSION",
    "adults_only",
    "declaration_text",
    "resolve",
    "state",
]
