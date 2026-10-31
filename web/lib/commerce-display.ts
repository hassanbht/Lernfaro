import type { Language } from "@/lib/datetime";
import { getLocale } from "@/lib/datetime";
import type { EntitlementStatus, EntitlementSummary, PlanPrice } from "@/lib/commerce-api";

/**
 * Presentation-only helpers for the commerce screens.
 *
 * Nothing here decides access: the status shown is the one the server computed
 * for "now", and these helpers only pick a label, a color tone and a localized
 * number format.
 */

export const STATUS_LABEL_KEYS: Record<EntitlementStatus, string> = {
  active: "Active",
  pending: "Pending",
  expired: "Expired",
  cancelled: "Cancelled",
  revoked: "Revoked",
};

export type StatusTone = "positive" | "pending" | "muted" | "negative";

export function statusTone(status: EntitlementStatus): StatusTone {
  if (status === "active") return "positive";
  if (status === "pending") return "pending";
  if (status === "expired") return "muted";
  return "negative";
}

export const INTERVAL_LABEL_KEYS: Record<string, string> = {
  week: "per week",
  month: "per month",
  year: "per year",
  once: "one-time",
};

export function intervalLabelKey(interval: string | null | undefined): string | null {
  if (!interval) return null;
  return INTERVAL_LABEL_KEYS[interval] ?? null;
}

/**
 * Format an operator-supplied price.
 *
 * The amount is a decimal string on purpose (no float rounding), so it is parsed
 * only for `Intl`; if the currency is unusable the raw pair is shown rather than
 * a wrong symbol.
 */
export function formatPrice(price: PlanPrice | null | undefined, lang: Language): string | null {
  if (!price) return null;
  const amount = Number(price.amount);
  if (!Number.isFinite(amount)) return `${price.amount} ${price.currency}`;
  try {
    return new Intl.NumberFormat(getLocale(lang), {
      style: "currency",
      currency: price.currency,
    }).format(amount);
  } catch {
    return `${price.amount} ${price.currency}`;
  }
}

export const CHECKOUT_REASON_KEYS: Record<string, string> = {
  "catalog-unconfigured": "No plans or prices have been approved yet.",
  "provider-not-approved": "No payment provider has been approved yet.",
  "provider-not-registered": "The payment provider is not available on this server.",
  "unknown-plan": "That plan is not offered.",
};

/** Translation key explaining why purchasing is closed, or null when open. */
export function checkoutReasonKey(reason: string | null | undefined): string | null {
  if (!reason) return null;
  return CHECKOUT_REASON_KEYS[reason] ?? "Purchasing is not open yet.";
}

export function isEntitlementActive(entitlement: EntitlementSummary): boolean {
  return entitlement.status === "active";
}

export function activeEntitlement(
  entitlements: EntitlementSummary[],
): EntitlementSummary | undefined {
  return entitlements.find(isEntitlementActive);
}

export const SOURCE_LABEL_KEYS: Record<string, string> = {
  "admin-grant": "Granted by an administrator",
  provider: "Activated by the payment provider",
  migration: "Migrated from an earlier record",
};

export function sourceLabelKey(source: string | null | undefined): string {
  if (!source) return "Granted by an administrator";
  return SOURCE_LABEL_KEYS[source] ?? "Granted by an administrator";
}

export const RENEWAL_LABEL_KEYS: Record<string, string> = {
  auto: "Renews automatically",
  manual: "Renews manually",
  none: "Does not renew",
};

export function renewalLabelKey(renewal: string | null | undefined): string {
  if (!renewal) return "Does not renew";
  return RENEWAL_LABEL_KEYS[renewal] ?? "Does not renew";
}
