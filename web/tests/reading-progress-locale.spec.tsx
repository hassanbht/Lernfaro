import React from "react";
import { render, screen } from "@testing-library/react";
import { createInstance, type i18n as I18n } from "i18next";
import { I18nextProvider } from "react-i18next";
import { describe, expect, it } from "vitest";

import { ReadingStartSummary } from "@/components/learning/ReadingStartSummary";
import { ProgressRing } from "@/components/space/learning/ProgressRing";
import faApp from "@/locales/fa-IR/app.json";
import deApp from "@/locales/de/app.json";
import enApp from "@/locales/en/app.json";
import plApp from "@/locales/pl/app.json";

/**
 * Counting copy and progress figures in the reader's own script.
 *
 * A Persian interface that prints `2 of 3` reads as two systems leaking into
 * each other: the sentence is Persian and the figure is not. Both the summary
 * line and the ring go through the locale's own number formatting, so these
 * tests assert the rendered string rather than the presence of a translation
 * key — the failure they catch is exactly the one a key-presence check misses.
 *
 * The Slavic catalogs are here because "1 of 5" and "1 of 2" are different
 * plural forms there; the wrong branch is a grammar bug a single-locale test
 * cannot see.
 */

async function mount(language: keyof typeof BUNDLES) {
  const i18n = createInstance();
  await i18n.init({
    resources: { [language]: { app: BUNDLES[language] } },
    lng: language,
    fallbackLng: "en",
    defaultNS: "app",
    ns: ["app"],
    keySeparator: false,
    interpolation: { escapeValue: false },
    initImmediate: false,
  });
  return i18n;
}

const BUNDLES = {
  en: enApp,
  "fa-IR": faApp,
  de: deApp,
  pl: plApp,
} as const;

async function renderSummary(started: number, ready: number, language: keyof typeof BUNDLES) {
  const i18n = await mount(language);
  return render(
    <I18nextProvider i18n={i18n as I18n}>
      <ReadingStartSummary started={started} ready={ready} />
    </I18nextProvider>
  );
}

describe("the reading summary line", () => {
  it("says how many readable materials were started, in English", async () => {
    await renderSummary(2, 3, "en");
    expect(screen.getByText("2 of 3 ready materials started")).toBeInTheDocument();
  });

  it("uses the singular for a single readable material", async () => {
    await renderSummary(1, 1, "en");
    expect(screen.getByText("1 of 1 ready material started")).toBeInTheDocument();
  });

  it("writes Persian digits inside the Persian sentence", async () => {
    await renderSummary(2, 3, "fa-IR");
    const line = screen.getByText(/منبع آماده آغاز شده/);
    expect(line.textContent).toContain("۲ از ۳");
    // No Latin figure survives the translation.
    expect(line.textContent).not.toMatch(/[0-9]/);
  });

  it("uses the Slavic plural form that matches the count", async () => {
    await renderSummary(1, 5, "pl");
    expect(screen.getByText("Rozpoczęto 1 z 5 dostępnych materiałów")).toBeInTheDocument();
    await renderSummary(1, 2, "pl");
    expect(screen.getByText("Rozpoczęto 1 z 2 dostępnych materiałów")).toBeInTheDocument();
  });

  it("declines to measure a collection with nothing readable in it", async () => {
    await renderSummary(0, 0, "en");
    expect(screen.getByText("No material is ready to read yet")).toBeInTheDocument();
    await renderSummary(0, 0, "fa-IR");
    expect(screen.getByText("هنوز هیچ منبعی آمادهٔ خواندن نیست")).toBeInTheDocument();
  });
});

describe("the progress ring", () => {
  it("renders its percentage in the locale's digits", async () => {
    const i18n = await mount("fa-IR");
    render(
      <I18nextProvider i18n={i18n as I18n}>
        <ProgressRing value={0.25} />
      </I18nextProvider>
    );
    expect(screen.getByText("۲۵")).toBeInTheDocument();
    expect(screen.queryByText("25")).not.toBeInTheDocument();
  });

  it("keeps Latin digits in a Latin locale", async () => {
    const i18n = await mount("en");
    render(
      <I18nextProvider i18n={i18n as I18n}>
        <ProgressRing value={0.25} />
      </I18nextProvider>
    );
    expect(screen.getByText("25")).toBeInTheDocument();
  });
});
