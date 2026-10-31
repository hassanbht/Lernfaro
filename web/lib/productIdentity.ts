/**
 * Centralized customer-facing product identity.
 *
 * Everything a user can read as "the product name" comes from here, so the
 * final legal/trademark decision can be applied in one place instead of a
 * repository-wide string replacement.
 *
 * Scope rules:
 * - This module owns *customer-visible* identity only: names, titles, taglines
 *   and the metadata a browser tab shows.
 * - It deliberately does NOT rename internal modules, packages, API paths,
 *   settings keys (`deeptutor-*` browser keys) or storage locations. Those are
 *   compatibility surfaces, not branding.
 * - `upstreamAttribution` is required provenance/attribution. It must keep
 *   naming the upstream project and must remain reachable by users; removing
 *   it is a licensing problem, not a branding improvement. The full notices
 *   live in `LICENSE` and `THIRD_PARTY_NOTICES.md`.
 * - No support URL, company registration, postal address or contact address is
 *   invented here. Anything unapproved stays `null` and the UI omits the link.
 */
export const PRODUCT_IDENTITY = {
  /** Working brand. Final trademark/legal clearance is still open. */
  displayName: "SmartBookTutor",
  /** Short product description used in metadata and auth screens. */
  subtitle: "Intelligent learning companion",
  /** Browser tab / document title for the app shell. */
  applicationTitle: "SmartBookTutor",
  /** Metadata description; intentionally generic, no marketing claims. */
  description: "Agent-native intelligent learning companion",
  /** Page titles are composed as `${page} · SmartBookTutor`. */
  titleSuffix: "SmartBookTutor",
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