import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { createInstance, type i18n as I18n } from "i18next";
import { I18nextProvider } from "react-i18next";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AudienceGate from "@/components/auth/AudienceGate";

/**
 * The declaration has to reach a reader in their own language, and it has to be
 * the *version* the server records — not a client-side paraphrase of it.
 *
 * Three things are checked against real catalogs, per locale:
 *
 *  1. the rendered sentence is that locale's entry, not the English one;
 *  2. the age is interpolated, so nobody sees a raw `{{age}}`;
 *  3. the version on screen is the version the acknowledgement will echo back.
 *
 * The key is written out once here and cross-checked against every catalog. The
 * backend's copy of the same sentence is pinned by
 * `tests/i18n/test_audience_declaration_locales.py`, so a change on either side
 * fails somewhere rather than drifting silently.
 */

// Verbatim the backend's `audience.DECLARATION_KEY`.
const DECLARATION_KEY =
  "I am {{age}} years of age or older. I understand this product is offered to adults only, that it is not age verification, and that accounts must meet the minimum age to be used.";
const LOCAL_INSTALL_KEY =
  "This installation is offered to adults aged {{age}} and over. It needs to confirm this before it can be used.";
const VERSION_KEY = "Declaration version {{version}}";

const POLICY_VERSION = "2026-10-adults-only";

const LOCALES = ["en", "de", "de-AT", "fa-IR", "fr", "pl", "uk", "zh"] as const;
type Locale = (typeof LOCALES)[number];

const loaders: Record<Locale, () => Promise<Record<string, string>>> = {
  en: () => import("@/locales/en/app.json").then((m) => m.default),
  de: () => import("@/locales/de/app.json").then((m) => m.default),
  "de-AT": () => import("@/locales/de-AT/app.json").then((m) => m.default),
  "fa-IR": () => import("@/locales/fa-IR/app.json").then((m) => m.default),
  fr: () => import("@/locales/fr/app.json").then((m) => m.default),
  pl: () => import("@/locales/pl/app.json").then((m) => m.default),
  uk: () => import("@/locales/uk/app.json").then((m) => m.default),
  zh: () => import("@/locales/zh/app.json").then((m) => m.default),
};

vi.mock("@/lib/auth", () => ({
  fetchAuthStatus: vi.fn(),
  invalidateAuthStatusCache: vi.fn(),
  logout: vi.fn(async () => {}),
  // The gate subscribes so it can re-read after a sign-in that happens without
  // leaving the root layout. Nothing in this spec crosses that boundary.
  subscribeAuthBoundary: vi.fn(() => () => {}),
}));

const { fetchAuthStatus } = await import("@/lib/auth");

function audienceStatus(scope: "account" | "local_install") {
  return {
    enabled: true,
    authenticated: scope === "account",
    audience: {
      policy: {
        mode: "adults_only",
        configured: true,
        adults_only: true,
        min_age: 18,
        policy_version: POLICY_VERSION,
        declaration: DECLARATION_KEY.replace("{{age}}", "18"),
        declaration_key: DECLARATION_KEY,
        env: "DEEPTUTOR_PRODUCT_AUDIENCE",
        detail: "",
      },
      account: {
        scope,
        required: true,
        satisfied: false,
        accepted_at: "",
        accepted_version: "",
        policy_version: POLICY_VERSION,
        min_age: 18,
        reason_key: "audienceAgeDeclarationRequired",
        detail: "",
      },
    },
  };
}

async function renderIn(locale: Locale, scope: "account" | "local_install" = "account") {
  const catalog = await loaders[locale]();
  const i18n: I18n = createInstance();
  await i18n.init({
    lng: locale,
    fallbackLng: "en",
    defaultNS: "app",
    ns: ["app"],
    keySeparator: false,
    interpolation: { escapeValue: false },
    returnEmptyString: false,
    returnNull: false,
    resources: {
      en: { app: await loaders.en() },
      [locale]: { app: catalog },
    },
  });
  vi.mocked(fetchAuthStatus).mockResolvedValue(audienceStatus(scope) as never);

  const view = render(
    <I18nextProvider i18n={i18n}>
      <AudienceGate>
        <div data-testid="application">the application</div>
      </AudienceGate>
    </I18nextProvider>,
  );
  await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
  return { catalog, view };
}

beforeEach(() => {
  vi.mocked(fetchAuthStatus).mockReset();
});

describe("the age declaration reaches a reader in their own language", () => {
  it.each(LOCALES)("%s shows its own translated declaration", async (locale) => {
    const { catalog } = await renderIn(locale);

    const expected = catalog[DECLARATION_KEY]?.replace("{{age}}", "18");
    // The catalog must carry the backend's key at all.
    expect(expected, `${locale} has no declaration entry`).toBeTruthy();
    expect(screen.getByText(expected!)).toBeInTheDocument();

    // Never the raw placeholder, and never the English sentence standing in for
    // a translation the locale is supposed to have.
    expect(screen.queryByText(/\{\{age\}\}/)).not.toBeInTheDocument();
    if (locale !== "en") {
      expect(expected).not.toBe(DECLARATION_KEY.replace("{{age}}", "18"));
    }
    // Nothing behind the gate renders while the declaration is outstanding.
    expect(screen.queryByTestId("application")).not.toBeInTheDocument();
  });

  it.each(LOCALES)("%s names the version the acknowledgement will echo", async (locale) => {
    const { catalog } = await renderIn(locale);
    const versionLabel = catalog[VERSION_KEY]?.replace("{{version}}", POLICY_VERSION);
    expect(versionLabel, `${locale} has no version label`).toBeTruthy();
    expect(screen.getByText(versionLabel!)).toBeInTheDocument();
  });

  it.each(LOCALES)("%s offers the accept action in its own language", async (locale) => {
    const { catalog } = await renderIn(locale);
    const label = catalog["I am {{age}} or older"]?.replace("{{age}}", "18");
    expect(screen.getByRole("button", { name: label! })).toBeInTheDocument();
  });

  it("falls back to the canonical English text when a locale is missing the key", async () => {
    // A locale bundle that has not translated the sentence yet must not render
    // `{{age}}` or a key identifier: the person still has to be able to read
    // what they are agreeing to.
    const i18n = createInstance();
    await i18n.init({
      lng: "zh",
      fallbackLng: "en",
      defaultNS: "app",
      ns: ["app"],
      keySeparator: false,
      interpolation: { escapeValue: false },
      returnEmptyString: false,
      returnNull: false,
      resources: { zh: { app: {} } },
    });
    vi.mocked(fetchAuthStatus).mockResolvedValue(audienceStatus("account") as never);

    render(
      <I18nextProvider i18n={i18n}>
        <AudienceGate>
          <div data-testid="application">the application</div>
        </AudienceGate>
      </I18nextProvider>,
    );
    await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
    expect(screen.getByText(DECLARATION_KEY.replace("{{age}}", "18"))).toBeInTheDocument();
    expect(screen.queryByText(/\{\{age\}\}/)).not.toBeInTheDocument();
  });
});

describe("a single-user install is told about the install, not an account", () => {
  it("uses the install sentence and still shows the declaration", async () => {
    const { catalog } = await renderIn("fa-IR", "local_install");

    const installLine = catalog[LOCAL_INSTALL_KEY]?.replace("{{age}}", "18");
    expect(installLine, "fa-IR has no install sentence").toBeTruthy();
    expect(screen.getByText(installLine!)).toBeInTheDocument();
    expect(
      screen.queryByText(
        catalog[
          "This deployment is offered to adults aged {{age}} and over. Your account needs to confirm this before you can continue."
        ].replace("{{age}}", "18"),
      ),
    ).not.toBeInTheDocument();
    expect(screen.getByText(catalog[DECLARATION_KEY].replace("{{age}}", "18"))).toBeInTheDocument();
    // There is no session to end on a single-user install.
    expect(screen.queryByRole("button", { name: catalog["Sign out"] })).not.toBeInTheDocument();
  });

  it("still offers sign-out for an account", async () => {
    const { catalog } = await renderIn("en", "account");
    expect(screen.getByRole("button", { name: catalog["Sign out"] })).toBeInTheDocument();
  });
});

describe("the gate is localized through the application's own provider", () => {
  /**
   * The cases above hand the gate a prepared i18next instance. The application
   * does not: `I18nProvider` loads the catalog asynchronously and calls
   * `changeLanguage`. A browser run on a cold load showed the difference — the
   * gate rendered English over an RTL `lang="fa-IR"` document, because the
   * provider was nested *inside* the gate and never mounted while the gate was
   * showing. This renders the real provider the way `app/layout.tsx` composes it.
   */
  it("renders Persian when the real provider wraps the gate", async () => {
    const { I18nProvider } = await import("@/i18n/I18nProvider");
    const catalog = await loaders["fa-IR"]();
    vi.mocked(fetchAuthStatus).mockResolvedValue(audienceStatus("local_install") as never);

    render(
      <I18nProvider language="fa-IR" enabled>
        <AudienceGate>
          <div data-testid="application">the application</div>
        </AudienceGate>
      </I18nProvider>,
    );

    await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());

    // The Persian sentence, not the English one it used to fall back to.
    expect(
      screen.getByText(catalog[DECLARATION_KEY].replace("{{age}}", "18")),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(DECLARATION_KEY.replace("{{age}}", "18")),
    ).not.toBeInTheDocument();
  });
});
