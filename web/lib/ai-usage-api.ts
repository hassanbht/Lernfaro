import { apiFetch, apiUrl } from "@/lib/api";

/**
 * Client for the AI usage accounting endpoints (Phase 1J.3-C4/C5).
 *
 * These types mirror the backend contracts exactly. The one deliberate absence
 * is an overall "total spend": the backend reports confirmed, estimated,
 * reserved, held and released capacity as separate buckets, and merging them
 * here would invent a number no ledger records.
 */

export type UsagePeriod = "today" | "last7" | "last30" | "all";

export interface UsageCounts {
  requests: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_input_tokens: number;
  reasoning_tokens: number;
}

export interface UsageBucket {
  confirmed: UsageCounts;
  estimated: UsageCounts;
  held_conservative: UsageCounts;
  outstanding_reserved: UsageCounts;
  released: UsageCounts;
  request_status: Record<string, number>;
  unknown_usage_requests: number;
  stale_reservations: { requests: number; held_tokens: number };
  over_reservation_requests: number;
}

export interface UnmeteredPath {
  capability: string;
  path: string;
  accounting_coverage: "unverified_or_unmetered";
  detail: string;
}

export interface Coverage {
  instrumented: string;
  unmetered: UnmeteredPath[];
  statement: string;
  hard_quota_ready: boolean;
}

export interface MediaCapabilityUsage {
  capability: string;
  modality: string;
  invocations: number;
  outstanding: number;
  charge_unknown: number;
  units: Record<string, { requested: number; observed: number }>;
  provenance: Record<string, number>;
}

/** Media provider invocations, in their own native units. */
export interface MediaSummary {
  totals: { invocations: number; charge_unknown: number; outstanding: number };
  by_capability: Record<string, MediaCapabilityUsage>;
  statement: string;
}

export interface PolicyDimension {
  dimension: string;
  unit: string;
  evidence: "measured" | "derived" | string;
  window: string;
  window_kind: string;
  window_start: string;
  window_end: string;
  scope: string;
  threshold: number;
  confirmed: number;
  estimated: number;
  reserved: number;
  held_conservative: number;
  upper_bound: number;
  remaining_from_confirmed: number;
  remaining_from_upper_bound: number;
  remaining_is_estimate: boolean;
  charge_unknown_invocations: number;
  status: string;
  enforcement_eligible: boolean;
  enforced: boolean;
}

/** One shadow policy verdict, recorded at a real dispatch boundary. */
export interface ShadowDecision {
  created_at: string;
  dimension: string;
  unit: string;
  capability: string;
  provider: string;
  model: string;
  verdict: string;
  reason_code: string;
  threshold: number | null;
  projected: number | null;
  confirmed: number;
  estimated: number;
  reserved: number;
  held_conservative: number;
  unsplit: number;
  enforcement_eligible: boolean;
  policy_version: number;
  window_start: string;
  window_end: string;
  /**
   * False when the numbers came from several independent per-owner databases,
   * so no single transaction could have protected the decision.
   */
  atomic_across_owners: boolean;
  /** Which reservations fed the verdict; `sample` is bounded, `count` is not. */
  contributing: { count: number; sample: string[] };
}

/**
 * How a future admission gate would have treated each dispatch.
 *
 * `enforced` is always false: these counts describe decisions that did not
 * change request admission.
 */
export interface ShadowSummary {
  evaluations: number;
  /** Verdicts computed across independent per-owner databases. */
  non_atomic_evaluations: number;
  atomic_across_owners: boolean;
  verdicts: Record<string, number>;
  would_admit: number;
  would_deny: number;
  indeterminate: number;
  not_enforceable: number;
  by_dimension: Record<string, { total: number; verdicts: Record<string, number> }>;
  recent: ShadowDecision[];
  enforced: boolean;
  statement: string;
}

/** The audit-only view of the organization's configured thresholds. */
export interface PolicyAudit {
  version: number;
  mode: string;
  audit_only: boolean;
  configured: boolean;
  evaluated_at: string;
  scope: string;
  dimensions: Record<string, PolicyDimension>;
  statement: string;
}

export interface UsageSummary {
  window: {
    period: string;
    timezone: string;
    start: string;
    end: string;
    bucket: string;
  };
  scope: { kind: "user" | "installation"; owner_id: string | null; ledgers_read: number };
  totals: UsageBucket;
  by_capability: Record<string, UsageBucket>;
  by_model: Record<string, UsageBucket>;
  by_provider: Record<string, UsageBucket>;
  by_user?: Record<string, UsageBucket>;
  settlement: { requests: number; tokens: number; window?: unknown };
  truncated: boolean;
  sampled_requests: number;
  coverage: Coverage;
  media?: MediaSummary;
  policy?: PolicyAudit;
  shadow?: ShadowSummary;
}

export interface UsageRequestRow {
  reservation_id: string;
  created_at: string | null;
  settled_at: string | null;
  capability: string;
  provider: string;
  model: string;
  status: string;
  reservation_state: string;
  usage_category: "confirmed" | "estimated" | "held" | "reserved" | "released" | string;
  usage_source: string;
  usage_confidence: string;
  dispatch_proven: boolean;
  attempt_index: number;
  tokens: number;
  reserved_tokens: number;
  reported_tokens: number | null;
  owner_id?: string;
}

export interface UsageRequestPage {
  pagination: { limit: number; offset: number; total: number; has_more: boolean };
  requests: UsageRequestRow[];
}

export interface Diagnostics {
  ledgers: Array<Record<string, unknown>>;
  totals: UsageBucket;
  coverage: Coverage;
  [key: string]: unknown;
}

export interface ReconciliationProposal {
  action: "mark_reviewed_hold_retained" | "release_proven_non_dispatched";
  allowed: boolean;
  reason: string;
  changes_capacity: boolean;
}

export interface ReconciliationQueueRow {
  reservation_id: string;
  owner_id: string;
  created_at: string | null;
  capability: string;
  provider: string;
  model: string;
  status: string;
  reservation_state: string;
  dispatch_proven: boolean;
  dispatch_state: string;
  reserved_tokens: number;
  reported_tokens: number | null;
  usage_category: string;
  proposals: ReconciliationProposal[];
}

export interface ReconciliationQueue {
  pagination: { limit: number; offset: number; total: number; has_more: boolean };
  reservations: ReconciliationQueueRow[];
  actions: string[];
  reason_codes: string[];
}

export interface ReconciliationDetail {
  reservation: Record<string, unknown>;
  owner_id: string;
  audit_events: Array<Record<string, unknown>>;
  allowed_actions: string[];
  read_only: boolean;
}

function query(params: Record<string, string | number | undefined>): string {
  // The backend's periods are today | yesterday | last7 | last30 | range; there
  // is no "all". Translate the open-ended choice into a range that starts before
  // this product existed, so "All time" cannot become a 400.
  if (params.period === "all") {
    params = {
      ...params,
      period: "range",
      start: params.start || "2020-01-01",
      end: params.end || new Date().toISOString().slice(0, 10),
    };
  }
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "") continue;
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

async function getJson<T>(path: string): Promise<T> {
  const res = await apiFetch(apiUrl(path));
  if (!res.ok) {
    // Sanitized: the server's message only, never a raw body or stack.
    let message = `Request failed (${res.status})`;
    try {
      const payload = (await res.json()) as { detail?: unknown };
      if (typeof payload.detail === "string") message = payload.detail;
      else if (payload.detail && typeof payload.detail === "object") {
        const detail = payload.detail as { message?: unknown };
        if (typeof detail.message === "string") message = detail.message;
      }
    } catch {
      /* keep the status message */
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

export interface WindowArgs {
  period: UsagePeriod;
  start?: string;
  end?: string;
}

export function fetchMyUsage(args: WindowArgs): Promise<UsageSummary> {
  return getJson<UsageSummary>(`/api/ai/usage/me${query({ ...args })}`);
}

export function fetchMyRequests(
  args: WindowArgs & { limit?: number; offset?: number; category?: string },
): Promise<UsageRequestPage> {
  return getJson<UsageRequestPage>(`/api/ai/usage/me/requests${query({ ...args })}`);
}

export function fetchInstallationUsage(args: WindowArgs): Promise<UsageSummary> {
  return getJson<UsageSummary>(`/api/admin/ai/usage/summary${query({ ...args })}`);
}

export function fetchUsersUsage(args: WindowArgs): Promise<UsageSummary> {
  return getJson<UsageSummary>(`/api/admin/ai/usage/users${query({ ...args })}`);
}

export function fetchCapabilitiesUsage(args: WindowArgs): Promise<UsageSummary> {
  return getJson<UsageSummary>(`/api/admin/ai/usage/capabilities${query({ ...args })}`);
}

export function fetchModelsUsage(args: WindowArgs): Promise<UsageSummary> {
  return getJson<UsageSummary>(`/api/admin/ai/usage/models${query({ ...args })}`);
}

export function fetchAdminRequests(
  args: WindowArgs & {
    limit?: number;
    offset?: number;
    category?: string;
    user_id?: string;
    capability?: string;
    model?: string;
    request_status?: string;
  },
): Promise<UsageRequestPage> {
  return getJson<UsageRequestPage>(`/api/admin/ai/usage/requests${query({ ...args })}`);
}

export function fetchDiagnostics(args: WindowArgs & { stale_seconds?: number }): Promise<Diagnostics> {
  return getJson<Diagnostics>(`/api/admin/ai/usage/diagnostics${query({ ...args })}`);
}

export function fetchReconciliationQueue(
  args: WindowArgs & { limit?: number; offset?: number; owner_id?: string },
): Promise<ReconciliationQueue> {
  return getJson<ReconciliationQueue>(`/api/admin/ai/usage/reconciliation${query({ ...args })}`);
}

export function fetchReconciliationDetail(
  reservationId: string,
  args: WindowArgs & { owner_id?: string },
): Promise<ReconciliationDetail> {
  return getJson<ReconciliationDetail>(
    `/api/admin/ai/usage/reconciliation/${encodeURIComponent(reservationId)}${query({ ...args })}`,
  );
}

export interface ReconcileArgs {
  owner_id: string;
  action: ReconciliationProposal["action"];
  reason_code: string;
  idempotency_key: string;
  justification?: string;
  evidence_ref?: string;
}

export interface ReconcileResult {
  applied: boolean;
  duplicate: boolean;
  capacity_changed: boolean;
  reservation: Record<string, unknown>;
  audit: Record<string, unknown>;
}

export async function reconcileReservation(
  reservationId: string,
  body: ReconcileArgs,
): Promise<ReconcileResult> {
  const res = await apiFetch(
    apiUrl(`/api/admin/ai/usage/reconciliation/${encodeURIComponent(reservationId)}`),
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  );
  const payload = (await res.json().catch(() => ({}))) as {
    detail?: { message?: string; allowed_actions?: string[] } | string;
  };
  if (!res.ok) {
    const detail = payload?.detail;
    if (typeof detail === "string") throw new Error(detail);
    if (detail && typeof detail === "object") {
      const error = new Error(detail.message || `Request failed (${res.status})`);
      (error as Error & { allowedActions?: string[] }).allowedActions = detail.allowed_actions;
      throw error;
    }
    throw new Error(`Request failed (${res.status})`);
  }
  return payload as unknown as ReconcileResult;
}

/** A stable key for one intended decision, so a retry replays instead of duplicating. */
export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return `ui-${crypto.randomUUID()}`;
  }
  return `ui-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
