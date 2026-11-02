import { apiFetch, apiUrl } from "@/lib/api";

export interface TutorContext {
  learner_id: string;
  course_id: string;
  revision_id: string;
  module_id?: string | null;
  lesson_id?: string | null;
  objective_ids: string[];
  concept_ids: string[];
  prerequisite_ids: string[];
  mastery_states: Record<string, string>;
  knowledge_gaps: string[];
  recommended_next?: string | null;
  source_refs: Array<Record<string, unknown>>;
  evidence_excerpts: string[];
}

export interface VisualNode {
  id: string;
  label: string;
  kind: string;
  evidence_refs: string[];
}

export interface VisualEdge {
  source: string;
  target: string;
  label: string;
  relation: string;
}

export interface VisualSpec {
  visual_type: string;
  title: string;
  description: string;
  nodes: VisualNode[];
  edges: VisualEdge[];
  steps: string[];
  columns: string[];
  rows: string[][];
  accessibility_text: string;
}

export interface ProviderStatus {
  available: boolean;
  status: string;
  reason: string;
  provider_dependent_features_blocked: boolean;
  provider_independent_features_available: boolean;
}

export class TutorError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "TutorError";
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(apiUrl(path), init);
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const detail =
      typeof data === "object" && data !== null && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : "Request failed";
    throw new TutorError(detail, res.status);
  }
  return data as T;
}

export function fetchProviderStatus(): Promise<ProviderStatus> {
  return request<ProviderStatus>("/api/tutor/provider-status");
}

export function postContext(body: Partial<TutorContext> & { course_id: string; revision_id: string }): Promise<{ context: TutorContext }> {
  return request<{ context: TutorContext }>("/api/tutor/context", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function postVisual(body: Record<string, unknown>): Promise<{ visual: VisualSpec }> {
  return request<{ visual: VisualSpec }>("/api/tutor/visual", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}
