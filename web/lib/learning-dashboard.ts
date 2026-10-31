import { scopedUrl } from "@/lib/workspace-scope";
import type { Book } from '@/lib/book-types'
import type { MasteryTopic } from '@/lib/learning-api'
import type { ReadingWorkspace } from '@/lib/reading-workspace-api'
import type { SessionSummary } from '@/lib/session-api'
import { bookRoute, masteryTopicRoute, readingCollectionRoute } from '@/lib/learning-routes'
import { sessionRoute } from '@/lib/mastery-session'

export type LearningKind = 'books' | 'mastery' | 'reading' | 'watching'
export type Located<T> = T & { content_workspace_id?: string; content_workspace_name?: string }
export interface LearningSources {
  books: Located<Book>[]
  mastery: Located<MasteryTopic>[]
  reading: Located<ReadingWorkspace>[]
  watching: SessionSummary[]
}
export interface LearningActivity {
  key: string
  kind: LearningKind
  title: string
  href: string
  updatedAt: number
  workspaceName?: string
  progress?: number
  /**
   * Reading only: how many of the collection's readable materials have a saved
   * position, and how many are readable at all. Both counts come from the same
   * server projection the library's rows use, so the hub summary can never
   * disagree with the rows behind it.
   */
  startedMaterials?: number
  readyMaterials?: number
}
/**
 * Whether the hub should fetch right now.
 *
 * The first load always runs: a page can be born hidden — opened in a
 * background tab, or restored by a browser that fires no visibility change for
 * it — and it still has exactly one chance to load before anyone sees it.
 * Polling, focus and visibility refreshes are what may wait until the tab is
 * actually visible.
 */
export function shouldRefreshLearningIndex(state: {
  initial: boolean
  busy: boolean
  hidden: boolean
}): boolean {
  if (state.busy) return false
  return state.initial || !state.hidden
}

export function isWatchingSession(session: SessionSummary): boolean {
  return (
    session.preferences?.workspace_mode === 'immersive_watching' ||
    session.preferences?.capability === 'immersive_watching'
  )
}
/** Every activity across the surfaces, newest first. Archived paths are not work in progress. */
function allLearningActivity(sources: LearningSources): LearningActivity[] {
  return [
    ...sources.books.map(book => ({
      key: `book:${book.content_workspace_id || ""}:${book.id}`,
      kind: 'books' as const,
      title: book.title,
      href: scopedUrl(bookRoute(book.id, null, ""), book.content_workspace_id || ""),
      updatedAt: book.updated_at,
      workspaceName: book.content_workspace_name,
      progress: (book.reading?.percent ?? 0) / 100,
    })),
    ...sources.mastery
      .filter(topic => topic.metadata.status === 'active')
      .map(topic => ({
        key: `topic:${topic.content_workspace_id || ""}:${topic.path_id}`,
        kind: 'mastery' as const,
        title: topic.name || topic.metadata.goal,
        href: scopedUrl(masteryTopicRoute(topic.path_id, ""), topic.content_workspace_id || ""),
        updatedAt: topic.updated_at,
        workspaceName: topic.content_workspace_name,
        progress: topic.map.counts.total ? topic.map.counts.mastered / topic.map.counts.total : 0,
      })),
    ...sources.reading.map(workspace => ({
      key: `reading:${workspace.content_workspace_id || ""}:${workspace.workspace_id}`,
      kind: 'reading' as const,
      title: workspace.title,
      href: scopedUrl(readingCollectionRoute(workspace.workspace_id, ""), workspace.content_workspace_id || ""),
      updatedAt: workspace.updated_at,
      workspaceName: workspace.content_workspace_name,
      // A collection is not one document: the server weights each material by
      // its own length, and answers `null` until one has been opened. Undefined
      // keeps the card from drawing a ring it cannot justify.
      progress: workspace.reading_progress?.percent ?? undefined,
      startedMaterials: workspace.reading_progress?.materials_opened,
      readyMaterials: workspace.reading_progress?.materials_ready,
    })),
    ...sources.watching.filter(isWatchingSession).map(session => ({
      key: `session:${session.session_id}`,
      kind: 'watching' as const,
      title: session.title,
      href: sessionRoute(session),
      updatedAt: session.updated_at,
    })),
  ].sort((a, b) => b.updatedAt - a.updatedAt || a.key.localeCompare(b.key))
}
export function recentLearningActivity(sources: LearningSources): LearningActivity[] {
  return allLearningActivity(sources).slice(0, 6)
}
/**
 * The counts behind the hub's reading summary: "2 of 3 started".
 *
 * A collection has no percentage of its own — the ring is length-weighted — so
 * the honest second line is how many materials the learner actually opened out
 * of the ones that can be read right now. Materials still processing, failed,
 * or of unknown length are not readable, so they are not in the denominator;
 * the numerator is clamped against it because a stale payload must never claim
 * more started materials than the collection holds.
 *
 * `null` means the server sent no counts at all (an older payload, or a
 * collection that could not be measured), which draws no summary rather than
 * a confident "0 of 0".
 */
export function readingStartCounts(
  activity: Pick<LearningActivity, 'startedMaterials' | 'readyMaterials'>
): { started: number; ready: number } | null {
  const ready = Math.max(0, Math.trunc(activity.readyMaterials ?? NaN))
  if (!Number.isFinite(ready)) return null
  const started = Math.min(ready, Math.max(0, Math.trunc(activity.startedMaterials ?? 0)))
  return { started, ready }
}
/**
 * What each surface holds right now: how much, and the one piece of it the
 * learner touched last. The hub's surface cards lead with that title, so a
 * surface they already use names their own work rather than a bare count.
 */
export function learningSurfaceStats(
  sources: LearningSources
): Record<LearningKind, { count: number; latest?: LearningActivity }> {
  const stats: Record<LearningKind, { count: number; latest?: LearningActivity }> = {
    books: { count: 0 },
    mastery: { count: 0 },
    reading: { count: 0 },
    watching: { count: 0 },
  }
  // Sorted newest first, so the first activity seen for a kind is its latest.
  for (const activity of allLearningActivity(sources)) {
    const stat = stats[activity.kind]
    stat.count += 1
    stat.latest ??= activity
  }
  return stats
}
export function learningTodos(sources: LearningSources) {
  return {
    reviews: sources.mastery.filter(
      topic => topic.metadata.status === 'active' && topic.reviews.some(review => review.due)
    ),
    books: sources.books
      .filter(book => book.status === 'paused' || book.status === 'compiling')
      .sort(
        (a, b) =>
          Number(b.status === 'paused') - Number(a.status === 'paused') ||
          b.updated_at - a.updated_at
      ),
  }
}
