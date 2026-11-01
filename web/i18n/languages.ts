/**
 * UI locales that have a selectable bundle.
 *
 * `code` is the canonical identifier written to `interface.json` and to
 * browser storage, so it must be a valid BCP-47 tag: `fa-IR` and `de-AT` are
 * region-qualified on purpose, and every code here round-trips through `Intl`
 * formatting without translation.
 */
export const APP_LANGUAGES = [
  { code: "en", labelKey: "language.english" },
  { code: "fa-IR", labelKey: "language.persian" },
  { code: "de-AT", labelKey: "language.germanAustrian" },
  { code: "zh", labelKey: "language.chinese" },
  { code: "fr", labelKey: "language.french" },
  { code: "de", labelKey: "language.german" },
  { code: "uk", labelKey: "language.ukrainian" },
  { code: "pl", labelKey: "language.polish" },
  { code: "pt", labelKey: "language.portuguese" },
  { code: "vi", labelKey: "language.vietnamese" },
  { code: "ja", labelKey: "language.japanese" },
  { code: "tr", labelKey: "language.turkish" },
] as const;

export type AppLanguage = (typeof APP_LANGUAGES)[number]["code"];

/** The locale the app renders before a stored preference is known. */
export const DEFAULT_LANGUAGE: AppLanguage = "en";

export type TextDirection = "ltr" | "rtl";

/**
 * Writing directions are decided by the language subtag, so a future
 * `ar-*`/`ur-*` bundle inherits RTL without touching this list again.
 *
 * Exported as an array because the pre-paint script in `LanguageScript` is a
 * string of browser JavaScript and has to inline the same list; keeping one
 * source stops the inline copy from drifting away from this one.
 */
export const RTL_BASE_LANGUAGES = ["fa", "ar", "he", "ur"] as const;

const RTL_BASES: ReadonlySet<string> = new Set(RTL_BASE_LANGUAGES);

const SUPPORTED_CODES: ReadonlySet<string> = new Set(
  APP_LANGUAGES.map(({ code }) => code),
);

export function isAppLanguage(value: unknown): value is AppLanguage {
  return typeof value === "string" && SUPPORTED_CODES.has(value);
}

/** Canonical BCP-47 tag for `Intl.*`; unknown input falls back to the default. */
export function languageTag(value: unknown): AppLanguage {
  return normalizeLanguage(value);
}

export function isRtlLanguage(value: unknown): boolean {
  const code = normalizeLanguage(value);
  return RTL_BASES.has(baseLanguage(code));
}

export function languageDirection(value: unknown): TextDirection {
  return isRtlLanguage(value) ? "rtl" : "ltr";
}

function baseLanguage(code: string): string {
  return code.split("-", 1)[0].toLowerCase();
}

/**
 * Map any stored/aliased value onto a supported locale.
 *
 * Deterministic by construction: the function is total, so a junk value, a
 * language we no longer ship, or a region we never offered all resolve to the
 * explicit default instead of throwing or rendering an empty UI.
 */
export function normalizeLanguage(value: unknown): AppLanguage {
  if (typeof value !== "string") return DEFAULT_LANGUAGE;
  const code = value.trim().toLowerCase().replaceAll("_", "-");
  const base = baseLanguage(code);

  if (code === "persian" || code === "farsi" || base === "fa") return "fa-IR";
  // Austrian German is checked before the generic German case so `de-AT`
  // cannot collapse back into `de`.
  if (code === "de-at" || code === "austrian" || code === "österreichisch") {
    return "de-AT";
  }
  if (code === "german" || code === "deutsch" || base === "de") return "de";
  if (base === "zh" || code === "chinese" || base === "cn") return "zh";
  if (base === "fr" || code === "french") return "fr";
  if (base === "uk" || base === "ua" || code === "ukrainian") return "uk";
  if (base === "pl" || code === "polish" || code === "polski") return "pl";
<<<<<<< HEAD
  if (base === "en" || code === "english") return "en";

  return DEFAULT_LANGUAGE;
  if (base === "pt" || code === "portuguese" || code === "português") return "pt";
  if (base === "vi" || code === "vietnamese" || code === "tiếng việt") return "vi";
  if (base === "ja" || base === "jp" || code === "japanese") return "ja";
  if (base === "tr" || code === "turkish" || code === "türkçe") return "tr";
}

/** Model output can use more languages than the app UI locale supports. */
export type ResponseLanguage =
  | "en"
  | "zh"
  | "zh-tw"
  | "ja"
  | "ko"
  | "es"
  | "fr"
  | "de"
  | "ru"
  | "pt"
  | "it"
  | "ar"
  | "pl"
  | "uk"
  | "ms"
  // Persian. Bare `fa` on purpose: the *interface* locale is `fa-IR`, but the
  // answer language is a model-output choice and must stay independent of it.
  | "fa"
  | "vi"
  | "tr";
