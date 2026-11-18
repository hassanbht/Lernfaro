import { apiFetch, apiUrl } from '@/lib/api'

const ROOT = '/api/course-factory'

export interface CourseSource {
  kb_ref: string
  document_key: string
  title: string
  source_digest: string
  page_count: number
  pinned_at: number
}

export interface Evidence {
  id: string
  kb_ref: string
  document_key: string
  page: number
  quote: string
  verified: boolean
  problem: string
}

export interface OutlineConcept {
  id: string
  name: string
  evidence_ids: string[]
}

export interface OutlineObjective {
  id: string
  text: string
  concept_ids: string[]
  evidence_ids: string[]
}

export type PrerequisiteStatus = 'suggested' | 'accepted' | 'rejected'

export interface Prerequisite {
  id: string
  prerequisite_concept_id: string
  dependent_concept_id: string
  rationale: string
  basis: 'source_sequence' | 'model_suggestion' | 'owner_edited'
  status: PrerequisiteStatus
  evidence_ids: string[]
}

export interface OutlineModule {
  id: string
  title: string
  order: number
  purpose: string
  objectives: OutlineObjective[]
  concepts: OutlineConcept[]
  evidence_ids: string[]
}

export interface CourseOutline {
  title: string
  description: string
  level: string
  modules: OutlineModule[]
  prerequisites: Prerequisite[]
}

export interface LessonBlock {
  id: string
  heading: string
  body: string
  evidence_ids: string[]
}

export interface LessonWarning {
  code: string
  detail: string
}

export type LessonState =
  | 'draft'
  | 'needs_review'
  | 'approved'
  | 'rejected'
  | 'stale'
  | 'superseded'
  | 'unresolved'

export interface Lesson {
  id: string
  module_id: string
  title: string
  state: LessonState
  objectives: string[]
  blocks: LessonBlock[]
  key_concepts: string[]
  summary: string
  review_prompts: string[]
  warnings: LessonWarning[]
  approved_at: number
  superseded_at: number
  superseded_reason: string
}

export interface CourseRevision {
  number: number
  state: string
  language: string
  outline: CourseOutline
  lessons: Lesson[]
  evidence: Evidence[]
  created_at: number
  approved_at: number
  published_at: number
  status_reason: string
  /** The structure revision this revision was built and approved against. */
  structure_revision: number
  /** Which chunks supplied the outline and each lesson. Ids only, never text. */
  evidence_packs: EvidencePackRecord[]
}

export interface GenerationJob {
  id: string
  course_id: string
  revision: number
  kind: 'outline' | 'lessons'
  state: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted'
  stage: string
  error_code: string
  created_at: number
  updated_at: number
  finished_at: number
}

export type PageState = 'pending' | 'extracted' | 'blank' | 'no_text' | 'failed'

export interface PageCounts {
  extracted: number
  blank: number
  no_text: number
  failed: number
  pending: number
}

/** What happened to every page of one pinned document. Counts only, no text. */
export interface DocumentSummary {
  kb_ref: string
  document_key: string
  source_digest: string
  page_count: number
  counts: PageCounts
  complete: boolean
  readable_pages: number
  readable_ratio: number
  unreadable_pages: number[]
  unreadable_count: number
  batches: number
}

export type SectionDetection = 'bookmark' | 'toc' | 'heading' | 'page_sequence'
export type SectionReview = 'detected' | 'reviewed' | 'excluded'

/** One part of the book, in PDF pages, with the evidence that found it. */
export interface BookSection {
  id: string
  parent_id: string
  title: string
  level: number
  start_page: number
  end_page: number
  detection: SectionDetection
  confidence: 'high' | 'low'
  review: SectionReview
  structure_revision: number
  kb_ref: string
  document_key: string
}

export interface StructureSummary {
  sections: BookSection[]
  unclassified_pages: number[]
  page_count: number
}

export interface CoverageReport {
  processing: {
    documents: Record<string, DocumentSummary & { readable_ratio: number }>
    page_count: number
    accounted: number
    complete: boolean
    ratio: number
  }
  educational: {
    sections_considered: number
    sections_covered: number
    sections_excluded: number
    ratio: number
    covered_section_ids: string[]
    sections_without_evidence: string[]
  }
  /** Stored chunk sets, per source version. Separate from pages and citations. */
  chunks: {
    sources: Record<
      string,
      {
        known: boolean
        chunker_version?: number
        expected?: number
        persisted?: number
        complete?: boolean
        sections_with_chunks?: number
        sections_without_chunks?: number
        section_ids_without_chunks?: string[]
      }
    >
    complete: boolean
  }
  /** Whether each selected section can supply evidence at all. */
  retrieval: {
    selected_sections: number
    searchable_sections: number
    sections_without_chunks: number
    section_ids_without_chunks: string[]
    ratio: number
  }
  /** Per-section representation, computed from verified citations. */
  representation: {
    section_id: string
    document_key: string
    title: string
    start_page: number
    end_page: number
    state: 'represented' | 'not_represented'
    has_chunks: boolean
  }[]
}

export interface Course {
  id: string
  title: string
  state: string
  sources: CourseSource[]
  /** Per-source page accounting; empty until extraction has started. */
  documents: DocumentSummary[]
  structure: StructureSummary
  structure_state: 'none' | 'detected' | 'needs_review' | 'approved'
  structure_revision: number
  /** Processing and educational coverage are separate numbers on purpose. */
  coverage: CoverageReport
  current_revision: number
  published_revision: number
  revision: CourseRevision
  published: CourseRevision | null
  has_unpublished_changes: boolean
  jobs: GenerationJob[]
  allowed_actions: string[]
  /** Drafts kept for reference after an outline change; never learner-visible. */
  superseded_lessons: number
  pending_evidence_problems: { id: string; page: number; problem: string }[]
  created_at: number
  updated_at: number
  version: number
}

export interface LearnerCitation {
  id: string
  document: string
  source: string
  page: number
  quote: string
}

export interface LearnerModule {
  id: string
  title: string
  order: number
  purpose: string
  objectives: string[]
  lesson: {
    id: string
    title: string
    summary: string
    blocks: { id: string; heading: string; body: string; citations: string[] }[]
    key_concepts: string[]
    review_prompts: string[]
  }
  citations: LearnerCitation[]
}

export interface PublishedCourse {
  id: string
  title: string
  description: string
  level: string
  language: string
  published_at: number
  modules: LearnerModule[]
}

/** One durable record of what retrieval supplied to one generation request. */
export interface EvidencePackRecord {
  id: string
  module_id: string
  chunk_ids: string[]
  section_ids: string[]
  sections_without_evidence: string[]
  sources: { kb_ref: string; document_key: string; source_digest: string; title: string }[]
  chars: number
  pages: number
  reduced: boolean
  omitted_chunks: number
  created_at: number
}

/** One citation resolved to its document, section, page and stored chunks. */
export interface EvidenceCitation {
  block_id: string
  evidence_id: string
  document: string
  source_title: string
  page: number
  quote: string
  verified: boolean
  problem: string
  section_id: string
  chunk_ids: string[]
}

export interface LessonEvidence {
  lesson_id: string
  module_id: string
  title: string
  state: string
  citations: EvidenceCitation[]
  pack: EvidencePackRecord | null
  sources: { kb_ref: string; document_key: string; title: string; digest: string }[]
}

export type SourceStatus = 'ready' | 'preparing' | 'unreadable'

/**
 * One candidate document, with an explicit readiness state.
 *
 * `status` is the whole answer, and it is reported rather than inferred: a
 * document that is still being registered arrives as `preparing` with a reason
 * code instead of disappearing from the list. `indexing` is the knowledge
 * base's own index state and is deliberately separate - a failed embedding run
 * does not make the pages unreadable here, and is not shown as success either.
 */
export interface SourceOption {
  kb_ref: string
  kb_name: string
  document_key: string
  title: string
  page_count: number
  status: SourceStatus
  reason: string
  indexing: string
}

export interface UnavailableKnowledgeBase {
  kb_ref: string
  kb_name: string
  reason: string
  indexing?: string
}

export interface SourceOptions {
  sources: SourceOption[]
  unavailable_knowledge_bases: UnavailableKnowledgeBase[]
  ready: number
  preparing: number
}

/** The cheap readiness probe polled while a document is still arriving. */
export interface PendingSources {
  pdf_count: number
  unavailable_knowledge_bases: UnavailableKnowledgeBase[]
}

export interface GenerationStatus {
  enabled: boolean
  reason: string
  provider: string
  model: string
  languages: string[]
  test_provider: boolean
}

export class CourseFactoryError extends Error {
  constructor(
    message: string,
    public status: number,
    public code = ''
  ) {
    super(message)
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(apiUrl(`${ROOT}${path}`), { cache: 'no-store', ...init })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    const detail = body?.detail
    const code = typeof detail === 'object' && detail ? String(detail.code || '') : ''
    const message =
      typeof detail === 'string'
        ? detail
        : typeof detail === 'object' && detail && detail.message
          ? String(detail.message)
          : `Request failed: ${response.status}`
    throw new CourseFactoryError(message, response.status, code)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

const json = (body: unknown, method = 'POST'): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const generationStatus = () => request<GenerationStatus>('/status')
export const sourceOptions = () => request<SourceOptions>('/sources')

/**
 * Manifest-only readiness probe: no digest, no PDF parse.
 *
 * Polled with a bounded number of attempts; it is never the source of truth for
 * whether a document can be used, only for whether anything changed.
 */
export const pendingSources = () => request<PendingSources>('/sources/pending')
export const listCourses = () => request<{ courses: Course[]; count: number }>('/courses')
export const getCourse = (id: string) => request<Course>(`/courses/${encodeURIComponent(id)}`)
export const deleteCourse = (id: string) =>
  request<void>(`/courses/${encodeURIComponent(id)}`, { method: 'DELETE' })

export const createCourse = (body: {
  kb_ref: string
  document_key: string
  title?: string
  language?: string
  level?: string
  /** Further documents chosen at the same time; pinned before anything is written. */
  sources?: { kb_ref: string; document_key: string }[]
}) => request<Course>('/courses', json(body))

export const generateOutline = (id: string, body: { request_id: string; language?: string; guidance?: string }) =>
  request<Course & { job: GenerationJob }>(`/courses/${encodeURIComponent(id)}/outline/generate`, json(body))

export const updateOutline = (
  id: string,
  body: {
    title?: string
    description?: string
    level?: string
    modules?: unknown[]
    prerequisites?: unknown[]
  }
) => request<Course>(`/courses/${encodeURIComponent(id)}/outline`, json(body, 'PATCH'))

export const approveOutline = (id: string) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/outline/approve`, json({}))

export const generateLessons = (id: string, body: { request_id: string; module_ids?: string[] }) =>
  request<Course & { job: GenerationJob }>(`/courses/${encodeURIComponent(id)}/lessons/generate`, json(body))

export const updateLesson = (
  id: string,
  lessonId: string,
  body: { title?: string; summary?: string; review_prompts?: string[]; blocks?: unknown[] }
) => request<Course>(`/courses/${encodeURIComponent(id)}/lessons/${encodeURIComponent(lessonId)}`, json(body, 'PATCH'))

export const approveLesson = (id: string, lessonId: string) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/lessons/${encodeURIComponent(lessonId)}/approve`, json({}))

export const rejectLesson = (id: string, lessonId: string) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/lessons/${encodeURIComponent(lessonId)}/reject`, json({}))

export const extractPages = (id: string, body: { request_id?: string; max_batches?: number } = {}) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/extract`, json(body))

export const detectBookStructure = (id: string, force = false) =>
  request<Course>(
    `/courses/${encodeURIComponent(id)}/structure/detect${force ? '?force=true' : ''}`,
    json({})
  )

export const updateBookStructure = (id: string, sections: Partial<BookSection>[]) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/structure`, json({ sections }, 'PATCH'))

export const approveBookStructure = (id: string) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/structure/approve`, json({}))

export const discardSupersededLessons = (id: string) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/lessons/discard-superseded`, json({}))

export const publishCourse = (id: string) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/publish`, json({}))

export const reviseCourse = (id: string) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/revise`, json({}))

export const learnerCourse = (id: string) =>
  request<PublishedCourse>(`/courses/${encodeURIComponent(id)}/learner`)

/** Store this source version's chunk set. Idempotent, so retrying is safe. */
export const persistSourceChunks = (id: string) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/chunks`, json({}))

/** Add one more authorized PDF; each document keeps its own page numbers. */
export const addCourseSource = (id: string, body: { kb_ref: string; document_key: string }) =>
  request<Course>(`/courses/${encodeURIComponent(id)}/sources`, json(body))

/**
 * Detach a document from a draft course.
 *
 * The knowledge-base PDF is not touched: this says the course no longer teaches
 * from it, not that the learner no longer owns it.
 */
export const removeCourseSource = (id: string, documentKey: string) =>
  request<Course>(
    `/courses/${encodeURIComponent(id)}/sources/${encodeURIComponent(documentKey)}`,
    { method: 'DELETE' }
  )

/** Which document, page and chunk each citation of this lesson came from. */
export const lessonEvidence = (id: string, lessonId: string) =>
  request<LessonEvidence>(
    `/courses/${encodeURIComponent(id)}/lessons/${encodeURIComponent(lessonId)}/evidence`
  )

export interface StartLearningResult {
  status: string
  path_id: string
  created: boolean
  source_course_id: string
  source_course_revision: number
}

export const startCourseLearning = (id: string, body: { revision_id?: number } = {}) =>
  request<StartLearningResult>(`/courses/${encodeURIComponent(id)}/learning-path`, json(body))

/**
 * What one objective's fate would be in a proposed course-revision update.
 * `retained` keeps the learner's state, `reset` starts the objective over,
 * `unresolved` means the server could not decide and refuses to guess.
 */
export type RevisionUpdateOutcome = 'retained' | 'reset' | 'added' | 'removed' | 'unresolved'

export interface PlannedObjective {
  outcome: RevisionUpdateOutcome
  objective_id: string
  previous_objective_id: string
  name: string
  previous_name: string
  module_id: string
  module_title: string
  previous_module_id: string
  course_module_id: string
  course_concept_id: string
  note: string
}

export interface RevisionUpdatePlan {
  path_id: string
  course_id: string
  from_revision: number
  to_revision: number
  policy_version: string
  state: 'current' | 'update_available' | 'update_blocked'
  base_revision: number
  objectives: PlannedObjective[]
  counts: Record<string, number>
  blockers: string[]
  preview_token: string
}

export interface RevisionUpdateResult {
  status: string
  applied: boolean
  reason: string
  path_id: string
  source_course_revision: number
  path_revision: number
}

/** Read-only: nothing is created, graded or written by a preview. */
export const previewRevisionUpdate = (id: string) =>
  request<{ status: string; plan: RevisionUpdatePlan }>(
    `/courses/${encodeURIComponent(id)}/learning-path/revision-update`
  )

/** Applies a reviewed preview. The server recomputes the plan and its token. */
export const confirmRevisionUpdate = (id: string, body: { target_revision: number; preview_token: string; update_id: string }) =>
  request<RevisionUpdateResult>(
    `/courses/${encodeURIComponent(id)}/learning-path/revision-update`,
    json(body)
  )

/** Whether practice generation is enabled here, and by which provider. */
export interface CoursePracticeStatus {
  enabled: boolean
  reason: string
  provider: string
  model: string
  languages: string[]
  test_provider: boolean
}

/**
 * The real state of one concept's practice, derived from persisted entities.
 * `published` means an item pinned to the *current* revision exists; a draft is
 * never coverage, and an item from an older revision needs review.
 */
export type PracticeReadinessState =
  | 'no_practice'
  | 'no_evidence'
  | 'ambiguous'
  | 'draft_pending'
  | 'draft_rejected'
  | 'published'
  | 'needs_revision_review'

export interface PracticeUnit {
  module_id: string
  module_title: string
  concept_id: string
  concept_name: string
  objective_texts: string[]
  knowledge_point_id: string
  evidence_count: number
  published_count: number
  stale_count: number
  draft_count: number
  state: PracticeReadinessState
}

export interface PracticeReadiness {
  course_id: string
  course_revision: number
  path_id: string
  path_exists: boolean
  total_concepts: number
  with_published: number
  awaiting_review: number
  without_evidence: number
  ambiguous: number
  needs_revision_review: number
  counts: Record<string, number>
  units: PracticeUnit[]
}

/** A generated draft, with the proposed key: the creator is the reviewer. */
export interface CoursePracticeDraft {
  draft_id: string
  batch_id: string
  objective_id: string
  language: string
  prompt: string
  options: { text: string; correct: boolean }[]
  explanation: string
  hints: string[]
  difficulty: string
  evidence: { page: number; quote: string; status: string; document: string }[]
  source: { kind: string; document: string; pages: number[] }
  course_context: Record<string, unknown>
  status: string
  source_status: string
  edited: boolean
  approved_item_id: string
  revision: number
  generation: { provider_id: string; model_id: string; test_provider: boolean }
  created_at: number
  updated_at: number
}

export const coursePracticeStatus = (id: string) =>
  request<CoursePracticeStatus>(`/courses/${encodeURIComponent(id)}/practice/status`)
export const coursePracticeReadiness = (id: string) =>
  request<PracticeReadiness>(`/courses/${encodeURIComponent(id)}/practice/readiness`)
export const listCoursePracticeDrafts = (id: string, includeClosed = false) =>
  request<{ path_id: string; drafts: CoursePracticeDraft[] }>(
    `/courses/${encodeURIComponent(id)}/practice/drafts${includeClosed ? '?include_closed=true' : ''}`
  )

/** Draft practice for one published concept. Nothing becomes learner-visible. */
export const generateCoursePractice = (
  id: string,
  body: { module_id: string; concept_id: string; language: string; count?: number; request_id: string }
) => request<{ path_id: string; drafts: CoursePracticeDraft[] }>(
  `/courses/${encodeURIComponent(id)}/practice/drafts`,
  json(body)
)

export const updateCoursePracticeDraft = (
  id: string,
  draftId: string,
  body: {
    revision: number
    objective_id: string
    prompt: string
    options: { text: string; correct: boolean }[]
    explanation: string
    hints: string[]
    difficulty: string
    evidence: { page: number; quote: string }[]
  }
) =>
  request<{ draft: CoursePracticeDraft }>(
    `/courses/${encodeURIComponent(id)}/practice/drafts/${encodeURIComponent(draftId)}`,
    json(body, 'PATCH')
  )

export const approveCoursePracticeDraft = (id: string, draftId: string) =>
  request<{ draft: CoursePracticeDraft; item_id: string }>(
    `/courses/${encodeURIComponent(id)}/practice/drafts/${encodeURIComponent(draftId)}/approve`,
    json({})
  )

export const rejectCoursePracticeDraft = (id: string, draftId: string) =>
  request<{ draft: CoursePracticeDraft }>(
    `/courses/${encodeURIComponent(id)}/practice/drafts/${encodeURIComponent(draftId)}/reject`,
    json({})
  )

/** A request id the server can treat as idempotent across a double click. */
export function newRequestId(prefix: string): string {
  const random = globalThis.crypto?.randomUUID?.()
  return random ? `${prefix}-${random}` : `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2)}`
}
