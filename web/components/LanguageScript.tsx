import {
  APP_LANGUAGES,
  DEFAULT_LANGUAGE,
  RTL_BASE_LANGUAGES,
} from "@/i18n/languages";

/**
 * LanguageScript - applies the stored interface locale before React hydrates.
 *
 * The server cannot know a browser-local preference, so SSR always emits the
 * explicit default (`lang="en" dir="ltr"`). Without this script a Persian
 * reader would see an LTR, English-tagged document until `I18nProvider` ran,
 * which flashes the wrong layout and gives assistive technology the wrong
 * `lang`. Setting the attributes here keeps server output and client DOM
 * consistent *after* the first paint instead of contradicting each other
 * mid-hydration.
 *
 * Must be a Server Component: in Next.js / React 19, `<script>` tags rendered
 * by Client Components are inert on the client.
 */
export default function LanguageScript() {
  const languageScript = `
    (function() {
      try {
        var codes = ${JSON.stringify(APP_LANGUAGES.map(({ code }) => code))};
        var rtlBases = ${JSON.stringify(RTL_BASE_LANGUAGES)};
        var stored = localStorage.getItem('deeptutor-language');
        var language = codes.indexOf(stored) >= 0 ? stored : ${JSON.stringify(DEFAULT_LANGUAGE)};
        var base = language.split('-')[0].toLowerCase();
        document.documentElement.lang = language;
        document.documentElement.dir = rtlBases.indexOf(base) >= 0 ? 'rtl' : 'ltr';
      } catch (e) {
        /* localStorage may be disabled; SSR defaults already apply */
      }
    })();
  `;

  return (
    <script
      dangerouslySetInnerHTML={{ __html: languageScript }}
      suppressHydrationWarning
    />
  );
}
