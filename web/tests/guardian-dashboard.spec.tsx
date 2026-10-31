import type { ReactNode } from "react";

import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import GuardianPage from "@/app/(utility)/guardian/page";
import { copyText } from "@/lib/clipboard";
import { GuardianDashboardError, acceptGuardianLink } from "@/lib/guardian-dashboard-api";

/**
 * The two-sided guardian page, driven against a mocked API.
 *
 * These tests exist for the branches that are easy to get silently wrong: an
 * outstanding invitation the guardian could not withdraw, and an unreadable
 * note inbox that used to blank out a progress report which had loaded.
 */

const fixture = vi.hoisted(() => ({
  preset: "standard" as "standard" | "learner",
  withdrawn: [] as string[],
  withdrawnCall: null as null | ((id: string) => Promise<void>),
  // Stable identities: the real `t` and router survive re-renders, and the page
  // reloads its data when either changes. A fresh function per render would put
  // the component in a fetch loop that never settles.
  t: (key: string) => key,
  i18n: { language: "en" },
  router: { replace: () => undefined, push: () => undefined, prefetch: () => undefined },
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: fixture.t, i18n: fixture.i18n }),
}));

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => fixture.router,
}));

// Timestamp formatting is not what these tests are about, and the real helper
// needs a locale bundle.
vi.mock("@/lib/datetime", () => ({ formatDate: () => "24 Oct 2026" }));

vi.mock("@/lib/clipboard", () => ({ copyText: vi.fn() }));

vi.mock("@/hooks/useAuthStatus", () => ({
  useAuthStatus: () => ({
    enabled: true,
    authenticated: true,
    isAdmin: false,
    userId: fixture.preset === "learner" ? "u_learner_self" : "u_guardian",
    statusAvailable: true,
    loading: false,
    learningPolicy: fixture.preset === "learner" ? { allowedSurfaces: ["chat"] } : null,
    preset: fixture.preset,
  }),
}));

vi.mock("@/lib/guardian-dashboard-api", () => {
  class GuardianDashboardError extends Error {
    status: number;
    constructor(message: string, status: number) {
      super(message);
      this.status = status;
    }
  }
  const relationship = {
    id: "ga_active",
    guardian_user_id: "u_guardian",
    guardian_username: "guardian",
    learner_user_id: "u_learner",
    learner_username: "sam",
    permissions: ["view_reports"],
    status: "active",
    initiated_by: "u_guardian",
    granted_at: "2026-10-20T10:00:00+00:00",
    activated_at: "2026-10-20T10:00:00+00:00",
    invite_expires_at: "",
    revoked_at: null,
    has_invite: false,
  };
  const pending = {
    ...relationship,
    id: "ga_pending",
    learner_username: "robin",
    status: "pending",
    activated_at: "",
    invite_expires_at: "2026-10-27T10:00:00+00:00",
    has_invite: true,
  };
  const withdraw = vi.fn(async (id: string) => {
    fixture.withdrawn.push(id);
  });
  fixture.withdrawnCall = withdraw;
  return {
    GuardianDashboardError,
    fetchMyLearners: vi.fn(async () => ({
      learners: [{ relationship, learner: { id: "u_learner", username: "sam", preset: "learner" } }],
      pending: [pending],
    })),
    fetchMyGuardianLinks: vi.fn(async () => ({
      guardians: [],
      requests: [
        {
          relationship: {
            ...pending,
            id: "ga_incoming",
            learner_user_id: "u_learner",
            guardian_username: "aunt",
          },
          guardian: { id: "u_aunt", username: "aunt" },
        },
      ],
    })),
    fetchMyFeedback: vi.fn(async () => ({ feedback: [], unacknowledged: 0 })),
    fetchLearnerProgress: vi.fn(async () => ({
      learner: { id: "u_learner", username: "sam", disabled: false },
      generated_at: "2026-10-24T10:00:00+00:00",
      unavailable: [],
      sessions: {
        recent_count: 3,
        recent_window: 200,
        truncated: false,
        active_last_7_days: 2,
        last_active_at: "2026-10-23T10:00:00+00:00",
      },
      mastery: {
        topics: [
          {
            path_id: "p1",
            name: "Fractions",
            mastered: 2,
            learning: 1,
            not_started: 1,
            total: 4,
            complete: false,
            due_reviews: 0,
            session_count: 2,
            updated_at: null,
          },
        ],
        topic_count: 1,
        truncated: false,
      },
    })),
    // The inbox is the failing half: it must not take the progress down with it.
    fetchLearnerFeedback: vi.fn(async () => {
      throw new GuardianDashboardError("unavailable", 503);
    }),
    requestGuardianLink: vi.fn(),
    acceptGuardianLink: vi.fn(),
    acknowledgeFeedback: vi.fn(),
    sendLearnerFeedback: vi.fn(),
    withdrawGuardianLink: withdraw,
  };
});

beforeEach(() => {
  fixture.preset = "standard";
  fixture.withdrawn.length = 0;
});

async function settle() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

it("shows an outstanding invitation and lets the guardian withdraw it", async () => {
  render(<GuardianPage />);
  await settle();

  expect(screen.getByText("Requests waiting for the learner")).toBeInTheDocument();
  expect(screen.getByText("robin")).toBeInTheDocument();
  // The expiry the server sent is shown instead of being silently dropped.
  expect(
    screen.getByText("The learner has until {{date}} to confirm."),
  ).toBeInTheDocument();
  // The learner who confirmed is listed separately, by name.
  expect(screen.getByText("sam")).toBeInTheDocument();
  // The guardian's own id is not the thing they hand out, so it is not shown.
  expect(screen.queryByTestId("account-id")).not.toBeInTheDocument();

  fireEvent.click(screen.getAllByRole("button", { name: "Withdraw request" })[0]);
  expect(screen.getByText("Withdraw this request?")).toBeInTheDocument();

  const confirmButtons = screen.getAllByRole("button", { name: "Withdraw request" });
  fireEvent.click(confirmButtons[confirmButtons.length - 1]);
  await settle();

  // The pending record is cancelled; the active link is never touched by it.
  expect(fixture.withdrawn).toEqual(["ga_pending"]);
});

it("keeps a loaded progress report when the note inbox fails", async () => {
  render(<GuardianPage />);
  await settle();

  expect(screen.getByText("Fractions")).toBeInTheDocument();
  expect(screen.getByText("Recent activity")).toBeInTheDocument();
  // An unreadable inbox is reported as unknown, not as "no notes".
  expect(screen.getByText("Your notes could not be loaded.")).toBeInTheDocument();
});

it("shows the consent half of the page to a learner account", async () => {
  fixture.preset = "learner";
  render(<GuardianPage />);
  await settle();

  expect(screen.getByRole("heading", { name: "Who can see my learning" })).toBeInTheDocument();
  expect(screen.getByText("Requests waiting for you")).toBeInTheDocument();
  expect(screen.getByLabelText("Invitation code")).toBeInTheDocument();
  // A learner has nothing to link and no progress report of their own here.
  expect(screen.queryByText("Link a learner")).not.toBeInTheDocument();
  expect(screen.queryByText("Learners I support")).not.toBeInTheDocument();
});

it("gives the learner the account id a guardian has to ask for", async () => {
  fixture.preset = "learner";
  vi.mocked(copyText).mockResolvedValue(undefined);
  render(<GuardianPage />);
  await settle();

  // A guardian sends POST /guardian-links with this exact value, and this page
  // is the only place the learner can read it.
  expect(screen.getByText("Your account id")).toBeInTheDocument();
  expect(screen.getByTestId("account-id").textContent).toBe("u_learner_self");

  fireEvent.click(screen.getByRole("button", { name: "Copy" }));
  await settle();

  expect(vi.mocked(copyText)).toHaveBeenCalledWith("u_learner_self");
  expect(screen.getByRole("button", { name: "Copied" })).toBeInTheDocument();
});

it("names a wrong invitation code instead of failing silently", async () => {
  fixture.preset = "learner";
  vi.mocked(acceptGuardianLink).mockRejectedValue(
    new GuardianDashboardError("Incorrect invitation code.", 400),
  );
  render(<GuardianPage />);
  await settle();

  fireEvent.change(screen.getByLabelText("Invitation code"), {
    target: { value: "wrong-code" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Accept" }));
  await settle();

  // A 400 on accept is a mistyped code, and saying only "the request could not
  // be completed" left the learner with nothing to act on.
  expect(
    screen.getByText(
      "That code is not correct. Check it with the person who sent it; a few wrong attempts cancel the request.",
    ),
  ).toBeInTheDocument();
});

it("keeps the id readable when the clipboard refuses", async () => {
  fixture.preset = "learner";
  vi.mocked(copyText).mockRejectedValue(new Error("blocked"));
  render(<GuardianPage />);
  await settle();

  fireEvent.click(screen.getByRole("button", { name: "Copy" }));
  await settle();

  // The failure is reported rather than claimed as a copy, and the value the
  // learner needs to send stays on screen.
  expect(
    screen.getByText("The clipboard is not available in this browser."),
  ).toBeInTheDocument();
  expect(screen.getByTestId("account-id").textContent).toBe("u_learner_self");
});
