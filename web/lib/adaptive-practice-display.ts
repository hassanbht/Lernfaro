import type {
  Availability,
  EmptyReason,
  PracticeCitation,
  PracticeHints,
  PracticeTarget,
  PracticeFeedback,
  PracticeGrounding,
  PracticeKind,
  PracticeOutcome,
  PracticeOverview,
  PracticeSession,
} from "@/lib/adaptive-practice-api";

/**
 * Presentation-only helpers for Adaptive Practice & Review.
 *
 * The server decides what to practise, how hard, and whether an answer was
 * correct; nothing here recalculates any of it. These helpers choose which
 * localized sentence describes the server's own reason and format the numbers
 * it measured. Each returns an i18n key (the English source sentence). An
 * unknown key from a newer server falls back to a neutral sentence instead of
 * printing an identifier.
 */

export const KIND_LABEL_KEYS: Record<PracticeKind, string> = {
  due_review: "Due review",
  recommended: "Recommended practice",
  selected: "Chosen practice",
  prerequisite_review: "Prerequisite check",
};

export function kindLabelKey(kind: string | undefined): string {
  return KIND_LABEL_KEYS[kind as PracticeKind] ?? "Practice";
}

export const REASON_KEYS: Record<string, string> = {
  reviewDue:
    "{{objective}} is due for review. Recalling it now helps you keep it.",
  practiceBelowGate:
    "{{objective}} is in progress and has not reached its mastery requirement yet.",
  selectedByLearner: "You chose to practise {{objective}}.",
  prerequisiteGap:
    "Recent answers suggest checking the prerequisite {{objective}} first.",
};

export function reasonKey(reason: string | undefined): string {
  return REASON_KEYS[reason ?? ""] ?? "This is the next practice step on your path.";
}

export const DIFFICULTY_KEYS: Record<string, string> = {
  noEvidence: "No earlier attempts are recorded, so this starts with a smaller step.",
  recentErrors: "A recent answer was incorrect, so this is a smaller step.",
  retentionCheck: "This checks recall after a gap, at normal difficulty.",
  steadySuccess: "You answered correctly several times in a row, so this question is harder.",
  maintain: "Normal difficulty, based on your recorded attempts.",
};

export function difficultyKey(reason: string | undefined): string {
  return DIFFICULTY_KEYS[reason ?? ""] ?? "Difficulty is based on your recorded attempts.";
}

export function unlabeledDifficulty(applied: string | undefined): boolean {
  return applied === "unlabeled";
}

export const OUTCOME_KEYS: Record<PracticeOutcome, string> = {
  correct: "Correct",
  incorrect: "Not quite",
  ungraded: "Not graded",
};

export function outcomeKey(outcome: string): string {
  return OUTCOME_KEYS[outcome as PracticeOutcome] ?? "Not graded";
}

export const NEXT_STEP_KEYS: Record<PracticeFeedback["next_step"], string> = {
  continue: "Continue with the next practice item.",
  reviewThenRetry:
    "Read the explanation, then try this objective again with a fresh question.",
  retry: "Choose one option and submit again. Nothing was recorded.",
};

export function nextStepKey(step: string): string {
  return NEXT_STEP_KEYS[step as PracticeFeedback["next_step"]] ?? NEXT_STEP_KEYS.retry;
}

export const EMPTY_KEYS: Record<EmptyReason, { title: string; body: string }> = {
  nothingToPractice: {
    title: "Nothing to practise right now",
    body: "No review is due and no objective is in progress. Start or continue a learning goal and it will appear here.",
  },
  noQuestionYet: {
    title: "No verified practice question yet",
    body: "You have objectives in progress, but none has a practice question yet. Add your own question to one of them, or answer one with the tutor in a study session.",
  },
  dueWithoutQuestion: {
    title: "Reviews are due, but cannot be practised here yet",
    body: "The due objectives have no verified practice question. Open the study session to review them with the tutor.",
  },
  sourceChanged: {
    title: "A cited source changed",
    body: "A question for a due objective cites a PDF that changed or is no longer available, so it was not used. Add a new question for it.",
  },
  pendingElsewhere: {
    title: "A tutor question is waiting",
    body: "Answer the question in your study session first, then come back to practise.",
  },
};

export function emptyCopy(reason: string | undefined): { title: string; body: string } {
  return EMPTY_KEYS[reason as EmptyReason] ?? EMPTY_KEYS.nothingToPractice;
}

/** What the page offers on entry, from the real queue only. */
export type EntryMode = "resume" | "due" | "recommended" | "empty";

export function entryMode(overview: PracticeOverview): EntryMode {
  if (overview.resumable) return "resume";
  if (overview.due.some((item) => item.practicable)) return "due";
  if (overview.recommended) return "recommended";
  return "empty";
}

/** The reason a start would be empty, from the overview, for the empty state. */
export function overviewEmptyReason(overview: PracticeOverview): EmptyReason {
  if (overview.blocked_paths.length) return "pendingElsewhere";
  if (overview.due.some((item) => item.availability === "source_changed")) return "sourceChanged";
  if (overview.due_count > 0) return "dueWithoutQuestion";
  if ((overview.authorable ?? []).length > 0) return "noQuestionYet";
  return "nothingToPractice";
}

export function percent(value: number | null | undefined): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return Math.round(Math.max(0, Math.min(1, value)) * 100);
}

/** Epoch seconds to a Date, or null: a missing schedule is not "never". */
export function epochToDate(value: number | null | undefined): Date | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return new Date(value * 1000);
}

export function groundingSources(grounding: PracticeGrounding): string {
  return grounding.sources
    .map((item) => (item.page ? `${item.document} · ${item.page}` : item.document))
    .join(", ");
}

/** The one-line explanation of mastery state; never a score the server did not send. */
export function masteryStateKey(mastery: PracticeFeedback["mastery"]): string {
  if (mastery.verified_mastered) return "Mastery requirement met";
  if (mastery.strength === "limited") return "Not enough evidence yet to judge mastery";
  return "Mastery requirement not met yet";
}

export function canRetry(session: PracticeSession | null): boolean {
  return session?.feedback?.next_step === "reviewThenRetry";
}

export const AVAILABILITY_KEYS: Record<Availability, string> = {
  ready: "Ready to practise",
  needs_question: "Needs a practice question",
  source_changed: "A cited source changed",
  blocked: "A tutor question is waiting",
};

export function availabilityKey(value: string | undefined): string {
  return AVAILABILITY_KEYS[value as Availability] ?? "Needs a practice question";
}

/** Only these two states are fixed by adding a question; `blocked` is not. */
export function canAuthorFor(target: Pick<PracticeTarget, "availability">): boolean {
  return target.availability === "needs_question" || target.availability === "source_changed";
}

export const ORIGIN_KEYS: Record<PracticeSession["origin"], string> = {
  learner_authored: "Written by you. Not independently verified.",
  learner_approved_ai_draft: "AI-drafted, reviewed and approved by you. Not independently verified.",
  mastery_path: "From your study session with the tutor.",
};

export function originKey(origin: string | undefined): string {
  return ORIGIN_KEYS[origin as PracticeSession["origin"]] ?? ORIGIN_KEYS.mastery_path;
}

/** Hints the learner can still ask for, in order; null when none remain or exist. */
export function nextHintLevel(hints: PracticeHints | undefined): number | null {
  if (!hints || hints.available <= 0) return null;
  const next = hints.revealed.length + 1;
  return next <= hints.available ? next : null;
}

export function hintButtonKey(level: number): string {
  return level === 1 ? "Show hint 1" : "Show hint 2";
}

export function hintHeadingKey(level: number): string {
  return level === 1 ? "Hint 1: the idea" : "Hint 2: the next step";
}

/** Citation text before the answer: where it is from, never a link. */
export function citationLabel(citation: PracticeCitation): string {
  const page = citation.page_label && citation.page_label !== String(citation.page)
    ? `${citation.page} (${citation.page_label})`
    : String(citation.page ?? "");
  return `${citation.document ?? ""} · ${page}`;
}

export const CITATION_STATUS_KEYS: Record<PracticeCitation["status"], string> = {
  available: "Source available",
  changed: "The source changed since this question was written",
  unavailable: "The source is no longer available",
};

export function citationStatusKey(status: string): string {
  return CITATION_STATUS_KEYS[status as PracticeCitation["status"]] ?? CITATION_STATUS_KEYS.unavailable;
}

export const AUTHORING_ERROR_KEYS: Record<string, string> = {
  prompt_invalid: "Write the question text (up to 1500 characters).",
  explanation_invalid: "Write an explanation (up to 1500 characters).",
  option_count: "Provide between two and six answer options.",
  option_invalid: "Every option needs text (up to 300 characters).",
  duplicate_options: "Answer options must all be different.",
  need_one_correct: "Mark exactly one option as correct.",
  difficulty_invalid: "Choose a valid difficulty.",
  hint_invalid: "Hints must be non-empty, different from each other and short.",
  hint_reveals_answer:
    "A hint must not contain the answer, name the correct option, or copy the explanation.",
  objective_not_found: "That objective no longer exists.",
  path_not_found: "That learning path no longer exists.",
  duplicate_item: "You already added this question.",
  item_limit: "This objective has reached its question limit.",
  source_unavailable: "That PDF is unavailable, or you may not read it.",
  source_unreadable: "That PDF could not be read.",
  page_out_of_range: "That page does not exist in the document.",
  quote_not_on_page: "That excerpt was not found on the cited page.",
  quote_invalid: "The excerpt is too long.",
};

export function authoringErrorKey(code: string): string {
  return AUTHORING_ERROR_KEYS[code] ?? "The question could not be saved. Please check the form.";
}

/** Client-side mirror of the form rules, so obvious mistakes never leave the browser. */
export interface AuthorDraft {
  prompt: string;
  options: { text: string; correct: boolean }[];
  explanation: string;
  hints: string[];
}

export function draftProblem(draft: AuthorDraft): string | null {
  if (!draft.prompt.trim()) return "prompt_invalid";
  if (!draft.explanation.trim()) return "explanation_invalid";
  const filled = draft.options.filter((option) => option.text.trim());
  if (filled.length < 2) return "option_count";
  if (draft.options.some((option) => option.correct && !option.text.trim())) return "option_invalid";
  const unique = new Set(filled.map((option) => option.text.trim().toLowerCase()));
  if (unique.size !== filled.length) return "duplicate_options";
  if (filled.filter((option) => option.correct).length !== 1) return "need_one_correct";
  return null;
}
