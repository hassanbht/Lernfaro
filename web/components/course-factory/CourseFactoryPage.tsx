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
  sourceOptions,
  type Course,
  type GenerationStatus,
  type SourceOption,
} from '@/lib/course-factory-api'
import { courseStateLabel, courseTone, toneClass } from '@/lib/course-factory-display'

const LANGUAGES = ['en', 'de', 'de-AT', 'fr', 'fa-IR', 'pl', 'uk', 'zh']

/** Course Factory home: what you have, and one way to start something new. */
export function CourseFactoryPage() {
  const { t } = useTranslation()
  const [courses, setCourses] = useState<Course[]>([])
  const [status, setStatus] = useState<GenerationStatus | null>(null)
  const [sources, setSources] = useState<SourceOption[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [creating, setCreating] = useState(false)

  const refresh = useCallback(async () => {
    setLoading(true)
    try {
      const [list, generation, options] = await Promise.all([
        listCourses(),
        generationStatus(),
        sourceOptions().catch(() => ({ sources: [] as SourceOption[] })),
      ])
      setCourses(list.courses)
      setStatus(generation)
      setSources(options.sources)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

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
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm hover:bg-[var(--muted)]/60"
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

      <CreateCoursePanel
        sources={sources}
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

      <section aria-labelledby="course-factory-list" className="mt-10">
        <h2 id="course-factory-list" className="mb-3 text-[13.5px] font-semibold">
          {t('Your courses')}
        </h2>
        {loading ? (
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
                    source: course.sources[0]?.title ?? '',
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
  }) => Promise<void>
}) {
  const { t } = useTranslation()
  const [selected, setSelected] = useState('')
  const [title, setTitle] = useState('')
  const [level, setLevel] = useState('')
  const [language, setLanguage] = useState('en')

  const chosen = sources.find(source => `${source.kb_ref}\u0000${source.document_key}` === selected)

  return (
    <section
      aria-labelledby="course-factory-new"
      className="rounded-xl border border-[var(--border)] p-4"
    >
      <h2 id="course-factory-new" className="flex items-center gap-2 text-[13.5px] font-semibold">
        <Plus size={16} /> {t('New course from a document')}
      </h2>
      {sources.length === 0 ? (
        <p className="mt-2 text-sm text-[var(--muted-foreground)]">
          {t(
            'No readable PDF was found in your knowledge bases. Add a PDF to a knowledge base first — Course Factory only uses documents you can already open.'
          )}
        </p>
      ) : (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="text-xs">
            <span className="mb-1 block text-[var(--muted-foreground)]">{t('Source document')}</span>
            <select
              className="dt-select h-9 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 text-sm"
              value={selected}
              onChange={event => setSelected(event.target.value)}
            >
              <option value="">{t('Choose a PDF')}</option>
              {sources.map(source => (
                <option
                  key={`${source.kb_ref}:${source.document_key}`}
                  value={`${source.kb_ref}\u0000${source.document_key}`}
                >
                  {source.title} · {t('{{count}} pages', { count: source.page_count })}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs">
            <span className="mb-1 block text-[var(--muted-foreground)]">{t('Course title')}</span>
            <input
              className="h-9 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 text-sm"
              value={title}
              onChange={event => setTitle(event.target.value)}
              placeholder={chosen?.title ?? t('Optional')}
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
      )}
      {sources.length > 0 && (
        <button
          type="button"
          disabled={!chosen || busy}
          onClick={() => {
            if (!chosen) return
            void onCreate({
              kb_ref: chosen.kb_ref,
              document_key: chosen.document_key,
              title: title.trim(),
              language,
              level: level.trim(),
            })
          }}
          className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-sm font-medium text-[var(--background)] disabled:opacity-40"
        >
          {busy && <Loader2 size={14} className="animate-spin" />}
          {t('Create course')}
        </button>
      )}
    </section>
  )
}
