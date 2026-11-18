import { apiFetch, apiUrl } from "@/lib/api";

/**
 * Client for Adaptive Practice & Review.
 *
 * Every value here is something the server read from the learner's own Mastery
 * Path records. The client never grades, schedules or scores: it renders the
 * question card (which carries no answer key), submits the learner's choice and
 * shows the verified result the server returns.
 */

export type PracticeKind =
  | "due_review"
  | "recommended"
  | "selected"
  | "prerequisite_review";

/**
 * Why an objective can or cannot be practised right now. `needs_question` and
 * `source_changed` both offer the authoring path; `blocked` means a tutor
 * question is waiting on the path.
 */
export type Availability = "ready" | "needs_question" | "source_changed" | "blocked";

export interface PracticeTarget {
  path_id: string;
  path_name: string;
  objective_id: string;
  objective_name: string;
  kind: PracticeKind | "authorable";
  /** Epoch seconds the scheduler says the review became due. */
  due_at: number | null;
  /** False when no verified question exists yet for this objective. */
  practicable: boolean;
  availability: Availability;
}

export interface PracticeOverview {
  rules_version: string;
  due_count: number;
  due: PracticeTarget[];
  /** Open objectives where the learner can add a question (never the queue itself). */
  authorable: PracticeTarget[];
  recommended: PracticeTarget | null;
  resumable: { path_id: string; session_id: string } | null;
  blocked_paths: string[];
  unavailable: string[];
}

export interface PracticeQuestionCard {
  question_id: string;
  prompt: string;
  question_type: string;
  objective: { id: string; name: string };
  difficulty: string;
  attempt: number;
  options: { label: string; body: string }[];
}

export interface PracticeGrounding {
  status: "source_verified" | "no_source_scope";
  sources: { document: string; page: string }[];
}

/** A cited PDF page. The link and preview exist only once the answer is graded. */
export interface PracticeCitation {
  status: "available" | "changed" | "unavailable";
  document?: string;
  page?: number;
  page_label?: string;
  /** True when the learner's excerpt was found on the cited page at authoring time. */
  quote_matched?: boolean;
  url?: string;
  preview_url?: string;
}

export interface PracticeHints {
  /** How many hints exist; their text is served only on request. */
  available: number;
  revealed: string[];
}

export interface HintResult {
  level: number;
  text: string;
  revealed: string[];
  remaining: number;
}

export type PracticeOutcome = "correct" | "incorrect" | "ungraded";

export interface PracticeFeedback {
  outcome: PracticeOutcome;
  replayed: boolean;
  hints_used: number;
  learner_label: string;
  learner_body: string;
  correct_label: string;
  correct_body: string;
  explanation: string;
  next_step: "continue" | "reviewThenRetry" | "retry";
  mastery: {
    value: number | null;
    threshold: number | null;
    verified_mastered: boolean;
    attempts: number;
    strength: "supported" | "limited";
  };
  review: { next_review_at: number | null; review_count: number };
}

export interface PracticeSession {
  session_id: string;
  path_id: string;
  path_name: string;
  objective: { id: string; name: string };
  status: "awaiting_answer" | "graded";
  question: PracticeQuestionCard;
  grounding: PracticeGrounding;
  /** A learner-authored (or learner-approved AI draft) question is never presented as verified. */
  origin: "learner_authored" | "learner_approved_ai_draft" | "mastery_path";
  citation: PracticeCitation | null;
  hints: PracticeHints;
  // Present when the session was just planned, absent when it is resumed.
  kind?: PracticeKind;
  reason?: { key: string; params: Record<string, string> };
  difficulty?: { requested: string; reason_key: string; applied: string };
  interleaved?: boolean;
  evidence?: { attempts: number; strength: "supported" | "limited" };
  resumed?: boolean;
  feedback?: PracticeFeedback;
}

export type EmptyReason =
  | "nothingToPractice"
  | "noQuestionYet"
  | "dueWithoutQuestion"
  | "sourceChanged"
  | "pendingElsewhere";

export interface StartResult {
  session: PracticeSession | null;
  empty_reason?: EmptyReason;
  due_count?: number;
}

export interface PracticeObjectiveRef {
  id: string;
  name: string;
}

export class PracticeError extends Error {
  status: number;
  /** Stable machine code (e.g. `need_one_correct`); the UI localizes it. */
  code: string;
  field: string;
  /**
   * The objective the server says already has an unfinished question, and the
   * objective this request selected. Both are the authenticated learner's own
   * and are present only on conflict responses that can disclose them safely.
   */
  activeObjective: PracticeObjectiveRef | null;
  selectedObjective: PracticeObjectiveRef | null;

  constructor(
    message: string,
    status: number,
    code = "",
    field = "",
    activeObjective: PracticeObjectiveRef | null = null,
    selectedObjective: PracticeObjectiveRef | null = null,
  ) {
    super(message);
    this.name = "PracticeError";
    this.status = status;
    this.code = code;
    this.field = field;
    this.activeObjective = activeObjective;
    this.selectedObjective = selectedObjective;
  }
}

interface ErrorDetail {
  message: string;
  code: string;
  field: string;
  activeObjective: PracticeObjectiveRef | null;
  selectedObjective: PracticeObjectiveRef | null;
}

function objectiveRef(value: unknown): PracticeObjectiveRef | null {
  if (typeof value !== "object" || value === null) return null;
  const record = value as Record<string, unknown>;
  const id = typeof record.id === "string" ? record.id : "";
  const name = typeof record.name === "string" ? record.name : "";
  if (!id && !name) return null;
  return { id, name };
}

function extractDetail(value: unknown): ErrorDetail | null {
  if (typeof value !== "object" || value === null || !("detail" in value)) return null;
  const detail = (value as { detail: unknown }).detail;
  if (typeof detail === "string")
    return {
      message: detail,
      code: "",
      field: "",
      activeObjective: null,
      selectedObjective: null,
    };
  if (typeof detail === "object" && detail !== null) {
    const record = detail as Record<string, unknown>;
    return {
      message: typeof record.message === "string" ? record.message : "Request failed",
      code: typeof record.code === "string" ? record.code : "",
      field: typeof record.field === "string" ? record.field : "",
      activeObjective: objectiveRef(record.active_objective),
      selectedObjective: objectiveRef(record.selected_objective),
    };
  }
  return null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(apiUrl(`/api/mastery-paths/practice${path}`), init);
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = extractDetail(data);
    throw new PracticeError(
      detail?.message ?? "Request failed",
      res.status,
      detail?.code ?? "",
      detail?.field ?? "",
      detail?.activeObjective ?? null,
      detail?.selectedObjective ?? null,
    );
  }
  return data as T;
}

function post<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function fetchPracticeOverview(): Promise<PracticeOverview> {
  return request<PracticeOverview>("/overview");
}

export interface StartPracticeInput {
  path_id?: string;
  objective_id?: string;
  previous_path_id?: string;
  previous_session_id?: string;
}

export function startPractice(input: StartPracticeInput = {}): Promise<StartResult> {
  return post<StartResult>("/start", input);
}

export function submitPracticeAnswer(
  session: Pick<PracticeSession, "path_id" | "session_id">,
  answer: string,
): Promise<PracticeSession> {
  return post<PracticeSession>(
    `/sessions/${encodeURIComponent(session.path_id)}/${encodeURIComponent(session.session_id)}/answer`,
    { answer },
  );
}

/**
 * Start a guided practice session from a Visual Tutor element.
 *
 * The server resolves the visual element to a knowledge point in the
 * learner's own path and starts a practice session through the existing
 * adaptive practice path.  The client only supplies the course, revision,
 * objective and the selected visual element; everything else is
 * server-authoritative.
 */
export interface StartTutorPracticeInput {
  course_id: string;
  revision_id: string;
  objective_id: string;
  visual_element_id: string;
  visual_element_type: "concept" | "step" | "entity";
}

export async function startTutorPractice(
  input: StartTutorPracticeInput,
): Promise<StartResult> {
  const res = await apiFetch(apiUrl("/api/tutor/practice/start"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    const detail = extractDetail(data);
    throw new PracticeError(
      detail?.message ?? "Request failed",
      res.status,
      detail?.code ?? "",
      detail?.field ?? "",
      detail?.activeObjective ?? null,
      detail?.selectedObjective ?? null,
    );
  }
  return res.json() as Promise<StartResult>;
}

/**
 * The learner's course practice card inside Chat.
 *
 * `session` is the canonical practice session payload: it carries no answer
 * key before submission, and a graded session only after the server graded an
 * explicit submission. `available` is false when the published revision does
 * not assess the concept through exactly one objective.
 */
export interface ChatPracticeContext {
  course_id: string;
  course_title: string;
  course_revision: number;
  module_id: string;
  module_title: string;
  concept_id: string;
  concept_name: string;
  objective_id: string;
  objective_name: string;
}

export interface ChatPracticeCard {
  context: ChatPracticeContext;
  session: PracticeSession | null;
  available: boolean;
}

export async function fetchChatPracticeCard(input: {
  course_id: string;
  concept_id: string;
}): Promise<ChatPracticeCard> {
  const res = await apiFetch(apiUrl("/api/tutor/practice/chat-card"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    const detail = extractDetail(data);
    throw new PracticeError(
      detail?.message ?? "Request failed",
      res.status,
      detail?.code ?? "",
      detail?.field ?? "",
    );
  }
  return res.json() as Promise<ChatPracticeCard>;
}

export interface AttachChatPracticeCardInput {
  session_id: string;
  course_id: string;
  concept_id: string;
  request_id?: string;
}

export interface AttachChatPracticeCardResult {
  card_id: string;
  session_id: string;
  created: boolean;
  context: ChatPracticeContext;
  available: boolean;
}

/**
 * Attach a server-originated course_practice card to a Chat session.
 *
 * Every identity is resolved server-side; the client only names the session,
 * course and concept. Idempotent on (session_id, path_id, item_id).
 */
export async function attachChatPracticeCard(
  input: AttachChatPracticeCardInput,
): Promise<AttachChatPracticeCardResult> {
  const res = await apiFetch(apiUrl("/api/tutor/practice/chat-card/attach"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    const detail = extractDetail(data);
    throw new PracticeError(
      detail?.message ?? "Request failed",
      res.status,
      detail?.code ?? "",
      detail?.field ?? "",
    );
  }
  return res.json() as Promise<AttachChatPracticeCardResult>;
}

export function requestPracticeHint(
  session: Pick<PracticeSession, "path_id" | "session_id">,
  level: number,
): Promise<HintResult> {
  return post<HintResult>(
    `/sessions/${encodeURIComponent(session.path_id)}/${encodeURIComponent(session.session_id)}/hint`,
    { level },
  );
}

export interface AuthorSourceInput {
  kb_ref: string;
  document_key: string;
  /** 1-based physical page. */
  page: number;
  /** Optional excerpt the server must find on that page. */
  quote?: string;
}

export interface AuthorInput {
  path_id: string;
  objective_id: string;
  prompt: string;
  options: { text: string; correct: boolean }[];
  explanation: string;
  hints: string[];
  difficulty?: "easy" | "medium" | "hard" | null;
  source?: AuthorSourceInput | null;
}

/** Management view of an authored question: never its key, explanation or hints. */
export interface PracticeItemSummary {
  item_id: string;
  objective_id: string;
  prompt: string;
  option_count: number;
  hint_count: number;
  difficulty: string;
  origin: "learner_authored" | "learner_approved_ai_draft";
  status: "published" | "retired";
  citation: PracticeCitation | null;
  created_at: number;
}

export async function authorPracticeItem(input: AuthorInput): Promise<PracticeItemSummary> {
  const data = await post<{ item: PracticeItemSummary }>("/items", input);
  return data.item;
}

export async function listPracticeItems(
  pathId: string,
  objectiveId = "",
): Promise<PracticeItemSummary[]> {
  const query = new URLSearchParams({ path_id: pathId });
  if (objectiveId) query.set("objective_id", objectiveId);
  const data = await request<{ items: PracticeItemSummary[] }>(`/items?${query.toString()}`);
  return data.items;
}

export async function retirePracticeItem(pathId: string, itemId: string): Promise<void> {
  await request<{ status: string }>(
    `/items/${encodeURIComponent(pathId)}/${encodeURIComponent(itemId)}`,
    { method: "DELETE" },
  );
}

// --------------------------------------------------------------------------
// AI question drafts: generated on request, reviewed and approved by the learner
// --------------------------------------------------------------------------

export interface DraftingStatus {
  enabled: boolean;
  /** Why drafting is off (e.g. `provider_not_approved`); empty when enabled. */
  reason: string;
  provider: string;
  model: string;
  languages: string[];
  /** True for the deterministic test generator: drafts prove the flow, not quality. */
  test_provider: boolean;
  max_questions: number;
  max_pages: number;
  /** Request and storage limits the server enforces (absent on older servers). */
  limits?: DraftingLimits;
}

export interface DraftingLimits {
  max_questions: number;
  max_pages: number;
  max_source_chars: number;
  max_output_tokens: number;
  timeout_seconds: number;
  hourly_requests: number;
  daily_requests: number;
  max_open_drafts: number;
  review_days: number;
}

export interface DraftObjective {
  path_id: string;
  path_name: string;
  objective_id: string;
  objective_name: string;
}

export type DraftSourceInput =
  | { kind: "pdf_pages"; kb_ref: string; document_key: string; pages: number[]; focus?: string }
  | { kind: "notebook_block"; doc_id: string; block_id: string; focus?: string };

export interface DraftEvidence extends PracticeCitation {
  /** The exact excerpt the server found on the cited page. */
  quote: string;
}

export type DraftStatus = "needs_review" | "approved" | "rejected" | "stale_source" | "expired";

export interface QuestionDraft {
  draft_id: string;
  batch_id: string;
  objective_id: string;
  language: string;
  prompt: string;
  options: { text: string; correct: boolean }[];
  explanation: string;
  hints: string[];
  difficulty: string;
  evidence: DraftEvidence[];
  source: {
    kind: string;
    document: string;
    pages: number[];
    notebook: { doc_id?: string; block_id?: string };
  };
  status: DraftStatus;
  source_status: "" | "available" | "changed" | "unavailable";
  edited: boolean;
  approved_item_id: string;
  revision: number;
  generation: {
    provider_id: string;
    model_id: string;
    test_provider: boolean;
    prompt_version: string;
    schema_version: string;
    generated_at: number;
  };
  created_at: number;
  updated_at: number;
}

export interface DraftBatch {
  batch_id: string;
  status: "completed" | "generation_failed";
  error_code: string;
  draft_ids: string[];
  generation: {
    validation?: {
      proposed: number;
      accepted: number;
      rejected: { index: number; code: string }[];
    };
  };
}

export interface GenerateDraftsInput {
  path_id: string;
  objective_id: string;
  language: string;
  count: number;
  /** Client-generated; resending the same id returns the same drafts. */
  request_id: string;
  source: DraftSourceInput;
}

export interface DraftUpdateInput {
  revision: number;
  objective_id: string;
  prompt: string;
  options: { text: string; correct: boolean }[];
  explanation: string;
  hints: string[];
  difficulty: string | null;
  evidence: { page: number; quote: string }[];
}

export function fetchDraftingStatus(): Promise<DraftingStatus> {
  return request<DraftingStatus>("/drafting/status");
}

export async function fetchDraftObjectives(): Promise<DraftObjective[]> {
  return (await request<{ objectives: DraftObjective[] }>("/drafting/objectives")).objectives;
}

export function generateDrafts(
  input: GenerateDraftsInput,
  signal?: AbortSignal,
): Promise<{ batch: DraftBatch; drafts: QuestionDraft[]; replayed: boolean }> {
  return request("/drafts/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
    signal,
  });
}

export async function listDrafts(pathId: string): Promise<QuestionDraft[]> {
  const query = new URLSearchParams({ path_id: pathId });
  return (await request<{ drafts: QuestionDraft[] }>(`/drafts?${query.toString()}`)).drafts;
}

function draftUrl(pathId: string, draftId: string): string {
  return `/drafts/${encodeURIComponent(pathId)}/${encodeURIComponent(draftId)}`;
}

export async function updateDraft(
  pathId: string,
  draftId: string,
  input: DraftUpdateInput,
): Promise<QuestionDraft> {
  const data = await request<{ draft: QuestionDraft }>(draftUrl(pathId, draftId), {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  return data.draft;
}

export function approveDraft(
  pathId: string,
  draftId: string,
  revision: number,
): Promise<{ draft: QuestionDraft; item_id: string }> {
  return post(`${draftUrl(pathId, draftId)}/approve`, { revision });
}

export async function rejectDraft(pathId: string, draftId: string): Promise<QuestionDraft> {
  return (await post<{ draft: QuestionDraft }>(`${draftUrl(pathId, draftId)}/reject`, {})).draft;
}

export async function deleteDraft(pathId: string, draftId: string): Promise<void> {
  await request<{ status: string }>(draftUrl(pathId, draftId), { method: "DELETE" });
}
