import { apiFetch, apiUrl } from "@/lib/api";
import type { AccountRole } from "@/lib/account-role";

/**
 * Client for the customer and admin commerce endpoints.
 *
 * The server is the only authority on plans, prices and entitlement state;
 * everything here is display data. Nothing in this module decides access, and a
 * failure never invents a subscription.
 */

export interface PlanPrice {
  amount: string;
  currency: string;
  interval: string;
}

export interface PlanSummary {
  id: string;
  name: string;
  description: string;
  features: string[];
  price: PlanPrice | null;
  trial_days: number | null;
}

export interface CatalogResponse {
  configured: boolean;
  currency: string | null;
  plans: PlanSummary[];
  enforcement: { enabled: boolean; features: string[] };
  checkout: { available: boolean; reason: string | null };
  catalog_error?: string | null;
}

export type EntitlementStatus = "pending" | "active" | "expired" | "cancelled" | "revoked";

export interface EntitlementSummary {
  id: string;
  plan_id: string;
  features: string[];
  status: EntitlementStatus;
  starts_at: string | null;
  expires_at: string | null;
  renewal: "none" | "manual" | "auto";
  cancel_at_period_end: boolean;
  cancelled_at: string | null;
  source: string;
  plan?: PlanSummary;
}

export interface SubscriptionResponse {
  account_id: string;
  catalog_configured: boolean;
  catalog_error: string | null;
  currency: string | null;
  entitlements: EntitlementSummary[];
  active_plan_ids: string[];
  features: string[];
  enforcement: { enabled: boolean; features: string[] };
}

export interface AdminAccountRow {
  id: string;
  username: string;
  role: AccountRole;
  disabled: boolean;
  created_at: string;
  error: string | null;
  entitlements: EntitlementSummary[];
}

export interface AdminDirectoryResponse {
  total: number;
  limit: number;
  offset: number;
  catalog_configured: boolean;
  catalog_error: string | null;
  plans: PlanSummary[];
  rows: AdminAccountRow[];
  accounts_with_records: number;
}

export interface CommerceAuditEntry {
  time: string;
  actor_username?: string;
  action: string;
  target_user_id?: string;
  summary?: Record<string, unknown>;
}

export interface GrantEntitlementInput {
  userId: string;
  planId: string;
  periodDays: number;
  reason: string;
}

/** A failure the UI can map to a localized explanation by `code`. */
export class CommerceApiError extends Error {
  readonly code: string;
  readonly status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = "CommerceApiError";
    this.code = code;
    this.status = status;
  }
}

async function readError(response: Response, fallback: string): Promise<CommerceApiError> {
  let code = "request-failed";
  let message = fallback;
  try {
    const body = (await response.json()) as {
      detail?: string | { code?: string; message?: string };
    };
    if (typeof body.detail === "string") {
      message = body.detail;
    } else if (body.detail && typeof body.detail === "object") {
      if (typeof body.detail.code === "string") code = body.detail.code;
      if (typeof body.detail.message === "string") message = body.detail.message;
    }
  } catch {
    // A non-JSON error body keeps the fallback message.
  }
  return new CommerceApiError(code, message, response.status);
}

function localeQuery(locale?: string | null): string {
  return locale ? `?locale=${encodeURIComponent(locale)}` : "";
}

export async function fetchCatalog(locale?: string | null): Promise<CatalogResponse> {
  const response = await apiFetch(apiUrl(`/api/commerce/catalog${localeQuery(locale)}`));
  if (!response.ok) throw await readError(response, "Failed to load plans");
  return (await response.json()) as CatalogResponse;
}

export async function fetchMySubscription(
  locale?: string | null,
): Promise<SubscriptionResponse> {
  const response = await apiFetch(apiUrl(`/api/commerce/me${localeQuery(locale)}`));
  if (!response.ok) throw await readError(response, "Failed to load subscription");
  return (await response.json()) as SubscriptionResponse;
}

/**
 * Ask the server to open a hosted checkout.
 *
 * Returns the provider's redirect URL, or throws a `CommerceApiError` whose
 * code is one of `catalog-unconfigured`, `provider-not-approved`,
 * `provider-not-registered`, `unknown-plan`. The browser never grants anything.
 */
export async function startCheckout(
  planId: string,
  locale?: string | null,
): Promise<{ provider: string; session_id: string; redirect_url: string }> {
  const response = await apiFetch(apiUrl("/api/commerce/checkout"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ plan_id: planId, locale: locale ?? null }),
  });
  if (!response.ok) throw await readError(response, "Checkout is not available");
  return (await response.json()) as {
    provider: string;
    session_id: string;
    redirect_url: string;
  };
}

export async function fetchAdminDirectory(options: {
  query?: string;
  limit?: number;
  offset?: number;
  locale?: string | null;
}): Promise<AdminDirectoryResponse> {
  const params = new URLSearchParams({
    query: options.query ?? "",
    limit: String(options.limit ?? 25),
    offset: String(options.offset ?? 0),
  });
  if (options.locale) params.set("locale", options.locale);
  const response = await apiFetch(apiUrl(`/api/commerce/admin/entitlements?${params}`));
  if (!response.ok) throw await readError(response, "Failed to load subscriptions");
  return (await response.json()) as AdminDirectoryResponse;
}

async function postAdmin(path: string, body: unknown, fallback: string) {
  const response = await apiFetch(apiUrl(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw await readError(response, fallback);
  return (await response.json()) as { entitlement: EntitlementSummary };
}

export async function grantEntitlement(
  input: GrantEntitlementInput,
): Promise<EntitlementSummary> {
  const data = await postAdmin(
    "/api/commerce/admin/entitlements",
    {
      user_id: input.userId,
      plan_id: input.planId,
      period_days: input.periodDays,
      reason: input.reason,
    },
    "Failed to grant the plan",
  );
  return data.entitlement;
}

export async function revokeEntitlement(
  entitlementId: string,
  input: { userId: string; reason: string },
): Promise<EntitlementSummary> {
  const data = await postAdmin(
    `/api/commerce/admin/entitlements/${encodeURIComponent(entitlementId)}/revoke`,
    { user_id: input.userId, reason: input.reason },
    "Failed to revoke the entitlement",
  );
  return data.entitlement;
}

export async function extendEntitlement(
  entitlementId: string,
  input: { userId: string; expiresAt: string; reason: string },
): Promise<EntitlementSummary> {
  const data = await postAdmin(
    `/api/commerce/admin/entitlements/${encodeURIComponent(entitlementId)}/renew`,
    { user_id: input.userId, expires_at: input.expiresAt, reason: input.reason },
    "Failed to extend the entitlement",
  );
  return data.entitlement;
}

export async function cancelEntitlement(
  entitlementId: string,
  input: { userId: string; atPeriodEnd: boolean; reason: string },
): Promise<EntitlementSummary> {
  const data = await postAdmin(
    `/api/commerce/admin/entitlements/${encodeURIComponent(entitlementId)}/cancel`,
    {
      user_id: input.userId,
      at_period_end: input.atPeriodEnd,
      reason: input.reason,
    },
    "Failed to cancel the entitlement",
  );
  return data.entitlement;
}

export async function fetchCommerceAudit(options: {
  userId?: string | null;
  limit?: number;
}): Promise<CommerceAuditEntry[]> {
  const params = new URLSearchParams({ limit: String(options.limit ?? 20) });
  if (options.userId) params.set("user_id", options.userId);
  const response = await apiFetch(apiUrl(`/api/commerce/admin/audit?${params}`));
  if (!response.ok) throw await readError(response, "Failed to load recent changes");
  const data = (await response.json()) as { entries: CommerceAuditEntry[] };
  return data.entries;
}
