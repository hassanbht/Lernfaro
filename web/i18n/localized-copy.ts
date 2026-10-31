/**
 * Legacy `{ zh, en }` copy pairs.
 *
 * A handful of modules predate the catalog and store their interface text as a
 * Chinese/English pair. Chinese keeps that short copy; every other locale asks
 * the catalog, keyed by the English copy, so a pair with no translation renders
 * exactly the English text it always did instead of silently ignoring the
 * selected interface language.
 */
export type LocalizedCopy = { zh: string; en: string };

export function localizeCopy(
  copy: LocalizedCopy,
  language: string | undefined,
  translate: (key: string) => string,
): string {
  if (language?.toLowerCase().startsWith("zh")) return copy.zh;
  return translate(copy.en);
}
