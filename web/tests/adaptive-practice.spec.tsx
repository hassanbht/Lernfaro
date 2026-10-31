import fs from "node:fs";
import path from "node:path";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AdaptivePractice } from "@/components/learning/AdaptivePractice";
import type {
  PracticeOverview,
  PracticeSession,
} from "@/lib/adaptive-practice-api";

const fixture = vi.hoisted(() => ({
  catalog: {} as Record<string, string>,
  language: "en",
  fetchOverview: vi.fn(),
  start: vi.fn(),
  submit: vi.fn(),
}));

// Stable identity, like the real hook: an unstable `t` re-runs every effect.
const translate = vi.hoisted(
  () => (key: string, params?: Record<string, unknown>) =>
    (fixture.catalog[key] ?? key).replace(/\{\{\s*(\w+)\s*\}\}/g, (_m, name: string) =>
      String(params?.[name] ?? ""),
    ),
);
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: translate, i18n: { language: fixture.language } }),
}));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));
vi.mock("@/components/learning/LearningShell", () => ({
  LearningShell: ({
    title,
    action,
    children,
  }: {
    title: ReactNode;
    action?: ReactNode;
    children: ReactNode;
  }) => (
    <main>
      <h1>{title}</h1>
      {action}
      {children}
    </main>
  ),
}));
vi.mock("@/features/knowledge/api/client", () => ({
  listKnowledgeBases: async () => [],
  listKnowledgeBaseFiles: async () => [],
}));
vi.mock("@/lib/adaptive-practice-api", async (original) => ({
  ...(await original<typeof import("@/lib/adaptive-practice-api")>()),
  fetchPracticeOverview: fixture.fetchOverview,
  startPractice: fixture.start,
  submitPracticeAnswer: fixture.submit,
}));

import { PracticeError } from "@/lib/adaptive-practice-api";

const EXPLANATION = "Subtract 3 from both sides.";

const target = (kind: "due_review" | "recommended" = "due_review", practicable = true) => ({
  path_id: "algebra",
  path_name: "Algebra",
  objective_id: "kp1",
  objective_name: "Linear equations",
  kind,
  due_at: kind === "due_review" ? 1_700_000_000 : null,
  practicable,
  availability: practicable ? ("ready" as const) : ("needs_question" as const),
});

const overview = (overrides: Partial<PracticeOverview> = {}): PracticeOverview => ({
  rules_version: "practice.v1",
  due_count: 0,
  due: [],
  authorable: [],
  recommended: null,
  resumable: null,
  blocked_paths: [],
  unavailable: [],
  ...overrides,
});

const session = (overrides: Partial<PracticeSession> = {}): PracticeSession => ({
  session_id: "practice:abc",
  path_id: "algebra",
  path_name: "Algebra",
  objective: { id: "kp1", name: "Linear equations" },
  status: "awaiting_answer",
  kind: "due_review",
  reason: { key: "reviewDue", params: { objective: "Linear equations" } },
  difficulty: { requested: "standard", reason_key: "retentionCheck", applied: "medium" },
  interleaved: false,
  evidence: { attempts: 1, strength: "limited" },
  grounding: { status: "no_source_scope", sources: [] },
  origin: "mastery_path",
  citation: null,
  hints: { available: 0, revealed: [] },
  question: {
    question_id: "practice:abc",
    prompt: "Solve x + 3 = 5",
    question_type: "choice",
    objective: { id: "kp1", name: "Linear equations" },
    difficulty: "medium",
    attempt: 2,
    options: [
      { label: "A", body: "x = 8" },
      { label: "B", body: "x = 2" },
      { label: "C", body: "x = 5" },
    ],
  },
  ...overrides,
});

const graded = (outcome: "correct" | "incorrect", verified = false): PracticeSession =>
  session({
    status: "graded",
    feedback: {
      outcome,
      replayed: false,
      hints_used: 0,
      learner_label: outcome === "correct" ? "B" : "A",
      learner_body: outcome === "correct" ? "x = 2" : "x = 8",
      correct_label: "B",
      correct_body: "x = 2",
      explanation: EXPLANATION,
      next_step: outcome === "correct" ? "continue" : "reviewThenRetry",
      mastery: {
        value: 0.5,
        threshold: 0.7,
        verified_mastered: verified,
        attempts: 2,
        strength: "supported",
      },
      review: { next_review_at: 1_800_000_000, review_count: 2 },
    },
  });

beforeEach(() => {
  fixture.catalog = {};
  fixture.language = "en";
  fixture.fetchOverview.mockReset().mockResolvedValue(overview());
  fixture.start.mockReset();
  fixture.submit.mockReset();
});
afterEach(cleanup);

describe("entry", () => {
  it("shows a loading state, then the real due-review queue", async () => {
    let resolve: (value: PracticeOverview) => void = () => {};
    fixture.fetchOverview.mockReturnValue(new Promise((r) => (resolve = r)));
    render(<AdaptivePractice />);
    expect(screen.getByText("Loading…")).toBeTruthy();

    resolve(overview({ due_count: 1, due: [target()] }));
    expect(await screen.findByText("Reviews are due")).toBeTruthy();
    expect(screen.getByText("Reviews due: 1")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Start due review/ })).toBeTruthy();
    expect(screen.getByText("Linear equations")).toBeTruthy();
    expect(screen.getByText(/Due since/)).toBeTruthy();
    expect(screen.getByText(/is due for review/)).toBeTruthy();
  });

  it("offers recommended practice only when nothing is due, with its reason", async () => {
    fixture.fetchOverview.mockResolvedValue(overview({ recommended: target("recommended") }));
    render(<AdaptivePractice />);
    expect(await screen.findByRole("heading", { name: "Recommended practice" })).toBeTruthy();
    expect(screen.getByText("Reviews due: 0")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Start recommended practice/ })).toBeTruthy();
    expect(screen.getByText(/has not reached its mastery requirement/)).toBeTruthy();
    expect(screen.queryByText("Due for review")).toBeNull();
  });

  it("never fabricates work: an empty queue has no start button", async () => {
    render(<AdaptivePractice />);
    expect(await screen.findByText("Nothing to practise right now")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Start/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Open my learning goals" })).toBeTruthy();
  });

  it("explains due reviews that have no verified question instead of offering them", async () => {
    fixture.fetchOverview.mockResolvedValue(
      overview({ due_count: 1, due: [target("due_review", false)] }),
    );
    render(<AdaptivePractice />);
    expect(
      await screen.findByText("Reviews are due, but cannot be practised here yet"),
    ).toBeTruthy();
    expect(screen.getByText("Needs a practice question")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add a practice question" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Start/ })).toBeNull();
  });

  it("reports an overview failure without inventing counts", async () => {
    fixture.fetchOverview.mockRejectedValue(new PracticeError("boom", 500));
    render(<AdaptivePractice />);
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Practice could not be loaded. Please try again.",
    );
    expect(screen.queryByText(/Reviews due/)).toBeNull();
  });
});

describe("practice journey", () => {
  async function openDueSession() {
    fixture.fetchOverview.mockResolvedValue(overview({ due_count: 1, due: [target()] }));
    fixture.start.mockResolvedValueOnce({ session: session() });
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: /Start due review/ }));
    await screen.findByText("Solve x + 3 = 5");
  }

  it("shows the question first: no answer, no explanation, submit disabled until a choice", async () => {
    await openDueSession();
    expect(fixture.start).toHaveBeenCalledWith({});
    expect(screen.queryByText(EXPLANATION)).toBeNull();
    expect(screen.queryByText("Correct answer")).toBeNull();
    expect(screen.queryByText("Correct")).toBeNull();
    expect(
      screen.getByRole("button", { name: "Submit answer" }).hasAttribute("disabled"),
    ).toBe(true);
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.getByText("Due review")).toBeTruthy();
    expect(screen.getByText(/checks recall after a gap/)).toBeTruthy();
    expect(screen.getByText(/fewer than two recorded attempts/)).toBeTruthy();
    expect(screen.getByText(/not tied to a source page/)).toBeTruthy();
  });

  it("incorrect answer: specific feedback, then retry with a fresh question, then success", async () => {
    await openDueSession();
    fixture.submit.mockResolvedValueOnce(graded("incorrect"));
    fireEvent.click(screen.getByLabelText(/x = 8/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));

    const feedback = await screen.findByRole("status");
    expect(fixture.submit).toHaveBeenCalledWith(
      expect.objectContaining({ session_id: "practice:abc", path_id: "algebra" }),
      "A",
    );
    expect(within(feedback).getByText("Not quite")).toBeTruthy();
    expect(within(feedback).getByText("Your answer")).toBeTruthy();
    expect(within(feedback).getByText("Correct answer")).toBeTruthy();
    expect(within(feedback).getByText(EXPLANATION)).toBeTruthy();
    expect(
      within(feedback).getByText(/try this objective again with a fresh question/),
    ).toBeTruthy();
    expect(within(feedback).getByText("Mastery 50% of 70% required")).toBeTruthy();
    expect(within(feedback).getByText("Mastery requirement not met yet")).toBeTruthy();
    expect(within(feedback).getByText(/Next review:/)).toBeTruthy();
    expect(screen.getByLabelText(/x = 8/).matches(":disabled")).toBe(true);

    fixture.start.mockResolvedValueOnce({
      session: session({ session_id: "practice:def", kind: "selected" }),
    });
    fireEvent.click(screen.getByRole("button", { name: "Try this objective again" }));
    await waitFor(() =>
      expect(fixture.start).toHaveBeenLastCalledWith({
        path_id: "algebra",
        objective_id: "kp1",
        previous_path_id: "algebra",
        previous_session_id: "practice:abc",
      }),
    );
    await screen.findByText("Chosen practice");
    expect(screen.queryByText(EXPLANATION)).toBeNull();

    fixture.submit.mockResolvedValueOnce({
      ...graded("correct", true),
      session_id: "practice:def",
    });
    fireEvent.click(screen.getByLabelText(/x = 2/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    const done = await screen.findByRole("status");
    expect(within(done).getByText("Correct")).toBeTruthy();
    expect(within(done).getByText("Mastery requirement met")).toBeTruthy();
    expect(within(done).queryByText("Correct answer")).toBeNull();
    expect(screen.queryByRole("button", { name: "Try this objective again" })).toBeNull();
    expect(screen.getByRole("button", { name: /Next practice/ })).toBeTruthy();
  });

  it("limited evidence is never presented as mastery", async () => {
    await openDueSession();
    const result = graded("correct");
    result.feedback!.mastery = {
      value: 0.5,
      threshold: 0.7,
      verified_mastered: false,
      attempts: 1,
      strength: "limited",
    };
    fixture.submit.mockResolvedValueOnce(result);
    fireEvent.click(screen.getByLabelText(/x = 2/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    const feedback = await screen.findByRole("status");
    expect(within(feedback).getByText("Not enough evidence yet to judge mastery")).toBeTruthy();
    expect(within(feedback).queryByText("Mastery requirement met")).toBeNull();
  });

  it("a rejected submission keeps the question open and says nothing was graded", async () => {
    await openDueSession();
    fixture.submit.mockRejectedValueOnce(new PracticeError("conflict", 409));
    fireEvent.click(screen.getByLabelText(/x = 5/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "This question could not be graded, so no grade was saved. Please try again.",
    );
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByRole("button", { name: "Submit answer" })).toBeTruthy();
  });

  it("an expired session points back to starting a new one", async () => {
    await openDueSession();
    fixture.submit.mockRejectedValueOnce(new PracticeError("gone", 410));
    fireEvent.click(screen.getByLabelText(/x = 5/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    expect((await screen.findByRole("alert")).textContent).toContain("no longer available");
  });

  it("an empty start refreshes the real queue instead of showing a stale session", async () => {
    fixture.fetchOverview.mockResolvedValue(overview({ recommended: target("recommended") }));
    fixture.start.mockResolvedValueOnce({ session: null, empty_reason: "pendingElsewhere" });
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: /Start recommended practice/ }));
    await waitFor(() => expect(fixture.start).toHaveBeenCalled());
    await waitFor(() => expect(fixture.fetchOverview).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("shows source grounding and the interleaving note only when the server sent them", async () => {
    fixture.fetchOverview.mockResolvedValue(overview({ due_count: 1, due: [target()] }));
    fixture.start.mockResolvedValueOnce({
      session: session({
        interleaved: true,
        evidence: { attempts: 4, strength: "supported" },
        grounding: {
          status: "source_verified",
          sources: [{ document: "notes.pdf", page: "3" }],
        },
      }),
    });
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: /Start due review/ }));
    expect(await screen.findByText(/Based on your selected source: notes.pdf · 3/)).toBeTruthy();
    expect(screen.getByText(/Mixed with a related objective/)).toBeTruthy();
    expect(screen.queryByText(/fewer than two recorded attempts/)).toBeNull();
  });
});

describe("localization", () => {
  it("renders Persian from the real catalog with no raw English on the entry screen", async () => {
    const file = path.join(process.cwd(), "locales/fa-IR/app.json");
    fixture.catalog = JSON.parse(fs.readFileSync(file, "utf8")) as Record<string, string>;
    fixture.language = "fa-IR";
    fixture.fetchOverview.mockResolvedValue(overview({ due_count: 2, due: [target()] }));
    render(<AdaptivePractice />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "تمرین و مرور تطبیقی" }),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: /شروع مرور موعدرسیده/ })).toBeTruthy();
    expect(screen.getByText("مرورهای موعدرسیده: 2")).toBeTruthy();
    expect(screen.queryByText("Reviews due: 2")).toBeNull();
  });

  it("every practice key is present and non-empty in every shipped catalog", () => {
    const keys = [
      "Adaptive Practice & Review",
      "Start due review",
      "Submit answer",
      "Mastery requirement met",
      "Not enough evidence yet to judge mastery",
      "A tutor question is waiting",
    ];
    for (const locale of ["en", "de", "de-AT", "fa-IR", "pl", "uk", "zh"]) {
      const catalog = JSON.parse(
        fs.readFileSync(path.join(process.cwd(), `locales/${locale}/app.json`), "utf8"),
      ) as Record<string, string>;
      for (const key of keys) {
        expect(catalog[key], `${locale}: ${key}`).toBeTruthy();
      }
    }
  });
});
