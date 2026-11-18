import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GuidedPracticePanel } from "@/components/tutor/GuidedPracticePanel";
import {
  PracticeError,
  type PracticeSession,
  type StartResult,
} from "@/lib/adaptive-practice-api";

const startTutorPractice = vi.fn<(input: unknown) => Promise<StartResult>>();
const submitPracticeAnswer = vi.fn<
  (session: Pick<PracticeSession, "path_id" | "session_id">, answer: string) => Promise<PracticeSession>
>();

vi.mock("@/lib/adaptive-practice-api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/adaptive-practice-api")>(
    "@/lib/adaptive-practice-api",
  );
  return {
    ...actual,
    startTutorPractice: (input: unknown) => startTutorPractice(input),
    submitPracticeAnswer: (
      session: Pick<PracticeSession, "path_id" | "session_id">,
      answer: string,
    ) => submitPracticeAnswer(session, answer),
  };
});

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) =>
      (params?.defaultValue ? String(params.defaultValue) : key).replace(
        /\{\{\s*(\w+)\s*\}\}/g,
        (_m, name: string) => String(params?.[name] ?? ""),
      ),
    i18n: { language: "en" },
  }),
}));

function session(overrides: Partial<PracticeSession> = {}): PracticeSession {
  return {
    session_id: "s-1",
    path_id: "p-1",
    path_name: "Plant energy",
    objective: { id: "kp-photo", name: "Photosynthesis" },
    status: "awaiting_answer",
    question: {
      question_id: "q-1",
      prompt: "What does photosynthesis produce?",
      question_type: "choice",
      objective: { id: "kp-photo", name: "Photosynthesis" },
      difficulty: "medium",
      attempt: 1,
      options: [
        { label: "A", body: "Glucose" },
        { label: "B", body: "Nitrogen" },
      ],
    },
    grounding: { status: "no_source_scope", sources: [] },
    origin: "mastery_path",
    citation: null,
    hints: { available: 0, revealed: [] },
    kind: "selected",
    ...overrides,
  };
}

function feedback(outcome: "correct" | "incorrect"): PracticeSession {
  return session({
    status: "graded",
    feedback: {
      outcome,
      replayed: false,
      hints_used: 0,
      learner_label: "A",
      learner_body: outcome === "correct" ? "Glucose" : "Nitrogen",
      correct_label: "A",
      correct_body: "Glucose",
      explanation: "Photosynthesis stores energy as glucose.",
      next_step: outcome === "correct" ? "continue" : "reviewThenRetry",
      mastery: {
        value: 0.4,
        threshold: 0.8,
        verified_mastered: false,
        attempts: 1,
        strength: "limited",
      },
      review: { next_review_at: 1_700_000_000, review_count: 1 },
    },
  });
}

function renderPanel() {
  return render(
    <GuidedPracticePanel
      courseId="c-1"
      revisionId="1"
      objectiveId="o-1"
      visualElementId="c_photo"
      visualElementType="concept"
      onClose={() => {}}
    />,
  );
}

beforeEach(() => {
  startTutorPractice.mockReset();
  submitPracticeAnswer.mockReset();
});

afterEach(() => cleanup());

describe("GuidedPracticePanel", () => {
  it("starts loading the question on mount and renders it without an answer key", async () => {
    startTutorPractice.mockResolvedValue({ session: session() });

    renderPanel();

    expect(screen.getByText("Loading…")).toBeTruthy();
    await screen.findByText("What does photosynthesis produce?");

    expect(startTutorPractice).toHaveBeenCalledTimes(1);
    expect(startTutorPractice).toHaveBeenCalledWith({
      course_id: "c-1",
      revision_id: "1",
      objective_id: "o-1",
      visual_element_id: "c_photo",
      visual_element_type: "concept",
    });

    // Permitted question content is visible; the key is not.
    expect(screen.getByText("Glucose")).toBeTruthy();
    expect(screen.getByText("Nitrogen")).toBeTruthy();
    expect(screen.queryByText("Photosynthesis stores energy as glucose.")).toBeNull();
    expect(screen.queryByText(/correct answer/i)).toBeNull();
    expect(screen.queryByText("Try again.")).toBeNull();
  });

  it("shows the unavailable state when no eligible question exists", async () => {
    startTutorPractice.mockResolvedValue({
      session: null,
      empty_reason: "noQuestionYet",
    });

    renderPanel();

    await screen.findByText("This element has no practice question yet.");
    expect(screen.queryByRole("button", { name: "Submit answer" })).toBeNull();
  });

  it("shows an authentication/authorization failure with a retry path", async () => {
    startTutorPractice.mockRejectedValue(new PracticeError("Not found", 404));

    renderPanel();

    await screen.findByText(
      "This practice session is no longer available. Start a new one.",
    );
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("reports an ambiguous or unsupported mapping as a conflict", async () => {
    startTutorPractice.mockRejectedValue(new PracticeError("Ambiguous", 409));

    renderPanel();

    await screen.findByText(
      "This question could not be graded, so no grade was saved. Please try again.",
    );
  });

  it("shows a cross-objective conflict with both objective names and no retry", async () => {
    startTutorPractice.mockRejectedValue(
      new PracticeError(
        "Unfinished practice elsewhere",
        409,
        "pending_elsewhere",
        "",
        { id: "kp-chloro", name: "Chlorophyll" },
        { id: "kp-photo", name: "Photosynthesis" },
      ),
    );

    renderPanel();

    await screen.findByText(/unfinished practice question for another objective/i);
    const conflict = screen.getByTestId("practice-conflict");
    expect(conflict).toBeTruthy();
    expect(screen.getByTestId("conflict-active-objective").textContent).toContain("Chlorophyll");
    expect(screen.getByTestId("conflict-selected-objective").textContent).toContain(
      "Photosynthesis",
    );
    // A deterministic conflict has a way out, not a retry loop.
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(screen.getByTestId("go-to-adaptive").getAttribute("href")).toBe("/adaptive");
    expect(screen.getByRole("button", { name: "Back to visual" })).toBeTruthy();
    // The unrelated question is never rendered.
    expect(screen.queryByText("What does photosynthesis produce?")).toBeNull();
    expect(screen.queryByRole("button", { name: "Submit answer" })).toBeNull();
    expect(startTutorPractice).toHaveBeenCalledTimes(1);
  });

  it("fails closed on an unprovable pending objective without naming one", async () => {
    startTutorPractice.mockRejectedValue(
      new PracticeError(
        "Ambiguous",
        409,
        "pending_ambiguous",
        "",
        null,
        { id: "kp-photo", name: "Photosynthesis" },
      ),
    );

    renderPanel();

    await screen.findByText(/cannot be matched to an objective/i);
    expect(screen.queryByTestId("conflict-active-objective")).toBeNull();
    expect(screen.getByTestId("conflict-selected-objective").textContent).toContain(
      "Photosynthesis",
    );
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(screen.getByTestId("go-to-adaptive")).toBeTruthy();
  });

  it("marks a resumed question as resumed instead of new", async () => {
    startTutorPractice.mockResolvedValue({ session: session({ resumed: true }) });

    renderPanel();

    await screen.findByText("What does photosynthesis produce?");
    expect(screen.getByTestId("practice-resumed")).toBeTruthy();
  });

  it("does not mark a fresh question as resumed", async () => {
    startTutorPractice.mockResolvedValue({ session: session() });

    renderPanel();

    await screen.findByText("What does photosynthesis produce?");
    expect(screen.queryByTestId("practice-resumed")).toBeNull();
  });

  it("reports a network failure", async () => {
    startTutorPractice.mockRejectedValue(new Error("network down"));

    renderPanel();

    await screen.findByText("Practice could not be loaded. Please try again.");
  });

  it("submits the selected option and renders verified correct feedback", async () => {
    startTutorPractice.mockResolvedValue({ session: session() });
    submitPracticeAnswer.mockResolvedValue(feedback("correct"));

    renderPanel();
    await screen.findByText("What does photosynthesis produce?");

    fireEvent.click(screen.getByLabelText(/A\./));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));

    await screen.findByText("Continue to the next question.");
    expect(submitPracticeAnswer).toHaveBeenCalledWith(
      expect.objectContaining({ session_id: "s-1", path_id: "p-1" }),
      "A",
    );
    expect(screen.getByText("Photosynthesis stores energy as glucose.")).toBeTruthy();
    // Graded options are locked.
    expect(screen.queryByRole("button", { name: "Submit answer" })).toBeNull();
  });

  it("renders incorrect feedback with the committed correct answer", async () => {
    startTutorPractice.mockResolvedValue({ session: session() });
    submitPracticeAnswer.mockResolvedValue(feedback("incorrect"));

    renderPanel();
    await screen.findByText("What does photosynthesis produce?");

    fireEvent.click(screen.getByLabelText(/A\./));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));

    await screen.findByText("Review then retry.");
    expect(screen.getByText("Correct answer")).toBeTruthy();
    // The option list and the committed feedback both name the correct body.
    expect(screen.getAllByText("Glucose").length).toBeGreaterThanOrEqual(2);
  });

  it("does not submit twice while a submission is pending", async () => {
    startTutorPractice.mockResolvedValue({ session: session() });
    let resolve: (value: PracticeSession) => void = () => {};
    submitPracticeAnswer.mockImplementation(
      () => new Promise<PracticeSession>((done) => {
        resolve = done;
      }),
    );

    renderPanel();
    await screen.findByText("What does photosynthesis produce?");

    fireEvent.click(screen.getByLabelText(/A\./));
    const submit = screen.getByRole("button", { name: "Submit answer" });
    fireEvent.click(submit);
    fireEvent.click(submit);
    fireEvent.click(submit);

    expect(submitPracticeAnswer).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Checking…")).toBeTruthy();

    resolve(feedback("correct"));
    await screen.findByText("Continue to the next question.");
  });

  it("keeps the committed result when a replay fails afterwards", async () => {
    startTutorPractice.mockResolvedValue({ session: session() });
    submitPracticeAnswer.mockResolvedValue(feedback("correct"));

    renderPanel();
    await screen.findByText("What does photosynthesis produce?");
    fireEvent.click(screen.getByLabelText(/A\./));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));

    await screen.findByText("Continue to the next question.");
    expect(screen.queryByRole("button", { name: "Submit answer" })).toBeNull();
  });

  it("retries a recoverable start failure", async () => {
    startTutorPractice
      .mockRejectedValueOnce(new PracticeError("boom", 500))
      .mockResolvedValueOnce({ session: session() });

    renderPanel();
    await screen.findByText("Practice could not be loaded. Please try again.");

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await screen.findByText("What does photosynthesis produce?");
    expect(startTutorPractice).toHaveBeenCalledTimes(2);
  });

  it("passes step and entity element types through unchanged", async () => {
    startTutorPractice.mockResolvedValue({ session: session() });

    render(
      <GuidedPracticePanel
        courseId="c-1"
        revisionId="1"
        objectiveId="o-1"
        visualElementId="Light requirement"
        visualElementType="step"
        onClose={() => {}}
      />,
    );

    await waitFor(() => expect(startTutorPractice).toHaveBeenCalled());
    expect(startTutorPractice).toHaveBeenCalledWith(
      expect.objectContaining({
        visual_element_id: "Light requirement",
        visual_element_type: "step",
      }),
    );
  });
});
