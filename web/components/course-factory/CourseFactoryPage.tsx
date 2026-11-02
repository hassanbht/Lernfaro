'use client'

import { useCallback, useEffect, useState } from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import { BookMarked, Loader2, Plus, RefreshCw } from 'lucide-react'
import { LearningErrorState, LearningShell } from '@/components/learning/LearningShell'
import { pageGridClass } from '@/components/layout/FeaturePage'
import {
  createCourse,
  generationStatus,
  listCourses,
  pendingSources,
  sourceOptions,
  type Course,
  type GenerationStatus,
  type SourceOption,
  type SourceOptions,
  type UnavailableKnowledgeBase,
} from '@/lib/course-factory-api'
import {
  courseStateLabel,
  courseTone,
  indexStateLabel,
  sourceReasonLabel,
  toneClass,
} from '@/lib/course-factory-display'

const LANGUAGES = ['en', 'de', 'de-AT', 'fr', 'fa-IR', 'pl', 'uk', 'zh']

/**
 * Readiness polling budget.
 *
 * A document that has just been uploaded is registered and parsed by the upload
 * pipeline, which takes a moment. Instead of sleeping an arbitrary amount once,
 * the page polls a manifest-only probe with a hard attempt ceiling and then
 * stops and offers an explicit retry - no endless polling, no fixed sleep, and
 * never a list that silently looks empty.
 */
const MAX_POLLS = 8
const POLL_INTERVAL_MS = 1200

/** Mirrors MAX_SOURCES on the server; the server is the authority, this is copy. */
const MAX_SOURCES = 4

/** A document is identified by its knowledge base and its key, never by title. */
function sourceKey(source: Pick<SourceOption, 'kb_ref' | 'document_key'>): string {
  return `${source.kb_ref}\u0000${source.document_key}`
}

/** Summarize the source documents a course was built from.
 *
 * A single-source course names its document. A multi-source course names the
 * first and counts the rest, so the learner does not see a multi-book course
 * described as if it came from only the first PDF (Finding 39).
 */
function sourceSummary(sources: { title: string }[]): string {
  if (!sources.length) return ''
  if (sources.length === 1) return sources[0].title
  return `${sources[0].title} + ${sources.length - 1} more`
}

/** Course Factory home: what you have, and one way to start something new. */
export function CourseFactoryPage() {
  const { t } = useTranslation()
  const [courses, setCourses] = useState<Course[]>([])
  const [status, setStatus] = useState<GenerationStatus | null>(null)
  const [options, setOptions] = useState<SourceOptions | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [creating, setCreating] = useState(false)
  const [polls, setPolls] = useState(0)
  const [pollingStopped, setPollingStopped] = useState(false)

  const refresh = useCallback(async () => {
    setLoading(true)
    try {
      const [list, generation, sources] = await Promise.all([
        listCourses(),
        generationStatus(),
        sourceOptions(),
      ])
      setCourses(list.courses)
      setStatus(generation)
      setOptions(sources)
      setError('')
      return sources
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      return null
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const sources = options?.sources ?? []
  const ready = sources.filter(source => source.status === 'ready')
  const preparing = sources.filter(source => source.status === 'preparing')
  const unreadable = sources.filter(source => source.status === 'unreadable')
  const unavailable = options?.unavailable_knowledge_bases ?? []
  // A list that is empty while a document or a knowledge base is still arriving
  // is not an empty list, and must never be presented as one.
  const waiting = preparing.length > 0 || (ready.length === 0 && unavailable.length > 0)

  useEffect(() => {
    if (!waiting || loading || pollingStopped) return
    let cancelled = false
    let attempt = 0
    let timer: ReturnType<typeof setTimeout> | undefined

    const tick = async () => {
      attempt += 1
      setPolls(attempt)
      const next = await refresh()
      if (cancelled) return
      const stillWaiting =
        !!next &&
        (next.sources.some(source => source.status === 'preparing') ||
          (next.sources.every(source => source.status !== 'ready') &&
            next.unavailable_knowledge_bases.length > 0))
      if (!stillWaiting) return
      if (attempt >= MAX_POLLS) {
        setPollingStopped(true)
        return
      }
      timer = setTimeout(() => void tick(), POLL_INTERVAL_MS)
    }

    timer = setTimeout(() => void tick(), POLL_INTERVAL_MS)
    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
    }
  }, [waiting, loading, pollingStopped, refresh])

  const checkAgain = () => {
    setPollingStopped(false)
    setPolls(0)
    void refresh()
  }

  return (
    <LearningShell
      title={t('Course Factory')}
      subtitle={t(
        'Turn a document you can already read into a reviewable course. Nothing is published until you approve it.'
      )}
      action={
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm hover:bg-[var(--muted)]/60 disabled:opacity-40"
        >
          <RefreshCw size={14} />
          {t('Refresh')}
        </button>
      }
    >
      {status && !status.enabled && (
        <div
          role="status"
          className="mb-6 rounded-xl border border-[var(--border)] bg-[var(--muted)]/40 p-4 text-sm"
        >
          <p className="font-medium">{t('Course generation is not enabled in this deployment.')}</p>
          <p className="mt-1 text-[var(--muted-foreground)]">
            {status.reason === 'provider_not_approved'
              ? t(
                  'No generation provider has been approved for the Course Factory. You can still create a course record, but no outline can be proposed and nothing can be approved without source citations.'
                )
              : t('The configured generator is not available ({{reason}}).', {
                  reason: status.reason,
                })}
          </p>
        </div>
      )}
      {status?.test_provider && (
        <div
          role="status"
          className="mb-6 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm"
        >
          {t(
            'This deployment is using the deterministic test generator. It exercises the workflow with quotations taken from your own document; it says nothing about teaching quality.'
          )}
        </div>
      )}

      {error && <LearningErrorState message={error} onRetry={() => void refresh()} />}

      <section
        aria-labelledby="course-factory-new"
        aria-busy={loading || Boolean(creating)}
        className="rounded-xl border border-[var(--border)] p-4"
      >
        <h2 id="course-factory-new" className="flex items-center gap-2 text-[13.5px] font-semibold">
          <Plus size={16} /> {t('New course from a document')}
        </h2>

        {/* Readiness is announced, not implied: a screen reader hears the same
            thing the spinner is saying. */}
        <div aria-live="polite" className="mt-2 grid gap-2 text-sm">
          {loading && !options && (
            <p role="status" className="text-[var(--muted-foreground)]">
              {t('Reading your knowledge bases…')}
            </p>
          )}

          {preparing.length > 0 && (
            <p role="status" className="flex items-start gap-2 text-[var(--muted-foreground)]">
              <Loader2 size={15} className="mt-0.5 shrink-0 animate-spin" />
              {pollingStopped
                ? t('{{count}} document is still being prepared. Check again in a moment.', {
                    count: preparing.length,
                  })
                : t(
                    '{{count}} document is still being prepared. Reading its pages can take a few seconds.',
                    { count: preparing.length }
                  )}
            </p>
          )}

          {preparing.map(source => (
            <p key={`${source.kb_ref}:${source.document_key}`} className="text-xs">
              <span className="font-medium">{source.title}</span>
              <span className="text-[var(--muted-foreground)]">
                {' · '}
                {t(sourceReasonLabel(source.reason))}
              </span>
            </p>
          ))}

          {unreadable.length > 0 && (
            <div className="rounded-lg border border-[var(--destructive)]/30 bg-[var(--destructive)]/10 p-2 text-xs">
              <p className="font-medium">
                {t('{{count}} document cannot be read here.', { count: unreadable.length })}
              </p>
              <ul className="mt-1 grid gap-0.5">
                {unreadable.map(source => (
                  <li key={`${source.kb_ref}:${source.document_key}`}>
                    {source.title} · {t(sourceReasonLabel(source.reason))}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {ready.length === 0 && unavailable.length > 0 && (
            <p role="status" className="text-[var(--muted-foreground)]">
              {t(
                'A knowledge base is not ready to be listed yet, so this is not an empty library. It may still be finishing its first upload.'
              )}
            </p>
          )}
        </div>

        {ready.length > 0 ? (
          <CreateCoursePanel
            sources={ready}
            languages={status?.languages?.length ? status.languages : LANGUAGES}
            busy={creating}
            onCreate={async body => {
              setCreating(true)
              try {
                const course = await createCourse(body)
                window.location.assign(`/course-factory/${encodeURIComponent(course.id)}`)
              } catch (err) {
                setError(err instanceof Error ? err.message : String(err))
                setCreating(false)
              }
            }}
          />
        ) : (
          <div className="mt-3 text-sm text-[var(--muted-foreground)]">
            {preparing.length === 0 && unreadable.length === 0 && unavailable.length === 0 && (
              <p>
                {t(
                  'No readable PDF was found in your knowledge bases. Add a PDF to a knowledge base first — Course Factory only uses documents you can already open.'
                )}
              </p>
            )}
            {(preparing.length > 0 || unavailable.length > 0) && (
              <button
                type="button"
                onClick={checkAgain}
                disabled={loading}
                className="mt-1 inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm text-[var(--foreground)] hover:bg-[var(--muted)]/60 disabled:opacity-40"
              >
                <RefreshCw size={14} />
                {pollingStopped
                  ? t('Check again')
                  : polls > 0
                    ? t('Checking again… ({{done}}/{{max}})', { done: polls, max: MAX_POLLS })
                    : t('Check again')}
              </button>
            )}
          </div>
        )}
      </section>

      <section aria-labelledby="course-factory-list" className="mt-10">
        <h2 id="course-factory-list" className="mb-3 text-[13.5px] font-semibold">
          {t('Your courses')}
        </h2>
        {loading && courses.length === 0 ? (
          <p role="status" className="text-sm text-[var(--muted-foreground)]">
            {t('Loading…')}
          </p>
        ) : courses.length === 0 ? (
          <p className="rounded-xl border border-dashed border-[var(--border)] px-4 py-8 text-center text-sm text-[var(--muted-foreground)]">
            {t('No courses yet. Choose a source above to start one.')}
          </p>
        ) : (
          <div className={pageGridClass(2)}>
            {courses.map(course => (
              <Link
                key={course.id}
                href={`/course-factory/${encodeURIComponent(course.id)}`}
                className="group flex flex-col gap-2 rounded-xl border border-[var(--border)] p-4 transition-colors hover:bg-[var(--muted)]/40"
              >
                <span className="flex items-start gap-2">
                  <BookMarked size={18} className="mt-0.5 shrink-0 text-[var(--muted-foreground)]" />
                  <span className="min-w-0 flex-1 text-sm font-medium">{course.title}</span>
                </span>
                <span
                  className={`w-fit rounded-full border px-2 py-0.5 text-[11px] ${toneClass(courseTone(course.state))}`}
                >
                  {t(courseStateLabel(course.state))}
                </span>
                <span className="text-xs text-[var(--muted-foreground)]">
                  {t('{{modules}} modules · {{lessons}} lesson drafts from {{source}}', {
                    modules: course.revision.outline.modules.length,
                    lessons: course.revision.lessons.length,
                    source: sourceSummary(course.sources),
                  })}
                </span>
                {course.published_revision > 0 && (
                  <span className="text-xs text-[var(--muted-foreground)]">
                    {t('Revision {{number}} is published.', { number: course.published_revision })}
                  </span>
                )}
              </Link>
            ))}
          </div>
        )}
      </section>
    </LearningShell>
  )
}

function CreateCoursePanel({
  sources,
  languages,
  busy,
  onCreate,
}: {
  sources: SourceOption[]
  languages: string[]
  busy: boolean
  onCreate: (body: {
    kb_ref: string
    document_key: string
    title?: string
    language?: string
    level?: string
    sources?: { kb_ref: string; document_key: string }[]
  }) => Promise<void>
}) {
  const { t } = useTranslation()
  const [selected, setSelected] = useState<string[]>([])
  const [title, setTitle] = useState('')
  const [level, setLevel] = useState('')
  const [language, setLanguage] = useState('en')

  const chosen = sources.filter(source => selected.includes(sourceKey(source)))
  const atLimit = selected.length >= MAX_SOURCES

  const toggle = (source: SourceOption) => {
    const key = sourceKey(source)
    setSelected(current =>
      current.includes(key)
        ? current.filter(item => item !== key)
        : current.length >= MAX_SOURCES
          ? current
          : [...current, key]
    )
  }

  return (
    <div className="mt-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <fieldset className="text-xs sm:col-span-2">
          <legend className="mb-1 block text-[var(--muted-foreground)]">
            {t('Source documents')}
          </legend>
          {/* Every page number a citation names belongs to one of these rows, so
              which documents are selected is shown as a list, not carried
              invisibly in a single dropdown value. */}
          <ul className="grid gap-1.5">
            {sources.map(source => {
              const key = sourceKey(source)
              const checked = selected.includes(key)
              return (
                <li key={key}>
                  <label className="flex items-start gap-2 rounded-lg border border-[var(--border)] px-2 py-1.5">
                    <input
                      type="checkbox"
                      className="mt-0.5"
                      checked={checked}
                      disabled={!checked && atLimit}
                      onChange={() => toggle(source)}
                    />
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{source.title}</span>
                      <span className="block text-[var(--muted-foreground)]">
                        {t('{{count}} pages', { count: source.page_count })}
                        {source.indexing !== 'ready' ? ` · ${t(indexStateLabel(source.indexing))}` : ''}
                      </span>
                    </span>
                  </label>
                </li>
              )
            })}
          </ul>
          <p aria-live="polite" className="mt-1 text-[var(--muted-foreground)]">
            {t('{{count}} of {{max}} selected', { count: selected.length, max: MAX_SOURCES })}
            {atLimit ? ` · ${t('A course can combine at most {{max}} documents.', { max: MAX_SOURCES })}` : ''}
          </p>
        </fieldset>
        <label className="text-xs">
          <span className="mb-1 block text-[var(--muted-foreground)]">{t('Course title')}</span>
          <input
            className="h-9 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 text-sm"
            value={title}
            onChange={event => setTitle(event.target.value)}
            placeholder={chosen[0]?.title ?? t('Optional')}
          />
        </label>
        <label className="text-xs">
          <span className="mb-1 block text-[var(--muted-foreground)]">{t('Intended level')}</span>
          <input
            className="h-9 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 text-sm"
            value={level}
            onChange={event => setLevel(event.target.value)}
            placeholder={t('Only if you want to state it')}
          />
        </label>
        <label className="text-xs">
          <span className="mb-1 block text-[var(--muted-foreground)]">{t('Language')}</span>
          <select
            className="dt-select h-9 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 text-sm"
            value={language}
            onChange={event => setLanguage(event.target.value)}
          >
            {languages.map(code => (
              <option key={code} value={code}>
                {code}
              </option>
            ))}
          </select>
        </label>
      </div>
      {/* The index state is shown, not assumed: a document whose search index
          failed is still readable page by page, and the reader is told so. */}
      {chosen.some(source => source.indexing !== 'ready') && (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">
          {t('A document whose search index is not ready is still read page by page here.')}
        </p>
      )}
      <button
        type="button"
        disabled={!chosen.length || busy}
        onClick={() => {
          if (!chosen.length) return
          void onCreate({
            kb_ref: chosen[0].kb_ref,
            document_key: chosen[0].document_key,
            title: title.trim(),
            language,
            level: level.trim(),
            sources: chosen.slice(1).map(source => ({
              kb_ref: source.kb_ref,
              document_key: source.document_key,
            })),
          })
        }}
        className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-sm font-medium text-[var(--background)] disabled:opacity-40"
      >
        {busy && <Loader2 size={14} className="animate-spin" />}
        {t('Create course')}
      </button>
    </div>
  )
}
