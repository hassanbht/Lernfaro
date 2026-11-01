import i18n, { type Resource } from "i18next";
import { initReactI18next } from "react-i18next";

import enApp from "@/locales/en/app.json";
import { DEFAULT_LANGUAGE, normalizeLanguage, type AppLanguage } from "./languages";

export {
  APP_LANGUAGES,
  DEFAULT_LANGUAGE,
  isAppLanguage,
  isRtlLanguage,
  languageDirection,
  languageTag,
  normalizeLanguage,
} from "./languages";
export type { AppLanguage, TextDirection } from "./languages";

let _initialized = false;

/**
 * Lazily fetched bundles. English is imported statically because it is the
 * fallback for every other locale; the rest are split so a Persian reader does
 * not download seven unused catalogs.
 */
const BUNDLE_LOADERS: Record<AppLanguage, () => Promise<Record<string, string>>> = {
  en: () => Promise.resolve(enApp as Record<string, string>),
  "fa-IR": () => import("@/locales/fa-IR/app.json").then((m) => m.default),
  "de-AT": () => import("@/locales/de-AT/app.json").then((m) => m.default),
  zh: () => import("@/locales/zh/app.json").then((m) => m.default),
  fr: () => import("@/locales/fr/app.json").then((m) => m.default),
  de: () => import("@/locales/de/app.json").then((m) => m.default),
  uk: () => import("@/locales/uk/app.json").then((m) => m.default),
  pl: () => import("@/locales/pl/app.json").then((m) => m.default),
  pt: () => import("@/locales/pt/app.json").then((m) => m.default),
  vi: () => import("@/locales/vi/app.json").then((m) => m.default),
  ja: () => import("@/locales/ja/app.json").then((m) => m.default),
  tr: () => import("@/locales/tr/app.json").then((m) => m.default),
};

export function initI18n(language?: unknown) {
  if (_initialized) return i18n;

  const resources: Resource = {
    en: { app: enApp },
  };

  i18n.use(initReactI18next).init({
    resources,
    lng: normalizeLanguage(language ?? DEFAULT_LANGUAGE),
    fallbackLng: "en",
    // Use a single default namespace to keep lookups simple.
    // We intentionally keep keySeparator disabled so keys like "Generating..." remain valid.
    // nsSeparator too: keys like "Query:" or "http://localhost:8080" would otherwise split as ns:key.
    defaultNS: "app",
    ns: ["app"],
    keySeparator: false,
    nsSeparator: false,
    interpolation: {
      escapeValue: false,
    },
    returnEmptyString: false,
    returnNull: false,
  });

  _initialized = true;
  return i18n;
}

/**
 * Make `language` renderable.
 *
 * Every bundle is complete (one key set, checked by `npm run i18n:check`), so
 * loading is a single add; keys a bundle deliberately leaves untranslated are
 * resolved by the one `fallbackLng: "en"` rule rather than per-locale chains.
 */
export async function ensureLanguage(language: AppLanguage) {
  if (i18n.hasResourceBundle(language, "app")) return;
  const bundle = await BUNDLE_LOADERS[language]();
  i18n.addResourceBundle(language, "app", bundle, true, true);
}
