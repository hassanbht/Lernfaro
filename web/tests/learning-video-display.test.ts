import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import {
  BLOCKER_MESSAGE,
  JOB_STATUS_LABEL,
  JOB_STATUS_REASON_LABEL,
  REVIEW_STATUS_LABEL,
  RIGHTS_BASIS_LABEL,
  RIGHTS_LABEL,
  STAGE_LABEL,
  STAGE_REASON_LABEL,
  SUPPORT_LABEL,
  VIDEO_ERROR_MESSAGE,
  VISUAL_DIRECTION_LABEL,
  blockerMessageKey,
  blockerSummary,
  blockedPhaseKey,
  evidenceBasisLabelKey,
  formatClock,
  formatSize,
  isJobActive,
  isJobTerminal,
  isValidatedLesson,
  jobStatusLabelKey,
  jobStatusReasonKey,
  narrationKindLabelKey,
  personalizationLabelKey,
  pipelinePhaseKey,
  pipelineSteps,
  reviewLabelKey,
  rightsBasisLabelKey,
  rightsLabelKey,
  stageLabelKey,
  stageReasonKey,
  supportLabelKey,
  videoErrorMessageKey,
  visualDirectionLabelKey,
} from "../lib/learning-video-display";

// Find <web>/locales by walking up from the compiled test location
// (dist/node-tests/tests/*.js), the same way tests/i18n-placeholders.test.ts does.
function findWebRoot(): string {
  let dir = __dirname;
  for (let i = 0; i < 8; i += 1) {
    if (existsSync(path.join(dir, "locales", "en"))) return dir;
    dir = path.dirname(dir);
  }
  throw new Error(`could not locate locales/ above ${__dirname}`);
}

const WEB = findWebRoot();

function catalog(locale: string): Record<string, string> {
  return JSON.parse(readFileSync(path.join(WEB, "locales", locale, "app.json"), "utf8"));
}

/**
 * Every label these helpers can return is a translation key. The interface has
 * no other source of copy for a job, a blocker or a rights state, so a key that
 * is missing from a catalog is a sentence the learner would see as raw English
 * (or not at all). This is the check that catches a label added to the map but
 * forgotten in the catalogues.
 */
const ALL_KEYS = new Set<string>([
  ...Object.values(JOB_STATUS_LABEL),
  ...Object.values(REVIEW_STATUS_LABEL),
  ...Object.values(SUPPORT_LABEL),
  ...Object.values(RIGHTS_LABEL),
  ...Object.values(RIGHTS_BASIS_LABEL),
  ...Object.values(STAGE_LABEL),
  ...Object.values(BLOCKER_MESSAGE),
  ...Object.values(STAGE_REASON_LABEL),
  ...Object.values(JOB_STATUS_REASON_LABEL),
  ...Object.values(VIDEO_ERROR_MESSAGE),
  ...Object.values(VISUAL_DIRECTION_LABEL),
  "Unknown state",
  "Not reviewed",
  "Support unknown",
  "Rights not checked",
  "No licence decision has been recorded",
  "Pipeline stage",
  "This stage cannot run in the current configuration.",
  "Unavailable",
  "No reason was recorded.",
  "The request could not be completed.",
  "Show the passage this scene narrates",
  "Generic lesson video",
  "Mastery gate",
  "Review schedule",
  "Recorded attempts",
  "Teaching record",
  "Quoted from your material",
]);

test("every learner-facing label exists in the catalogs that have parity tests", () => {
  for (const locale of ["en", "de", "de-AT", "fa-IR", "pl", "uk", "zh"]) {
    const entries = catalog(locale);
    const missing = [...ALL_KEYS].filter((key) => !(key in entries));
    assert.deepEqual(missing, [], `${locale} is missing ${missing.length} lesson-video labels`);
  }
});

test("no lesson-video label falls back to an empty string in a translated locale", () => {
  for (const locale of ["de", "de-AT", "fa-IR", "pl", "uk"]) {
    const entries = catalog(locale);
    const blank = [...ALL_KEYS].filter((key) => !entries[key]?.trim());
    assert.deepEqual(blank, [], `${locale} has blank values`);
  }
});

test("the eight job states each read as a different sentence", () => {
  const statuses = ["draft", "approved", "running", "assembling", "blocked", "ready", "failed", "cancelled"];
  const labels = statuses.map(jobStatusLabelKey);
  assert.equal(new Set(labels).size, statuses.length);
  for (const label of labels) assert.notEqual(label, statuses[0]);
});

test("a state this build does not know is described, never echoed", () => {
  assert.equal(jobStatusLabelKey("teleported"), "Unknown state");
  assert.equal(reviewLabelKey("maybe"), "Not reviewed");
  assert.equal(supportLabelKey("probably"), "Support unknown");
  assert.equal(rightsLabelKey("sort-of"), "Rights not checked");
  assert.equal(rightsBasisLabelKey("hearsay"), "No licence decision has been recorded");
  assert.equal(stageLabelKey("transcoding"), "Pipeline stage");
  assert.equal(stageReasonKey("somethingNew"), "Unavailable");
  assert.equal(visualDirectionLabelKey("interpretiveDance"), "Show the passage this scene narrates");
  assert.equal(
    blockerMessageKey("brand_new_code"),
    "This stage cannot run in the current configuration.",
  );
  assert.equal(personalizationLabelKey("mystery"), "Generic lesson video");
});

test("every way a voice stage can be off says which one it is", () => {
  // These are the reason keys the narration stage actually emits. Each used to
  // fall through to the generic "Unavailable", which hides the operator action:
  // add credentials, enable the pilot, or set a ceiling.
  const keys = ["pilotDisabled", "budgetUnconfigured", "invalidConfiguration"];
  const labels = keys.map(stageReasonKey);
  for (const label of labels) {
    assert.notEqual(label, "Unavailable");
    assert.ok(label.length > 20);
  }
  assert.equal(new Set(labels).size, keys.length);
});

test("a blocker is never shown as its server code", () => {
  const blockers = Object.keys(BLOCKER_MESSAGE).map((code) => ({
    code,
    stage: "narration",
    params: {},
  }));
  const lines = blockerSummary(blockers);
  assert.equal(lines.length, blockers.length);
  for (const [index, line] of lines.entries()) {
    assert.ok(line.length > 10);
    assert.ok(!line.includes(blockers[index].code));
  }
});

test("the ready state is terminal and does not consume the account allowance", () => {
  for (const status of ["draft", "approved", "running", "assembling", "blocked"]) {
    assert.equal(isJobActive(status), true, status);
    assert.equal(isJobTerminal(status), false, status);
  }
  for (const status of ["ready", "failed", "cancelled"]) {
    assert.equal(isJobActive(status), false, status);
    assert.equal(isJobTerminal(status), true, status);
  }
  assert.equal(isJobActive("unknown"), false);
  assert.equal(isJobTerminal("unknown"), false);
});

test("the four stages the readiness report sends are all named", () => {
  for (const stage of ["script", "narration", "visuals", "assembly"]) {
    assert.notEqual(stageLabelKey(stage), "Pipeline stage", stage);
  }
});

test("durations and sizes are formatted without inventing precision", () => {
  assert.equal(formatClock(0), "0:00");
  assert.equal(formatClock(null), "0:00");
  assert.equal(formatClock(undefined), "0:00");
  assert.equal(formatClock(-3), "0:00");
  assert.equal(formatClock(9), "0:09");
  assert.equal(formatClock(75), "1:15");
  assert.equal(formatClock(480), "8:00");

  assert.equal(formatSize(0), "0 B");
  assert.equal(formatSize(null), "0 B");
  assert.equal(formatSize(512), "512 B");
  assert.equal(formatSize(1500), "1 KB");
  assert.equal(formatSize(1024 * 1024 * 2.5), "2.5 MB");
});

test("a quoted scene says it is a quotation and an unknown kind says nothing", () => {
  assert.equal(narrationKindLabelKey("source_quote"), "Quoted from your material");
  assert.equal(narrationKindLabelKey("paraphrase"), "");
  assert.equal(evidenceBasisLabelKey("mastery_gate"), "Mastery gate");
  assert.equal(evidenceBasisLabelKey("an_unknown_basis"), "an_unknown_basis");
});

test("a job's recorded reason is a sentence, never its server key", () => {
  for (const [key, label] of Object.entries(JOB_STATUS_REASON_LABEL)) {
    assert.ok(label.length > 10, key);
    assert.notEqual(label, key);
    assert.equal(jobStatusReasonKey(key), label);
  }
  assert.equal(jobStatusReasonKey("something_new"), "No reason was recorded.");
});

test("a refused request is described by its code, not the server's prose", () => {
  for (const [code, message] of Object.entries(VIDEO_ERROR_MESSAGE)) {
    assert.ok(message.length > 10, code);
    assert.ok(!message.includes(code), code);
    assert.equal(videoErrorMessageKey(code), message);
  }
  assert.equal(
    videoErrorMessageKey("brand_new_code"),
    "The request could not be completed.",
  );
});

/**
 * A job reduced to the fields the pipeline helpers read. Building it here rather
 * than reusing a fixture keeps the test honest about what those helpers depend
 * on: if one of them starts reading a field, this file stops compiling.
 */
type Facts = Parameters<typeof pipelineSteps>[0];

function facts(overrides: Partial<Facts> = {}): Facts {
  return {
    status: "draft",
    status_reason_key: "",
    review: { status: "pending" },
    blockers: [],
    artifact: null,
    ...overrides,
  };
}

const LESSON_ARTIFACT: Facts["artifact"] = {
  kind: "lesson",
  clip_only: false,
  scene_count: 3,
  narration_seconds: 20.46,
  streams_verified: true,
};

test("a codec-refusing build is a tool problem, and each reason has its own sentence", () => {
  // FFmpeg installed but unusable must not read as "tool not installed": the
  // remedy is a different build, and the reason key says which property failed.
  assert.equal(blockedPhaseKey(["assembly_codec_unavailable"]), "Blocked by tool");
  assert.equal(blockedPhaseKey(["gplBuild"]), "Blocked by tool");
  assert.equal(blockedPhaseKey(["nonfreeBuild"]), "Blocked by tool");
  assert.equal(blockedPhaseKey(["noCompatibleEncoder"]), "Blocked by tool");
  assert.equal(blockedPhaseKey(["buildNotVerified"]), "Blocked by tool");
  assert.equal(blockedPhaseKey(["assembly_tool_missing"]), "Blocked by tool");

  const sentences = [
    "assembly_codec_unavailable",
    "gplBuild",
    "nonfreeBuild",
    "gplEncoder",
    "noCompatibleEncoder",
    "buildNotVerified",
  ].map((code) => blockerMessageKey(code));
  assert.equal(new Set(sentences).size, sentences.length, "each reason reads differently");
  for (const sentence of sentences) assert.ok(sentence.length > 40, sentence);
});

test("the four obstacle kinds are named by who can clear them", () => {
  assert.equal(blockedPhaseKey(["narration_provider_missing"]), "Blocked by provider");
  assert.equal(blockedPhaseKey(["providerNotApproved"]), "Blocked by provider");
  assert.equal(blockedPhaseKey(["assembly_tool_missing"]), "Blocked by tool");
  assert.equal(blockedPhaseKey(["budget_exceeded"]), "Blocked by cost");
  assert.equal(blockedPhaseKey(["priceUnverified"]), "Blocked by cost");
  assert.equal(blockedPhaseKey(["rights_rejected"]), "Blocked by rights");
  assert.equal(blockedPhaseKey(["source_changed"]), "Blocked by rights");
  // An unrecognised code is not attributed to a subsystem.
  assert.equal(blockedPhaseKey(["something_new"]), "Cannot be generated yet");
  assert.equal(blockedPhaseKey([]), "Cannot be generated yet");
});

test("a published file only counts as a validated lesson when the evidence agrees", () => {
  assert.equal(isValidatedLesson(LESSON_ARTIFACT), true);
  assert.equal(isValidatedLesson(null), false);
  assert.equal(isValidatedLesson(undefined), false);
  // A provider clip is watchable but is not the narrated lesson.
  assert.equal(isValidatedLesson({ ...LESSON_ARTIFACT, kind: "clip", clip_only: true }), false);
  // Structural validation alone cannot claim verified streams.
  assert.equal(isValidatedLesson({ ...LESSON_ARTIFACT, streams_verified: false }), false);
  assert.equal(isValidatedLesson({ ...LESSON_ARTIFACT, streams_verified: undefined }), false);
  // No scenes means no lesson, whatever the label says.
  assert.equal(isValidatedLesson({ ...LESSON_ARTIFACT, scene_count: 0 }), false);
  assert.equal(isValidatedLesson({ ...LESSON_ARTIFACT, scene_count: null }), false);
});

test("a script that was never generated is never called complete", () => {
  assert.equal(pipelinePhaseKey(facts({ status: "draft" })), "Awaiting approval");
  assert.equal(
    pipelinePhaseKey(facts({ status: "draft", review: { status: "rejected" } })),
    "Script prepared",
  );
  assert.equal(
    pipelinePhaseKey(facts({ status: "approved", review: { status: "approved" } })),
    "Script prepared",
  );
  assert.equal(pipelinePhaseKey(facts({ status: "assembling" })), "Assembly in progress");
  assert.equal(pipelinePhaseKey(facts({ status: "running" })), "Assembly in progress");
  assert.equal(pipelinePhaseKey(facts({ status: "failed" })), "Generation failed");
  assert.equal(pipelinePhaseKey(facts({ status: "cancelled" })), "Cancelled");
  assert.equal(pipelinePhaseKey(facts({ status: "teleported" })), "Unknown state");
});

test("a clip-only job says it is a clip, not a complete lesson", () => {
  const clip = facts({
    status: "ready",
    artifact: { ...LESSON_ARTIFACT, kind: "clip", clip_only: true },
  });
  assert.equal(pipelinePhaseKey(clip), "Single generated clip");
  assert.notEqual(pipelinePhaseKey(clip), "Complete and validated");

  const unverified = facts({
    status: "ready",
    artifact: { ...LESSON_ARTIFACT, streams_verified: false },
  });
  assert.equal(pipelinePhaseKey(unverified), "Single generated clip");

  const lesson = facts({ status: "ready", artifact: LESSON_ARTIFACT });
  assert.equal(pipelinePhaseKey(lesson), "Complete and validated");
});

test("a blocked job names the obstacle the server recorded first", () => {
  const blocked = facts({
    status: "blocked",
    blockers: [{ code: "assembly_codec_unavailable" }],
  });
  assert.equal(pipelinePhaseKey(blocked), "Blocked by tool");

  const cost = facts({
    status: "blocked",
    blockers: [],
    status_reason_key: "budgetExceeded",
  });
  assert.equal(pipelinePhaseKey(cost), "Blocked by cost");

  const both = facts({
    status: "blocked",
    blockers: [{ code: "rights_unverified" }, { code: "assembly_tool_missing" }],
  });
  assert.equal(pipelinePhaseKey(both), "Blocked by rights");
});

test("the pipeline shows every stage and marks only evidenced ones as finished", () => {
  const draft = pipelineSteps(facts({ status: "draft" }));
  assert.deepEqual(
    draft.map((step) => step.id),
    ["script", "approval", "narration", "visuals", "assembly", "validation"],
  );
  assert.deepEqual(
    draft.map((step) => step.state),
    ["done", "current", "pending", "pending", "pending", "pending"],
  );

  const ready = pipelineSteps(
    facts({ status: "ready", review: { status: "approved" }, artifact: LESSON_ARTIFACT }),
  );
  for (const step of ready) assert.equal(step.state, "done", step.id);

  // A clip reaches the end of encoding but never the validation stage.
  const clip = pipelineSteps(
    facts({ status: "ready", artifact: { ...LESSON_ARTIFACT, kind: "clip", clip_only: true } }),
  );
  const validation = clip.find((step) => step.id === "validation");
  assert.notEqual(validation?.state, "done");
});

test("every pipeline label is a key the catalogs already carry", () => {
  const labels = new Set(pipelineSteps(facts()).map((step) => step.labelKey));
  labels.add(blockedPhaseKey(["narration_provider_missing"]));
  labels.add(pipelinePhaseKey(facts({ status: "ready", artifact: LESSON_ARTIFACT })));
  labels.add(pipelinePhaseKey(facts({ status: "ready", artifact: null })));
  for (const locale of ["en", "de", "de-AT", "fa-IR", "pl", "uk", "zh"]) {
    const entries = catalog(locale);
    const missing = [...labels].filter((key) => !(key in entries));
    assert.deepEqual(missing, [], `${locale} is missing pipeline labels`);
  }
});
