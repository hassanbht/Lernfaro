import { createInstance, type i18n as I18n } from "i18next";
import { describe, expect, it } from "vitest";

import {
  acknowledgementErrorMessage,
  AudienceAcknowledgementError,
} from "@/lib/audience";

/**
 * A refusal is part of the localized surface.
 *
 * The one refusal a person can reach from the gate is an unreadable acceptance
 * record: the server answers 503 with `reason_key: audienceRecordUnavailable`,
 * the state fails closed, and the only way forward is an operator repairing the
 * file. Showing the server's English sentence there — inside a Persian dialog,
 * above a button that will keep failing — is the same class of defect as
 * rendering the declaration itself in English.
 */

const UNAVAILABLE_KEY =
  "The declaration could not be saved because the server's record is unreadable. An operator has to repair it.";

const SERVERS_SENTENCE = "The age-declaration record could not be read.";

async function instance(locale: "en" | "fa-IR" | "de-AT"): Promise<I18n> {
  const catalog =
    locale === "en"
      ? (await import("@/locales/en/app.json")).default
      : locale === "fa-IR"
        ? (await import("@/locales/fa-IR/app.json")).default
        : (await import("@/locales/de-AT/app.json")).default;
  const i18n = createInstance();
  await i18n.init({
    lng: locale,
    fallbackLng: "en",
    defaultNS: "app",
    ns: ["app"],
    keySeparator: false,
    interpolation: { escapeValue: false },
    returnEmptyString: false,
    returnNull: false,
    resources: { [locale]: { app: catalog } },
  });
  return i18n;
}

describe("a failed acknowledgement is explained in the reader's language", () => {
  it.each(["fa-IR", "de-AT"] as const)("%s translates the unreadable-record refusal", async (locale) => {
    const t = (await instance(locale)).getFixedT(locale, "app");
    const catalog = (await import(`@/locales/${locale}/app.json`)).default as Record<
      string,
      string
    >;

    const message = acknowledgementErrorMessage(
      new AudienceAcknowledgementError("audienceRecordUnavailable", SERVERS_SENTENCE, 503),
      t,
    );

    expect(message).toBe(catalog[UNAVAILABLE_KEY]);
    // Not the server's English sentence, and never the key itself.
    expect(message).not.toBe(SERVERS_SENTENCE);
    expect(message).not.toBe(UNAVAILABLE_KEY);
  });

  it("falls back to the server's sentence for a reason no catalog knows", async () => {
    const t = (await instance("fa-IR")).getFixedT("fa-IR", "app");

    const message = acknowledgementErrorMessage(
      new AudienceAcknowledgementError("somethingNew", SERVERS_SENTENCE, 503),
      t,
    );

    expect(message).toBe(SERVERS_SENTENCE);
  });

  it("survives a plain error from somewhere other than the endpoint", async () => {
    const t = (await instance("en")).getFixedT("en", "app");

    expect(acknowledgementErrorMessage(new Error("network down"), t)).toBe("network down");
    expect(acknowledgementErrorMessage("not an error", t)).toBe("not an error");
  });

  it("carries the reason key and status the gate needs", () => {
    const error = new AudienceAcknowledgementError("audienceRecordUnavailable", "x", 503);

    expect(error.reasonKey).toBe("audienceRecordUnavailable");
    expect(error.status).toBe(503);
    expect(error.name).toBe("AudienceAcknowledgementError");
  });
});
