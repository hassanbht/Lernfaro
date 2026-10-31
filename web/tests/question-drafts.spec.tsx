import fs from "node:fs";
import path from "node:path";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AdaptivePractice } from "@/components/learning/AdaptivePractice";
import type {
  DraftingStatus,
  PracticeOverview,
  QuestionDraft,
} from "@/lib/adaptive-practice-api";

const fixture = vi.hoisted(() => ({
  catalog: {} as Record<string, string>,
  language: "en",
  fetchOverview: vi.fn(),
  status: vi.fn(),
  objectives: vi.fn(),
  generate: vi.fn(),
  list: vi.fn(),
  update: vi.fn(),
  approve: vi.fn(),
  reject: vi.fn(),
  remove: vi.fn(),
  listKbs: vi.fn(),
  listFiles: vi.fn(),
}));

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
  fetchDraftingStatus: fixture.status,
  fetchDraftObjectives: fixture.objectives,
  generateDrafts: fixture.generate,
  listDrafts: fixture.list,
  updateDraft: fixture.update,
  approveDraft: fixture.approve,
  rejectDraft: fixture.reject,
  deleteDraft: fixture.remove,
}));

import { PracticeError } from "@/lib/adaptive-practice-api";
import { stashDraftFocus } from "@/lib/question-draft-handoff";

const enabled = (overrides: Partial<DraftingStatus> = {}): DraftingStatus => ({
  enabled: true,
  reason: "",
  provider: "deterministic-test-fake",
  model: "deterministic-v1",
  languages: ["en", "de", "de-AT", "fr", "fa-IR", "pl", "uk", "zh"],
  test_provider: true,
  max_questions: 5,
  max_pages: 3,
  ...overrides,
});

const disabled: DraftingStatus = {
  ...enabled(),
  enabled: false,
  reason: "provider_not_approved",
  provider: "",
  model: "",
  languages: [],
  test_provider: false,
};

const authorable = {
  path_id: "bio",
  path_name: "Biology",
  objective_id: "kp1",
  objective_name: "Cell respiration",
  kind: "authorable" as const,
  due_at: null,
  practicable: false,
  availability: "needs_question" as const,
};

const overview = (overrides: Partial<PracticeOverview> = {}): PracticeOverview => ({
  rules_version: "practice.v1",
  due_count: 0,
  due: [],
  authorable: [authorable],
  recommended: null,
  resumable: null,
  blocked_paths: [],
  unavailable: [],
  ...overrides,
});

const draft = (overrides: Partial<QuestionDraft> = {}): QuestionDraft => ({
  draft_id: "d1",
  batch_id: "qd-1",
  objective_id: "kp1",
  language: "en",
  prompt: "Where does the Krebs cycle take place?",
  options: [
    { text: "In the mitochondrial matrix", correct: true },
    { text: "In the chloroplast", correct: false },
  ],
  explanation: "Page 2 says so.",
  hints: ["Which organelle does page 2 discuss?", "Look for a compartment."],
  difficulty: "medium",
  evidence: [
    {
      status: "available",
      document: "notes.pdf",
      page: 2,
      page_label: "",
      quote_matched: true,
      url: "/api/knowledge-bases/kb1/files/notes.pdf#page=2",
      preview_url: "/api/knowledge-bases/kb1/source-page?source_path=notes.pdf&page=2",
      quote: "The Krebs cycle runs in the mitochondrial matrix.",
    },
  ],
  source: { kind: "pdf_pages", document: "notes.pdf", pages: [1, 2], notebook: {} },
  status: "needs_review",
  source_status: "available",
  edited: false,
  approved_item_id: "",
  revision: 1,
  generation: {
    provider_id: "deterministic-test-fake",
    model_id: "deterministic-v1",
    test_provider: true,
    prompt_version: "question-draft-prompt.v1",
    schema_version: "question-draft.v1",
    generated_at: 1,
  },
  created_at: 1,
  updated_at: 1,
  ...overrides,
});

beforeEach(() => {
  fixture.catalog = {};
  fixture.language = "en";
  fixture.fetchOverview.mockReset().mockResolvedValue(overview());
  fixture.status.mockReset().mockResolvedValue(enabled());
  fixture.objectives.mockReset().mockResolvedValue([
    { path_id: "bio", path_name: "Biology", objective_id: "kp1", objective_name: "Cell respiration" },
    { path_id: "bio", path_name: "Biology", objective_id: "kp2", objective_name: "Photosynthesis" },
  ]);
  fixture.generate.mockReset();
  fixture.list.mockReset().mockResolvedValue([]);
  fixture.update.mockReset();
  fixture.approve.mockReset();
  fixture.reject.mockReset();
  fixture.remove.mockReset();
  fixture.listKbs.mockReset().mockResolvedValue([{ name: "kb1" }]);
  fixture.listFiles.mockReset().mockResolvedValue([{ name: "notes.pdf", type: "file" }]);
  window.history.replaceState(null, "", "/learning/adaptive-practice");
  window.sessionStorage.clear();
});
afterEach(cleanup);

async function openFromPractice() {
  render(<AdaptivePractice />);
  fireEvent.click(await screen.findByRole("button", { name: "Draft with AI" }));
  await screen.findByRole("heading", { name: "Draft practice questions from a source" });
}

async function choosePdf() {
  await screen.findByRole("option", { name: "kb1" });
  fireEvent.change(screen.getByLabelText("Knowledge base"), { target: { value: "kb1" } });
  await screen.findByRole("option", { name: "notes.pdf" });
  fireEvent.change(screen.getByLabelText("PDF document"), { target: { value: "notes.pdf" } });
  fireEvent.change(screen.getByLabelText("Pages (up to 3, e.g. 2-3)"), { target: { value: "1-2" } });
}

describe("entry points and the provider gate", () => {
  it("is reachable from Adaptive Practice with the objective preselected", async () => {
    await openFromPractice();
    await waitFor(() =>
      expect((screen.getByLabelText("Objective") as HTMLSelectElement).value).toBe("bio::kp1"),
    );
    expect(fixture.list).toHaveBeenCalledWith("bio");
    expect(screen.getByText(/Test generator:/)).toBeTruthy();
  });

  it("explains a disabled gate and keeps manual authoring available", async () => {
    fixture.status.mockResolvedValue(disabled);
    await openFromPractice();
    expect(
      await screen.findByText(
        "AI question drafting is off: no generation provider has been approved for it. You can still write questions yourself.",
      ),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Create practice questions" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Write a question yourself" }));
    expect(await screen.findByRole("heading", { name: "Add a practice question" })).toBeTruthy();
    expect(fixture.generate).not.toHaveBeenCalled();
  });

  it("opens from a selected Notebook passage without putting the text in the URL", async () => {
    stashDraftFocus("abcdef0123456789", "para1", "The Krebs cycle runs in the matrix.");
    window.history.replaceState(
      null,
      "",
      "/learning/adaptive-practice?draft=notebook&doc=abcdef0123456789&block=para1",
    );
    fixture.generate.mockResolvedValue({
      batch: { batch_id: "x", status: "completed", error_code: "", draft_ids: ["d1"], generation: {} },
      drafts: [draft()],
      replayed: false,
    });
    render(<AdaptivePractice />);
    expect(await screen.findByText("The Krebs cycle runs in the matrix.")).toBeTruthy();
    expect((screen.getByLabelText("The selected Notebook passage") as HTMLInputElement).checked).toBe(
      true,
    );
    expect(window.location.search).not.toContain("Krebs");
    fireEvent.change(await screen.findByLabelText("Objective"), { target: { value: "bio::kp2" } });
    fireEvent.click(screen.getByRole("button", { name: "Create practice questions" }));
    await waitFor(() => expect(fixture.generate).toHaveBeenCalledTimes(1));
    const [input] = fixture.generate.mock.calls[0];
    expect(input).toMatchObject({
      path_id: "bio",
      objective_id: "kp2",
      language: "en",
      source: {
        kind: "notebook_block",
        doc_id: "abcdef0123456789",
        block_id: "para1",
        focus: "The Krebs cycle runs in the matrix.",
      },
    });
    expect(input.request_id).toMatch(/^qd-[A-Za-z0-9_-]+$/);
    // The stashed passage lives in this tab only and is cleared when the panel closes.
    fireEvent.click(screen.getByRole("button", { name: "Back to overview" }));
    await waitFor(() => expect(window.sessionStorage.length).toBe(0));
  });
});

describe("generation", () => {
  it("shows a loading state, can be cancelled, and reuses the request id on retry", async () => {
    let signal: AbortSignal | undefined;
    fixture.generate.mockImplementation(
      (_input: unknown, s: AbortSignal) =>
        new Promise((_resolve, reject) => {
          signal = s;
          s.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    );
    await openFromPractice();
    await choosePdf();
    fireEvent.click(screen.getByRole("button", { name: "Create practice questions" }));
    expect(await screen.findByRole("button", { name: "Drafting questions…" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("Drafting was cancelled. Nothing was added.")).toBeTruthy();
    expect(signal?.aborted).toBe(true);
    const firstId = fixture.generate.mock.calls[0][0].request_id;
    expect(fixture.generate.mock.calls[0][0].source).toEqual({
      kind: "pdf_pages",
      kb_ref: "kb1",
      document_key: "notes.pdf",
      pages: [1, 2],
    });

    fixture.generate.mockResolvedValue({
      batch: { batch_id: firstId, status: "completed", error_code: "", draft_ids: ["d1"], generation: { validation: { proposed: 2, accepted: 1, rejected: [{ index: 1, code: "evidence_not_on_page" }] } } },
      drafts: [draft()],
      replayed: false,
    });
    fixture.list.mockResolvedValue([draft()]);
    fireEvent.click(screen.getByRole("button", { name: "Create practice questions" }));
    expect(
      await screen.findByText("Drafts ready for review: 1. Discarded by validation: 1."),
    ).toBeTruthy();
    expect(fixture.generate.mock.calls[1][0].request_id).toBe(firstId);
  });

  it("reports refusals and failed batches with localized messages and moves focus there", async () => {
    await openFromPractice();
    await choosePdf();
    fixture.generate.mockRejectedValueOnce(
      new PracticeError("no", 422, "language_not_approved", "language"),
    );
    fireEvent.click(screen.getByRole("button", { name: "Create practice questions" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(
      "The approved generator is not cleared for that language. Choose another language.",
    );
    await waitFor(() => expect(document.activeElement).toBe(alert));

    fixture.generate.mockResolvedValueOnce({
      batch: { batch_id: "y", status: "generation_failed", error_code: "no_valid_drafts", draft_ids: [], generation: {} },
      drafts: [],
      replayed: false,
    });
    fireEvent.click(screen.getByRole("button", { name: "Create practice questions" }));
    expect(
      await screen.findByText(
        "None of the generated questions passed validation. Try other pages.",
      ),
    ).toBeTruthy();
  });

  it("refuses an invalid page selection before calling the server", async () => {
    await openFromPractice();
    await choosePdf();
    fireEvent.change(screen.getByLabelText("Pages (up to 3, e.g. 2-3)"), {
      target: { value: "1-5" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create practice questions" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Choose between one and three pages.",
    );
    expect(fixture.generate).not.toHaveBeenCalled();
  });
});

describe("review", () => {
  async function openWithDraft(value: QuestionDraft = draft()) {
    fixture.list.mockResolvedValue([value]);
    await openFromPractice();
    return screen.findByRole("article", { name: value.prompt });
  }

  it("labels drafts as unverified and shows the evidence beside the proposed key", async () => {
    const card = await openWithDraft();
    const scope = within(card);
    expect(scope.getByText("AI-generated draft — not yet verified")).toBeTruthy();
    expect((scope.getByLabelText("Mark option 1 as correct") as HTMLInputElement).checked).toBe(true);
    expect(scope.getByText(/notes\.pdf · 2/)).toBeTruthy();
    expect(
      (scope.getByLabelText("Quoted evidence on page 2") as HTMLTextAreaElement).value,
    ).toBe("The Krebs cycle runs in the mitochondrial matrix.");
    const link = scope.getByRole("link", { name: "View the cited page" });
    expect(link.getAttribute("href")).toContain("source-page?source_path=notes.pdf&page=2");
  });

  it("edits question, options, key, explanation and hints, then saves before approving", async () => {
    const card = await openWithDraft();
    const scope = within(card);
    fireEvent.change(scope.getByLabelText("Question"), { target: { value: "Which compartment?" } });
    fireEvent.change(scope.getByLabelText("Option 2"), { target: { value: "The nucleus" } });
    fireEvent.click(scope.getByLabelText("Mark option 2 as correct"));
    fireEvent.change(scope.getByLabelText("Explanation"), { target: { value: "Edited." } });
    fireEvent.change(scope.getByLabelText("Hint 2: the next step"), { target: { value: "" } });
    const approve = scope.getByRole("button", { name: "Approve and add to practice" });
    expect((approve as HTMLButtonElement).disabled).toBe(true);
    fixture.update.mockResolvedValue(
      draft({ prompt: "Which compartment?", revision: 2, edited: true }),
    );
    fireEvent.click(scope.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(fixture.update).toHaveBeenCalledTimes(1));
    expect(fixture.update.mock.calls[0]).toEqual([
      "bio",
      "d1",
      {
        revision: 1,
        objective_id: "kp1",
        prompt: "Which compartment?",
        options: [
          { text: "In the mitochondrial matrix", correct: false },
          { text: "The nucleus", correct: true },
        ],
        explanation: "Edited.",
        hints: ["Which organelle does page 2 discuss?"],
        difficulty: "medium",
        evidence: [{ page: 2, quote: "The Krebs cycle runs in the mitochondrial matrix." }],
      },
    ]);
  });

  it("approves with the current revision and removes the draft from the queue", async () => {
    const card = await openWithDraft();
    fixture.approve.mockResolvedValue({ draft: draft({ status: "approved" }), item_id: "item-1" });
    fireEvent.click(within(card).getByRole("button", { name: "Approve and add to practice" }));
    await waitFor(() => expect(fixture.approve).toHaveBeenCalledWith("bio", "d1", 1));
    expect(
      await screen.findByText(
        "Approved. The question is now part of Adaptive Practice; nothing about your progress changed.",
      ),
    ).toBeTruthy();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("rejects a draft", async () => {
    const card = await openWithDraft();
    fixture.reject.mockResolvedValue(draft({ status: "rejected" }));
    fireEvent.click(within(card).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(fixture.reject).toHaveBeenCalledWith("bio", "d1"));
    await waitFor(() => expect(screen.queryByRole("article")).toBeNull());
    expect(fixture.approve).not.toHaveBeenCalled();
  });

  it("warns about a stale source and blocks approval and editing", async () => {
    const card = await openWithDraft(draft({ status: "stale_source", source_status: "changed" }));
    const scope = within(card);
    expect(scope.getByRole("alert").textContent).toContain("The source changed or is no longer available");
    expect(
      (scope.getByRole("button", { name: "Approve and add to practice" }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    expect((scope.getByLabelText("Question") as HTMLTextAreaElement).disabled).toBe(true);
  });

  it("shows a server refusal on the card", async () => {
    const card = await openWithDraft();
    fixture.approve.mockRejectedValue(new PracticeError("gone", 409, "stale_source"));
    fireEvent.click(within(card).getByRole("button", { name: "Approve and add to practice" }));
    expect((await within(card).findByRole("alert")).textContent).toBe(
      "The source document changed. Generate new drafts from the current version.",
    );
  });

  it("is operable from the keyboard with native controls", async () => {
    const card = await openWithDraft();
    const scope = within(card);
    const radios = scope.getAllByRole("radio");
    expect(radios).toHaveLength(2);
    expect(radios.every((radio) => radio.getAttribute("name") === "draft-d1-correct")).toBe(true);
    for (const button of scope.getAllByRole("button")) expect(button.tagName).toBe("BUTTON");
    act(() => scope.getByLabelText("Question").focus());
    expect(document.activeElement).toBe(scope.getByLabelText("Question"));
  });
});

describe("localization and direction", () => {
  const catalog = (locale: string) =>
    JSON.parse(
      fs.readFileSync(path.join(process.cwd(), `locales/${locale}/app.json`), "utf8"),
    ) as Record<string, string>;

  it("renders a Persian draft right-to-left inside a Persian interface", async () => {
    fixture.catalog = catalog("fa-IR");
    fixture.language = "fa-IR";
    fixture.list.mockResolvedValue([
      draft({ language: "fa-IR", prompt: "چرخه کربس کجا انجام می‌شود؟" }),
    ]);
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: "پیش‌نویس با هوش مصنوعی" }));
    const card = await screen.findByRole("article", { name: "چرخه کربس کجا انجام می‌شود؟" });
    expect(within(card).getByText("پیش‌نویس تولیدشده با هوش مصنوعی — هنوز تأیید نشده")).toBeTruthy();
    const content = card.querySelector('[lang="fa-IR"]');
    expect(content?.getAttribute("dir")).toBe("rtl");
    await waitFor(() =>
      expect((screen.getByLabelText("زبان پرسش‌ها") as HTMLSelectElement).value).toBe("fa-IR"),
    );
  });

  it("keeps an English draft left-to-right inside a Persian interface", async () => {
    fixture.catalog = catalog("fa-IR");
    fixture.language = "fa-IR";
    fixture.list.mockResolvedValue([draft()]);
    render(<AdaptivePractice />);
    fireEvent.click(await screen.findByRole("button", { name: "پیش‌نویس با هوش مصنوعی" }));
    const card = await screen.findByRole("article", { name: draft().prompt });
    expect(card.querySelector('[lang="en"]')?.getAttribute("dir")).toBe("ltr");
  });

  it("uses only logical (RTL-safe) utilities", () => {
    for (const file of ["components/learning/QuestionDrafts.tsx"]) {
      const source = fs.readFileSync(path.join(process.cwd(), file), "utf8");
      expect(source, file).not.toMatch(
        /\b(ml|mr|pl|pr|left|right)-\d|text-(left|right)|\b(left|right)-0\b/,
      );
    }
  });

  it("every drafting key exists, with its placeholders, in all eight catalogs", () => {
    const english = catalog("en");
    const source = [
      "components/learning/QuestionDrafts.tsx",
      "lib/question-draft-display.ts",
    ]
      .map((file) => fs.readFileSync(path.join(process.cwd(), file), "utf8"))
      .join("\n");
    const keys = Object.keys(english).filter((key) => source.includes(JSON.stringify(key)));
    expect(keys.length).toBeGreaterThan(50);
    for (const locale of ["en", "de", "de-AT", "fr", "fa-IR", "pl", "uk", "zh"]) {
      const translated = catalog(locale);
      for (const key of [...keys, "Create practice questions", "Draft with AI"]) {
        const value = translated[key];
        expect(value, `${locale}: ${key}`).toBeTruthy();
        const placeholders = (text: string) => (text.match(/\{\{\w+\}\}/g) ?? []).sort();
        expect(placeholders(value), `${locale}: ${key}`).toEqual(placeholders(key));
      }
    }
  });
});
