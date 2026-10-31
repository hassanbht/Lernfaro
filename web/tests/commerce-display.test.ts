import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  CHECKOUT_REASON_KEYS,
  INTERVAL_LABEL_KEYS,
  RENEWAL_LABEL_KEYS,
  SOURCE_LABEL_KEYS,
  STATUS_LABEL_KEYS,
  activeEntitlement,
  checkoutReasonKey,
  formatPrice,
  intervalLabelKey,
  isEntitlementActive,
  renewalLabelKey,
  sourceLabelKey,
  statusTone,
} from "../lib/commerce-display";
import type { EntitlementSummary } from "../lib/commerce-api";

const webRoot = path.resolve(process.cwd());
const catalog = (locale: string) =>
  JSON.parse(fs.readFileSync(path.join(webRoot, `locales/${locale}/app.json`), "utf8")) as Record<
    string,
    unknown
  >;

const euro = { amount: "9.90", currency: "EUR", interval: "month" };

function entitlement(overrides: Partial<EntitlementSummary>): EntitlementSummary {
  return {
    id: "ent_1",
    plan_id: "family",
    features: [],
    status: "active",
    starts_at: null,
    expires_at: null,
    renewal: "none",
    cancel_at_period_end: false,
    cancelled_at: null,
    source: "admin-grant",
    ...overrides,
  };
}

test("every status has a label and a tone", () => {
  const statuses: EntitlementSummary["status"][] = [
    "active",
    "pending",
    "expired",
    "cancelled",
    "revoked",
  ];
  for (const status of statuses) {
    assert.equal(typeof STATUS_LABEL_KEYS[status], "string");
    assert.ok(["positive", "pending", "muted", "negative"].includes(statusTone(status)));
  }
  // Only a live entitlement is presented as the current one.
  assert.equal(statusTone("active"), "positive");
  assert.notEqual(statusTone("expired"), "positive");
});

test("every label helper returns a key that exists in the catalog", () => {
  // A typo'd key would render as the raw key name in the UI, which no other
  // check catches because the key is never referenced from JSX directly.
  const english = catalog("en");
  const keys = new Set<string>([
    ...Object.values(STATUS_LABEL_KEYS),
    ...Object.values(INTERVAL_LABEL_KEYS),
    ...Object.values(CHECKOUT_REASON_KEYS),
    ...Object.values(SOURCE_LABEL_KEYS),
    ...Object.values(RENEWAL_LABEL_KEYS),
    checkoutReasonKey("something-else") as string,
    sourceLabelKey("unknown-source"),
    renewalLabelKey("unknown-renewal"),
  ]);
  for (const key of keys) {
    assert.ok(key in english, `missing English catalog entry for ${JSON.stringify(key)}`);
  }
  // The commerce screens are translated into the two strict locales as well.
  for (const locale of ["fa-IR", "de-AT"]) {
    const values = catalog(locale);
    for (const key of keys) {
      assert.ok(key in values, `${locale} is missing ${JSON.stringify(key)}`);
    }
  }
});

test("prices use the locale's own currency convention", () => {
  // Austrian German puts the symbol first, German puts it last; the decimal
  // comma is shared. This is the regional formatting the UI actually renders.
  const austrian = formatPrice(euro, "de-AT") as string;
  const german = formatPrice(euro, "de") as string;
  assert.equal(austrian.replace(/\s/g, ""), "€9,90");
  assert.equal(german.replace(/\s/g, ""), "9,90€");
  assert.ok((formatPrice(euro, "en") as string).includes("9.90"));
  // Persian renders Persian digits rather than ASCII ones.
  assert.match(formatPrice(euro, "fa-IR") as string, /[۰-۹]/);
});

test("an unusable price is shown verbatim instead of guessed", () => {
  assert.equal(formatPrice(null, "en"), null);
  assert.equal(formatPrice(undefined, "en"), null);
  assert.equal(
    formatPrice({ amount: "9.90", currency: "NOT-A-CODE", interval: "month" }, "en"),
    "9.90 NOT-A-CODE",
  );
  assert.equal(
    formatPrice({ amount: "n/a", currency: "EUR", interval: "month" }, "en"),
    "n/a EUR",
  );
});

test("checkout reasons map to an explanation or a generic closed message", () => {
  assert.equal(checkoutReasonKey("catalog-unconfigured"), "No plans or prices have been approved yet.");
  assert.equal(
    checkoutReasonKey("provider-not-approved"),
    "No payment provider has been approved yet.",
  );
  assert.equal(checkoutReasonKey("something-new"), "Purchasing is not open yet.");
  assert.equal(checkoutReasonKey(null), null);
  assert.equal(checkoutReasonKey(""), null);
});

test("interval labels stay limited to what the server can send", () => {
  assert.equal(intervalLabelKey("month"), "per month");
  assert.equal(intervalLabelKey("year"), "per year");
  assert.equal(intervalLabelKey("week"), "per week");
  assert.equal(intervalLabelKey("once"), "one-time");
  assert.equal(intervalLabelKey("fortnight"), null);
  assert.equal(intervalLabelKey(null), null);
});

test("the current plan is the live entitlement, not the newest record", () => {
  const expired = entitlement({ id: "ent_old", status: "expired" });
  const live = entitlement({ id: "ent_live", status: "active" });
  assert.equal(activeEntitlement([expired, live])?.id, "ent_live");
  assert.equal(activeEntitlement([expired]), undefined);
  assert.equal(activeEntitlement([]), undefined);
  assert.equal(isEntitlementActive(live), true);
  // A pending entitlement is stored but grants nothing yet.
  assert.equal(isEntitlementActive(entitlement({ status: "pending" })), false);
});
