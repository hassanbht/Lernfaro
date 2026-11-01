import { normalizeLanguage, type AppLanguage } from "@/i18n/languages";

export type Language = AppLanguage;

export function getLocale(lang: Language): string {
  // ``fa-IR`` and ``de-AT`` are region-qualified on purpose: Intl needs the
  // region to pick the Persian (Jalali) calendar and Persian digits for the
  // former, and Austrian conventions (month names such as „Jänner“) for the
  // latter. Falling through to ``en-US`` here would silently format a Persian
  // reader's dates in English.
  if (lang === "fa-IR") return "fa-IR";
  if (lang === "de-AT") return "de-AT";
  if (lang === "zh") return "zh-CN";
  if (lang === "fr") return "fr-FR";
  if (lang === "de") return "de-DE";
  if (lang === "uk") return "uk-UA";
  if (lang === "pl") return "pl-PL";
  if (lang === "pt") return "pt-BR";
  if (lang === "vi") return "vi-VN";
  if (lang === "ja") return "ja-JP";
  if (lang === "tr") return "tr-TR";
  return "en-US";
}

/**
 * A whole number as this locale writes it.
 *
 * Counting copy ("2 of 3 started", a ring's percentage) is interrupted by a
 * Latin digit in every locale that does not use them: a Persian reader sees
 * `2` next to `۳` in the same row. `Intl` already knows the locale's digits and
 * separators, so the figure goes through it like dates do.
 */
export function formatCount(value: number, lang: unknown): string {
  if (!Number.isFinite(value)) return "0";
  return new Intl.NumberFormat(getLocale(normalizeLanguage(lang)), {
    maximumFractionDigits: 0,
  }).format(Math.round(value));
}

export function formatDate(
  date: Date,
  lang: Language,
  options: Intl.DateTimeFormatOptions = {
    year: "numeric",
    month: "short",
    day: "numeric",
  },
): string {
  return new Intl.DateTimeFormat(getLocale(lang), options).format(date);
}

export function formatTime(
  date: Date,
  lang: Language,
  options: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit" },
): string {
  return new Intl.DateTimeFormat(getLocale(lang), options).format(date);
}
