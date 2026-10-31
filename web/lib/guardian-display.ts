import type { GuardianFeedback, LearnerProgress } from "@/lib/guardian-dashboard-api";

/**
 * Pure presentation helpers for the guardian dashboard.
 *
 * They exist so the decisions that must stay honest — "is this 0% or unknown?",
 * "is this note unread?" — are testable without a browser.
 */

export const PERMISSION_LABEL_KEYS: Record<string, string> = {
  view_reports: "View progress",
  assign_materials: "Assign reading materials",
  manage_restrictions: "Manage learning restrictions",
  reset_credentials: "Reset learner credentials",
};

export function permissionLabelKey(permission: string): string {
  return PERMISSION_LABEL_KEYS[permission] ?? "Another permission";
}

export const LINK_STATUS_LABEL_KEYS: Record<string, string> = {
  pending: "Waiting for the learner",
  active: "Active",
};

export function linkStatusLabelKey(status: string): string {
  return LINK_STATUS_LABEL_KEYS[status] ?? "Unknown";
}

export type ViewerRole = "learner" | "guardian";

/**
 * Which half of the two-sided guardian page an account sees.
 *
 * The server's preset is the authority. The learning-policy fallback exists
 * only for a status payload that predates the preset field: an account whose
 * policy failed to load already fell through to the guardian view, which hides
 * the consent screen from the very person who has to give consent.
 */
export function viewerRole(input: {
  preset: string | null;
  hasLearningPolicy: boolean;
}): ViewerRole {
  if (input.preset === "learner") return "learner";
  if (input.preset === null && input.hasLearningPolicy) return "learner";
  return "guardian";
}

/** One learner's two independently-settled reads. */
export interface LearnerSourceResult {
  id: string;
  progressResult: PromiseSettledResult<LearnerProgress>;
  notesResult: PromiseSettledResult<GuardianFeedback[]>;
}

/**
 * Combine per-learner reads without letting one failure erase the other.
 *
 * A learner id lands in ``notesUnavailable`` when the inbox could not be read,
 * so the panel says so instead of rendering an empty list. An unreadable
 * progress report is signalled by the id being absent from ``progress``.
 */
export function mergeLearnerSources(results: LearnerSourceResult[]): {
  progress: Record<string, LearnerProgress>;
  notes: Record<string, GuardianFeedback[]>;
  notesUnavailable: string[];
} {
  const progress: Record<string, LearnerProgress> = {};
  const notes: Record<string, GuardianFeedback[]> = {};
  const notesUnavailable: string[] = [];
  for (const result of results) {
    if (result.progressResult.status === "fulfilled") {
      progress[result.id] = result.progressResult.value;
    }
    if (result.notesResult.status === "fulfilled") {
      notes[result.id] = result.notesResult.value;
    } else {
      notesUnavailable.push(result.id);
    }
  }
  return { progress, notes, notesUnavailable };
}

/** The action that failed, when the status code alone is ambiguous. */
export type GuardianAction = "accept" | "link";

/**
 * Why a guardian or learner action failed, as an i18n key.
 *
 * The server distinguishes these cases with a status code and an English detail
 * string, but this page is translated, so passing the detail through would hand
 * a Persian learner an English sentence. Status plus the action that failed
 * names every distinct case the API produces: a mistyped invitation code is a
 * ``400`` on ``accept``, an id that is not a learner is a ``400`` on ``link``,
 * and they are not the same problem.
 */
export function guardianErrorMessageKey(input: {
  status: number;
  action?: GuardianAction;
}): string {
  const { status, action } = input;
  if (status === 403) return "You do not have access to this learner.";
  if (status === 503) return "This is temporarily unavailable. Try again shortly.";
  if (status === 429) return "Too many open requests. Withdraw one you no longer need.";
  if (status === 409) {
    return action === "link"
      ? "You already have access to this learner."
      : "This learner account is disabled.";
  }
  if (status === 400 && action === "link") {
    return "That account cannot be linked as a learner.";
  }
  if (status === 400 && action === "accept") {
    // The server drops the invitation after five wrong attempts, so saying so
    // is part of the recovery, not extra detail.
    return "That code is not correct. Check it with the person who sent it; a few wrong attempts cancel the request.";
  }
  return "The request could not be completed.";
}

/**
 * Whether the guardian may still withdraw this request.
 *
 * Only an unanswered invitation can be withdrawn: the server refuses every
 * other case, and a record that already granted access is ended by the learner,
 * not cancelled by the person who asked for it. Offering the action where it
 * cannot succeed would be a button that always fails.
 */
export function linkIsWithdrawable(relationship: {
  status: string;
  revoked_at?: string | null;
}): boolean {
  return relationship.status === "pending" && !relationship.revoked_at;
}

/**
 * Mastery as a fraction of the path, or ``null`` when the path has no
 * objectives yet. A path with no objectives is *not* 0% complete, and rendering
 * it as such would report progress that does not exist.
 */
export function masteryRatio(topic: { mastered: number; total: number }): number | null {
  if (!Number.isFinite(topic.total) || topic.total <= 0) return null;
  const mastered = Math.max(0, Math.min(topic.mastered, topic.total));
  return mastered / topic.total;
}

export function masteryPercent(topic: { mastered: number; total: number }): number | null {
  const ratio = masteryRatio(topic);
  return ratio === null ? null : Math.round(ratio * 100);
}

export function unacknowledgedCount(entries: GuardianFeedback[]): number {
  return entries.filter((entry) => !entry.acknowledged_at).length;
}

/** Newest note first, keeping the server's order when timestamps tie. */
export function sortFeedback(entries: GuardianFeedback[]): GuardianFeedback[] {
  return [...entries].sort((left, right) =>
    String(right.created_at).localeCompare(String(left.created_at)),
  );
}

/**
 * Whether there is nothing to show yet. Unavailable sources do not count as
 * empty: a dashboard that cannot read a learner's activity says so instead of
 * claiming there is none.
 */
export function progressIsEmpty(progress: LearnerProgress): boolean {
  if (progress.unavailable.length > 0) return false;
  const sessions = progress.sessions?.recent_count ?? 0;
  const topics = progress.mastery?.topic_count ?? 0;
  const journal =
    (progress.journal?.mission_topic ? 1 : 0) +
    (progress.journal?.insight_count ?? 0) +
    (progress.journal?.has_session_note ? 1 : 0);
  return sessions === 0 && topics === 0 && journal === 0;
}
