import type { TFunction } from "i18next";

import { apiFetch, apiUrl } from "@/lib/api";

/**
 * The deployment's declared audience, and this account's standing under it.
 *
 * This is a *report* of a server decision, never the decision itself: the backend
 * refuses every gated route whether or not a page chose to render a gate. The
 * client reads these facts for two purposes only — to show a person why they are
 * blocked, and to give them the single action that unblocks them.
 *
 * The declaration text is served, not written here, so the words an account
 * agrees to and the words the server records cannot drift apart.
 */
export interface AudiencePolicyView {
  mode: string;
  configured: boolean;
  adults_only: boolean;
  min_age: number;
  policy_version: string;
  /** Canonical English declaration, age substituted. What the record asserts. */
  declaration: string;
  /**
   * The same sentence with `{{age}}` left as a placeholder, and the key the
   * interface looks up in its own catalogs so a reader sees the declaration in
   * their language. Absent from an older backend, in which case `declaration`
   * is shown verbatim.
   */
  declaration_key?: string;
  env: string;
  detail: string;
}

export interface AudienceAccountView {
  audience_mode?: string;
  /**
   * Whose acceptance this is: `account` for a signed-in account, `local_install`
   * for a deployment running without accounts.
   */
  scope?: "account" | "local_install";
  required: boolean;
  satisfied: boolean;
  accepted_at: string;
  accepted_version: string;
  policy_version: string;
  min_age: number;
  reason_key: string;
  detail: string;
}

export interface AudienceView {
  policy: AudiencePolicyView;
  account: AudienceAccountView | null;
}

/** Whether this deployment is configured to serve adults only. */
export function isAdultsOnly(view: AudienceView | null | undefined): boolean {
  return Boolean(view?.policy?.adults_only);
}

/**
 * The declaration text to display, in the reader's language.
 *
 * The server sends the sentence as a message key plus the canonical English. The
 * key is resolved through the catalogs like any other message, so a translated
 * locale shows the promise it is actually making rather than an English sentence
 * above localized buttons. A locale that has not translated it falls back to the
 * canonical English — never to a raw `{{age}}` placeholder, which is why the
 * fallback is passed explicitly instead of relying on i18next returning the key.
 */
export function declarationText(policy: AudiencePolicyView, t: TFunction): string {
  const key = policy.declaration_key;
  if (!key) return policy.declaration;
  return String(
    t(key, { age: policy.min_age, defaultValue: policy.declaration }),
  );
}

/**
 * Whether the shell must ask before rendering the application.
 *
 * Deliberately conservative: an unreadable audience block asks nothing, because
 * the server is already refusing; a *missing* account block for an authenticated
 * user also asks nothing rather than inventing a refusal the server did not make.
 */
export function needsAgeDeclaration(view: AudienceView | null | undefined): boolean {
  const account = view?.account;
  return Boolean(account?.required && !account.satisfied);
}

/**
 * A refusal to record the declaration, keeping the server's reason.
 *
 * The gate needs the reason as a *key*, not as a sentence: the server's sentence
 * is English, and showing it inside a Persian dialog is the same defect as
 * rendering the declaration in English. `message` is kept as the fallback for a
 * reason a catalog has not translated yet.
 */
export class AudienceAcknowledgementError extends Error {
  constructor(
    readonly reasonKey: string,
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "AudienceAcknowledgementError";
  }
}

/**
 * Refusals the interface can explain in the reader's own language.
 *
 * Deliberately short: only reasons a person can actually reach from this screen.
 * An unreadable acceptance store is one of them — it fails closed, and without a
 * line here the person is left staring at an English sentence and a button that
 * will never work until an operator repairs the file.
 */
const ACKNOWLEDGEMENT_REASONS: Record<string, string> = {
  audienceRecordUnavailable:
    "The declaration could not be saved because the server's record is unreadable. An operator has to repair it.",
};

/** The message to show for a failed acknowledgement, translated when possible. */
export function acknowledgementErrorMessage(error: unknown, t: TFunction): string {
  if (
    error instanceof AudienceAcknowledgementError &&
    error.reasonKey in ACKNOWLEDGEMENT_REASONS
  ) {
    return String(
      t(ACKNOWLEDGEMENT_REASONS[error.reasonKey], { defaultValue: error.message }),
    );
  }
  return error instanceof Error ? error.message : String(error);
}

/**
 * POST the age declaration. Returns the refreshed standing.
 *
 * The version is echoed deliberately: if the declaration changed between reading
 * and accepting it, the server refuses rather than recording consent for text the
 * person never saw.
 */
export async function acknowledgeAgeDeclaration(
  policyVersion: string,
): Promise<AudienceAccountView> {
  const response = await apiFetch(apiUrl("/api/audience/acknowledge"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ accept: true, policy_version: policyVersion }),
    cache: "no-store",
  });
  const payload = (await response.json().catch(() => ({}))) as {
    account?: AudienceAccountView;
    detail?: unknown;
  };
  if (!response.ok) {
    const detail = payload.detail;
    const structured = (
      detail && typeof detail === "object" ? detail : {}
    ) as { reason_key?: unknown; message?: unknown };
    const message =
      typeof detail === "string"
        ? detail
        : typeof structured.message === "string"
          ? structured.message
          : null;
    throw new AudienceAcknowledgementError(
      typeof structured.reason_key === "string" ? structured.reason_key : "",
      message || `Could not save the declaration (${response.status})`,
      response.status,
    );
  }
  return (
    payload.account ?? {
      required: true,
      satisfied: true,
      accepted_at: "",
      accepted_version: policyVersion,
      policy_version: policyVersion,
      min_age: 18,
      reason_key: "",
      detail: "",
    }
  );
}
