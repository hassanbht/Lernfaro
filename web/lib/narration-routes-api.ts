import { apiFetch, apiUrl } from "@/lib/api";

/**
 * Per-locale narration routing.
 *
 * These payloads contain **no credential** and never will: the backend stores a
 * provider id, a model id, a voice id and an optional style. Whether the provider
 * has a key is reported as a boolean (`credential_present`), which is the only
 * thing this interface is allowed to know about it.
 */

export interface NarrationProviderSpec {
  provider: string;
  label: string;
  models: string[];
  voices: string[];
  default_model: string;
  default_voice: string;
  supports_style: boolean;
  credential_env: string;
}

export interface NarrationRoute {
  locale: string;
  provider: string;
  model: string;
  voice: string;
  style: string;
  enabled: boolean;
}

/**
 * One locale's resolved state. Deliberately six separate booleans, because each
 * has a different fix:
 *
 * - `configured` — a valid route is stored;
 * - `credential_present` — the provider's key exists on the server;
 * - `available` — the provider's own switch and budget allow it;
 * - `eligible` — a recorded determination says the provider's terms cover this
 *   product's audience (which includes users under 18);
 * - `approved` — the egress policy permits it in this runtime;
 * - `ready` — all of the above.
 *
 * Only `ready` means a lesson may speak, and it is still not a claim that any
 * audio has been produced.
 *
 * `eligible` is reported and never writable from here: there is no field in
 * `NarrationRoute` for it, because it is an operator determination recorded on the
 * server rather than an interface setting.
 */
export interface NarrationRouteState {
  locale: string;
  resolved: boolean;
  configured: boolean;
  credential_present: boolean;
  available: boolean;
  eligible: boolean;
  approved: boolean;
  ready: boolean;
  enabled: boolean;
  provider: string;
  provider_label: string;
  model: string;
  voice: string;
  style: string;
  source: string;
  endpoint_host: string;
  reason_key: string;
  detail: string;
  production_gate?: { enabled?: boolean; ceiling_usd?: number };
  budget?: { max_usd?: number | null; spent_usd?: number; ceiling_usd?: number };
  eligibility?: {
    status?: string;
    determined?: boolean;
    eligible?: boolean;
    detail?: string;
    restrictions?: { code: string; summary: string; source: string; effective: string }[];
  };
  eligibility_requirements?: string[];
}

export interface NarrationRoutesPayload {
  version: number;
  storage: string;
  lesson_locale: string;
  providers: NarrationProviderSpec[];
  locales: string[];
  states: NarrationRouteState[];
  routes: NarrationRoute[];
}

export interface NarrationRouteValidation {
  valid: boolean;
  results: {
    locale: string;
    ok: boolean;
    reason_key: string;
    detail: string;
    provider?: string;
    model?: string;
    voice?: string;
  }[];
}

async function unwrap<T>(response: Response): Promise<T> {
  if (!response.ok) {
    throw await responseError(response);
  }
  return (await response.json()) as T;
}

async function responseError(response: Response): Promise<Error> {
  const payload = await response.json().catch(() => ({}));
  const detail = (payload as { detail?: unknown })?.detail;
  const message =
    typeof detail === "string"
      ? detail
      : typeof (detail as { message?: unknown } | undefined)?.message === "string"
        ? (detail as { message: string }).message
        : null;
  return new Error(message || `Request failed (${response.status})`);
}

export async function getNarrationRoutes(): Promise<NarrationRoutesPayload> {
  return unwrap(
    await apiFetch(apiUrl("/api/settings/narration-routes"), { cache: "no-store" }),
  );
}

export async function saveNarrationRoutes(
  routes: NarrationRoute[],
): Promise<NarrationRoutesPayload> {
  return unwrap(
    await apiFetch(apiUrl("/api/settings/narration-routes"), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ routes }),
    }),
  );
}

/**
 * Check a draft without saving it.
 *
 * This is a pure validation call: it makes no synthesis request and no network
 * call to a provider, so it costs nothing and can be pressed freely.
 */
export async function validateNarrationRoutes(
  routes: NarrationRoute[],
): Promise<NarrationRouteValidation> {
  return unwrap(
    await apiFetch(apiUrl("/api/settings/narration-routes/validate"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ routes }),
    }),
  );
}
