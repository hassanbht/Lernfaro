import { apiFetch, apiUrl } from "@/lib/api";

/**
 * Client for the guardian dashboard.
 *
 * Two different people use this file: an account that supports a learner, and a
 * learner who decides whether to be supported. Both read the same relationship
 * records the administrator console uses, so there is no second source of truth
 * for "who may see this learner".
 */

export type GuardianLinkStatus = "pending" | "active";

export interface GuardianRelationship {
  id: string;
  guardian_user_id: string;
  guardian_username: string;
  learner_user_id: string;
  learner_username: string;
  permissions: string[];
  status: GuardianLinkStatus;
  initiated_by: string;
  granted_at: string;
  activated_at: string;
  invite_expires_at: string;
  revoked_at?: string | null;
  revoked_by?: string;
  revocation_reason?: string;
  /** Whether this record still carries an unconfirmed invitation. */
  has_invite: boolean;
}

export interface LinkedLearner {
  relationship: GuardianRelationship;
  learner: { id: string; username: string; preset: string };
}

export interface GuardianRequestView {
  relationship: GuardianRelationship;
  guardian: { id: string; username: string };
}

export interface LearnerProgress {
  learner: { id: string; username: string; disabled: boolean };
  generated_at: string;
  unavailable: string[];
  sessions?: {
    recent_count: number;
    recent_window: number;
    truncated: boolean;
    active_last_7_days: number;
    last_active_at: string | null;
  };
  mastery?: {
    topics: Array<{
      path_id: string;
      name: string;
      mastered: number;
      learning: number;
      not_started: number;
      total: number;
      complete: boolean;
      due_reviews: number;
      session_count: number;
      updated_at: string | null;
    }>;
    topic_count: number;
    truncated: boolean;
  };
  journal?: {
    mission_topic: string;
    mission_level: string;
    has_session_note: boolean;
    insight_count: number;
    updated_at: string | null;
  };
}

export interface GuardianFeedback {
  id: string;
  guardian_user_id: string;
  guardian_username?: string;
  learner_user_id: string;
  relationship_id: string;
  message: string;
  created_at: string;
  acknowledged_at: string | null;
}

export class GuardianDashboardError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "GuardianDashboardError";
    this.status = status;
  }
}

function extractDetail(value: unknown): string | null {
  if (typeof value !== "object" || value === null || !("detail" in value)) return null;
  const detail = (value as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  // FastAPI validation errors arrive as a list of {msg, loc} objects.
  if (Array.isArray(detail)) {
    const first = detail.find((entry) => typeof entry === "object" && entry !== null) as
      | { msg?: unknown }
      | undefined;
    return typeof first?.msg === "string" ? first.msg : null;
  }
  return null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(apiUrl(path), init);
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    throw new GuardianDashboardError(extractDetail(data) ?? "Request failed", res.status);
  }
  return data as T;
}

export async function fetchMyLearners(): Promise<{
  learners: LinkedLearner[];
  pending: GuardianRelationship[];
}> {
  return request("/api/multi-user/me/learners");
}

export async function requestGuardianLink(
  learnerUserId: string,
  permissions: string[] = ["view_reports"],
): Promise<{ relationship: GuardianRelationship; code: string; learner: { id: string; username: string } }> {
  return request("/api/multi-user/guardian-links", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ learner_user_id: learnerUserId, permissions }),
  });
}

export async function fetchMyGuardianLinks(): Promise<{
  guardians: GuardianRequestView[];
  requests: GuardianRequestView[];
}> {
  return request("/api/multi-user/me/guardian-links");
}

export async function acceptGuardianLink(
  relationshipId: string,
  code: string,
): Promise<GuardianRelationship> {
  const data = await request<{ relationship: GuardianRelationship }>(
    `/api/multi-user/guardian-links/${encodeURIComponent(relationshipId)}/accept`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    },
  );
  return data.relationship;
}

export async function withdrawGuardianLink(relationshipId: string): Promise<void> {
  await request(`/api/multi-user/guardian-links/${encodeURIComponent(relationshipId)}`, {
    method: "DELETE",
  });
}

export function fetchLearnerProgress(learnerUserId: string): Promise<LearnerProgress> {
  return request(
    `/api/multi-user/learners/${encodeURIComponent(learnerUserId)}/progress`,
  );
}

export async function fetchLearnerFeedback(
  learnerUserId: string,
): Promise<GuardianFeedback[]> {
  const data = await request<{ feedback: GuardianFeedback[] }>(
    `/api/multi-user/learners/${encodeURIComponent(learnerUserId)}/feedback`,
  );
  return data.feedback;
}

export async function sendLearnerFeedback(
  learnerUserId: string,
  message: string,
): Promise<GuardianFeedback> {
  const data = await request<{ feedback: GuardianFeedback }>(
    `/api/multi-user/learners/${encodeURIComponent(learnerUserId)}/feedback`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    },
  );
  return data.feedback;
}

export async function fetchMyFeedback(): Promise<{
  feedback: GuardianFeedback[];
  unacknowledged: number;
}> {
  return request("/api/multi-user/me/feedback");
}

export async function acknowledgeFeedback(feedbackId: string): Promise<GuardianFeedback> {
  const data = await request<{ feedback: GuardianFeedback }>(
    `/api/multi-user/me/feedback/${encodeURIComponent(feedbackId)}/acknowledge`,
    { method: "POST" },
  );
  return data.feedback;
}
