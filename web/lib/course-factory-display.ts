/**
 * How Course Factory states are presented.
 *
 * The one rule this file exists to enforce: a draft must never look like
 * published learning material. Every state maps to a tone, and the tones are
 * ordered so that only `published` reads as finished. Labels are translation
 * keys — nothing here is rendered raw.
 */

export type CourseTone = 'draft' | 'review' | 'approved' | 'published' | 'error'

const STATE_TONES: Record<string, CourseTone> = {
  created: 'draft',
  outline_generating: 'review',
  outline_needs_review: 'review',
  outline_approved: 'approved',
  lessons_generating: 'review',
  lessons_needs_review: 'review',
  ready_for_publication: 'approved',
  published: 'published',
  stale: 'error',
  failed: 'error',
}

const STATE_LABELS: Record<string, string> = {
  created: 'Draft — no outline yet',
  outline_generating: 'Proposing an outline',
  outline_needs_review: 'Outline needs your review',
  outline_approved: 'Outline approved — lessons not drafted',
  lessons_generating: 'Drafting lessons',
  lessons_needs_review: 'Lessons need your review',
  ready_for_publication: 'Every lesson approved — ready to publish',
  published: 'Published',
  stale: 'Source changed — review required',
  failed: 'Generation failed',
}

const LESSON_LABELS: Record<string, string> = {
  draft: 'Draft',
  needs_review: 'Needs review',
  approved: 'Approved',
  rejected: 'Rejected',
  stale: 'Stale',
  // Kept for reference after an outline change; not part of the course.
  superseded: 'From an earlier outline',
}

/**
 * Why a document cannot be used yet, as a translation key.
 *
 * Every code the server can return maps to one sentence; an unknown code falls
 * back to a neutral one rather than echoing a raw identifier at the reader.
 */
const SOURCE_REASONS: Record<string, string> = {
  source_unavailable: 'This document is not available to your account yet.',
  source_unreadable: 'This document cannot be read yet.',
  page_out_of_range: 'This document has no readable pages.',
  quote_too_short: 'The document has too little text on this page.',
  not_registered: 'This document is still being registered.',
  missing: 'Its document folder cannot be read right now.',
  unavailable: 'Its document list cannot be read right now.',
  remote: 'It is hosted remotely, so its documents cannot be listed here.',
  agent: 'It is a connected agent, not a document collection.',
}

export function sourceReasonLabel(reason: string): string {
  return SOURCE_REASONS[reason] ?? 'This document is not ready yet.'
}

/**
 * The index state, phrased so a failure is never mistaken for success.
 *
 * Course Factory reads page text, so a document with a failed index is still
 * usable - and the reader is told exactly that instead of being blocked.
 */
export function indexStateLabel(indexing: string): string {
  switch (indexing) {
    case 'ready':
      return 'Search index ready'
    case 'processing':
      return 'Search index still building'
    case 'needs_reindex':
      return 'Search index needs rebuilding'
    case 'error':
      return 'Search index failed — the pages are still readable here'
    case 'not_configured':
      return 'Source files only — no search index'
    default:
      return 'Search index state unknown'
  }
}

export function courseTone(state: string): CourseTone {
  return STATE_TONES[state] ?? 'draft'
}

export function courseStateLabel(state: string): string {
  return STATE_LABELS[state] ?? state
}

export function lessonStateLabel(state: string): string {
  return LESSON_LABELS[state] ?? state
}

/** Tailwind classes per tone. Semantic tokens only, so light/dark and RTL match. */
export function toneClass(tone: CourseTone): string {
  switch (tone) {
    case 'published':
      return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
    case 'approved':
      return 'border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300'
    case 'review':
      return 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300'
    case 'error':
      return 'border-[var(--destructive)]/30 bg-[var(--destructive)]/10 text-[var(--destructive)]'
    default:
      return 'border-[var(--border)] bg-[var(--muted)]/40 text-[var(--muted-foreground)]'
  }
}

/** A citation may only be shown as support once the server has located it. */
export function citationLabel(verified: boolean): string {
  return verified ? 'Found on the page it names' : 'Could not be found in the source'
}

/**
 * Whether a lesson is safe to show as learner content. Only these appear in the
 * published view, so this predicate is the last line of defence in the UI.
 */
export function isPublishableLesson(state: string): boolean {
  return state === 'approved'
}

export function evidenceById<T extends { id: string }>(evidence: readonly T[]): Map<string, T> {
  return new Map(evidence.map(item => [item.id, item]))
}
