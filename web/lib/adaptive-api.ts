import { apiFetch, apiUrl } from "@/lib/api";

/**
 * Client for the learner's adaptive study recommendations.
 *
 * Every call is scoped to the authenticated session: there is no account id in
 * this file because the server derives the learner from the session. The
 * numbers below are evidence the server measured — mastery, a threshold, an
 * attempt count — and the UI must render them as such, never as an ability
 * score.
 */

export type AdaptiveState = "active" | "complete" | "insufficient_evidence";

export type RecommendationType = "review" | "practice" | "revisit" | "continue" | "general";

export type RecommendationStatus =
  | "proposed"
  | "presented"
  | "accepted"
  | "dismissed"
  | "completed"
  | "superseded"
  | "expired";

export interface RecommendationOutcome {
  change: "improved" | "unchanged" | "declined";
  mastery_before: number;
  mastery_after: number;
  attempts_added: number;
}

export interface RecommendationEvidence {
  mastery?: number;
  threshold?: number;
  attempts?: number;
  incorrect_attempts?: number;
  learning_evidence?: number;
  open_errors?: number;
  due_reviews?: number;
  path_mastered?: number;
  path_objectives?: number;
  forgetting_risk?: number;
}

export interface AdaptiveRecommendation {
  id: string;
  policy_version: string;
  /**
   * How much evidence stands behind the advice. `limited` is the honest answer
   * for a single unverified signal (an untouched objective, one attempt); the
   * UI says so instead of implying a measured weakness.
   */
  confidence: "supported" | "limited";
  status: RecommendationStatus;
  type: RecommendationType;
  action: string;
  route_mode: string;
  path_id: string;
  path_name: string;
  module_id: string;
  module_name: string;
  kp_id: string;
  kp_name: string;
  reason_key: string;
  reason_params: Record<string, string | number | boolean>;
  sources: string[];
  evidence: RecommendationEvidence;
  created_at: string;
  presented_at: string | null;
  responded_at: string | null;
  closed_at: string | null;
  outcome: RecommendationOutcome | null;
}

export interface AdaptiveNext {
  state: AdaptiveState;
  policy_version: string;
  recommendation: AdaptiveRecommendation | null;
  reason_key: string;
  reason_params: Record<string, string | number | boolean>;
  unavailable: string[];
  suppressed: number;
  generated_at: string;
  learner: { id: string; username: string };
}

export class AdaptiveError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "AdaptiveError";
    this.status = status;
  }
}

function extractDetail(value: unknown): string | null {
  if (typeof value !== "object" || value === null || !("detail" in value)) return null;
  const detail = (value as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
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
    throw new AdaptiveError(extractDetail(data) ?? "Request failed", res.status);
  }
  return data as T;
}

/**
 * One published course objective the learner can open in the Visual Tutor.
 *
 * A read-only projection of the learner's own courses: it carries the course,
 * published revision and objective id the backend itself validated, so the
 * tutor never has to guess which objective a learner meant.
 */
export interface AdaptiveCourseObjective {
  course_id: string;
  course_title: string;
  revision_id: number;
  module_id: string;
  module_name: string;
  objective_id: string;
  objective_text: string;
  source_count: number;
}

export interface AdaptiveDashboard {
  generated_at: string | null;
  policy_version: string;
  overall_progress: number;
  total_objectives: number;
  mastered: number;
  learning: number;
  not_started: number;
  due_reviews: number;
  finished_paths: number;
  active_paths: number;
  recommendation: AdaptiveNext["recommendation"];
  knowledge_gaps: any[];
  objectives: any[];
  /** Objectives of the learner's published courses; empty when none exist. */
  course_objectives?: AdaptiveCourseObjective[];
  unavailable: string[];
}

export function fetchAdaptiveDashboard(): Promise<AdaptiveDashboard> {
  return request<AdaptiveDashboard>("/api/adaptive/dashboard");
}

export function fetchNextRecommendation(): Promise<AdaptiveNext> {
  return request<AdaptiveNext>("/api/adaptive/next");
}

export async function fetchRecommendationHistory(
  limit = 20,
): Promise<AdaptiveRecommendation[]> {
  const data = await request<{ recommendations: AdaptiveRecommendation[] }>(
    `/api/adaptive/recommendations?limit=${encodeURIComponent(String(limit))}`,
  );
  return data.recommendations;
}

export async function acceptRecommendation(
  recommendationId: string,
): Promise<AdaptiveRecommendation> {
  const data = await request<{ recommendation: AdaptiveRecommendation }>(
    `/api/adaptive/recommendations/${encodeURIComponent(recommendationId)}/accept`,
    { method: "POST" },
  );
  return data.recommendation;
}

export async function dismissRecommendation(
  recommendationId: string,
): Promise<AdaptiveRecommendation> {
  const data = await request<{ recommendation: AdaptiveRecommendation }>(
    `/api/adaptive/recommendations/${encodeURIComponent(recommendationId)}/dismiss`,
    { method: "POST" },
  );
  return data.recommendation;
}
