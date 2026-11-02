import { masterySessionRoute } from "@/lib/mastery-mode";
import type { AdaptiveRecommendation, RecommendationStatus } from "@/lib/adaptive-api";

/**
 * Presentation-only helpers for the adaptive study screen.
 *
 * The server decides what to recommend; nothing here recalculates it. These
 * helpers only choose which localized sentence describes the server's own
 * reason, format the evidence it measured, and resolve the route to the
 * surface where the learner actually does the work.
 */

export interface ReasonCopy {
  title: string;
  body: string;
}

/**
 * The title and explanation for each reason key, in the source language.
 *
 * A reason key is a closed enum on the server, so an unknown value means the
 * client and server versions disagree; the page says "recommended next step"
 * rather than showing a raw identifier.
 */
export const REASON_COPY: Record<string, ReasonCopy> = {
  reviewDue: {
    title: "Review {{objective}}",
    body: "{{objective}} in {{path}} is due for review. Reviewing it now keeps what you already learned from fading.",
  },
  answerPending: {
    title: "Answer the question you were given",
    body: "A question on {{objective}} is waiting for your answer. Your answer tells the tutor what to explain next.",
  },
  prerequisiteGap: {
    title: "Learn {{objective}} first",
    body: "{{blocks}} builds on {{objective}}, which is at {{mastery}}% and needs {{threshold}}%. Clearing this foundation first is what unlocks your next objective.",
  },
  practiceBelowGate: {
    title: "Practise {{objective}}",
    body: "{{objective}} is at {{mastery}}% mastery and counts as learned at {{threshold}}%. Only one attempt is recorded so far, so treat this as a starting point rather than a judgement.",
  },
  practiceAfterMistakes: {
    title: "Practise {{objective}} again",
    body: "{{objective}} is at {{mastery}}% mastery and counts as learned at {{threshold}}%. The attempts recorded so far are listed below.",
  },
  explanationNeeded: {
    title: "Explain {{objective}} in your own words",
    body: "This objective is cleared by explaining it, not by a quiz score. A short explanation is what unlocks it.",
  },
  revisitLesson: {
    title: "Revisit {{objective}}",
    body: "You have looked at {{objective}} in {{path}} but have not practised it yet.",
  },
  nextObjective: {
    title: "Continue with {{objective}}",
    body: "{{mastered}} of {{total}} objectives in {{path}} are mastered. {{objective}} is the next one.",
  },
  outlineMissing: {
    title: "Design the outline for {{path}}",
    body: "{{path}} has no objectives yet, so there is nothing to practise. Designing the outline is the next step.",
  },
  noActivePaths: {
    title: "No study goal yet",
    body: "Create a learning goal and the tutor can suggest what to study next.",
  },
  evidenceUnavailable: {
    title: "Not enough evidence yet",
    body: "Your learning progress could not be read, so nothing is recommended. Your usual study path is unchanged.",
  },
  dismissedRecently: {
    title: "Nothing else to suggest right now",
    body: "You set the last suggestion aside. It can return once its evidence changes or the cooldown ends.",
  },
  allPathsComplete: {
    title: "Every goal is mastered",
    body: "All {{paths}} learning goals are complete and nothing is due for review. You can start a new goal.",
  },
};

export function reasonTitleKey(reasonKey: string): string {
  return REASON_COPY[reasonKey]?.title ?? "Recommended next step";
}

export function reasonBodyKey(reasonKey: string): string {
  return REASON_COPY[reasonKey]?.body ?? "";
}

/** `reason_params` arrive from the server as strings or numbers. */
export function reasonParams(
  params: Record<string, string | number | boolean> | undefined,
): Record<string, string | number> {
  const cleaned: Record<string, string | number> = {};
  for (const [key, value] of Object.entries(params ?? {})) {
    if (typeof value === "string" || typeof value === "number") cleaned[key] = value;
  }
  return cleaned;
}

// Namespaced rather than the bare words: "Review" already exists in this
// product meaning *proofread*, and reusing it labelled the mastery review as
// 审阅 instead of the revision it is.
export const TYPE_LABEL_KEYS: Record<string, string> = {
  review: "Review step",
  practice: "Practice step",
  revisit: "Revisit step",
  prerequisite: "Prerequisite step",
  continue: "Continue step",
  general: "Next goal",
};

export function typeLabelKey(type: string): string {
  return TYPE_LABEL_KEYS[type] ?? "Next step";
}

export const STATUS_LABEL_KEYS: Record<RecommendationStatus, string> = {
  proposed: "Proposed",
  presented: "Suggested",
  accepted: "Accepted",
  dismissed: "Set aside",
  completed: "Completed",
  superseded: "Replaced",
  expired: "Expired",
};

export function statusLabelKey(status: string): string {
  return STATUS_LABEL_KEYS[status as RecommendationStatus] ?? "Unknown";
}

const ACTIVE_STATUSES: readonly string[] = ["proposed", "presented", "accepted"];

export function isActiveStatus(status: string): boolean {
  return ACTIVE_STATUSES.includes(status);
}

export const OUTCOME_LABEL_KEYS: Record<string, string> = {
  improved: "Mastery improved",
  unchanged: "No change yet",
  declined: "Mastery went down",
};

export function outcomeLabelKey(change: string): string {
  return OUTCOME_LABEL_KEYS[change] ?? "No outcome recorded";
}

export const SOURCE_LABEL_KEYS: Record<string, string> = {
  mastery_gate: "Mastery gate",
  spaced_repetition: "Review schedule",
  quiz_attempts: "Recorded attempts",
  teaching_record: "Lesson record",
  prerequisite_graph: "Prerequisite requirement",
  guardian_focus: "A guardian asked for extra practice on this topic",
};

export function sourceLabelKey(source: string): string {
  return SOURCE_LABEL_KEYS[source] ?? "Learning record";
}

export const CONFIDENCE_LABEL_KEYS: Record<string, string> = {
  supported: "Based on repeated evidence",
  limited: "Based on limited evidence",
};

export function confidenceLabelKey(confidence: string | undefined): string {
  return CONFIDENCE_LABEL_KEYS[confidence ?? ""] ?? "Based on your learning records";
}

/**
 * A measured mastery value as a whole percentage.
 *
 * ``null`` when the server did not send one. A missing value is not 0%: an
 * objective nobody has assessed has no mastery to show.
 */
export function percent(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return Math.round(Math.max(0, Math.min(1, value)) * 100);
}

/** The numeric evidence behind a recommendation, omitting what was not sent. */
export function evidenceRows(
  recommendation: Pick<AdaptiveRecommendation, "evidence">,
): Array<{ labelKey: string; value: string }> {
  const evidence = recommendation.evidence ?? {};
  const rows: Array<{ labelKey: string; value: string }> = [];
  const mastery = percent(evidence.mastery);
  const threshold = percent(evidence.threshold);
  if (mastery !== null) rows.push({ labelKey: "Current mastery", value: `${mastery}%` });
  if (threshold !== null) rows.push({ labelKey: "Required mastery", value: `${threshold}%` });
  if (typeof evidence.attempts === "number") {
    rows.push({ labelKey: "Attempts recorded", value: String(evidence.attempts) });
  }
  if (typeof evidence.incorrect_attempts === "number" && evidence.incorrect_attempts > 0) {
    rows.push({
      labelKey: "Incorrect attempts",
      value: String(evidence.incorrect_attempts),
    });
  }
  if (typeof evidence.due_reviews === "number" && evidence.due_reviews > 0) {
    rows.push({ labelKey: "Reviews due", value: String(evidence.due_reviews) });
  }
  if (
    typeof evidence.path_mastered === "number" &&
    typeof evidence.path_objectives === "number" &&
    evidence.path_objectives > 0
  ) {
    rows.push({
      labelKey: "Objectives mastered",
      value: `${evidence.path_mastered}/${evidence.path_objectives}`,
    });
  }
  return rows;
}

/**
 * Where the learner does the recommended work.
 *
 * Only supported surfaces: the mastery atlas for a general next step, and the
 * path's own conversation in the mode the advice names. No fabricated deep
 * link to a question or a lesson.
 */
export function recommendationRoute(recommendation: AdaptiveRecommendation): string {
  if (!recommendation.path_id || recommendation.type === "general") {
    return "/learning/mastery";
  }
  const mode =
    recommendation.route_mode === "review"
      ? "review"
      : recommendation.route_mode === "outline"
        ? "outline"
        : "study";
  return masterySessionRoute(recommendation.path_id, mode);
}

/** Whether a closed record carries a measured outcome to show. */
export function hasOutcome(
  recommendation: AdaptiveRecommendation,
): recommendation is AdaptiveRecommendation & {
  outcome: NonNullable<AdaptiveRecommendation["outcome"]>;
} {
  return Boolean(recommendation.outcome && recommendation.outcome.change);
}
