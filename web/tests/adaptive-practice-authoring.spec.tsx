import fs from "node:fs";
import path from "node:path";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AdaptivePractice } from "@/components/learning/AdaptivePractice";
import type { PracticeOverview, PracticeSession } from "@/lib/adaptive-practice-api";

const fixture = vi.hoisted(() => ({
  catalog: {} as Record<string, string>,
  language: "en",
  fetchOverview: vi.fn(),
  start: vi.fn(),
  submit: vi.fn(),
  hint: vi.fn(),
  author: vi.fn(),
  listKbs: vi.fn(),
  listFiles: vi.fn(),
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
  LearningShell: ({ title, children }: { title: ReactNode; children: ReactNode }) => (
    <main>
      <h1>{title}</h1>
      {children}
    </main>
  ),
}));
vi.mock("@/features/knowledge/api/client", () => ({
  listKnowledgeBases: fixture.listKbs,
  listKnowledgeBaseFiles: fixture.listFiles,
}));
vi.mock("@/lib/adaptive-practice-api", async (original) => ({
  ...(await original<typeof import("@/lib/adaptive-practice-api")>()),
  fetchPracticeOverview: fixture.fetchOverview,
  startPractice: fixture.start,
  submitPracticeAnswer: fixture.submit,
  requestPracticeHint: fixture.hint,
  authorPracticeItem: fixture.author,
}));

import { PracticeError } from "@/lib/adaptive-practice-api";

const target = (availability: "needs_question" | "source_changed" | "ready" = "needs_question") => ({
  path_id: "algebra",
  path_name: "Algebra",
  objective_id: "kp1",
  objective_name: "Linear equations",
  kind: "due_review" as const,
  due_at: 1_700_000_000,
  practicable: availability === "ready",
  availability,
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
  origin: "learner_authored",
  citation: null,
  hints: { available: 2, revealed: [] },
  question: {
    question_id: "practice:abc",
    prompt: "Where does the Krebs cycle take place?",
    question_type: "choice",
    objective: { id: "kp1", name: "Linear equations" },
    difficulty: "medium",
    attempt: 1,
    options: [
      { label: "A", body: "Mitochondrial matrix" },
      { label: "B", body: "Chloroplast stroma" },
    ],
  },
  ...overrides,
});

const gradedWith = (citation: PracticeSession["citation"]): PracticeSession =>
  session({
    status: "graded",
    citation,
    hints: { available: 2, revealed: [] },
    feedback: {
      outcome: "incorrect",
      replayed: false,
      hints_used: 0,
      learner_label: "B",
      learner_body: "Chloroplast stroma",
      correct_label: "A",
      correct_body: "Mitochondrial matrix",
      explanation: "Respiration finishes in mitochondria.",
      next_step: "reviewThenRetry",
      mastery: { value: 0, threshold: 1, verified_mastered: false, attempts: 1, strength: "limited" },
      review: { next_review_at: 1_800_000_000, review_count: 1 },
    },
  });

const SECRET_HINT_ONE = "Think about the powerhouse of the cell.";
const SECRET_HINT_TWO = "It is the organelle with a double membrane.";

beforeEach(() => {
  fixture.catalog = {};
  fixture.language = "en";
  fixture.fetchOverview.mockReset().mockResolvedValue(overview());
  fixture.start.mockReset();
  fixture.submit.mockReset();
  fixture.hint.mockReset();
  fixture.author.mockReset();
  fixture.listKbs.mockReset().mockResolvedValue([{ name: "kb1" }]);
  fixture.listFiles.mockReset().mockResolvedValue([
    { name: "notes.pdf", type: "file" },
    { name: "slides", type: "folder" },
    { name: "readme.txt", type: "file" },
  ]);
});
afterEach(cleanup);

async function openAuthoring(availability: "needs_question" | "source_changed" = "needs_question") {
  fixture.fetchOverview.mockResolvedValue(
    overview({ due_count: 1, due: [target(availability)], authorable: [target(availability)] }),
  );
  render(<AdaptivePractice />);
  const buttons = await screen.findAllByRole("button", { name: "Add a practice question" });
  fireEvent.click(buttons[0]);
  await screen.findByRole("heading", { name: "Add a practice question" });
}

function fillValidForm() {
  fireEvent.change(screen.getByLabelText("Question"), {
    target: { value: "Where does the Krebs cycle take place?" },
  });
  fireEvent.change(screen.getByLabelText("Option 1"), { target: { value: "Mitochondrial matrix" } });
  fireEvent.change(screen.getByLabelText("Option 2"), { target: { value: "Chloroplast stroma" } });
  fireEvent.click(screen.getByLabelText("Mark option 1 as correct"));
  fireEvent.change(screen.getByLabelText("Explanation"), {
    target: { value: "Respiration finishes in mitochondria." },
  });
}

describe("due but unpracticable", () => {
  it("explains why and offers the authoring path without removing the due record", async () => {
    fixture.fetchOverview.mockResolvedValue(
      overview({ due_count: 1, due: [target("needs_question")], authorable: [target("needs_question")] }),
    );
    render(<AdaptivePractice />);
    expect(await screen.findByText("Needs a practice question")).toBeTruthy();
    expect(screen.getByText("Reviews due: 1")).toBeTruthy();
    expect(
      screen.getAllByRole("button", { name: "Add a practice question" }).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /Start due review/ })).toBeNull();
  });

  it("distinguishes a changed source from a missing question", async () => {
    fixture.fetchOverview.mockResolvedValue(
      overview({ due_count: 1, due: [target("source_changed")], authorable: [target("source_changed")] }),
    );
    render(<AdaptivePractice />);
    expect((await screen.findAllByText("A cited source changed")).length).toBeGreaterThan(0);
  });

  it("does not offer authoring for a path blocked by a tutor question", async () => {
    const blocked = { ...target(), availability: "blocked" as const };
    fixture.fetchOverview.mockResolvedValue(
      overview({ due_count: 1, due: [blocked], blocked_paths: ["algebra"] }),
    );
    render(<AdaptivePractice />);
    expect((await screen.findAllByText("A tutor question is waiting")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Add a practice question" })).toBeNull();
  });

  it("lists open objectives that have no question yet", async () => {
    fixture.fetchOverview.mockResolvedValue(
      overview({ authorable: [{ ...target(), kind: "authorable" }] }),
    );
    render(<AdaptivePractice />);
    expect(await screen.findByText("Objectives without a practice question")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add a practice question" })).toBeTruthy();
  });
});

describe("authoring form", () => {
  it("shows the trust boundary and blocks an invalid draft before any request", async () => {
    await openAuthoring();
    expect(screen.getByText(/not independently verified/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("Write the question text (up to 1500 characters).");
    expect(document.activeElement).toBe(alert);
    expect(fixture.author).not.toHaveBeenCalled();
  });

  it("rejects a draft with no option marked correct, locally", async () => {
    await openAuthoring();
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "Q?" } });
    fireEvent.change(screen.getByLabelText("Option 1"), { target: { value: "One" } });
    fireEvent.change(screen.getByLabelText("Option 2"), { target: { value: "Two" } });
    fireEvent.change(screen.getByLabelText("Explanation"), { target: { value: "Because." } });
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Mark exactly one option as correct.",
    );
    expect(fixture.author).not.toHaveBeenCalled();
  });

  it("rejects duplicate options locally", async () => {
    await openAuthoring();
    fillValidForm();
    fireEvent.change(screen.getByLabelText("Option 2"), {
      target: { value: "mitochondrial MATRIX" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Answer options must all be different.",
    );
    expect(fixture.author).not.toHaveBeenCalled();
  });

  it("submits exactly one correct option, the hints and no source, then offers practice", async () => {
    await openAuthoring();
    fillValidForm();
    fireEvent.change(screen.getByLabelText("Hint 1: the idea"), {
      target: { value: SECRET_HINT_ONE },
    });
    fireEvent.change(screen.getByLabelText("Hint 2: the next step"), {
      target: { value: SECRET_HINT_TWO },
    });
    fixture.author.mockResolvedValue({ item_id: "i1" });
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));

    await screen.findByText("Question saved");
    expect(fixture.author).toHaveBeenCalledWith({
      path_id: "algebra",
      objective_id: "kp1",
      prompt: "Where does the Krebs cycle take place?",
      options: [
        { text: "Mitochondrial matrix", correct: true },
        { text: "Chloroplast stroma", correct: false },
      ],
      explanation: "Respiration finishes in mitochondria.",
      hints: [SECRET_HINT_ONE, SECRET_HINT_TWO],
      difficulty: null,
      source: null,
    });
    // The request carries no mastery, review state or outcome field.
    const sent = fixture.author.mock.calls[0][0] as Record<string, unknown>;
    for (const key of ["mastery", "mastery_levels", "next_review_at", "is_correct", "account_id"]) {
      expect(key in sent).toBe(false);
    }
    expect(screen.getByRole("status").textContent).toContain("Nothing about your progress");

    fixture.start.mockResolvedValue({ session: session() });
    fireEvent.click(screen.getByRole("button", { name: "Practise this objective now" }));
    await waitFor(() =>
      expect(fixture.start).toHaveBeenCalledWith({ path_id: "algebra", objective_id: "kp1" }),
    );
    expect(await screen.findByText("Where does the Krebs cycle take place?")).toBeTruthy();
  });

  it("maps a server refusal code to a localized sentence and keeps the draft", async () => {
    await openAuthoring();
    fillValidForm();
    fixture.author.mockRejectedValue(new PracticeError("x", 422, "hint_reveals_answer", "hints"));
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "A hint must not contain the answer, name the correct option, or copy the explanation.",
    );
    expect((screen.getByLabelText("Question") as HTMLTextAreaElement).value).toContain("Krebs");
    expect(screen.queryByText("Question saved")).toBeNull();
  });

  it("an unknown server failure still yields a safe message", async () => {
    await openAuthoring();
    fillValidForm();
    fixture.author.mockRejectedValue(new PracticeError("boom", 500));
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "The question could not be saved. Please check the form.",
    );
  });

  it("cites a PDF page chosen from the learner's own knowledge bases", async () => {
    await openAuthoring();
    fillValidForm();
    fireEvent.click(screen.getByLabelText("Cite a PDF page from my materials"));
    await screen.findByRole("option", { name: "kb1" });
    fireEvent.change(screen.getByLabelText("Knowledge base"), { target: { value: "kb1" } });
    await screen.findByRole("option", { name: "notes.pdf" });
    // Only PDFs are offered: neither folders nor other file types.
    expect(screen.queryByRole("option", { name: "readme.txt" })).toBeNull();
    expect(screen.queryByRole("option", { name: "slides" })).toBeNull();
    fireEvent.change(screen.getByLabelText("PDF document"), { target: { value: "notes.pdf" } });
    fireEvent.change(screen.getByLabelText("Page number"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText(/Excerpt on that page/), {
      target: { value: "Krebs cycle" },
    });
    fixture.author.mockResolvedValue({ item_id: "i1" });
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));
    await screen.findByText("Question saved");
    expect(fixture.author.mock.calls[0][0].source).toEqual({
      kb_ref: "kb1",
      document_key: "notes.pdf",
      page: 2,
      quote: "Krebs cycle",
    });
  });

  it("surfaces a page or excerpt mismatch from the server", async () => {
    await openAuthoring();
    fillValidForm();
    fixture.author.mockRejectedValue(new PracticeError("x", 422, "quote_not_on_page", "source"));
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "That excerpt was not found on the cited page.",
    );
  });

  it("has labelled controls and cancel returns to the overview", async () => {
    await openAuthoring();
    for (const label of ["Question", "Explanation", "Hint 1: the idea", "Difficulty (optional)"]) {
      expect(screen.getByLabelText(label)).toBeTruthy();
    }
    expect(screen.getByLabelText("Hint 2: the next step").hasAttribute("disabled")).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByText("Reviews due: 1")).toBeTruthy());
  });
});

describe("progressive hints", () => {
  async function openSession(value: PracticeSession) {
    fixture.fetchOverview.mockResolvedValue(
      overview({ due_count: 1, due: [target("ready")], recommended: null }),
    );
    fixture.start.mockResolvedValueOnce({ session: value });
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: /Start due review/ }));
    await screen.findByText("Where does the Krebs cycle take place?");
  }

  it("never renders hint text until it is requested, one level at a time", async () => {
    await openSession(session());
    expect(document.body.innerHTML).not.toContain(SECRET_HINT_ONE);
    expect(screen.queryByRole("button", { name: "Show hint 2" })).toBeNull();

    fixture.hint.mockResolvedValueOnce({
      level: 1,
      text: SECRET_HINT_ONE,
      revealed: [SECRET_HINT_ONE],
      remaining: 1,
    });
    fireEvent.click(screen.getByRole("button", { name: "Show hint 1" }));
    expect(await screen.findByText(SECRET_HINT_ONE)).toBeTruthy();
    expect(fixture.hint).toHaveBeenCalledWith(
      expect.objectContaining({ session_id: "practice:abc" }),
      1,
    );
    expect(document.body.innerHTML).not.toContain(SECRET_HINT_TWO);

    fixture.hint.mockResolvedValueOnce({
      level: 2,
      text: SECRET_HINT_TWO,
      revealed: [SECRET_HINT_ONE, SECRET_HINT_TWO],
      remaining: 0,
    });
    fireEvent.click(await screen.findByRole("button", { name: "Show hint 2" }));
    expect(await screen.findByText(SECRET_HINT_TWO)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Show hint/ })).toBeNull();
    // Neither hint repeats the correct option text.
    expect(SECRET_HINT_ONE + SECRET_HINT_TWO).not.toContain("Mitochondrial matrix");
  });

  it("says plainly when no hint exists and never offers a hint control", async () => {
    await openSession(session({ hints: { available: 0, revealed: [] } }));
    expect(screen.getByText("No hint is available for this question.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Show hint/ })).toBeNull();
  });

  it("a failed hint request keeps the question usable", async () => {
    await openSession(session());
    fixture.hint.mockRejectedValueOnce(new PracticeError("gone", 410));
    fireEvent.click(screen.getByRole("button", { name: "Show hint 1" }));
    expect((await screen.findByRole("alert")).textContent).toContain("no longer available");
    expect(screen.getAllByRole("radio")).toHaveLength(2);
  });

  it("explains that a hint makes the attempt assisted, and reports hints used afterwards", async () => {
    await openSession(session());
    expect(screen.getByText(/recorded as assisted/)).toBeTruthy();
    const result = gradedWith(null);
    fixture.submit.mockResolvedValueOnce({
      ...result,
      feedback: { ...result.feedback!, hints_used: 2 },
    });
    fireEvent.click(screen.getByLabelText(/Chloroplast stroma/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    const feedback = await screen.findByRole("status");
    expect(within(feedback).getByText("Hints used: 2")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Show hint/ })).toBeNull();
  });
});

describe("source citation", () => {
  const cited = {
    status: "available" as const,
    document: "notes.pdf",
    page: 2,
    page_label: "",
    quote_matched: true,
  };

  async function startWith(before: PracticeSession["citation"], after: PracticeSession["citation"]) {
    fixture.fetchOverview.mockResolvedValue(overview({ due_count: 1, due: [target("ready")] }));
    fixture.start.mockResolvedValueOnce({ session: session({ citation: before }) });
    fixture.submit.mockResolvedValueOnce(gradedWith(after));
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: /Start due review/ }));
    await screen.findByText("Where does the Krebs cycle take place?");
  }

  it("shows where the question is from, but no page link, until it is answered", async () => {
    await startWith(cited, {
      ...cited,
      url: "/api/knowledge-bases/kb1/files/notes.pdf#page=2",
      preview_url: "/api/knowledge-bases/kb1/source-page?page=2",
    });
    expect(screen.getByText("Cited source: notes.pdf · 2")).toBeTruthy();
    expect(screen.getByText("Written by you. Not independently verified.")).toBeTruthy();
    expect(screen.getByText("The page link opens after you answer.")).toBeTruthy();
    expect(document.querySelector("a[href*='#page=']")).toBeNull();
    expect(document.querySelector("img")).toBeNull();
  });

  it("opens the cited page through the existing authorized viewer after the answer", async () => {
    await startWith(cited, {
      ...cited,
      url: "/api/knowledge-bases/kb1/files/notes.pdf#page=2",
      preview_url: "/api/knowledge-bases/kb1/source-page?source_path=notes.pdf&page=2",
    });
    fireEvent.click(screen.getByLabelText(/Chloroplast stroma/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    const link = await screen.findByRole("link", { name: /Open the cited page: notes.pdf · 2/ });
    const href = link.getAttribute("href") ?? "";
    expect(href).toContain("/api/knowledge-bases/kb1/files/notes.pdf");
    // The viewer reads the fragment, so workspace scoping must come before it.
    expect(href.endsWith("#page=2")).toBe(true);
    expect(href.split("#")).toHaveLength(2);
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    const preview = screen.getByAltText("Preview of the cited PDF page");
    expect(preview.getAttribute("src")).toContain("page=2");
    expect(screen.getByText("Source available")).toBeTruthy();
  });

  it("never links a source that changed or disappeared", async () => {
    await startWith(cited, { status: "changed", document: "notes.pdf", page: 2 });
    fireEvent.click(screen.getByLabelText(/Chloroplast stroma/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    expect(
      await screen.findByText("The source changed since this question was written"),
    ).toBeTruthy();
    expect(screen.queryByRole("link", { name: /Open the cited page/ })).toBeNull();
    expect(document.querySelector("img")).toBeNull();
  });

  it("reports a stale-source refusal as not graded", async () => {
    fixture.fetchOverview.mockResolvedValue(overview({ due_count: 1, due: [target("ready")] }));
    fixture.start.mockResolvedValueOnce({ session: session({ citation: cited }) });
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: /Start due review/ }));
    await screen.findByText("Where does the Krebs cycle take place?");
    fixture.submit.mockRejectedValueOnce(new PracticeError("changed", 409, "source_changed"));
    fireEvent.click(screen.getByLabelText(/Chloroplast stroma/));
    fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "The cited source changed or is unavailable, so no grade was saved.",
    );
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("localization and direction", () => {
  const persian = () =>
    JSON.parse(
      fs.readFileSync(path.join(process.cwd(), "locales/fa-IR/app.json"), "utf8"),
    ) as Record<string, string>;

  it("renders the authoring form in Persian from the real catalog", async () => {
    fixture.catalog = persian();
    fixture.language = "fa-IR";
    fixture.fetchOverview.mockResolvedValue(
      overview({ due_count: 1, due: [target()], authorable: [target()] }),
    );
    render(<AdaptivePractice />);
    const buttons = await screen.findAllByRole("button", { name: "افزودن پرسش تمرین" });
    fireEvent.click(buttons[0]);
    expect(await screen.findByRole("heading", { name: "افزودن پرسش تمرین" })).toBeTruthy();
    expect(screen.getByLabelText("پرسش")).toBeTruthy();
    expect(screen.getByLabelText("راهنمای ۱: ایده")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "ذخیره پرسش" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "متن پرسش را بنویسید (حداکثر ۱۵۰۰ نویسه).",
    );
  });

  it("renders hints, origin and citation copy in Persian", async () => {
    fixture.catalog = persian();
    fixture.language = "fa-IR";
    fixture.fetchOverview.mockResolvedValue(overview({ due_count: 1, due: [target("ready")] }));
    fixture.start.mockResolvedValueOnce({
      session: session({ citation: { status: "available", document: "notes.pdf", page: 2 } }),
    });
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: /شروع مرور موعدرسیده/ }));
    expect(await screen.findByRole("button", { name: "نمایش راهنمای ۱" })).toBeTruthy();
    expect(screen.getByText("نوشته‌شده توسط شما. مستقل تأیید نشده است.")).toBeTruthy();
    expect(screen.getByText("منبع ارجاع‌شده: notes.pdf · 2")).toBeTruthy();
  });

  it("the new surface uses only logical (RTL-safe) utilities", () => {
    for (const file of [
      "components/learning/PracticeAuthor.tsx",
      "components/learning/AdaptivePractice.tsx",
    ]) {
      const source = fs.readFileSync(path.join(process.cwd(), file), "utf8");
      expect(source, file).not.toMatch(
        /\b(ml|mr|pl|pr|left|right)-\d|text-(left|right)|\b(left|right)-0\b/,
      );
    }
  });

  it("every new key exists in every shipped catalog", () => {
    const keys = [
      "Add a practice question",
      "Save question",
      "Show hint 1",
      "Show hint 2",
      "Written by you. Not independently verified.",
      "The page link opens after you answer.",
      "A hint must not contain the answer, name the correct option, or copy the explanation.",
      "The source changed since this question was written",
    ];
    for (const locale of ["en", "de", "de-AT", "fa-IR", "pl", "uk", "zh"]) {
      const catalog = JSON.parse(
        fs.readFileSync(path.join(process.cwd(), `locales/${locale}/app.json`), "utf8"),
      ) as Record<string, string>;
      for (const key of keys) expect(catalog[key], `${locale}: ${key}`).toBeTruthy();
    }
  });
});

describe("access refusal", () => {
  it("fails closed on a 403 (for example an unaccepted age declaration): no data, no controls", async () => {
    fixture.fetchOverview.mockRejectedValue(new PracticeError("forbidden", 403));
    render(<AdaptivePractice />);
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Practice could not be loaded. Please try again.",
    );
    expect(screen.queryByRole("button", { name: /Start/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add a practice question" })).toBeNull();
    expect(screen.queryByText(/Reviews due/)).toBeNull();
  });

  it("a refused authoring request leaves the draft in place and saves nothing", async () => {
    await openAuthoring();
    fillValidForm();
    fixture.author.mockRejectedValue(new PracticeError("forbidden", 403));
    fireEvent.click(screen.getByRole("button", { name: "Save question" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "The question could not be saved. Please check the form.",
    );
    expect(screen.queryByText("Question saved")).toBeNull();
  });
});
