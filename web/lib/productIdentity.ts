/**
 * Centralized customer-facing product identity.
 *
 * Everything a user can read as "the product name" comes from here, so the
 * final legal/trademark decision can be applied in one place instead of a
 * repository-wide string replacement.
 *
 * Phase 4.54: the product owner selected **Lernfaro** as the customer-facing
 * commercial brand. `Lernfaro` is the only canonical spelling; do not introduce
 * camel-case, spaced or hyphenated variants. Trademark and domain clearance are
 * still pending, so nothing here claims legal clearance.
 *
 * Scope rules:
 * - This module owns *customer-visible* identity only: names, titles, taglines,
 *   brand asset paths and the metadata a browser tab shows.
 * - It deliberately does NOT rename internal modules, packages, API paths,
 *   settings keys (`deeptutor-*` browser keys) or storage locations. Those are
 *   compatibility surfaces, not branding. The signed license product claim is
 *   also frozen (`deeptutor.license.models.PRODUCT`), independent of this file.
 * - `upstreamAttribution` is required provenance/attribution. It must keep
 *   naming the upstream project and must remain reachable by users; removing
 *   it is a licensing problem, not a branding improvement. The full notices
 *   live in `LICENSE` and `THIRD_PARTY_NOTICES.md`.
 * - No support URL, company registration, postal address or contact address is
 *   invented here. Anything unapproved stays `null` and the UI omits the link.
 * - The provisional German tagline is marketing copy, not a legal or product
 *   identifier, and is intentionally not used as a component name, title suffix
 *   or license value.
 */
export const PRODUCT_IDENTITY = {
  /** Customer-facing product name. Final trademark/legal clearance is open. */
  displayName: "Lernfaro",
  /** Short product description used in metadata and auth screens. */
  subtitle: "AI-Powered Personalized Learning Platform",
  /** Browser tab / document title for the app shell. */
  applicationTitle: "Lernfaro",
  /** Metadata description; intentionally generic, no marketing claims. */
  description: "AI-Powered Personalized Learning Platform",
  /** Page titles are composed as `${page} · Lernfaro`. */
  titleSuffix: "Lernfaro",
  /** Brand assets. Paths are stable; the symbol is our own, not upstream's. */
  logoSrc: "/brand/lernfaro-logo.svg",
  wordmarkSrc: "/brand/lernfaro-wordmark.svg",
  faviconSrc: "/brand/favicon.svg",
  /** No approved support destination exists yet. */
  supportUrl: null as string | null,
  supportEmail: null as string | null,
  /**
   * Required attribution to the upstream open-source project. Do not remove and
   * do not translate the project name itself.
   */
  upstreamAttribution: "Based on DeepTutor (HKUDS).",
  upstreamUrl: "https://github.com/HKUDS/DeepTutor",
  licenseName: "Apache-2.0",
} as const;

/** Compose a browser-tab title without scattering separators through pages. */
export function pageTitle(page?: string | null): string {
  const trimmed = page?.trim();
  if (!trimmed) return PRODUCT_IDENTITY.applicationTitle;
  return `${trimmed} · ${PRODUCT_IDENTITY.titleSuffix}`;
}
