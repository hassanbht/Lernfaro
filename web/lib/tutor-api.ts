import { apiFetch, apiUrl } from "@/lib/api";

/**
 * One objective concept as the course authored it.
 *
 * `evidence_refs` are opaque chunk ids the server resolved through retrieval.
 * They are not text: a citation says where a claim came from, never what it
 * says, so no source passage reaches the browser through this field.
 */
export interface TutorConcept {
  id: string;
  name: string;
  evidence_refs: string[];
}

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
  /** The selected objective's own statement from the course revision. */
  objective_text?: string;
  /** The objective's concepts, each with the chunks retrieval found for it. */
  concepts?: TutorConcept[];
  /** Every chunk id retrieval considers evidence for this objective. */
  evidence_refs?: string[];
}

export interface VisualNode {
  id: string;
  label: string;
  kind: string;
  evidence_refs: string[];
  description?: string;
  attributes?: Record<string, unknown>;
  citation?: {
    chunk_id: string;
    document_title: string;
    document_key: string;
    source_digest: string;
    section_title: string;
    page: number | null;
  } | null;
}

export interface VisualEdge {
  source: string;
  target: string;
  label: string;
  relation: string;
}

export interface ComparisonEntity {
  id: string;
  label: string;
  evidence_refs: string[];
  description?: string;
}

export interface ComparisonDimension {
  id: string;
  label: string;
  explanation?: string;
}

export interface Citation {
  chunk_id: string;
  document_title: string;
  document_key: string;
  source_digest: string;
  section_title: string;
  page: number | null;
}

export interface VisualNode {
  id: string;
  label: string;
  kind: string;
  evidence_refs: string[];
  description?: string;
  attributes?: Record<string, unknown>;
  citation?: Citation | null;
}

export interface VisualEdge {
  source: string;
  target: string;
  label: string;
  relation: string;
}

export interface ComparisonEntity {
  id: string;
  label: string;
  evidence_refs: string[];
  description?: string;
}

export interface ComparisonDimension {
  id: string;
  label: string;
  explanation?: string;
}

export interface ComparisonCellValue {
  value: string;
  evidence_refs: string[];
  citation?: Citation | null;
}

export interface ComparisonCell {
  entity_id: string;
  dimension_id: string;
  value: string;
  evidence_refs: string[];
  status?: "supported" | "conflict";
  values?: ComparisonCellValue[];
  citation?: Citation | null;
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
  entities?: ComparisonEntity[];
  dimensions?: ComparisonDimension[];
  cells?: ComparisonCell[];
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

/**
 * The request body for `/context`.
 *
 * It names *what* is being looked at and nothing about the learner: mastery,
 * gaps, sources and evidence are server-resolved, so they are not part of this
 * type and the backend rejects them as unknown fields.
 */
export interface TutorContextRequest {
  course_id: string;
  revision_id: string;
  objective_id?: string;
  lesson_id?: string;
  concept_id?: string;
  interaction_mode?: string;
  question?: string;
}

export function postContext(body: TutorContextRequest): Promise<{ context: TutorContext }> {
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
