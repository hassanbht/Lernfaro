import test from "node:test";
import assert from "node:assert/strict";

import {
  guardianErrorMessageKey,
  linkIsWithdrawable,
  masteryPercent,
  masteryRatio,
  mergeLearnerSources,
  permissionLabelKey,
  progressIsEmpty,
  sortFeedback,
  unacknowledgedCount,
  viewerRole,
} from "../lib/guardian-display";
import type { GuardianFeedback, LearnerProgress } from "../lib/guardian-dashboard-api";

function progress(overrides: Partial<LearnerProgress> = {}): LearnerProgress {
  return {
    learner: { id: "u_1", username: "learner", disabled: false },
    generated_at: "2026-10-24T10:00:00+00:00",
    unavailable: [],
    ...overrides,
  };
}

function note(overrides: Partial<GuardianFeedback> = {}): GuardianFeedback {
  return {
    id: "gf_1",
    guardian_user_id: "u_g",
    learner_user_id: "u_1",
    relationship_id: "ga_1",
    message: "Keep going",
    created_at: "2026-10-24T10:00:00+00:00",
    acknowledged_at: null,
    ...overrides,
  };
}

test("a path with no objectives is unknown, not zero percent", () => {
  assert.equal(masteryRatio({ mastered: 0, total: 0 }), null);
  assert.equal(masteryPercent({ mastered: 0, total: 0 }), null);
  assert.equal(masteryPercent({ mastered: 3, total: 4 }), 75);
  assert.equal(masteryPercent({ mastered: 1, total: 3 }), 33);
});

test("mastery is clamped to the objectives that exist", () => {
  assert.equal(masteryRatio({ mastered: 12, total: 10 }), 1);
  assert.equal(masteryRatio({ mastered: -2, total: 10 }), 0);
});

test("a permission the UI does not know still renders as a permission", () => {
  assert.equal(permissionLabelKey("view_reports"), "View progress");
  assert.equal(permissionLabelKey("future_scope"), "Another permission");
});

test("unavailable records are never reported as an empty learner", () => {
  assert.equal(progressIsEmpty(progress()), true);
  assert.equal(
    progressIsEmpty(
      progress({
        sessions: {
          recent_count: 0,
          recent_window: 200,
          truncated: false,
          active_last_7_days: 0,
          last_active_at: null,
        },
      }),
    ),
    true,
  );
  assert.equal(progressIsEmpty(progress({ unavailable: ["mastery"] })), false);
  assert.equal(
    progressIsEmpty(
      progress({
        sessions: {
          recent_count: 2,
          recent_window: 200,
          truncated: false,
          active_last_7_days: 1,
          last_active_at: null,
        },
      }),
    ),
    false,
  );
  assert.equal(
    progressIsEmpty(
      progress({
        journal: {
          mission_topic: "Fractions",
          mission_level: "",
          has_session_note: false,
          insight_count: 0,
          updated_at: null,
        },
      }),
    ),
    false,
  );
});

test("only an unanswered invitation can be withdrawn", () => {
  assert.equal(linkIsWithdrawable({ status: "pending" }), true);
  assert.equal(linkIsWithdrawable({ status: "pending", revoked_at: null }), true);
  // The server refuses these: an active link is ended by the learner, and a
  // revoked record is history. Offering the button would always fail.
  assert.equal(linkIsWithdrawable({ status: "active" }), false);
  assert.equal(linkIsWithdrawable({ status: "pending", revoked_at: "2026-10-24T10:00:00Z" }), false);
});

test("a failed link action says which failure it was", () => {
  // A 400 means different things on the two halves of the page, so the action
  // is part of the question. Both used to render one generic sentence.
  assert.match(
    guardianErrorMessageKey({ status: 400, action: "accept" }),
    /code is not correct/,
  );
  assert.match(
    guardianErrorMessageKey({ status: 400, action: "link" }),
    /cannot be linked as a learner/,
  );
  assert.match(
    guardianErrorMessageKey({ status: 429, action: "link" }),
    /Too many open requests/,
  );
  assert.match(
    guardianErrorMessageKey({ status: 409, action: "link" }),
    /already have access/,
  );
  // A 409 without a link action is the disabled-account case, not "approved".
  assert.equal(
    guardianErrorMessageKey({ status: 409 }),
    "This learner account is disabled.",
  );
  assert.equal(
    guardianErrorMessageKey({ status: 403 }),
    "You do not have access to this learner.",
  );
  // An unexpected status stays generic rather than inventing a cause.
  assert.equal(
    guardianErrorMessageKey({ status: 500 }),
    "The request could not be completed.",
  );
});

test("the account preset decides which half of the page is shown", () => {
  // A learner stays a learner even when their policy failed to load; the old
  // policy-only check sent them to the guardian view, past the consent screen.
  assert.equal(viewerRole({ preset: "learner", hasLearningPolicy: false }), "learner");
  assert.equal(viewerRole({ preset: "learner", hasLearningPolicy: true }), "learner");
  assert.equal(viewerRole({ preset: "standard", hasLearningPolicy: false }), "guardian");
  // A policy without a preset is the older payload shape.
  assert.equal(viewerRole({ preset: null, hasLearningPolicy: true }), "learner");
  assert.equal(viewerRole({ preset: null, hasLearningPolicy: false }), "guardian");
  // A custom account is not a learner: it has no consent screen of its own.
  assert.equal(viewerRole({ preset: "custom", hasLearningPolicy: true }), "guardian");
});

test("an unreadable inbox never blanks out a progress report that loaded", () => {
  const loaded = progress({ unavailable: ["journal"] });
  const merged = mergeLearnerSources([
    {
      id: "u_1",
      progressResult: { status: "fulfilled", value: loaded },
      notesResult: { status: "rejected", reason: new Error("503") },
    },
    {
      id: "u_2",
      progressResult: { status: "rejected", reason: new Error("403") },
      notesResult: { status: "fulfilled", value: [note()] },
    },
    {
      id: "u_3",
      progressResult: { status: "fulfilled", value: progress() },
      notesResult: { status: "fulfilled", value: [] },
    },
  ]);

  assert.deepEqual(Object.keys(merged.progress).sort(), ["u_1", "u_3"]);
  assert.equal(merged.progress.u_1, loaded);
  assert.deepEqual(Object.keys(merged.notes).sort(), ["u_2", "u_3"]);
  // u_1's notes are unknown, not empty; u_3's really are empty.
  assert.deepEqual(merged.notesUnavailable, ["u_1"]);
  assert.deepEqual(merged.notes.u_3, []);
});

test("unread feedback is counted and sorted newest first", () => {
  const entries = [
    note({ id: "old", created_at: "2026-10-20T09:00:00+00:00", acknowledged_at: "2026-10-21T09:00:00+00:00" }),
    note({ id: "new", created_at: "2026-10-23T09:00:00+00:00" }),
    note({ id: "mid", created_at: "2026-10-22T09:00:00+00:00" }),
  ];
  assert.equal(unacknowledgedCount(entries), 2);
  assert.deepEqual(
    sortFeedback(entries).map((entry) => entry.id),
    ["new", "mid", "old"],
  );
  // Sorting does not mutate the caller's array.
  assert.deepEqual(
    entries.map((entry) => entry.id),
    ["old", "new", "mid"],
  );
});
