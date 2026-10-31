"""Whether a speech provider may be used for *this product's audience at all*.

There is a question that sits before every other narration gate, and the routing
module had no way to ask it: a provider can be configured, credentialed, switched
on and approved for egress and still be **contractually unusable for the people
this product serves**. That is the situation with Google Gemini TTS.

Google's Gemini API Additional Terms, effective 23 March 2026, state that the
services may not be used as part of an application directed towards, or likely to
be accessed by, individuals under 18, and Google Cloud's Generative AI terms carry
a comparable restriction. SmartBookTutor is a learning product with a Guardian
role alongside the learner, so its audience plainly includes people under 18.
Neither fact is an opinion this module is entitled to reconcile, and nothing here
attempts an exemption — server-side synthesis, pre-generated audio, a billing
account, a parental-consent screen and a different Google API surface are all
things an owner might *hope* change the answer, and none of them is a
determination.

So this module does two things and no more:

* It records the policy facts, with their source and effective date, so a report
  can name them instead of gesturing at "privacy concerns".
* It requires a **recorded determination** before the provider counts as usable,
  and it fails closed when none exists.

What a code-level gate can and cannot do
----------------------------------------
It cannot verify a legal determination. It can only refuse to guess: the default
is :data:`STATUS_UNRESOLVED`, which blocks, and the only way to change that is for
an operator to record a written determination with a reference that identifies it
— ``approved:<reference>``. That is deliberately not a checkbox: there is no
settings-field, no API parameter and no admin toggle for it, because a toggle
would invite exactly the reasoning this restriction forbids ("we clicked it, so it
applies to us"). Setting the variable is the operator asserting that a
determination exists; the reference exists so that assertion can be audited later.

A determination that cannot be parsed is *not* an approval. ``approved`` without a
reference, ``true``, ``1`` and ``yes`` all resolve to unresolved.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from typing import Any, Mapping

from deeptutor.services.narration.routing import PROVIDER_AZURE, PROVIDER_GEMINI

#: Where an operator records the determination for the Gemini route. Not read by,
#: writable through, or displayed in the settings interface.
GEMINI_ELIGIBILITY_ENV = "DEEPTUTOR_GEMINI_TTS_ELIGIBILITY"

#: A reference must identify the determination. Eight characters is not security —
#: it only refuses ``1``, ``y`` and ``ok``, which are assertions with nothing to
#: audit.
REFERENCE_MIN_CHARS = 8

STATUS_UNRESOLVED = "unresolved"
STATUS_APPROVED = "approved"
STATUS_PROHIBITED = "prohibited"
STATUS_NOT_REQUIRED = "notRequired"


@dataclass(frozen=True, slots=True)
class PolicyRestriction:
    """One recorded provider-policy limit, with where it came from."""

    code: str
    summary: str
    source: str
    effective: str

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "summary": self.summary,
            "source": self.source,
            "effective": self.effective,
        }


#: The restriction that decides this provider's eligibility for this product.
GEMINI_MINORS_RESTRICTION = PolicyRestriction(
    code="minors",
    summary=(
        "The Gemini services may not be used as part of an application directed "
        "towards, or likely to be accessed by, individuals under 18."
    ),
    source="Gemini API Additional Terms",
    effective="2026-03-23",
)

#: A second, independent obligation rather than a disqualification: production use
#: from the EEA, Switzerland or the UK requires the paid-service terms. It is
#: recorded so an operator can see it, and it is *not* satisfied by anything this
#: code can check.
GEMINI_EEA_PAID_SERVICE = PolicyRestriction(
    code="eeaPaidService",
    summary=(
        "Making API clients available to users in the EEA, Switzerland or the UK "
        "requires the paid services. A paid tier does not by itself resolve the "
        "under-18 restriction."
    ),
    source="Gemini API Additional Terms",
    effective="2026-03-23",
)

def audience_facts(environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What this deployment declares about who it serves.

    The audience used to be a constant here, because the product had a Guardian
    role beside the learner role and therefore served people under 18 by
    construction. It is now a deployment declaration
    (:mod:`deeptutor.multi_user.audience`), and this function is how the narration
    layer reads it.

    Two readings matter and must not be confused:

    * an **unresolved** deployment is treated as possibly including minors, so a
      provider restricted for under-18 audiences stays blocked;
    * an **adult-only** deployment is no longer obviously inside that restriction,
      but "no longer obviously inside" is not a determination. It clears nothing.
      Whoever reads this payload still needs :func:`determination_for` to say yes.
    """

    from deeptutor.multi_user.audience import resolve

    policy = resolve(environ)
    return {
        "audience_mode": policy.mode,
        "audience_configured": policy.configured,
        "audience_includes_minors": policy.minors_are_in_audience,
        "audience_statement": (
            "This deployment declares an adult-only audience (18+). Whether that "
            "removes the provider's under-18 restriction is a question for the "
            "provider, not for this code."
            if policy.adults_only
            else (
                "No adult-only audience is declared, so the audience may include "
                "individuals under 18."
            )
        ),
    }

_POLICIES: dict[str, tuple[PolicyRestriction, ...]] = {
    PROVIDER_GEMINI: (GEMINI_MINORS_RESTRICTION, GEMINI_EEA_PAID_SERVICE),
    # No audience restriction has been recorded for Azure Speech in this review;
    # that is not a claim that its terms are unconstrained, only that no
    # determination is outstanding for it here.
    PROVIDER_AZURE: (),
}


@dataclass(frozen=True, slots=True)
class ProviderEligibility:
    """The recorded answer for one provider, and what it rests on."""

    provider: str
    status: str
    #: The operator's reference for the determination. Empty when none is recorded.
    reference: str = ""
    detail: str = ""
    restrictions: tuple[PolicyRestriction, ...] = ()
    #: What this deployment declares about its audience. Recorded beside the
    #: decision so a report can show the two facts without merging them.
    audience: dict[str, Any] = field(default_factory=dict)

    @property
    def determined(self) -> bool:
        """Whether an answer has been recorded at all."""

        return self.status != STATUS_UNRESOLVED

    @property
    def eligible(self) -> bool:
        """Whether this provider may be used for this product's audience."""

        return self.status in (STATUS_APPROVED, STATUS_NOT_REQUIRED)

    @property
    def reason_key(self) -> str:
        if self.eligible:
            return ""
        if self.status == STATUS_PROHIBITED:
            return "providerEligibilityProhibited"
        return "providerEligibilityUnresolved"

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "status": self.status,
            "determined": self.determined,
            "eligible": self.eligible,
            "reference": self.reference,
            "reason_key": self.reason_key,
            "detail": self.detail,
            "restrictions": [item.as_dict() for item in self.restrictions],
            "env": GEMINI_ELIGIBILITY_ENV,
            **self.audience,
        }


def _parse(raw: str) -> tuple[str, str, str]:
    """``approved:<reference>`` → (status, reference, ""), and every failure mode.

    A malformed value returns unresolved *with a detail that says what is wrong*,
    so an operator who typed ``approved`` learns the format instead of wondering
    why nothing changed.
    """

    text = str(raw or "").strip()
    if not text:
        return (
            STATUS_UNRESOLVED,
            "",
            (
                "No eligibility determination is recorded for this provider. Until "
                "one exists, this provider may not narrate for this product."
            ),
        )
    head, _sep, tail = text.partition(":")
    verdict = head.strip().lower()
    reference = tail.strip()
    if verdict not in (STATUS_APPROVED, STATUS_PROHIBITED):
        return (
            STATUS_UNRESOLVED,
            "",
            (
                f"{GEMINI_ELIGIBILITY_ENV} must read 'approved:<reference>' or "
                "'prohibited:<reference>'; a bare flag is not a determination."
            ),
        )
    if len(reference) < REFERENCE_MIN_CHARS:
        return (
            STATUS_UNRESOLVED,
            "",
            (
                f"A determination must name the record it rests on: "
                f"'{verdict}:<reference>' with a reference of at least "
                f"{REFERENCE_MIN_CHARS} characters."
            ),
        )
    if verdict == STATUS_APPROVED:
        return (
            STATUS_APPROVED,
            reference,
            (
                "An operator has recorded a determination that this provider's "
                "terms permit this product's audience."
            ),
        )
    return (
        STATUS_PROHIBITED,
        reference,
        "An operator has recorded that this provider's terms do not permit this use.",
    )


def determination_for(
    provider: str, environ: Mapping[str, str] | None = None
) -> ProviderEligibility:
    """The recorded eligibility of *provider* for this product's audience.

    Fail-closed: an absent, malformed or truncated determination is unresolved,
    which blocks. There is no code path that returns eligible for Gemini without a
    recorded reference.
    """

    source = os.environ if environ is None else environ
    restrictions = _POLICIES.get(str(provider or "").strip(), ())
    audience = audience_facts(source)

    if not restrictions:
        return ProviderEligibility(
            provider=str(provider or "").strip(),
            status=STATUS_NOT_REQUIRED,
            detail=(
                "No audience restriction is recorded for this provider, so no "
                "determination is outstanding for it."
            ),
            restrictions=(),
            audience=audience,
        )

    status, reference, detail = _parse(source.get(GEMINI_ELIGIBILITY_ENV, ""))
    return ProviderEligibility(
        provider=str(provider or "").strip(),
        status=status,
        reference=reference,
        detail=detail,
        restrictions=restrictions,
        audience=audience,
    )


def eligibility_state(
    provider: str, environ: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """The eligibility block a readiness report carries.

    ``eligible`` is the only field that means "may be used". ``determined`` is
    kept separate so a report can distinguish "nobody has decided" from "somebody
    decided no".
    """

    return determination_for(provider, environ).as_dict()


def outstanding_requirements(
    provider: str, environ: Mapping[str, str] | None = None
) -> tuple[str, ...]:
    """What an owner must obtain before this provider can be used, in order.

    The first requirement reads differently once the product is declared
    adult-only, because the question to the provider changes — but it does not
    become a requirement that can be satisfied here. An operator setting
    ``DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`` answers "who is this for"; it does
    not answer "does that displace the clause", which only the provider can.
    """

    if str(provider or "").strip() != PROVIDER_GEMINI:
        return ()
    policy_line = (
        "Obtain a written determination from Google or qualified counsel on whether "
        "an adult-only deployment (18+, enforced by an age declaration at account "
        "level) falls outside the under-18 restriction, and what Google requires as "
        "evidence of that boundary."
        if audience_facts(environ)["audience_mode"] == "adults_only"
        else (
            "Obtain a written determination from Google or qualified counsel on "
            "whether the intended SmartBookTutor audience (which may include users "
            "under 18) may be served through the Gemini API."
        )
    )
    return (
        policy_line,
        f"Record it as {GEMINI_ELIGIBILITY_ENV}='approved:<reference>' naming that "
        "determination, so the assertion can be audited.",
        "Confirm the applicable paid-service terms for EEA, Swiss and UK users, and "
        "review the Google data-processing addendum, prompt/output retention and "
        "residency for educational content.",
        "Only then add 'tts:google_gemini_tts' to the production egress allowlist.",
    )


__all__ = [
    "GEMINI_EEA_PAID_SERVICE",
    "GEMINI_ELIGIBILITY_ENV",
    "GEMINI_MINORS_RESTRICTION",
    "PolicyRestriction",
    "ProviderEligibility",
    "REFERENCE_MIN_CHARS",
    "STATUS_APPROVED",
    "STATUS_NOT_REQUIRED",
    "STATUS_PROHIBITED",
    "STATUS_UNRESOLVED",
    "audience_facts",
    "determination_for",
    "eligibility_state",
    "outstanding_requirements",
]
