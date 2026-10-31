import type { DraftStatus, QuestionDraft } from "@/lib/adaptive-practice-api";
import { AUTHORING_ERROR_KEYS } from "@/lib/adaptive-practice-display";

/**
 * Presentation-only helpers for reviewing AI question drafts.
 *
 * The server validates, resolves sources and publishes; nothing here decides
 * whether a draft is correct. Each helper returns an i18n key (the English
 * source sentence); unknown codes from a newer server fall back to a neutral
 * sentence rather than an identifier.
 */

/** Interface locales a draft can be requested in, mirroring the server list. */
export const DRAFT_LANGUAGES = ["en", "de", "de-AT", "fr", "fa-IR", "pl", "uk", "zh"] as const;

export const DRAFT_LANGUAGE_LABELS: Record<string, string> = {
  en: "English",
  de: "Deutsch",
  "de-AT": "Deutsch (Österreich)",
  fr: "Français",
  "fa-IR": "فارسی",
  pl: "Polski",
  uk: "Українська",
  zh: "中文",
};

const RTL_LANGUAGES = new Set(["fa-IR", "fa", "ar", "he"]);

/** Text direction for content written in `language` (independent of the UI language). */
export function draftDirection(language: string): "rtl" | "ltr" {
  return RTL_LANGUAGES.has(language) || language.startsWith("fa") ? "rtl" : "ltr";
}

/** The draft language closest to the interface language, if the generator supports it. */
export function defaultDraftLanguage(uiLanguage: string, supported: string[]): string {
  const candidates = [uiLanguage, uiLanguage.split("-")[0]];
  for (const candidate of candidates) {
    const match = supported.find((lang) => lang.toLowerCase() === candidate.toLowerCase());
    if (match) return match;
  }
  return supported.includes("en") ? "en" : (supported[0] ?? "en");
}

export const DISABLED_REASON_KEYS: Record<string, string> = {
  provider_not_approved:
    "AI question drafting is off: no generation provider has been approved for it. You can still write questions yourself.",
  approval_incomplete:
    "AI question drafting is off: its provider approval is incomplete. You can still write questions yourself.",
  approved_model_mismatch:
    "AI question drafting is off: the configured model is not the one approved for drafting. You can still write questions yourself.",
  test_provider_in_production:
    "AI question drafting is off: the test generator cannot run in production. You can still write questions yourself.",
  provider_unknown:
    "AI question drafting is off: the configured generator is not recognized. You can still write questions yourself.",
};

export function disabledReasonKey(reason: string): string {
  return (
    DISABLED_REASON_KEYS[reason] ??
    "AI question drafting is not available. You can still write questions yourself."
  );
}

export const DRAFT_STATUS_KEYS: Record<DraftStatus, string> = {
  needs_review: "Needs your review",
  approved: "Approved",
  rejected: "Rejected",
  stale_source: "Source changed",
  expired: "Expired",
};

export function draftStatusKey(status: string): string {
  return DRAFT_STATUS_KEYS[status as DraftStatus] ?? "Needs your review";
}

export const DRAFT_ERROR_KEYS: Record<string, string> = {
  ...AUTHORING_ERROR_KEYS,
  provider_not_approved: DISABLED_REASON_KEYS.provider_not_approved,
  language_unsupported: "That language is not supported for drafts.",
  language_not_approved:
    "The approved generator is not cleared for that language. Choose another language.",
  structured_output_unsupported: "The approved generator cannot produce structured drafts.",
  page_count: "Choose between one and three pages.",
  source_no_text: "The selected pages have no extractable text.",
  source_no_provenance:
    "This passage has no single PDF source, so questions cannot be grounded in it.",
  notebook_not_found: "That Notebook page was not found.",
  block_not_found: "That Notebook block was not found.",
  stale_source: "The source document changed. Generate new drafts from the current version.",
  draft_limit: "Review or reject your open drafts before generating more.",
  draft_closed: "This draft was already reviewed.",
  draft_changed: "This draft changed in another window. Reload and try again.",
  draft_not_found: "That draft no longer exists.",
  evidence_missing: "Keep at least one source citation.",
  evidence_page_invalid: "Evidence must cite one of the selected pages.",
  evidence_quote_invalid: "Evidence needs a short exact quote (up to 300 characters).",
  evidence_not_on_page: "That quote was not found on the cited page.",
  evidence_unverified: "The cited evidence could not be verified.",
  malformed_output: "The generator returned no usable drafts. Try again.",
  no_valid_drafts: "None of the generated questions passed validation. Try other pages.",
  generation_timeout: "Drafting took too long and was stopped. Try again.",
  generation_error: "Drafting failed. Try again later.",
  output_too_large: "The generator returned no usable drafts. Try again.",
  provider_unavailable: "Drafting failed. Try again later.",
  provider_not_permitted: DISABLED_REASON_KEYS.provider_not_approved,
  approved_model_mismatch: DISABLED_REASON_KEYS.approved_model_mismatch,
  rate_limited: "You have reached the drafting limit for now. Try again later.",
  generation_in_progress: "Another drafting request is still running. Wait for it to finish.",
  draft_expired: "This draft expired without review. Generate new drafts.",
  provider_rate_limited: "The drafting service is busy. Try again later.",
  source_too_long: "The selected pages are too long to draft from. Choose fewer pages.",
};

export function draftErrorKey(code: string): string {
  return DRAFT_ERROR_KEYS[code] ?? "Something went wrong. Please try again.";
}

/** Parse "1, 3-4" into sorted unique 1-based pages; null when invalid or too many. */
export function parsePages(input: string, maxPages: number): number[] | null {
  const pages = new Set<number>();
  for (const part of input.split(/[,\s]+/).filter(Boolean)) {
    const range = /^(\d+)(?:-(\d+))?$/.exec(part);
    if (!range) return null;
    const start = Number(range[1]);
    const end = range[2] ? Number(range[2]) : start;
    if (start < 1 || end < start || end - start >= maxPages) return null;
    for (let page = start; page <= end; page += 1) pages.add(page);
  }
  if (pages.size === 0 || pages.size > maxPages) return null;
  return [...pages].sort((a, b) => a - b);
}

/** A fresh idempotency key for one explicit "generate" action. */
export function newRequestId(): string {
  const random =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
  return `qd-${random.replace(/[^A-Za-z0-9_-]/g, "")}`.slice(0, 64);
}

/** Approval needs a saved, open draft whose source still matches. */
export function canApprove(draft: Pick<QuestionDraft, "status">, dirty: boolean): boolean {
  return draft.status === "needs_review" && !dirty;
}
