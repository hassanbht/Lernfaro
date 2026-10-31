import { apiFetch, apiUrl } from "@/lib/api";

/**
 * Client for the lesson-video pipeline.
 *
 * Every call is scoped to the authenticated session: there is no account id in
 * this file because the server derives the learner from the session and answers
 * `404` for a lesson or job that belongs to somebody else.
 *
 * The types below describe what the server measured or recorded. A plan is a
 * script and a storyboard, `status` says how far the pipeline actually got, and
 * an artifact exists only when the server validated one. Nothing here may be
 * rendered as a finished video without `has_video`.
 */

export type VideoJobStatus =
  | "draft"
  | "approved"
  | "running"
  | "assembling"
  | "blocked"
  | "ready"
  | "failed"
  | "cancelled";

export type ReviewStatus = "pending" | "approved" | "rejected";

export type RightsState = "verified" | "unchecked" | "rejected";

export type SegmentSupport = "supported" | "partial" | "unsupported";

export interface LessonSummary {
  path_id: string;
  name: string;
  emoji: string;
  modules: number;
  objectives: number;
  outline_ready: boolean;
  sources: number;
  updated_at: number;
}

export interface SegmentSourceRef {
  source_sid: string;
  source_name: string;
  source_kind: string;
  char_start: number;
  char_end: number;
  quote: string;
  locator: string;
}

export interface VideoSegment {
  segment_id: string;
  order: number;
  module_id: string;
  module_name: string;
  module_objective: string;
  kp_id: string;
  kp_name: string;
  knowledge_type: string;
  narration: string;
  narration_kind: string;
  narration_chars: number;
  visual_direction: string;
  sources: SegmentSourceRef[];
  support: SegmentSupport;
  evidence_score: number;
  estimated_seconds: number;
  focus: boolean;
}

export interface PlanSourceSummary {
  sid: string;
  name: string;
  kind: string;
  readable: boolean;
  used: boolean;
  rights: RightsState;
  rights_basis: string;
  note: string;
}

export interface EvidenceGap {
  segment_id: string;
  kp_id: string;
  kp_name: string;
  reason_key: string;
  source_name: string;
}

export interface PlanPersonalization {
  personalized: boolean;
  reason_key: string;
  basis: string[];
  focus: {
    kp_id: string;
    kp_name: string;
    objective_type: string;
    gate: string;
    mastery: number;
    threshold: number;
    attempts: number;
    incorrect_attempts: number;
    confidence: string;
  } | null;
}

export interface VideoPlan {
  policy_version: string;
  generated_at: string;
  path_id: string;
  path_name: string;
  title: string;
  audience: { known: boolean; target_level: string };
  learning_objectives: { module_id: string; module_name: string; objective: string }[];
  outline: { module_id: string; module_name: string; objective: string; segment_ids: string[] }[];
  segments: VideoSegment[];
  estimated_duration_seconds: number;
  duration_basis: {
    words_per_minute: number;
    minimum_segment_seconds: number;
    segments: number;
  };
  narration_chars: number;
  evidence_gaps: EvidenceGap[];
  truncated: boolean;
  skipped_objectives: number;
  redactions: { instruction: number; personal: number };
  personalization: PlanPersonalization;
  source_summary: PlanSourceSummary[];
  materials_unavailable: string[];
  warnings: string[];
}

export interface VideoBlocker {
  stage: string;
  code: string;
  params: Record<string, string | number | boolean | string[]>;
}

export interface VideoEstimate {
  priced: boolean;
  currency: string;
  estimated_total: number | null;
  units?: Record<string, number>;
  missing_units?: string[];
  reason_key?: string;
}

export interface VideoSceneArtifact {
  scene_id: string;
  seconds: number;
  planned_seconds: number;
  /** Measured length of the narration, or null when the container was unreadable. */
  narration_seconds: number | null;
  /** `"measured"` or `"planned"` — which number set this scene's duration. */
  narration_source: string;
  narration_bytes: number;
  narration_container?: string;
  still_bytes: number;
  still_format?: string;
}

export interface VideoJobArtifact {
  filename: string;
  size_bytes: number;
  duration_seconds: number;
  sha256: string;
  validated_at: string;
  /** True when one generated scene was published instead of a full lesson. */
  clip_only?: boolean;
  /** `"lesson"` for narrated multi-scene work, `"clip"` for one provider shot. */
  kind?: string;
  scene_count?: number;
  narration_seconds?: number;
  /** `"ffprobe"` when streams were read; `"container"` is structural only. */
  validation_level?: string;
  streams_verified?: boolean;
  scenes?: VideoSceneArtifact[];
}

export interface VideoJob {
  id: string;
  path_id: string;
  path_name: string;
  status: VideoJobStatus;
  status_reason_key: string;
  plan: VideoPlan;
  plan_fingerprint: string;
  plan_policy_version: string;
  policy_version: string;
  review: {
    status: ReviewStatus;
    reviewer_user_id: string;
    reviewed_at: string | null;
    note: string;
    plan_fingerprint: string;
  };
  blockers: VideoBlocker[];
  readiness: Record<string, unknown>;
  estimate: VideoEstimate;
  artifact: VideoJobArtifact | null;
  has_video: boolean;
  video_url: string;
  attempts: number;
  created_at: string;
  updated_at: string;
  approved_at: string | null;
  closed_at: string | null;
}

export interface VideoStageState {
  stage: string;
  ready: boolean;
  reason_key: string;
}

export interface VideoCapabilities {
  policy_version: string;
  checked_at: string | null;
  stages: VideoStageState[];
  narration: { configured: boolean; approved: boolean; provider: string; reason_key: string } | null;
  visuals: { configured: boolean; approved: boolean; provider: string; reason_key: string } | null;
  assembly: {
    available: boolean;
    missing: string[];
    /**
     * Reason key when FFmpeg is present but this build may not encode (GPL,
     * nonfree, no permitted encoder pair, or unidentifiable). Empty when the
     * build is usable. "available" alone would be a half-truth: the binary is
     * installed and still cannot produce a file.
     */
    codec_blocked?: string;
  } | null;
  limits: Record<string, number>;
  rights: { require_verified: boolean; states: RightsState[] };
  cost: { priced: boolean; currency: string; per_job_max: number | null; reason_key: string };
  text_to_video?: { configured: boolean; approved: boolean; provider: string } | null;
  text_to_video_used: boolean;
  /** True when narration, stills and assembly are all configured and approved. */
  lesson_ready?: boolean;
  /** True: a text-to-video render is one grounded scene, never a narrated lesson. */
  clip_only?: boolean;
  script_ready: boolean;
  video_generation_ready: boolean;
  /** True when a single-scene clip can still be rendered as a fallback. */
  clip_fallback_available?: boolean;
}

export class LearningVideoError extends Error {
  status: number;
  code: string;
  blockers: VideoBlocker[];

  constructor(
    message: string,
    status: number,
    code = "",
    blockers: VideoBlocker[] = [],
  ) {
    super(message);
    this.name = "LearningVideoError";
    this.status = status;
    this.code = code;
    this.blockers = blockers;
  }
}

type Detail = { code?: unknown; message?: unknown; blockers?: unknown };

function readDetail(value: unknown): Detail | null {
  if (typeof value !== "object" || value === null || !("detail" in value)) return null;
  const detail = (value as { detail: unknown }).detail;
  if (typeof detail === "string") return { message: detail };
  if (Array.isArray(detail)) {
    const first = detail.find((entry) => typeof entry === "object" && entry !== null) as
      | { msg?: unknown }
      | undefined;
    return typeof first?.msg === "string" ? { message: first.msg } : null;
  }
  return typeof detail === "object" && detail !== null ? (detail as Detail) : null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(apiUrl(path), init);
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = readDetail(data);
    throw new LearningVideoError(
      typeof detail?.message === "string" ? detail.message : "Request failed",
      res.status,
      typeof detail?.code === "string" ? detail.code : "",
      Array.isArray(detail?.blockers) ? (detail.blockers as VideoBlocker[]) : [],
    );
  }
  return data as T;
}

function jsonBody(value: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
  };
}

export async function fetchLessons(): Promise<LessonSummary[]> {
  const data = await request<{ lessons: LessonSummary[] }>("/api/learning-video/lessons");
  return data.lessons;
}

export function fetchCapabilities(): Promise<VideoCapabilities> {
  return request<VideoCapabilities>("/api/learning-video/capabilities");
}

export async function fetchJobs(limit = 20): Promise<VideoJob[]> {
  const data = await request<{ jobs: VideoJob[] }>(
    `/api/learning-video/jobs?limit=${encodeURIComponent(String(limit))}`,
  );
  return data.jobs;
}

export async function fetchJob(jobId: string): Promise<VideoJob> {
  const data = await request<{ job: VideoJob }>(
    `/api/learning-video/jobs/${encodeURIComponent(jobId)}`,
  );
  return data.job;
}

export interface CreateJobResult {
  job: VideoJob;
  deduplicated: boolean;
  blockers: VideoBlocker[];
  estimate?: VideoEstimate;
}

export function createJob(pathId: string): Promise<CreateJobResult> {
  return request<CreateJobResult>("/api/learning-video/jobs", jsonBody({ path_id: pathId }));
}

export async function approveJob(jobId: string, note = ""): Promise<VideoJob> {
  const data = await request<{ job: VideoJob }>(
    `/api/learning-video/jobs/${encodeURIComponent(jobId)}/approve`,
    jsonBody({ note }),
  );
  return data.job;
}

export async function rejectJob(jobId: string, note = ""): Promise<VideoJob> {
  const data = await request<{ job: VideoJob }>(
    `/api/learning-video/jobs/${encodeURIComponent(jobId)}/reject`,
    jsonBody({ note }),
  );
  return data.job;
}

export interface GenerateResult {
  job: VideoJob;
  blocked: boolean;
  started: boolean;
  blockers?: VideoBlocker[];
}

export function generateJob(jobId: string): Promise<GenerateResult> {
  return request<GenerateResult>(
    `/api/learning-video/jobs/${encodeURIComponent(jobId)}/generate`,
    { method: "POST" },
  );
}

export async function cancelJob(jobId: string): Promise<VideoJob> {
  const data = await request<{ job: VideoJob }>(
    `/api/learning-video/jobs/${encodeURIComponent(jobId)}/cancel`,
    { method: "POST" },
  );
  return data.job;
}

export async function deleteJob(jobId: string): Promise<void> {
  await request<{ ok: boolean }>(`/api/learning-video/jobs/${encodeURIComponent(jobId)}`, {
    method: "DELETE",
  });
}

/** Playback URL for a validated artifact. The server re-checks ownership. */
export function videoUrl(jobId: string, download = false): string {
  const suffix = download ? "?download=true" : "";
  return apiUrl(`/api/learning-video/jobs/${encodeURIComponent(jobId)}/video${suffix}`);
}
