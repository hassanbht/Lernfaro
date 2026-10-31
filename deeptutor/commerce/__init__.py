"""Product commerce: plan catalog, entitlements, and the checkout boundary.

Public surface used by the API layer:

* :mod:`deeptutor.commerce.catalog` — operator-supplied plans (never invented).
* :mod:`deeptutor.commerce.service` — grants, lifecycle, and the feature gate.
* :mod:`deeptutor.commerce.checkout` — provider boundary; nothing can be
  purchased until an owner-approved provider is registered.
"""

from .catalog import CatalogError, Plan, PlanCatalog, PlanPrice, load_catalog
from .checkout import (
    CheckoutRejected,
    CheckoutSession,
    CheckoutUnavailable,
    PaymentProvider,
    ProviderEvent,
    checkout_availability,
    handle_provider_event,
    register_provider,
    registered_providers,
    start_checkout,
    unregister_provider,
)
from .models import (
    EffectiveStatus,
    Entitlement,
    EntitlementConflict,
    EntitlementError,
    EntitlementNotFound,
    EntitlementStorageError,
    EntitlementValidationError,
)
from .service import (
    DEFAULT_PERIOD_DAYS,
    MAX_PERIOD_DAYS,
    CatalogNotConfigured,
    DuplicateEntitlement,
    FeatureDecision,
    PlanUnknown,
    account_entitlements,
    account_features,
    admin_directory,
    cancel,
    customer_snapshot,
    evaluate_feature,
    grant_manual,
    record_provider_activation,
    renew,
    revoke,
)

__all__ = [
    "CatalogError",
    "CatalogNotConfigured",
    "CheckoutRejected",
    "CheckoutSession",
    "CheckoutUnavailable",
    "DEFAULT_PERIOD_DAYS",
    "DuplicateEntitlement",
    "EffectiveStatus",
    "Entitlement",
    "EntitlementConflict",
    "EntitlementError",
    "EntitlementNotFound",
    "EntitlementStorageError",
    "EntitlementValidationError",
    "FeatureDecision",
    "MAX_PERIOD_DAYS",
    "PaymentProvider",
    "Plan",
    "PlanCatalog",
    "PlanPrice",
    "PlanUnknown",
    "ProviderEvent",
    "account_entitlements",
    "account_features",
    "admin_directory",
    "cancel",
    "checkout_availability",
    "customer_snapshot",
    "evaluate_feature",
    "grant_manual",
    "handle_provider_event",
    "load_catalog",
    "record_provider_activation",
    "register_provider",
    "registered_providers",
    "renew",
    "revoke",
    "start_checkout",
    "unregister_provider",
]
