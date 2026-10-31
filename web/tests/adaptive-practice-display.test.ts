import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  AUTHORING_ERROR_KEYS,
  DIFFICULTY_KEYS,
  EMPTY_KEYS,
  NEXT_STEP_KEYS,
  REASON_KEYS,
  authoringErrorKey,
  availabilityKey,
  canAuthorFor,
  canRetry,
  citationLabel,
  difficultyKey,
  draftProblem,
  nextHintLevel,
  originKey,
  emptyCopy,
  entryMode,
  epochToDate,
  groundingSources,
  kindLabelKey,
  masteryStateKey,
  nextStepKey,
  outcomeKey,
  overviewEmptyReason,
  percent,
  reasonKey,
  unlabeledDifficulty,
} from "../lib/adaptive-practice-display";
import type {
  PracticeOverview,
  PracticeSession,
  PracticeTarget,
} from "../lib/adaptive-practice-api";

function target(overrides: Partial<PracticeTarget> = {}): PracticeTarget {
  return {
    path_id: "p1",
    path_name: "Algebra",
    objective_id: "kp1",
    objective_name: "Linear equations",
    kind: "due_review",
    due_at: 1_700_000_000,
    practicable: true,
    availability: "ready",
    ...overrides,
  };
}

function overview(overrides: Partial<PracticeOverview> = {}): PracticeOverview {
  return {
    rules_version: "practice.v1",
    due_count: 0,
    due: [],
    authorable: [],
    recommended: null,
    resumable: null,
    blocked_paths: [],
    unavailable: [],
    ...overrides,
  };
}

test("entry mode follows the real queue and never invents work", () => {
  assert.equal(entryMode(overview()), "empty");
  assert.equal(entryMode(overview({ due_count: 1, due: [target()] })), "due");
  assert.equal(
    entryMode(overview({ recommended: target({ kind: "recommended", due_at: null }) })),
    "recommended",
  );
  assert.equal(
    entryMode(overview({ resumable: { path_id: "p1", session_id: "practice:1" } })),
    "resume",
  );
});

test("a due review that cannot be practised does not become a start button", () => {
  const unpracticable = overview({ due_count: 1, due: [target({ practicable: false, availability: "needs_question" })] });
  assert.equal(entryMode(unpracticable), "empty");
  assert.equal(overviewEmptyReason(unpracticable), "dueWithoutQuestion");
  assert.equal(
    overviewEmptyReason(overview({ blocked_paths: ["p1"] })),
    "pendingElsewhere",
  );
  assert.equal(overviewEmptyReason(overview()), "nothingToPractice");
});

test("due review outranks recommended practice", () => {
  const both = overview({
    due_count: 1,
    due: [target()],
    recommended: target({ kind: "recommended", due_at: null }),
  });
  assert.equal(entryMode(both), "due");
});

test("every server reason, difficulty and outcome has copy and unknowns stay neutral", () => {
  for (const key of ["reviewDue", "practiceBelowGate", "selectedByLearner", "prerequisiteGap"]) {
    assert.ok(REASON_KEYS[key], key);
  }
  for (const key of ["noEvidence", "recentErrors", "retentionCheck", "steadySuccess", "maintain"]) {
    assert.ok(DIFFICULTY_KEYS[key], key);
  }
  assert.equal(reasonKey("somethingNew"), "This is the next practice step on your path.");
  assert.equal(difficultyKey(undefined), "Difficulty is based on your recorded attempts.");
  assert.equal(kindLabelKey("bogus"), "Practice");
  assert.equal(outcomeKey("correct"), "Correct");
  assert.equal(outcomeKey("incorrect"), "Not quite");
  assert.equal(outcomeKey("weird"), "Not graded");
  assert.equal(nextStepKey("weird"), NEXT_STEP_KEYS.retry);
  for (const reason of Object.keys(EMPTY_KEYS)) {
    assert.ok(emptyCopy(reason).title && emptyCopy(reason).body);
  }
});

test("difficulty copy says smaller/harder only for the rules that justify it", () => {
  assert.match(DIFFICULTY_KEYS.recentErrors, /smaller step/);
  assert.match(DIFFICULTY_KEYS.steadySuccess, /harder/);
  assert.doesNotMatch(DIFFICULTY_KEYS.retentionCheck, /harder|smaller/);
  assert.equal(unlabeledDifficulty("unlabeled"), true);
  assert.equal(unlabeledDifficulty("hard"), false);
});

test("mastery state never claims mastery without server verification", () => {
  const base = { value: 0.5, threshold: 0.7, attempts: 1 };
  assert.equal(
    masteryStateKey({ ...base, verified_mastered: false, strength: "limited" }),
    "Not enough evidence yet to judge mastery",
  );
  assert.equal(
    masteryStateKey({ ...base, verified_mastered: false, strength: "supported" }),
    "Mastery requirement not met yet",
  );
  assert.equal(
    masteryStateKey({ ...base, verified_mastered: true, strength: "supported" }),
    "Mastery requirement met",
  );
});

test("numbers: a missing value is not zero", () => {
  assert.equal(percent(null), null);
  assert.equal(percent(undefined), null);
  assert.equal(percent(Number.NaN), null);
  assert.equal(percent(0), 0);
  assert.equal(percent(0.456), 46);
  assert.equal(epochToDate(null), null);
  assert.equal(epochToDate(0)?.getTime(), 0);
  assert.equal(epochToDate(1_700_000_000)?.getTime(), 1_700_000_000_000);
});

test("grounding lists only what the server recorded", () => {
  assert.equal(
    groundingSources({
      status: "source_verified",
      sources: [
        { document: "notes.pdf", page: "3" },
        { document: "book.pdf", page: "" },
      ],
    }),
    "notes.pdf · 3, book.pdf",
  );
  assert.equal(groundingSources({ status: "no_source_scope", sources: [] }), "");
});

test("retry is offered only after an incorrect, recorded answer", () => {
  const session = (step: string | null) =>
    ({
      feedback: step ? { next_step: step } : undefined,
    }) as unknown as PracticeSession;
  assert.equal(canRetry(null), false);
  assert.equal(canRetry(session(null)), false);
  assert.equal(canRetry(session("continue")), false);
  assert.equal(canRetry(session("reviewThenRetry")), true);
});

test("the practice surface uses logical (RTL-safe) utilities only", () => {
  const source = fs.readFileSync(
    path.join(process.cwd(), "components/learning/AdaptivePractice.tsx"),
    "utf8",
  );
  assert.doesNotMatch(source, /\b(ml|mr|pl|pr|left|right)-\d|text-(left|right)|\b(left|right)-0\b/);
  assert.match(source, /rtl:rotate-180/);
});

test("availability separates actionable reviews from ones that need a question", () => {
  assert.equal(canAuthorFor({ availability: "needs_question" }), true);
  assert.equal(canAuthorFor({ availability: "source_changed" }), true);
  assert.equal(canAuthorFor({ availability: "ready" }), false);
  assert.equal(canAuthorFor({ availability: "blocked" }), false);
  assert.equal(availabilityKey("ready"), "Ready to practise");
  assert.equal(availabilityKey("blocked"), "A tutor question is waiting");
  assert.equal(availabilityKey("surprise"), "Needs a practice question");
});

test("hints are offered one at a time, in order, and only when they exist", () => {
  assert.equal(nextHintLevel(undefined), null);
  assert.equal(nextHintLevel({ available: 0, revealed: [] }), null);
  assert.equal(nextHintLevel({ available: 2, revealed: [] }), 1);
  assert.equal(nextHintLevel({ available: 2, revealed: ["a"] }), 2);
  assert.equal(nextHintLevel({ available: 2, revealed: ["a", "b"] }), null);
  assert.equal(nextHintLevel({ available: 1, revealed: ["a"] }), null);
});

test("a learner-authored question is never described as verified", () => {
  assert.match(originKey("learner_authored"), /Not independently verified/);
  assert.doesNotMatch(originKey("mastery_path"), /verified/i);
});

test("every server authoring code has localized copy", () => {
  const serverCodes = [
    "prompt_invalid", "explanation_invalid", "option_count", "option_invalid",
    "duplicate_options", "need_one_correct", "difficulty_invalid", "hint_invalid",
    "hint_reveals_answer", "objective_not_found", "path_not_found", "duplicate_item",
    "item_limit", "source_unavailable", "source_unreadable", "page_out_of_range",
    "quote_not_on_page", "quote_invalid",
  ];
  for (const code of serverCodes) assert.ok(AUTHORING_ERROR_KEYS[code], code);
  assert.equal(
    authoringErrorKey("nope"),
    "The question could not be saved. Please check the form.",
  );
});

test("the client draft check mirrors the server rules", () => {
  const ok = {
    prompt: "Q?",
    explanation: "Because.",
    hints: [],
    options: [
      { text: "A", correct: true },
      { text: "B", correct: false },
    ],
  };
  assert.equal(draftProblem(ok), null);
  assert.equal(draftProblem({ ...ok, prompt: " " }), "prompt_invalid");
  assert.equal(draftProblem({ ...ok, explanation: "" }), "explanation_invalid");
  assert.equal(draftProblem({ ...ok, options: [ok.options[0]] }), "option_count");
  assert.equal(
    draftProblem({ ...ok, options: [{ text: "A", correct: false }, { text: "B", correct: false }] }),
    "need_one_correct",
  );
  assert.equal(
    draftProblem({ ...ok, options: [{ text: "A", correct: true }, { text: "a", correct: false }] }),
    "duplicate_options",
  );
});

test("a citation label shows the physical page and the printed label only when they differ", () => {
  assert.equal(citationLabel({ status: "available", document: "n.pdf", page: 2 }), "n.pdf · 2");
  assert.equal(
    citationLabel({ status: "available", document: "n.pdf", page: 2, page_label: "ii" }),
    "n.pdf · 2 (ii)",
  );
  assert.equal(
    citationLabel({ status: "available", document: "n.pdf", page: 2, page_label: "2" }),
    "n.pdf · 2",
  );
});
