import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

/**
 * The age declaration is rendered above every route, and it is the one screen a
 * reader must understand before anything else. `I18nProvider` is what loads a
 * non-English catalog and calls `changeLanguage`; it renders a neutral
 * placeholder until the locale is ready.
 *
 * With the provider nested *inside* the gate, it never mounted while the gate was
 * showing — so a cold load in Persian rendered the English declaration over an
 * RTL document whose `lang` the head script had already set to `fa-IR`. Every
 * unit test passed because each one handed the gate a prepared i18next instance;
 * a browser found it in one reload.
 *
 * The ordering is the fix, and ordering is not observable in a rendered tree when
 * the outer component's whole job is to gate the inner one. So it is asserted
 * here, on the composition itself.
 */

const webRoot = path.resolve(process.cwd());
const layout = fs.readFileSync(path.join(webRoot, "app/layout.tsx"), "utf8");

test("the workspace navigation mounts inside the age-declaration gate", () => {
  // The navigation is chrome that queries: it polls its own protected endpoints
  // and renders session and task lists. Mounted beside the gate rather than
  // inside it, it kept asking while an unacknowledged account was still reading
  // the declaration, and every answer was a `403` nobody could see or act on.
  // The gate only unmounts what is inside it, so belonging is the fix — and
  // belonging is not observable in a rendered tree.
  const gateOpen = layout.indexOf("<AudienceGate");
  const gateClose = layout.lastIndexOf("</AudienceGate>");
  const nav = layout.indexOf("<WorkspaceNavigation");

  assert.ok(gateOpen >= 0, "layout must mount AudienceGate");
  assert.ok(gateClose > gateOpen, "AudienceGate must be closed explicitly");
  assert.ok(nav >= 0, "layout must mount the workspace navigation");
  assert.ok(
    gateOpen < nav,
    "WorkspaceNavigation must sit inside AudienceGate, or it queries while the declaration is outstanding",
  );
  assert.ok(
    nav < gateClose,
    "WorkspaceNavigation must close before AudienceGate, or it is only partially gated",
  );
});

test("the i18n provider wraps the age-declaration gate", () => {
  const bridgeOpen = layout.indexOf("<I18nClientBridge");
  const bridgeClose = layout.lastIndexOf("</I18nClientBridge>");
  const gateOpen = layout.indexOf("<AudienceGate");

  assert.ok(bridgeOpen >= 0, "layout must mount I18nClientBridge");
  assert.ok(gateOpen >= 0, "layout must mount AudienceGate");
  assert.ok(bridgeClose > bridgeOpen, "I18nClientBridge must be closed explicitly");
  assert.ok(
    bridgeOpen < gateOpen,
    "I18nClientBridge must open before AudienceGate, or the gate renders in the fallback language",
  );
  assert.ok(
    gateOpen < bridgeClose,
    "AudienceGate must sit inside I18nClientBridge, or the catalog loads only after it is dismissed",
  );
});
