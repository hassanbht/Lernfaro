"""Checkout boundary and trusted payment-event reconciliation.

No payment provider is approved for this product, so nothing here can take a
payment: :func:`checkout_available` reports *why* checkout is closed and
:func:`start_checkout` refuses instead of returning a fake success.

The seam exists so an approved provider can be added without inventing a second
architecture:

* a provider object is registered server-side (its credentials stay in its own
  configuration — never in a plan, an entitlement record, an API response or a
  log line);
* Stripe-style checkout creation goes through :meth:`PaymentProvider.create_checkout`;
* entitlements are only ever activated by :func:`handle_provider_event`, which
  requires the registered provider to *verify* the event first.

A request body on its own can never grant access: an unregistered provider is
refused, and a registered one must return a verified event. That is what keeps
"POST /api/commerce/webhooks/anything" from being a free subscription.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Mapping, Protocol, runtime_checkable

from deeptutor.multi_user.identity import get_user_by_id

from .catalog import CatalogError, Plan, PlanCatalog, load_catalog
from .models import Entitlement, EntitlementError, utc_now
from .service import record_provider_activation

logger = logging.getLogger(__name__)

CHECKOUT_UNAVAILABLE = "checkout-unavailable"


class CheckoutError(RuntimeError):
    """Base class for checkout failures."""


class CheckoutUnavailable(CheckoutError):
    """Checkout cannot start; ``code`` explains which decision is missing."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class CheckoutRejected(CheckoutError):
    """A provider event was not accepted; ``code`` is a safe machine code."""

    def __init__(self, code: str, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class CheckoutSession:
    provider: str
    session_id: str
    redirect_url: str


@dataclass(frozen=True, slots=True)
class ProviderEvent:
    """What a *verifying* provider hands back, already authenticated."""

    event_id: str
    kind: str  # "subscription.activated" for now
    account_id: str
    plan_id: str
    starts_at: str | None = None
    expires_at: str | None = None
    note: str = ""


@runtime_checkable
class PaymentProvider(Protocol):
    """Minimal surface an approved provider must implement."""

    id: str

    def create_checkout(
        self, *, account_id: str, plan: Plan, currency: str, locale: str | None
    ) -> CheckoutSession: ...

    def verify_event(
        self, *, headers: Mapping[str, str], body: bytes
    ) -> ProviderEvent | None: ...


_PROVIDERS: dict[str, PaymentProvider] = {}


def register_provider(provider: PaymentProvider) -> None:
    """Register an approved provider implementation (server-side only)."""
    provider_id = str(getattr(provider, "id", "") or "").strip()
    if not provider_id:
        raise ValueError("A payment provider needs an id")
    if not callable(getattr(provider, "create_checkout", None)):
        raise ValueError("A payment provider must implement create_checkout")
    if not callable(getattr(provider, "verify_event", None)):
        raise ValueError("A payment provider must implement verify_event")
    _PROVIDERS[provider_id] = provider


def unregister_provider(provider_id: str) -> None:
    _PROVIDERS.pop(str(provider_id), None)


def registered_providers() -> tuple[str, ...]:
    return tuple(sorted(_PROVIDERS))


def _catalog() -> PlanCatalog:
    try:
        return load_catalog()
    except CatalogError as exc:
        raise CheckoutUnavailable("catalog-invalid", str(exc)) from exc


def checkout_availability(catalog: PlanCatalog | None = None) -> tuple[bool, str]:
    """Return ``(available, reason_code)`` for the customer-facing API."""
    active = catalog if catalog is not None else _catalog()
    if not active.configured:
        return False, "catalog-unconfigured"
    if not active.checkout_provider:
        return False, "provider-not-approved"
    if active.checkout_provider not in _PROVIDERS:
        return False, "provider-not-registered"
    return True, ""


def start_checkout(
    *,
    account_id: str,
    plan_id: str,
    locale: str | None = None,
    catalog: PlanCatalog | None = None,
) -> CheckoutSession:
    """Open a hosted checkout — impossible until a provider is approved."""
    active = catalog if catalog is not None else _catalog()
    available, reason = checkout_availability(active)
    if not available:
        raise CheckoutUnavailable(reason, _unavailable_message(reason))
    plan = active.find(plan_id)
    if plan is None:
        raise CheckoutUnavailable("unknown-plan", "That plan is not offered.")
    provider = _PROVIDERS[str(active.checkout_provider)]
    return provider.create_checkout(
        account_id=account_id,
        plan=plan,
        currency=active.currency,
        locale=locale,
    )


def _unavailable_message(reason: str) -> str:
    if reason == "catalog-unconfigured":
        return "No plans or prices have been approved yet, so purchasing is not open."
    if reason == "provider-not-approved":
        return "No payment provider has been approved, so purchasing is not open."
    if reason == "provider-not-registered":
        return "The configured payment provider is not available on this server."
    return "Checkout is not available."


def handle_provider_event(
    provider_id: str, *, headers: Mapping[str, str], body: bytes
) -> dict[str, Any]:
    """Reconcile one provider callback. Never trusts the body by itself."""
    provider = _PROVIDERS.get(str(provider_id or ""))
    if provider is None:
        raise CheckoutRejected("unknown-provider", "Unknown payment provider.", status_code=404)
    try:
        event = provider.verify_event(headers=headers, body=body)
    except Exception:  # pragma: no cover - a provider bug must not grant access
        logger.exception("Payment provider %s failed to verify an event", provider_id)
        raise CheckoutRejected("verification-failed", "The event could not be verified.") from None
    if event is None:
        raise CheckoutRejected("invalid-signature", "Invalid event signature.", status_code=400)
    if str(event.kind or "") != "subscription.activated":
        raise CheckoutRejected(
            "unsupported-event", "This event type does not change entitlements.", status_code=202
        )
    account_id = str(event.account_id or "")
    if not account_id or get_user_by_id(account_id) is None:
        raise CheckoutRejected("unknown-account", "The account is not known.", status_code=404)
    try:
        entitlement: Entitlement = record_provider_activation(
            user_id=account_id,
            plan_id=str(event.plan_id or ""),
            provider_event_id=str(event.event_id or ""),
            starts_at=event.starts_at,
            expires_at=event.expires_at,
            reason=event.note or f"Verified {provider_id} event {event.event_id}",
            now=utc_now(),
        )
    except EntitlementError as exc:
        raise CheckoutRejected("activation-refused", str(exc), status_code=409) from exc
    return {
        "ok": True,
        "provider": provider_id,
        "event_id": event.event_id,
        "entitlement_id": entitlement.id,
        "status": "applied",
    }
