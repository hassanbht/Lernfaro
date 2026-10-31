"""Deployment-supplied plan catalog.

Nothing in this module invents a product, a price or a term. The catalog is
operator data (``<runtime-home>/data/system/commerce/plans.json``); when it is
absent the product is *not configured* and the API says so instead of showing
placeholder offers. That is the honest state until the owner approves plans,
prices, currencies, billing intervals and the surrounding commercial terms.

Structure (everything except ``plans`` is optional)::

    {
      "version": 1,
      "currency": "EUR",
      "checkout": {"provider": null},
      "enforcement": {"enabled": false, "features": []},
      "plans": [
        {
          "id": "family",
          "name": "Family",
          "description": "...",
          "features": ["family-sharing"],
          "price": {"amount": "4.99", "interval": "month", "currency": "EUR"},
          "trial_days": null,
          "i18n": {"fa-IR": {"name": "...", "description": "...", "features": ["..."]}}
        }
      ]
    }

A malformed catalog is an error, never a silent empty offer page: an operator
typo must not look like "no plans".
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any

from .paths import catalog_path

CATALOG_VERSION = 1

_SLUG_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_AMOUNT_RE = re.compile(r"^\d{1,7}(?:\.\d{1,3})?$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")
INTERVALS: frozenset[str] = frozenset({"week", "month", "year", "once"})

#: A plan/feature payload may describe a product but may never carry a secret:
#: this file is read by the customer-facing API and must stay publishable.
_FORBIDDEN_FIELDS: frozenset[str] = frozenset(
    {"api_key", "apikey", "secret", "password", "token", "path", "base_url", "client_secret"}
)


class CatalogError(RuntimeError):
    """The plan catalog exists but cannot be trusted."""


@dataclass(frozen=True, slots=True)
class PlanPrice:
    amount: str
    currency: str
    interval: str

    def public_dict(self) -> dict[str, str]:
        return {"amount": self.amount, "currency": self.currency, "interval": self.interval}


@dataclass(frozen=True, slots=True)
class Plan:
    id: str
    name: str
    description: str = ""
    features: tuple[str, ...] = ()
    price: PlanPrice | None = None
    trial_days: int | None = None
    display: dict[str, dict[str, Any]] = field(default_factory=dict)

    def localized(self, locale: str | None = None) -> dict[str, Any]:
        """Return name/description/features for a locale, falling back to base."""
        base = {
            "name": self.name,
            "description": self.description,
            "features": list(self.features),
        }
        if not locale:
            return base
        override = self.display.get(locale) or self.display.get(str(locale).split("-")[0])
        if not isinstance(override, dict):
            return base
        merged = dict(base)
        for key in ("name", "description"):
            value = override.get(key)
            if isinstance(value, str) and value.strip():
                merged[key] = value
        override_features = override.get("features")
        if isinstance(override_features, list):
            localized_features = [
                str(item) for item in override_features if isinstance(item, str) and item.strip()
            ]
            # Only accept a translation that covers the same number of items:
            # a partial list would silently drop an included feature.
            if len(localized_features) == len(self.features):
                merged["features"] = localized_features
        return merged

    def public_dict(self, locale: str | None = None) -> dict[str, Any]:
        localized = self.localized(locale)
        return {
            "id": self.id,
            "name": localized["name"],
            "description": localized["description"],
            "features": localized["features"],
            "price": self.price.public_dict() if self.price else None,
            "trial_days": self.trial_days,
        }


@dataclass(frozen=True, slots=True)
class PlanCatalog:
    configured: bool
    plans: tuple[Plan, ...] = ()
    currency: str = ""
    enforced_features: frozenset[str] = frozenset()
    enforcement_enabled: bool = False
    checkout_provider: str | None = None
    source_path: str = ""

    def find(self, plan_id: str) -> Plan | None:
        for plan in self.plans:
            if plan.id == plan_id:
                return plan
        return None

    def public_dict(self, locale: str | None = None) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "currency": self.currency or None,
            "plans": [plan.public_dict(locale) for plan in self.plans],
            "enforcement": {
                "enabled": self.enforcement_enabled,
                "features": sorted(self.enforced_features),
            },
        }


EMPTY_CATALOG = PlanCatalog(configured=False)


def _reject_secrets(value: Any, trail: str = "catalog") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            lowered = str(key).lower()
            if lowered in _FORBIDDEN_FIELDS or lowered.endswith("_key"):
                raise CatalogError(
                    f"The plan catalog must not contain secret/path field: {trail}.{key}"
                )
            _reject_secrets(child, f"{trail}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_secrets(child, f"{trail}[{index}]")


def _parse_price(raw: Any, default_currency: str) -> PlanPrice | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise CatalogError("A plan price must be an object or null")
    raw_amount = raw.get("amount")
    if not isinstance(raw_amount, str):
        # A JSON number would round silently in transit; money is a string.
        raise CatalogError("A plan price amount must be a decimal string, not a number")
    amount = raw_amount.strip()
    if not _AMOUNT_RE.match(amount):
        raise CatalogError(f"A plan price amount must be a decimal string: {amount!r}")
    interval = str(raw.get("interval") or "").strip().lower()
    if interval not in INTERVALS:
        raise CatalogError(f"A plan price interval must be one of {sorted(INTERVALS)}")
    currency = str(raw.get("currency") or default_currency or "").strip().upper()
    if not _CURRENCY_RE.match(currency):
        raise CatalogError(f"A plan price needs an ISO-4217 currency code: {currency!r}")
    return PlanPrice(amount=amount, currency=currency, interval=interval)


def _parse_plan(raw: Any, default_currency: str) -> Plan:
    if not isinstance(raw, dict):
        raise CatalogError("Each plan must be an object")
    plan_id = str(raw.get("id") or "").strip()
    if not _SLUG_RE.match(plan_id):
        raise CatalogError(f"A plan id must be a lowercase slug: {plan_id!r}")
    name = str(raw.get("name") or "").strip()
    if not name:
        raise CatalogError(f"Plan {plan_id!r} needs a name")
    description = str(raw.get("description") or "").strip()
    raw_features = raw.get("features") or []
    if not isinstance(raw_features, list):
        raise CatalogError(f"Plan {plan_id!r} features must be a list")
    features: list[str] = []
    for item in raw_features:
        feature = str(item).strip()
        if not _SLUG_RE.match(feature):
            raise CatalogError(f"Plan {plan_id!r} has an invalid feature id: {feature!r}")
        if feature not in features:
            features.append(feature)
    trial_days = raw.get("trial_days")
    if trial_days is not None:
        if not isinstance(trial_days, int) or isinstance(trial_days, bool) or trial_days < 0:
            raise CatalogError(f"Plan {plan_id!r} trial_days must be a non-negative integer")
    display: dict[str, dict[str, Any]] = {}
    raw_display = raw.get("i18n")
    if raw_display is not None:
        if not isinstance(raw_display, dict):
            raise CatalogError(f"Plan {plan_id!r} i18n must be an object keyed by locale")
        for locale, value in raw_display.items():
            if not _LOCALE_RE.match(str(locale)):
                raise CatalogError(f"Plan {plan_id!r} has an invalid locale key: {locale!r}")
            if not isinstance(value, dict):
                raise CatalogError(f"Plan {plan_id!r} i18n.{locale} must be an object")
            display[str(locale)] = value
    return Plan(
        id=plan_id,
        name=name,
        description=description,
        features=tuple(features),
        price=_parse_price(raw.get("price"), default_currency),
        trial_days=trial_days,
        display=display,
    )


def parse_catalog(payload: Any, *, source_path: str = "") -> PlanCatalog:
    if not isinstance(payload, dict):
        raise CatalogError("The plan catalog must be a JSON object")
    _reject_secrets(payload)
    version = payload.get("version", CATALOG_VERSION)
    if version != CATALOG_VERSION:
        raise CatalogError(f"Unsupported plan catalog version: {version!r}")
    default_currency = str(payload.get("currency") or "").strip().upper()

    raw_plans = payload.get("plans")
    if raw_plans is None:
        raw_plans = []
    if not isinstance(raw_plans, list):
        raise CatalogError("The plan catalog 'plans' must be a list")
    plans: list[Plan] = []
    seen: set[str] = set()
    for raw_plan in raw_plans:
        plan = _parse_plan(raw_plan, default_currency)
        if plan.id in seen:
            raise CatalogError(f"Duplicate plan id in the catalog: {plan.id!r}")
        seen.add(plan.id)
        plans.append(plan)

    raw_enforcement = payload.get("enforcement") or {}
    if not isinstance(raw_enforcement, dict):
        raise CatalogError("The plan catalog 'enforcement' must be an object")
    enforced = raw_enforcement.get("features") or []
    if not isinstance(enforced, list):
        raise CatalogError("enforcement.features must be a list")
    enforced_features: list[str] = []
    for item in enforced:
        feature = str(item).strip()
        if not _SLUG_RE.match(feature):
            raise CatalogError(f"Invalid enforced feature id: {feature!r}")
        if feature not in enforced_features:
            enforced_features.append(feature)
    enforcement_enabled = bool(raw_enforcement.get("enabled", False))

    raw_checkout = payload.get("checkout") or {}
    if not isinstance(raw_checkout, dict):
        raise CatalogError("The plan catalog 'checkout' must be an object")
    provider = raw_checkout.get("provider")
    provider_id = str(provider).strip() if provider else None

    return PlanCatalog(
        configured=bool(plans),
        plans=tuple(plans),
        currency=default_currency,
        enforced_features=frozenset(enforced_features),
        enforcement_enabled=enforcement_enabled,
        checkout_provider=provider_id,
        source_path=source_path,
    )


def load_catalog(*, path: Path | None = None) -> PlanCatalog:
    """Read the operator catalog; absent file means "not configured"."""
    target = path or catalog_path()
    if not target.exists():
        return EMPTY_CATALOG
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise CatalogError("The plan catalog cannot be read") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CatalogError("The plan catalog is not valid JSON") from exc
    return parse_catalog(payload, source_path=str(target))
