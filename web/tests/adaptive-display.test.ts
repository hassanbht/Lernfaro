import test from "node:test";
import assert from "node:assert/strict";

import {
  REASON_COPY,
  confidenceLabelKey,
  evidenceRows,
  hasOutcome,
  isActiveStatus,
  outcomeLabelKey,
  percent,
  reasonBodyKey,
  reasonParams,
  reasonTitleKey,
  recommendationRoute,
  sourceLabelKey,
  statusLabelKey,
  typeLabelKey,
} from "../lib/adaptive-display";
import type { AdaptiveRecommendation } from "../lib/adaptive-api";

function recommendation(
  overrides: Partial<AdaptiveRecommendation> = {},
): AdaptiveRecommendation {
  return {
    id: "rec_1",
    policy_version: "adaptive.v1",
    confidence: "supported",
    status: "presented",
    type: "practice",
    action: "practice",
    route_mode: "study",
    path_id: "p1",
    path_name: "Algebra",
    module_id: "m1",
    module_name: "Equations",
    kp_id: "kp1",
    kp_name: "Linear equations",
    reason_key: "practiceAfterMistakes",
    reason_params: { path: "Algebra", objective: "Linear equations", mastery: 40 },
    sources: ["mastery_gate", "quiz_attempts"],
    evidence: { mastery: 0.4, threshold: 0.9, attempts: 3, incorrect_attempts: 2 },
    created_at: "2026-10-24T10:00:00+00:00",
    presented_at: "2026-10-24T10:00:01+00:00",
    responded_at: null,
    closed_at: null,
    outcome: null,
    ...overrides,
  };
}

test("every reason the server can send has an explanation", () => {
  for (const key of [
    "reviewDue",
    "answerPending",
    "practiceBelowGate",
    "practiceAfterMistakes",
    "explanationNeeded",
    "revisitLesson",
    "nextObjective",
    "outlineMissing",
    "noActivePaths",
    "allPathsComplete",
    "evidenceUnavailable",
    "dismissedRecently",
  ]) {
    assert.ok(REASON_COPY[key], `${key} has no copy`);
    assert.ok(reasonTitleKey(key));
    assert.ok(reasonBodyKey(key));
  }
});

test("an unknown reason key degrades to a generic title, not a raw identifier", () => {
  assert.equal(reasonTitleKey("someFutureRule"), "Recommended next step");
  assert.equal(reasonBodyKey("someFutureRule"), "");
});

test("a missing mastery value is unknown, not zero percent", () => {
  assert.equal(percent(undefined), null);
  assert.equal(percent(null), null);
  assert.equal(percent(Number.NaN), null);
  assert.equal(percent(0), 0);
  assert.equal(percent(1), 100);
  assert.equal(percent(0.425), 43);
  assert.equal(percent(1.4), 100);
  assert.equal(percent(-0.2), 0);
});

test("evidence rows only show values the server actually measured", () => {
  const rows = evidenceRows(recommendation());
  assert.deepEqual(rows, [
    { labelKey: "Current mastery", value: "40%" },
    { labelKey: "Required mastery", value: "90%" },
    { labelKey: "Attempts recorded", value: "3" },
    { labelKey: "Incorrect attempts", value: "2" },
  ]);

  // Nothing recorded: no row claims 0% mastery.
  assert.deepEqual(evidenceRows(recommendation({ evidence: {} })), []);
  assert.deepEqual(
    evidenceRows(recommendation({ evidence: { mastery: 0, threshold: 0.9 } })),
    [
      { labelKey: "Current mastery", value: "0%" },
      { labelKey: "Required mastery", value: "90%" },
    ],
  );
  assert.deepEqual(
    evidenceRows(
      recommendation({
        evidence: { due_reviews: 2, path_mastered: 3, path_objectives: 8 },
      }),
    ),
    [
      { labelKey: "Reviews due", value: "2" },
      { labelKey: "Objectives mastered", value: "3/8" },
    ],
  );
});

test("the action route is an existing supported surface", () => {
  assert.equal(recommendationRoute(recommendation()), "/learning/mastery/p1/sessions");
  assert.equal(
    recommendationRoute(recommendation({ route_mode: "review" })),
    "/learning/mastery/p1/sessions?mode=review",
  );
  assert.equal(
    recommendationRoute(recommendation({ route_mode: "outline" })),
    "/learning/mastery/p1/sessions?mode=outline",
  );
  // A general next step has no path to open, so it goes to the atlas.
  assert.equal(
    recommendationRoute(recommendation({ type: "general", path_id: "" })),
    "/learning/mastery",
  );
  // Ids are encoded rather than interpolated raw.
  assert.equal(
    recommendationRoute(recommendation({ path_id: "a b/c" })),
    "/learning/mastery/a%20b%2Fc/sessions",
  );
});

test("only open recommendations are active", () => {
  assert.equal(isActiveStatus("presented"), true);
  assert.equal(isActiveStatus("accepted"), true);
  assert.equal(isActiveStatus("completed"), false);
  assert.equal(isActiveStatus("dismissed"), false);
  assert.equal(isActiveStatus("superseded"), false);
  assert.equal(isActiveStatus("expired"), false);
  assert.equal(isActiveStatus("somethingElse"), false);
});

test("type labels are namespaced away from the proofreading word", () => {
  // "Review" already means proofread in this product; a review step is not it.
  assert.equal(typeLabelKey("review"), "Review step");
  assert.equal(typeLabelKey("practice"), "Practice step");
  assert.equal(typeLabelKey("general"), "Next goal");
  assert.equal(typeLabelKey("futureType"), "Next step");
});

test("unknown enum values still render as words", () => {
  assert.equal(statusLabelKey("dismissed"), "Set aside");
  assert.equal(statusLabelKey("futureStatus"), "Unknown");
  assert.equal(outcomeLabelKey("improved"), "Mastery improved");
  assert.equal(outcomeLabelKey("futureChange"), "No outcome recorded");
  assert.equal(sourceLabelKey("guardian_focus"), "A guardian asked for extra practice on this topic");
  assert.equal(sourceLabelKey("future_source"), "Learning record");
  assert.equal(confidenceLabelKey("limited"), "Based on limited evidence");
  assert.equal(confidenceLabelKey(undefined), "Based on your learning records");
});

test("reason params keep only values a translation can interpolate", () => {
  assert.deepEqual(
    reasonParams({ objective: "Fractions", mastery: 40, flag: true, nested: { a: 1 } as never }),
    { objective: "Fractions", mastery: 40 },
  );
  assert.deepEqual(reasonParams(undefined), {});
});

test("an outcome is shown only when it records a measured change", () => {
  assert.equal(hasOutcome(recommendation()), false);
  assert.equal(
    hasOutcome(
      recommendation({
        status: "completed",
        outcome: { change: "improved", mastery_before: 0.4, mastery_after: 0.9, attempts_added: 2 },
      }),
    ),
    true,
  );
});
