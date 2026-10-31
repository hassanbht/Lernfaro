import assert from 'node:assert/strict'
import test from 'node:test'
import {
  learningSurfaceStats,
  readingStartCounts,
  recentLearningActivity,
  learningTodos,
  isWatchingSession,
  shouldRefreshLearningIndex,
  type LearningSources,
} from '../lib/learning-dashboard'
import type { MasteryTopic } from '../lib/learning-api'
import type { Book } from '../lib/book-types'
import type { SessionSummary } from '../lib/session-api'

const topic = (status: 'active' | 'archived', due: boolean) =>
  ({
    path_id: status,
    name: 'Home',
    metadata: { status, goal: 'Home' },
    updated_at: 80,
    map: { counts: { mastered: 1, total: 2 } },
    reviews: [{ due }],
  }) as MasteryTopic
const sources: LearningSources = {
  books: [
    {
      id: 'b',
      title: 'Settings',
      updated_at: 60,
      status: 'paused',
      metadata: { pause_reason: 'provider' },
    },
    { id: 'c', title: 'c', updated_at: 100, status: 'compiling', metadata: {} },
    { id: 'd', title: 'd', updated_at: 10, status: 'ready', metadata: {} },
  ] as Book[],
  mastery: [topic('active', true), topic('archived', true)],
  reading: [
    {
      workspace_id: 'r',
      title: 'Memory',
      updated_at: 70,
      created_at: 1,
      description: '',
      tabs: [],
      active_material_id: null,
    },
  ],
  watching: [
    {
      session_id: 's',
      title: 'Home',
      updated_at: 90,
      preferences: { workspace_mode: 'immersive_watching' },
    },
    {
      session_id: 's2',
      title: 'legacy',
      updated_at: 30,
      preferences: { capability: 'immersive_watching' },
    },
  ] as SessionSummary[],
}

test('recent learning mixes four sources by epoch seconds and keeps six', () => {
  const recent = recentLearningActivity(sources)
  assert.deepEqual(
    recent.map(item => item.updatedAt),
    [100, 90, 80, 70, 60, 30]
  )
  assert.equal(recent[1].href, '/learning/watching/s?dt_workspace=')
  assert.equal(recent[2].title, 'Home')
  assert.equal(recent[2].progress, 0.5)
  assert.equal(recent[3].title, 'Memory')
  assert.equal(recent[4].title, 'Settings')
})

test('the hub always loads once, even in a tab that starts hidden', () => {
  // A page can be born hidden — restored in a background tab, or opened by a
  // browser that fires no visibility change for it. Skipping the first fetch
  // left the hub on its skeleton until the reader focused the window.
  assert.equal(shouldRefreshLearningIndex({ initial: true, busy: false, hidden: true }), true)
  assert.equal(shouldRefreshLearningIndex({ initial: true, busy: false, hidden: false }), true)
  // Later refreshes are still skipped while unseen, and never overlap.
  assert.equal(shouldRefreshLearningIndex({ initial: false, busy: false, hidden: true }), false)
  assert.equal(shouldRefreshLearningIndex({ initial: false, busy: false, hidden: false }), true)
  assert.equal(shouldRefreshLearningIndex({ initial: true, busy: true, hidden: false }), false)
})

test('todos contain due active topics and paused or compiling books only', () => {
  const todos = learningTodos(sources)
  assert.deepEqual(
    todos.reviews.map(item => item.path_id),
    ['active']
  )
  assert.deepEqual(
    todos.books.map(item => item.id),
    ['b', 'c']
  )
  assert.equal(learningTodos({ ...sources, mastery: [topic('active', false)] }).reviews.length, 0)
})

test('watching accepts legacy preferences without claiming ordinary chats', () => {
  assert.equal(isWatchingSession(sources.watching[1]), true)
  assert.equal(isWatchingSession({ preferences: { capability: 'chat' } } as SessionSummary), false)
})

test('a reading card shows the collection progress the server derived', () => {
  const readingWith = (progress: unknown) =>
    ({
      ...sources,
      reading: [
        {
          ...sources.reading[0],
          reading_progress: progress,
        } as LearningSources['reading'][number],
      ],
      // Older rows would otherwise win the newest-first sort.
      books: [],
      mastery: [],
      watching: [],
    }) as LearningSources

  const opened = recentLearningActivity(
    readingWith({
      percent: 0.8,
      units_read: 4,
      unit_count: 5,
      materials_opened: 1,
      materials_ready: 2,
      last_read_at: 70,
    })
  )
  assert.equal(opened[0].progress, 0.8)

  // Nothing opened: the server answers null rather than "0% read", and the
  // card must not draw a ring it cannot justify.
  const untouched = recentLearningActivity(
    readingWith({
      percent: null,
      units_read: 0,
      unit_count: 12,
      materials_opened: 0,
      materials_ready: 1,
      last_read_at: null,
    })
  )
  assert.equal(untouched[0].progress, undefined)

  // A payload from before the field existed behaves the same way.
  assert.equal(recentLearningActivity(readingWith(undefined))[0].progress, undefined)
})

test('a reading card carries the counts behind its summary line', () => {
  const readingWith = (progress: unknown) =>
    ({
      ...sources,
      reading: [{ ...sources.reading[0], reading_progress: progress } as LearningSources['reading'][number]],
      books: [],
      mastery: [],
      watching: [],
    }) as LearningSources

  const partial = recentLearningActivity(
    readingWith({
      percent: 0.4,
      units_read: 8,
      unit_count: 20,
      materials_opened: 2,
      materials_ready: 3,
      last_read_at: 70,
    })
  )
  assert.deepEqual(readingStartCounts(partial[0]), { started: 2, ready: 3 })

  // Nothing opened yet: a true "0 of 3", never a percentage.
  const untouched = recentLearningActivity(
    readingWith({
      percent: null,
      units_read: 0,
      unit_count: 0,
      materials_opened: 0,
      materials_ready: 3,
      last_read_at: null,
    })
  )
  assert.equal(untouched[0].progress, undefined)
  assert.deepEqual(readingStartCounts(untouched[0]), { started: 0, ready: 3 })

  // A payload with no counts at all draws no summary, rather than "0 of 0".
  assert.equal(readingStartCounts(recentLearningActivity(readingWith(undefined))[0]), null)
})

test('the summary counts cannot claim more started than readable, or survive nonsense', () => {
  assert.deepEqual(readingStartCounts({ startedMaterials: 3, readyMaterials: 3 }), {
    started: 3,
    ready: 3,
  })
  assert.deepEqual(readingStartCounts({ startedMaterials: 0, readyMaterials: 0 }), {
    started: 0,
    ready: 0,
  })
  // Stale payload: more opened than the collection now holds readable.
  assert.deepEqual(readingStartCounts({ startedMaterials: 5, readyMaterials: 2 }), {
    started: 2,
    ready: 2,
  })
  // Negative and fractional numbers cannot become a claim either.
  assert.deepEqual(readingStartCounts({ startedMaterials: -1, readyMaterials: 2.7 }), {
    started: 0,
    ready: 2,
  })
  // Unknown denominators are not a measurement.
  assert.equal(readingStartCounts({ startedMaterials: 1 }), null)
  assert.equal(readingStartCounts({ readyMaterials: Number.NaN }), null)
})

test('surface stats count each kind and name the piece of it touched last', () => {
  const stats = learningSurfaceStats(sources)
  assert.deepEqual(
    Object.fromEntries(Object.entries(stats).map(([kind, stat]) => [kind, stat.count])),
    { books: 3, mastery: 1, reading: 1, watching: 2, practice: 0 }
  )
  assert.equal(stats.books.latest?.title, 'c')
  assert.equal(stats.watching.latest?.updatedAt, 90)
  // Archived paths are not work in progress, so they are neither counted nor shown.
  assert.equal(stats.mastery.latest?.href, '/learning/mastery/active?dt_workspace=')
  const empty = learningSurfaceStats({ books: [], mastery: [], reading: [], watching: [] })
  assert.equal(empty.reading.count, 0)
  assert.equal(empty.reading.latest, undefined)
})
