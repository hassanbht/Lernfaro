import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { createInstance, type i18n as I18n } from "i18next";
import { I18nextProvider } from "react-i18next";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AudienceGate from "@/components/auth/AudienceGate";

/**
 * The gate must follow the authentication boundary, not remember the first
 * answer it got.
 *
 * It is mounted in the root layout, above the routes, and that layout does not
 * remount when the router moves — while signing in calls `router.replace` and
 * therefore never leaves it. Reading the answer once on mount kept the
 * signed-out answer ("no account, nothing to ask") for a freshly signed-in
 * account, which then landed in a shell where every request was refused with
 * nothing on screen to explain why.
 *
 * These cases are the regression: the boundary event and the route change are
 * the two things that make the gate look again.
 */

const POLICY_VERSION = "2026-10-adults-only";
const DECLARATION_KEY =
  "I am {{age}} years of age or older. I understand this product is offered to adults only, that it is not age verification, and that accounts must meet the minimum age to be used.";

type Listener = () => void;

const boundaryListeners = new Set<Listener>();

vi.mock("@/lib/auth", () => ({
  fetchAuthStatus: vi.fn(),
  invalidateAuthStatusCache: vi.fn(),
  logout: vi.fn(async () => {}),
  subscribeAuthBoundary: vi.fn((listener: Listener) => {
    boundaryListeners.add(listener);
    return () => boundaryListeners.delete(listener);
  }),
}));

// `vi.hoisted` so the mock factory can read the current path: a plain module
// variable would be captured before the factory runs.
const nav = vi.hoisted(() => ({ pathname: "/login" }));
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
}));

const { fetchAuthStatus } = await import("@/lib/auth");

function statusView(options: {
  authenticated?: boolean;
  satisfied?: boolean;
  adultsOnly?: boolean;
}) {
  const { authenticated = true, satisfied = false, adultsOnly = true } = options;
  return {
    enabled: true,
    authenticated,
    audience: {
      policy: {
        mode: adultsOnly ? "adults_only" : "unresolved",
        configured: adultsOnly,
        adults_only: adultsOnly,
        min_age: 18,
        policy_version: POLICY_VERSION,
        declaration: DECLARATION_KEY.replace("{{age}}", "18"),
        declaration_key: DECLARATION_KEY,
        env: "DEEPTUTOR_PRODUCT_AUDIENCE",
        detail: "",
      },
      account: authenticated
        ? {
            scope: "account" as const,
            required: adultsOnly,
            satisfied,
            accepted_at: satisfied ? "2026-10-28T09:00:00+00:00" : "",
            accepted_version: satisfied ? POLICY_VERSION : "",
            policy_version: POLICY_VERSION,
            min_age: 18,
            reason_key: satisfied ? "" : "audienceAgeDeclarationRequired",
            detail: "",
          }
        : null,
    },
  };
}

async function instance(): Promise<I18n> {
  const en = (await import("@/locales/en/app.json")).default;
  const i18n = createInstance();
  await i18n.init({
    lng: "en",
    fallbackLng: "en",
    defaultNS: "app",
    ns: ["app"],
    keySeparator: false,
    interpolation: { escapeValue: false },
    returnEmptyString: false,
    returnNull: false,
    resources: { en: { app: en } },
  });
  return i18n;
}

async function renderGate() {
  const i18n = await instance();
  return render(
    <I18nextProvider i18n={i18n}>
      <AudienceGate>
        <div data-testid="application">the application</div>
      </AudienceGate>
    </I18nextProvider>,
  );
}

function pushBoundary() {
  for (const listener of boundaryListeners) listener();
}

beforeEach(() => {
  boundaryListeners.clear();
  nav.pathname = "/login";
  vi.mocked(fetchAuthStatus).mockReset();
});

describe("the gate follows the authentication boundary", () => {
  it("appears when a sign-in moves a signed-out visitor to an unacknowledged account", async () => {
    // Signed out: no account, so nothing is asked and the page renders.
    vi.mocked(fetchAuthStatus).mockResolvedValue(statusView({ authenticated: false }) as never);
    await renderGate();
    await waitFor(() => expect(screen.getByTestId("application")).toBeInTheDocument());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // Signing in happens without leaving the layout, so only the boundary event
    // can tell the gate to look again.
    vi.mocked(fetchAuthStatus).mockResolvedValue(statusView({ satisfied: false }) as never);
    pushBoundary();

    await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
    expect(screen.queryByTestId("application")).not.toBeInTheDocument();
  });

  it("looks again when the route changes", async () => {
    vi.mocked(fetchAuthStatus).mockResolvedValue(statusView({ authenticated: false }) as never);
    const i18n = await instance();
    // A fresh element per render: React bails out of reconciling a subtree when
    // handed the identical element object, which would hide the very re-render
    // this case is about.
    const tree = () => (
      <I18nextProvider i18n={i18n}>
        <AudienceGate>
          <div data-testid="application">the application</div>
        </AudienceGate>
      </I18nextProvider>
    );
    const view = render(tree());
    await waitFor(() => expect(screen.getByTestId("application")).toBeInTheDocument());

    // Same signed-out visitor, a route that a gated account cannot reach: the
    // layout never remounted, so the pathname is what makes the gate look again.
    vi.mocked(fetchAuthStatus).mockResolvedValue(statusView({ satisfied: false }) as never);
    nav.pathname = "/chat";
    view.rerender(tree());

    await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
  });

  it("mounts nothing protected until the standing is known", async () => {
    // The request that answers "is a declaration required of me?" is in flight.
    // Rendering the shell meanwhile is what made a cold load start with a burst
    // of refusals: the navigation and the route both queried a server that was
    // already refusing, and nothing on screen explained a single one of them.
    let settle: (value: unknown) => void = () => {};
    vi.mocked(fetchAuthStatus).mockReturnValue(
      new Promise((resolve) => {
        settle = resolve;
      }) as never,
    );

    await renderGate();

    expect(screen.queryByTestId("application")).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // The answer arrives, and it is a refusal: the gate replaces the shell that
    // was never mounted.
    settle(statusView({ satisfied: false }));
    await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
    expect(screen.queryByTestId("application")).not.toBeInTheDocument();
  });

  it("lets an acknowledged account straight through, without asking", async () => {
    vi.mocked(fetchAuthStatus).mockResolvedValue(statusView({ satisfied: true }) as never);

    await renderGate();

    await waitFor(() => expect(screen.getByTestId("application")).toBeInTheDocument());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // Still asked once: the answer is a report of a server decision, not a
    // client-side assumption.
    expect(fetchAuthStatus).toHaveBeenCalled();
  });

  it("does not invent a gate from an unreadable status", async () => {
    // A backend that cannot be reached refuses every gated route by itself; a
    // dialog guessed from a failed read would be a second, contradictory answer.
    vi.mocked(fetchAuthStatus).mockResolvedValue(null as never);

    await renderGate();

    await waitFor(() => expect(screen.getByTestId("application")).toBeInTheDocument());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("asks nothing when the deployment has not declared an audience", async () => {
    vi.mocked(fetchAuthStatus).mockResolvedValue(
      statusView({ satisfied: false, adultsOnly: false }) as never,
    );

    await renderGate();

    await waitFor(() => expect(screen.getByTestId("application")).toBeInTheDocument());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
