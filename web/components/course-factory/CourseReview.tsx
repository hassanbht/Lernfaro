'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useTranslation } from 'react-i18next'
import {
  AlertCircle,
  ArrowLeft,
  Check,
  FileText,
  Loader2,
  Send,
  Sparkles,
  X,
} from 'lucide-react'
import { LearningErrorState, LearningShell } from '@/components/learning/LearningShell'
import { BookStructurePanel } from '@/components/course-factory/BookStructurePanel'
import { LessonEvidence } from '@/components/course-factory/LessonEvidence'
import { CoursePracticePanel } from '@/components/course-factory/CoursePracticePanel'
import {
  addCourseSource,
  approveLesson,
  approveOutline,
  confirmRevisionUpdate,
  CourseFactoryError,
  discardSupersededLessons,
  generateLessons,
  generateOutline,
  getCourse,
  learnerCourse,
  newRequestId,
  previewRevisionUpdate,
  publishCourse,
  rejectLesson,
  removeCourseSource,
  reviseCourse,
  sourceOptions,
  startCourseLearning,
  updateLesson,
  updateOutline,
  type Course,
  type Evidence,
  type LearnerModule,
  type Lesson,
  type OutlineModule,
  type Prerequisite,
  type RevisionUpdateOutcome,
  type RevisionUpdatePlan,
  type SourceOption,
} from '@/lib/course-factory-api'
import {
  courseStateLabel,
  courseTone,
  lessonStateLabel,
  toneClass,
} from '@/lib/course-factory-display'
import { fetchAllProgress } from '@/lib/learning-api'

/** A citation plus the title of the document it was located in. */
type EvidenceItem = Evidence & { label: string }

/**
 * The review surface.
 *
 * Three rules are visible here rather than only enforced in the API: a citation
 * shows its own verification verdict; an approval button exists only when the
 * server says the action is allowed; and the learner preview renders published
 * content from the published revision, never the draft being edited.
 */
export function CourseReview({ courseId }: { courseId: string }) {
  const { t } = useTranslation()
  const router = useRouter()
  const [course, setCourse] = useState<Course | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [published, setPublished] = useState<LearnerModule[] | null>(null)
  const [publicTitle, setPublicTitle] = useState('')
  const [linkedPathId, setLinkedPathId] = useState<string | null>(null)
  const [linkedRevision, setLinkedRevision] = useState<number>(0)
  const [starting, setStarting] = useState(false)
  const [updatePlan, setUpdatePlan] = useState<RevisionUpdatePlan | null>(null)
  const [updateBusy, setUpdateBusy] = useState(false)
  const [updateConfirming, setUpdateConfirming] = useState(false)
  const [updateError, setUpdateError] = useState('')
  const [updateNotice, setUpdateNotice] = useState('')
  // Opening or closing the preview unmounts the button that had keyboard focus,
  // so without these the focus falls back to <body> and the next Tab restarts at
  // the top of the page instead of continuing where the person was.
  const reviewUpdateRef = useRef<HTMLButtonElement | null>(null)
  const updatePanelRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!updatePlan) return
    // Land on "Keep current version", not on the destructive confirm: a stray
    // Enter right after the panel appears must not migrate the path.
    const buttons = updatePanelRef.current?.querySelectorAll<HTMLElement>('button')
    buttons?.[buttons.length - 1]?.focus()
  }, [updatePlan])

  const refresh = useCallback(async () => {
    try {
      const next = await getCourse(courseId)
      setCourse(next)
      setError('')
      if (next.published_revision > 0) {
        const learner = await learnerCourse(courseId).catch(() => null)
        setPublished(learner?.modules ?? null)
        setPublicTitle(learner?.title ?? '')
        // Read-only lookup of an existing learner path; never creates one.
        try {
          const all = await fetchAllProgress()
          const match = all.summaries.find(s => s.source_course_id === courseId)
          setLinkedPathId(match?.book_id ?? null)
          setLinkedRevision(match?.source_course_revision ?? 0)
        } catch {
          setLinkedPathId(null)
          setLinkedRevision(0)
        }
      } else {
        setPublished(null)
        setLinkedPathId(null)
        setLinkedRevision(0)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [courseId])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const run = useCallback(
    async (label: string, action: () => Promise<unknown>) => {
      setBusy(label)
      setError('')
      try {
        await action()
        await refresh()
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err))
      } finally {
        setBusy('')
      }
    },
    [refresh]
  )

  // A revision update is explicit at every step: the learner opens a read-only
  // preview, and nothing about their path changes until they confirm it.
  const openUpdatePreview = useCallback(async () => {
    setUpdateBusy(true)
    setUpdateError('')
    setUpdateNotice('')
    try {
      const result = await previewRevisionUpdate(courseId)
      setUpdatePlan(result.plan)
    } catch (err) {
      setUpdateError(err instanceof Error ? err.message : String(err))
    } finally {
      setUpdateBusy(false)
    }
  }, [courseId])

  const discardUpdatePreview = useCallback(() => {
    setUpdatePlan(null)
    setUpdateError('')
    requestAnimationFrame(() => reviewUpdateRef.current?.focus())
  }, [])

  const confirmUpdate = useCallback(async () => {
    if (!updatePlan || updateConfirming) return
    setUpdateConfirming(true)
    setUpdateError('')
    try {
      const result = await confirmRevisionUpdate(courseId, {
        target_revision: updatePlan.to_revision,
        preview_token: updatePlan.preview_token,
        update_id: newRequestId('revision-update'),
      })
      setUpdatePlan(null)
      setUpdateNotice(
        result.applied
          ? t('Learning path updated to revision {{number}}.', {
              number: result.source_course_revision,
            })
          : t('Your learning path was already on the published revision.')
      )
      // Re-read the path binding so this section shows the new revision.
      await refresh()
    } catch (err) {
      const code = err instanceof CourseFactoryError ? err.code : ''
      const key = revisionUpdateBlockerKey(code)
      setUpdateError(
        key ? t(key) : err instanceof Error ? err.message : String(err)
      )
      // A stale preview cannot be retried: review the update again.
      if (code === 'stale_preview' || code === 'published_revision_changed') {
        setUpdatePlan(null)
      }
    } finally {
      setUpdateConfirming(false)
    }
  }, [courseId, refresh, t, updateConfirming, updatePlan])

  if (!course) {
    return (
      <LearningShell title={t('Course Factory')} subtitle="">
        {error ? <LearningErrorState message={error} onRetry={() => void refresh()} /> : (
          <p role="status" className="text-sm text-[var(--muted-foreground)]">
            {t('Loading…')}
          </p>
        )}
      </LearningShell>
    )
  }

  const revision = course.revision
  const can = (action: string) => course.allowed_actions.includes(action)
  // A citation is shown with the document it came from, because two documents
  // both have a page 7 and a bare page number identifies neither.
  const sourceTitles = new Map(
    course.sources.map(source => [source.document_key, source.title])
  )
  const evidence = new Map<string, EvidenceItem>(
    revision.evidence.map(item => [
      item.id,
      { ...item, label: sourceTitles.get(item.document_key) ?? '' },
    ])
  )

  return (
    <LearningShell
      title={revision.outline.title || course.title}
      subtitle={
        <span className="flex flex-wrap items-center gap-2 text-xs">
          <span className={`rounded-full border px-2 py-0.5 ${toneClass(courseTone(course.state))}`}>
            {t(courseStateLabel(course.state))}
          </span>
          <span>
            {t('Revision {{number}}', { number: revision.number })}
            {course.published_revision
              ? ` · ${t('published revision {{number}}', { number: course.published_revision })}`
              : ` · ${t('nothing published yet')}`}
          </span>
          {course.has_unpublished_changes && (
            <span className="text-[var(--muted-foreground)]">
              {t('Your published course keeps serving the earlier revision.')}
            </span>
          )}
        </span>
      }
      action={
        <Link
          href="/course-factory"
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm hover:bg-[var(--muted)]/60"
        >
          <ArrowLeft size={14} className="rtl:rotate-180" />
          {t('All courses')}
        </Link>
      }
    >
      {error && <LearningErrorState message={error} onRetry={() => void refresh()} />}

      {/* The spinner is not the only way to know something is happening. */}
      <p aria-live="polite" role="status" className="sr-only">
        {busy ? t('Working…') : ''}
      </p>

      <SourcePanel course={course} busy={busy} run={run} can={can} />

      {/* The book comes before the course: what was read, where its chapters
          are, and how much of them the outline actually uses. */}
      <BookStructurePanel
        key={`${course.id}:${course.structure_revision}:${course.documents?.length ?? 0}`}
        course={course}
        busy={busy}
        can={can}
        run={run}
      />

      {revision.status_reason && (
        <p
          role="alert"
          className={`mt-4 flex items-start gap-2 rounded-xl border p-3 text-sm ${toneClass('error')}`}
        >
          <AlertCircle size={16} className="mt-0.5 shrink-0" />
          <span>
            {revision.status_reason === 'source_removed'
              ? t(
                  'A document was removed from this course, so its outline was cleared. Propose a new outline to continue.'
                )
              : revision.state === 'stale'
                ? t(
                    'The source changed or is no longer available, so this revision cannot be approved or published. Its citations no longer match the stored document.'
                  )
                : t('The last generation attempt failed ({{code}}).', {
                    code: revision.status_reason,
                  })}
          </span>
        </p>
      )}

      <ActionBar course={course} busy={busy} run={run} can={can} />

      {revision.outline.modules.length === 0 ? (
        <EmptyOutline course={course} busy={busy} run={run} />
      ) : (
        <>
          <OutlineEditor
            key={`${revision.number}:${revision.state}:${revision.outline.title}:${revision.outline.modules.length}`}
            course={course}
            busy={busy}
            can={can}
            run={run}
            evidence={evidence}
          />
          <LessonsPanel course={course} busy={busy} can={can} run={run} evidence={evidence} />
        </>
      )}

      {course.published_revision > 0 && (
        <section aria-labelledby="start-learning" className="mt-6 rounded-xl border border-[var(--border)] p-4">
          <h2 id="start-learning" className="text-[13.5px] font-semibold">
            {t('Adaptive Learning')}
          </h2>
          {linkedPathId ? (
            <div className="mt-2 grid gap-2">
              <p className="text-xs text-[var(--muted-foreground)]" role="status">
                {linkedRevision === course.published_revision
                  ? t('Your learning path is on the published revision.')
                  : t(
                      'Course updated — your learning path keeps the earlier revision until you review the update.'
                    )}
              </p>
              {updateNotice && (
                <p aria-live="polite" role="status" className="text-xs">
                  {updateNotice}
                </p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <Link
                  href={`/learning/mastery/${encodeURIComponent(linkedPathId)}`}
                  className="inline-flex w-fit items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-sm font-medium text-[var(--background)]"
                >
                  {t('Continue Learning')}
                </Link>
                {linkedRevision !== course.published_revision && !updatePlan && (
                  <button
                    type="button"
                    ref={reviewUpdateRef}
                    onClick={() => void openUpdatePreview()}
                    disabled={updateBusy}
                    aria-busy={updateBusy}
                    className="inline-flex w-fit items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm hover:bg-[var(--muted)]/60 disabled:opacity-40"
                  >
                    {updateBusy ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <Sparkles size={14} />
                    )}
                    {t('Review update')}
                  </button>
                )}
              </div>
              {updateError && !updatePlan && (
                <p role="alert" className={`text-xs ${toneClass('error')}`}>
                  {updateError}
                </p>
              )}
              {updatePlan && (
                <div ref={updatePanelRef}>
                  <RevisionUpdatePreview
                    plan={updatePlan}
                    confirming={updateConfirming}
                    error={updateError}
                    onConfirm={() => void confirmUpdate()}
                    onCancel={discardUpdatePreview}
                  />
                </div>
              )}
            </div>
          ) : (
            <div className="mt-2">
              <button
                type="button"
                disabled={starting || Boolean(busy)}
                onClick={async () => {
                  setStarting(true)
                  setError('')
                  try {
                    const result = await startCourseLearning(courseId)
                    router.push(`/learning/mastery/${encodeURIComponent(result.path_id)}`)
                  } catch (err) {
                    setError(err instanceof Error ? err.message : String(err))
                  } finally {
                    setStarting(false)
                  }
                }}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-sm font-medium text-[var(--background)] disabled:opacity-40"
              >
                {starting ? <Loader2 size={14} className="animate-spin" /> : null}
                {t('Start Learning This Course')}
              </button>
            </div>
          )}
        </section>
      )}

      <CoursePracticePanel courseId={courseId} />

      {published && (
        <section aria-labelledby="published-course" className="mt-10">
          <h2 id="published-course" className="mb-3 text-[13.5px] font-semibold">
            {t('What a learner sees')}
            {publicTitle ? ` · ${publicTitle}` : ''}
          </h2>
          <PublishedPreview modules={published} />
        </section>
      )}

      <JobHistory course={course} />
    </LearningShell>
  )
}

/** How many documents a course may combine. The server enforces this too. */
const MAX_SOURCES = 4

function documentId(source: { kb_ref: string; document_key: string }): string {
  return `${source.kb_ref}\u0000${source.document_key}`
}

function SourcePanel({
  course,
  busy,
  run,
  can,
}: {
  course: Course
  busy: string
  run: (label: string, action: () => Promise<unknown>) => Promise<void>
  can: (action: string) => boolean
}) {
  const { t } = useTranslation()
  const [asking, setAsking] = useState('')
  const [picking, setPicking] = useState(false)
  const [candidates, setCandidates] = useState<SourceOption[] | null>(null)
  const [chosen, setChosen] = useState('')

  // The confirmation replaces the button that opened it, so without this the
  // keyboard focus a person was using falls back to <body> and the next Tab
  // starts again at the top of the page.
  const confirmRef = useRef<HTMLSpanElement | null>(null)
  const removeRefs = useRef<Record<string, HTMLButtonElement | null>>({})

  useEffect(() => {
    if (!asking) return
    // Land on Cancel, not on the destructive action: a stray Enter after the
    // confirm appears must not remove a document.
    const buttons = confirmRef.current?.querySelectorAll<HTMLElement>('button')
    buttons?.[buttons.length - 1]?.focus()
  }, [asking])

  const closeConfirm = (id: string) => {
    setAsking('')
    requestAnimationFrame(() => removeRefs.current[id]?.focus())
  }

  // Loaded on the owner's click rather than on mount: the review page should not
  // read the whole knowledge-base inventory to render a course that may not be
  // editable at all.
  const openPicker = async () => {
    setPicking(value => !value)
    if (candidates !== null) return
    try {
      const options = await sourceOptions()
      const taken = new Set(course.sources.map(documentId))
      setCandidates(
        options.sources.filter(
          source => source.status === 'ready' && !taken.has(documentId(source))
        )
      )
    } catch {
      setCandidates([])
    }
  }

  if (!course.sources.length) return null

  return (
    <section aria-labelledby="course-sources" className="rounded-xl border border-[var(--border)] p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="course-sources" className="flex items-center gap-1.5 text-[13px] font-semibold">
          <FileText size={15} className="text-[var(--muted-foreground)]" />
          {t('Source documents')}
        </h2>
        <span className="text-xs text-[var(--muted-foreground)]">
          {t('{{count}} of {{max}}', { count: course.sources.length, max: MAX_SOURCES })}
        </span>
      </div>

      <ul className="mt-2 grid gap-2">
        {course.sources.map(source => {
          const id = documentId(source)
          const manifest = course.documents.find(
            item => item.kb_ref === source.kb_ref && item.document_key === source.document_key
          )
          return (
            <li key={id} className="rounded-lg border border-[var(--border)] p-2">
              <div className="flex flex-wrap items-center gap-2">
                {/* The title is a label, not an identity: two uploads can share a
                    filename, so the version below is what a citation is checked
                    against. */}
                <span className="min-w-0 flex-1 break-words font-medium">{source.title}</span>
                <span className="text-xs text-[var(--muted-foreground)]">
                  {t('{{count}} pages', { count: source.page_count })} ·{' '}
                  {t('pinned to SHA-256 {{digest}}…', {
                    digest: source.source_digest.slice(0, 12),
                  })}
                </span>
                {can('remove_source') && course.sources.length > 1 && (
                  asking === id ? (
                    <span
                      ref={confirmRef}
                      role="group"
                      aria-label={t('Remove document')}
                      onKeyDown={event => {
                        // A confirmation a keyboard user cannot dismiss is a trap.
                        if (event.key === 'Escape') {
                          event.stopPropagation()
                          closeConfirm(id)
                        }
                      }}
                      className="flex flex-wrap items-center gap-1 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2 py-1"
                    >
                      <span className="text-[11px]">
                        {t(
                          'Removing it keeps the PDF in your knowledge base and clears any outline built from it.'
                        )}
                      </span>
                      <button
                        type="button"
                        disabled={Boolean(busy)}
                        onClick={() => {
                          setAsking('')
                          void run('remove-source', () =>
                            removeCourseSource(course.id, source.document_key)
                          )
                        }}
                        className="rounded bg-[var(--foreground)] px-2 py-0.5 text-[11px] font-medium text-[var(--background)] disabled:opacity-40"
                      >
                        {t('Remove document')}
                      </button>
                      <button
                        type="button"
                        disabled={Boolean(busy)}
                        onClick={() => closeConfirm(id)}
                        className="rounded border border-[var(--border)] px-2 py-0.5 text-[11px] disabled:opacity-40"
                      >
                        {t('Cancel')}
                      </button>
                    </span>
                  ) : (
                    <button
                      ref={element => {
                        removeRefs.current[id] = element
                      }}
                      type="button"
                      disabled={Boolean(busy)}
                      onClick={() => setAsking(id)}
                      className="rounded-md border border-[var(--border)] px-2 py-0.5 text-[11px] disabled:opacity-40"
                    >
                      {t('Remove')}
                    </button>
                  )
                )}
              </div>
              <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                {manifest
                  ? t('{{readable}} of {{pages}} pages readable', {
                      readable: manifest.readable_pages,
                      pages: manifest.page_count,
                    })
                  : t('Pages have not been read yet.')}
                {manifest && manifest.unreadable_count > 0
                  ? ` · ${t('{{count}} pages have no text layer', { count: manifest.unreadable_count })}`
                  : ''}
              </p>
            </li>
          )
        })}
      </ul>

      <p className="mt-2 text-xs text-[var(--muted-foreground)]">
        {t(
          'Every citation names one of these documents and the exact version it was checked against. If a document changes, approval stops working until you rebuild the course.'
        )}
      </p>

      {can('add_source') && (
        <div className="mt-2">
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => void openPicker()}
            className="rounded-lg border border-[var(--border)] px-2.5 py-1 text-xs disabled:opacity-40"
          >
            {picking ? t('Close the document list') : t('Add a source document')}
          </button>
          {picking && (
            <div className="mt-2 grid gap-2">
              {candidates === null ? (
                <p role="status" className="text-xs text-[var(--muted-foreground)]">
                  {t('Loading…')}
                </p>
              ) : candidates.length === 0 ? (
                <p className="text-xs text-[var(--muted-foreground)]">
                  {t('No other readable PDF is available to add.')}
                </p>
              ) : (
                <>
                  <label className="text-xs">
                    <span className="mb-1 block text-[var(--muted-foreground)]">
                      {t('Document to add')}
                    </span>
                    <select
                      className="dt-select h-8 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 text-sm"
                      value={chosen}
                      onChange={event => setChosen(event.target.value)}
                    >
                      <option value="">{t('Choose a PDF')}</option>
                      {candidates.map(source => (
                        <option key={documentId(source)} value={documentId(source)}>
                          {source.title} · {t('{{count}} pages', { count: source.page_count })}
                        </option>
                      ))}
                    </select>
                  </label>
                  <button
                    type="button"
                    disabled={!chosen || Boolean(busy)}
                    onClick={() => {
                      const [kbRef, documentKey] = chosen.split('\u0000')
                      if (!kbRef || !documentKey) return
                      void run('add-source', async () => {
                        await addCourseSource(course.id, {
                          kb_ref: kbRef,
                          document_key: documentKey,
                        })
                        setCandidates(null)
                        setChosen('')
                        setPicking(false)
                      })
                    }}
                    className="w-fit rounded-lg bg-[var(--foreground)] px-2.5 py-1 text-xs font-medium text-[var(--background)] disabled:opacity-40"
                  >
                    {t('Add document')}
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function ActionBar({
  course,
  busy,
  run,
  can,
}: {
  course: Course
  busy: string
  run: (label: string, action: () => Promise<unknown>) => Promise<void>
  can: (action: string) => boolean
}) {
  const { t } = useTranslation()
  const buttons: { key: string; label: string; action: () => Promise<unknown>; primary?: boolean }[] = []
  if (can('generate_outline')) {
    buttons.push({
      key: 'outline',
      label: t('Propose an outline'),
      primary: true,
      action: () => generateOutline(course.id, { request_id: newRequestId('outline') }),
    })
  }
  if (can('approve_outline')) {
    buttons.push({
      key: 'approve-outline',
      label: t('Approve outline'),
      primary: true,
      action: () => approveOutline(course.id),
    })
  }
  if (can('generate_lessons')) {
    buttons.push({
      key: 'lessons',
      label: t('Draft lessons'),
      primary: true,
      action: () => generateLessons(course.id, { request_id: newRequestId('lessons') }),
    })
  }
  if (can('publish')) {
    buttons.push({
      key: 'publish',
      label: t('Publish this revision'),
      primary: true,
      action: () => publishCourse(course.id),
    })
  }
  if (can('revise')) {
    buttons.push({
      key: 'revise',
      label: t('Start a new revision'),
      action: () => reviseCourse(course.id),
    })
  }
  if (!buttons.length) return null
  return (
    <div className="mt-4 flex flex-wrap gap-2">
      {buttons.map(button =>
        button.key === 'publish' ? (
          <ConfirmAction
            key={button.key}
            label={button.label}
            confirmLabel={t('Publish now')}
            question={t(
              'Publishing shows this revision to learners. Approving is not publishing — this is the step that makes it visible.'
            )}
            busy={Boolean(busy)}
            onConfirm={() => void run(button.key, button.action)}
          />
        ) : (
          <button
            key={button.key}
            type="button"
            disabled={Boolean(busy)}
            onClick={() => void run(button.key, button.action)}
            className={
              button.primary
                ? 'inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-sm font-medium text-[var(--background)] disabled:opacity-40'
                : 'inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm disabled:opacity-40'
            }
          >
            {busy === button.key ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Sparkles size={14} />
            )}
            {button.label}
          </button>
        )
      )}
    </div>
  )
}

function EmptyOutline({
  course,
  busy,
  run,
}: {
  course: Course
  busy: string
  run: (label: string, action: () => Promise<unknown>) => Promise<void>
  can?: (action: string) => boolean
}) {
  const { t } = useTranslation()
  return (
    <div className="mt-8 rounded-xl border border-dashed border-[var(--border)] px-4 py-8 text-center">
      <p className="text-sm">{t('This course has no outline yet.')}</p>
      <p className="mx-auto mt-1 max-w-lg text-xs text-[var(--muted-foreground)]">
        {t(
          'An outline is proposed from the document and always waits for your review. Nothing is written to the learner side by generating it.'
        )}
      </p>
      {course.allowed_actions.includes('generate_outline') && (
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={() =>
            void run('outline', () =>
              generateOutline(course.id, { request_id: newRequestId('outline') })
            )
          }
          className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-sm font-medium text-[var(--background)]"
        >
          <Sparkles size={14} /> {t('Propose an outline')}
        </button>
      )}
    </div>
  )
}

function OutlineEditor({
  course,
  busy,
  can,
  run,
  evidence,
}: {
  course: Course
  busy: string
  can: (action: string) => boolean
  run: (label: string, action: () => Promise<unknown>) => Promise<void>
  evidence: Map<string, EvidenceItem>
}) {
  const { t } = useTranslation()
  const revision = course.revision
  const [title, setTitle] = useState(revision.outline.title)
  const [description, setDescription] = useState(revision.outline.description)
  const [level, setLevel] = useState(revision.outline.level)
  const [modules, setModules] = useState<OutlineModule[]>(revision.outline.modules)
  const [prerequisites, setPrerequisites] = useState<Prerequisite[]>(revision.outline.prerequisites)
  // Seeded once per revision: the parent keys this component on the revision,
  // so a new revision remounts it instead of needing a synchronising effect.
  const editable = can('edit_outline')

  const conceptName = useMemo(() => {
    const names = new Map<string, string>()
    for (const draftModule of modules) for (const concept of draftModule.concepts) names.set(concept.id, concept.name)
    return names
  }, [modules])

  const dirty =
    title !== revision.outline.title ||
    description !== revision.outline.description ||
    level !== revision.outline.level ||
    JSON.stringify(modules) !== JSON.stringify(revision.outline.modules) ||
    JSON.stringify(prerequisites) !== JSON.stringify(revision.outline.prerequisites)

  return (
    <section aria-labelledby="outline" className="mt-8">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 id="outline" className="text-[13.5px] font-semibold">
          {t('Outline — needs your review before lessons exist')}
        </h2>
        {can('approve_outline') && (
          <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px]">
            {t('Not approved')}
          </span>
        )}
      </div>

      <div className="grid gap-3">
        <label className="text-xs">
          <span className="mb-1 block text-[var(--muted-foreground)]">{t('Course title')}</span>
          <input
            className="h-9 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 text-sm disabled:opacity-60"
            value={title}
            disabled={!editable}
            onChange={event => setTitle(event.target.value)}
          />
        </label>
        <label className="text-xs">
          <span className="mb-1 block text-[var(--muted-foreground)]">{t('Description')}</span>
          <textarea
            className="min-h-16 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 py-1.5 text-sm disabled:opacity-60"
            value={description}
            disabled={!editable}
            onChange={event => setDescription(event.target.value)}
          />
        </label>

        <ol className="grid gap-3">
          {modules.map((draftModule, moduleIndex) => (
            <li key={draftModule.id} className="rounded-xl border border-[var(--border)] p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-md bg-[var(--muted)]/60 px-1.5 py-0.5 text-[11px]">
                  {moduleIndex + 1}
                </span>
                <input
                  aria-label={t('Module title')}
                  className="min-w-0 flex-1 rounded-md border border-transparent bg-transparent px-1 text-sm font-medium hover:border-[var(--border)] disabled:opacity-60"
                  value={draftModule.title}
                  disabled={!editable}
                  onChange={event =>
                    setModules(current =>
                      current.map(item =>
                        item.id === draftModule.id ? { ...item, title: event.target.value } : item
                      )
                    )
                  }
                />
                {editable && modules.length > 1 && (
                  <button
                    type="button"
                    className="rounded-md p-1 text-[var(--muted-foreground)] hover:bg-[var(--muted)]/60"
                    aria-label={t('Remove module')}
                    onClick={() => setModules(current => current.filter(item => item.id !== draftModule.id))}
                  >
                    <X size={14} />
                  </button>
                )}
              </div>
              {draftModule.purpose && (
                <p className="mt-1 text-xs text-[var(--muted-foreground)]">{draftModule.purpose}</p>
              )}
              <ul className="mt-2 grid gap-1.5">
                {draftModule.objectives.map(objective => (
                  <li key={objective.id} className="text-xs">
                    <span className="font-medium">{t('Objective')}:</span> {objective.text}
                    <CitationChips ids={objective.evidence_ids} evidence={evidence} />
                  </li>
                ))}
                {draftModule.concepts.length > 0 && (
                  <li className="text-xs text-[var(--muted-foreground)]">
                    {t('Concepts')}: {draftModule.concepts.map(concept => concept.name).join(' · ')}
                  </li>
                )}
              </ul>
            </li>
          ))}
        </ol>

        {prerequisites.length > 0 && (
          <div className="rounded-xl border border-[var(--border)] p-3">
            <h3 className="text-xs font-semibold">{t('Suggested prerequisites')}</h3>
            <p className="mt-1 text-xs text-[var(--muted-foreground)]">
              {t(
                'These are suggestions, not facts stated by the source. Accept only the ones you agree with.'
              )}
            </p>
            <ul className="mt-2 grid gap-1.5">
              {prerequisites.map(edge => (
                <li key={edge.id} className="flex flex-wrap items-center gap-2 text-xs">
                  <span>
                    {conceptName.get(edge.prerequisite_concept_id) ?? edge.prerequisite_concept_id}
                    <span aria-hidden className="px-1">
                      →
                    </span>
                    {conceptName.get(edge.dependent_concept_id) ?? edge.dependent_concept_id}
                  </span>
                  <span className="rounded-full border border-[var(--border)] px-1.5 py-0.5 text-[10px] text-[var(--muted-foreground)]">
                    {edge.status === 'accepted'
                      ? t('accepted by you')
                      : edge.status === 'rejected'
                        ? t('rejected')
                        : edge.basis === 'source_sequence'
                          ? t('suggested from source order')
                          : t('model suggestion')}
                  </span>
                  {editable && (
                    <span className="flex gap-1">
                      <button
                        type="button"
                        aria-label={t('Accept prerequisite')}
                        className="rounded-md border border-[var(--border)] p-1 hover:bg-[var(--muted)]/60"
                        onClick={() =>
                          setPrerequisites(current =>
                            current.map(item =>
                              item.id === edge.id ? { ...item, status: 'accepted' } : item
                            )
                          )
                        }
                      >
                        <Check size={12} />
                      </button>
                      <button
                        type="button"
                        aria-label={t('Reject prerequisite')}
                        className="rounded-md border border-[var(--border)] p-1 hover:bg-[var(--muted)]/60"
                        onClick={() =>
                          setPrerequisites(current =>
                            current.map(item =>
                              item.id === edge.id ? { ...item, status: 'rejected' } : item
                            )
                          )
                        }
                      >
                        <X size={12} />
                      </button>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {editable && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!dirty || Boolean(busy)}
              onClick={() =>
                void run('save-outline', () =>
                  updateOutline(course.id, {
                    title,
                    description,
                    level,
                    modules: modules.map(draftModule => ({
                      id: draftModule.id,
                      title: draftModule.title,
                      purpose: draftModule.purpose,
                      objectives: draftModule.objectives.map(objective => ({
                        id: objective.id,
                        text: objective.text,
                        concept_ids: objective.concept_ids,
                        evidence_ids: objective.evidence_ids,
                      })),
                      concepts: draftModule.concepts.map(concept => ({
                        id: concept.id,
                        name: concept.name,
                        evidence_ids: concept.evidence_ids,
                      })),
                      evidence_ids: draftModule.evidence_ids,
                    })),
                    prerequisites: prerequisites.map(edge => ({
                      id: edge.id,
                      prerequisite_concept_id: edge.prerequisite_concept_id,
                      dependent_concept_id: edge.dependent_concept_id,
                      rationale: edge.rationale,
                      status: edge.status,
                      evidence_ids: edge.evidence_ids,
                    })),
                  })
                )
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm disabled:opacity-40"
            >
              <Send size={14} /> {t('Save outline')}
            </button>
            {dirty && (
              <span className="text-xs text-[var(--muted-foreground)]">
                {t('Unsaved changes are not part of any revision yet.')}
              </span>
            )}
          </div>
        )}
      </div>

      <EvidencePanel evidence={Array.from(evidence.values())} />
    </section>
  )
}

function CitationChips({
  ids,
  evidence,
}: {
  ids: string[]
  evidence: Map<string, EvidenceItem>
}) {
  const { t } = useTranslation()
  if (!ids.length) {
    return (
      <span className="ms-2 rounded-full border border-[var(--destructive)]/30 bg-[var(--destructive)]/10 px-1.5 py-0.5 text-[10px]">
        {t('no citation')}
      </span>
    )
  }
  return (
    <span className="ms-2 inline-flex flex-wrap gap-1 align-middle">
      {ids.map(id => {
        const item = evidence.get(id)
        if (!item) return null
        return (
          <span
            key={id}
            title={item.quote}
            className={
              item.verified
                ? 'rounded-full border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px]'
                : 'rounded-full border border-[var(--destructive)]/30 bg-[var(--destructive)]/10 px-1.5 py-0.5 text-[10px]'
            }
          >
            {item.label ? `${item.label} · ` : ''}
            {t('page {{page}}', { page: item.page })}
            {item.verified ? '' : ` · ${item.problem}`}
          </span>
        )
      })}
    </span>
  )
}

function EvidencePanel({ evidence }: { evidence: EvidenceItem[] }) {
  const { t } = useTranslation()
  if (!evidence.length) return null
  return (
    <details className="mt-3 rounded-xl border border-[var(--border)] p-3 text-xs">
      <summary className="cursor-pointer font-medium">
        {t('Source evidence ({{count}})', { count: evidence.length })}
      </summary>
      <ul className="mt-2 grid gap-2">
        {evidence.map(item => (
          <li key={item.id} className="flex gap-2">
            <span
              className={
                item.verified
                  ? 'mt-0.5 shrink-0 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px]'
                  : 'mt-0.5 shrink-0 rounded-full border border-[var(--destructive)]/30 bg-[var(--destructive)]/10 px-1.5 py-0.5 text-[10px]'
              }
            >
              {t('page {{page}}', { page: item.page })}
            </span>
            <span className="min-w-0">
              {item.label && (
                <span className="block text-[10px] text-[var(--muted-foreground)]">
                  {item.label}
                </span>
              )}
              <q className="block">{item.quote}</q>
              {!item.verified && (
                <span className="text-[var(--destructive)]">{item.problem}</span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </details>
  )
}

function LessonsPanel({
  course,
  busy,
  can,
  run,
  evidence,
}: {
  course: Course
  busy: string
  can: (action: string) => boolean
  run: (label: string, action: () => Promise<unknown>) => Promise<void>
  evidence: Map<string, EvidenceItem>
}) {
  const { t } = useTranslation()
  const lessons = course.revision.lessons
  const current = lessons.filter(lesson => lesson.state !== 'superseded')
  const superseded = lessons.filter(lesson => lesson.state === 'superseded')
  if (!lessons.length) return null
  return (
    <section aria-labelledby="lessons" className="mt-10">
      <h2 id="lessons" className="mb-3 text-[13.5px] font-semibold">
        {t('Lesson drafts')}
      </h2>
      <p className="mb-3 text-xs text-[var(--muted-foreground)]">
        {t(
          'A generated lesson is a draft with a citation on every section. Approving one lesson does not publish the course.'
        )}
      </p>
      <ul className="grid gap-4">
        {current.map(lesson => (
          <LessonCard
            key={lesson.id}
            courseId={course.id}
            lesson={lesson}
            busy={busy}
            can={can}
            run={run}
            evidence={evidence}
          />
        ))}
      </ul>
      {superseded.length > 0 && (
        <SupersededLessons
          course={course}
          lessons={superseded}
          busy={busy}
          can={can}
          run={run}
        />
      )}
    </section>
  )
}


function SupersededLessons({
  course,
  lessons,
  busy,
  can,
  run,
}: {
  course: Course
  lessons: Lesson[]
  busy: string
  can: (action: string) => boolean
  run: (label: string, action: () => Promise<unknown>) => Promise<void>
}) {
  const { t } = useTranslation()
  return (
    <section
      aria-labelledby="superseded-lessons"
      className="mt-6 rounded-xl border border-dashed border-[var(--border)] p-4"
    >
      <h3 id="superseded-lessons" className="text-[13px] font-semibold">
        {t('Kept from an earlier outline ({{count}})', { count: lessons.length })}
      </h3>
      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
        {t(
          'These lessons described modules that are no longer in the outline. They are kept so nothing you wrote was thrown away, and they are never part of what a learner sees.'
        )}
      </p>
      <ul className="mt-3 grid gap-3">
        {lessons.map(lesson => (
          <li key={lesson.id} className="rounded-lg border border-[var(--border)] p-3 text-sm">
            <details>
              <summary className="cursor-pointer text-xs font-medium">
                {lesson.title}
                <span className="ms-2 rounded-full border border-[var(--border)] px-1.5 py-0.5 text-[10px] text-[var(--muted-foreground)]">
                  {t(lessonStateLabel(lesson.state))}
                </span>
              </summary>
              {lesson.summary && (
                <p className="mt-2 text-xs text-[var(--muted-foreground)]">{lesson.summary}</p>
              )}
              <ol className="mt-2 grid gap-2">
                {lesson.blocks.map(block => (
                  <li key={block.id}>
                    <p className="text-xs font-medium">{block.heading}</p>
                    <p className="mt-0.5 whitespace-pre-wrap text-xs leading-relaxed">
                      {block.body}
                    </p>
                  </li>
                ))}
              </ol>
            </details>
          </li>
        ))}
      </ul>
      {can('discard_superseded_lessons') && (
        <div className="mt-3">
          <ConfirmAction
            label={t('Discard these drafts')}
            confirmLabel={t('Discard permanently')}
            question={t(
              'This deletes the preserved drafts and their text. It cannot be undone, and only an approved earlier revision would still hold the published copy.'
            )}
            busy={Boolean(busy)}
            onConfirm={() => void run('discard-superseded', () => discardSupersededLessons(course.id))}
          />
        </div>
      )}
    </section>
  )
}


function ConfirmAction({
  label,
  confirmLabel,
  question,
  busy,
  onConfirm,
}: {
  label: string
  confirmLabel: string
  question: string
  busy: boolean
  onConfirm: () => void
}) {
  const { t } = useTranslation()
  const [asking, setAsking] = useState(false)
  if (!asking) {
    return (
      <button
        type="button"
        disabled={busy}
        onClick={() => setAsking(true)}
        className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm disabled:opacity-40"
      >
        <Sparkles size={14} />
        {label}
      </button>
    )
  }
  return (
    <span
      role="group"
      aria-label={label}
      className="inline-flex flex-wrap items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-sm"
    >
      <span className="text-xs">{question}</span>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          setAsking(false)
          onConfirm()
        }}
        className="rounded-md bg-[var(--foreground)] px-2.5 py-1 text-xs font-medium text-[var(--background)] disabled:opacity-40"
      >
        {confirmLabel}
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={() => setAsking(false)}
        className="rounded-md border border-[var(--border)] px-2.5 py-1 text-xs disabled:opacity-40"
      >
        {t('Cancel')}
      </button>
    </span>
  )
}

function LessonCard({
  courseId,
  lesson,
  busy,
  can,
  run,
  evidence,
}: {
  courseId: string
  lesson: Lesson
  busy: string
  can: (action: string) => boolean
  run: (label: string, action: () => Promise<unknown>) => Promise<void>
  evidence: Map<string, EvidenceItem>
}) {
  const { t } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(lesson.title)
  const [bodies, setBodies] = useState(() => Object.fromEntries(lesson.blocks.map(block => [block.id, block.body])))
  const [summary, setSummary] = useState(lesson.summary)

  return (
    <li className="rounded-xl border border-[var(--border)] p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={`rounded-full border px-2 py-0.5 text-[11px] ${toneClass(
            lesson.state === 'approved'
              ? 'approved'
              : lesson.state === 'rejected'
                ? 'error'
                : lesson.state === 'stale'
                  ? 'error'
                  : 'review'
          )}`}
        >
          {t(lessonStateLabel(lesson.state))}
        </span>
        <h3 className="min-w-0 flex-1 text-sm font-semibold">{lesson.title}</h3>
        {can('approve_lesson') && lesson.state === 'needs_review' && (
          <>
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => void run(`approve-${lesson.id}`, () => approveLesson(courseId, lesson.id))}
              className="inline-flex items-center gap-1 rounded-lg bg-[var(--foreground)] px-2.5 py-1 text-xs font-medium text-[var(--background)] disabled:opacity-40"
            >
              <Check size={12} /> {t('Approve lesson')}
            </button>
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => void run(`reject-${lesson.id}`, () => rejectLesson(courseId, lesson.id))}
              className="inline-flex items-center gap-1 rounded-lg border border-[var(--border)] px-2.5 py-1 text-xs disabled:opacity-40"
            >
              <X size={12} /> {t('Reject')}
            </button>
          </>
        )}
        {can('edit_lessons') &&
          lesson.state !== 'approved' &&
          lesson.state !== 'superseded' && (
          <button
            type="button"
            onClick={() => setEditing(value => !value)}
            className="rounded-lg border border-[var(--border)] px-2.5 py-1 text-xs"
          >
            {editing ? t('Cancel') : t('Edit')}
          </button>
        )}
      </div>

      {lesson.warnings.length > 0 && (
        <ul role="alert" className="mt-2 grid gap-1">
          {lesson.warnings.map((warning, index) => (
            <li key={`${warning.code}-${index}`} className="text-xs text-[var(--destructive)]">
              {t('Cannot support a claim')}: {warning.detail || warning.code}
            </li>
          ))}
        </ul>
      )}

      <ol className="mt-3 grid gap-3">
        {lesson.blocks.map(block => (
          <li key={block.id}>
            <p className="text-xs font-medium">{block.heading}</p>
            {editing ? (
              <textarea
                aria-label={t('Section text')}
                className="mt-1 min-h-20 w-full rounded-lg border border-[var(--border)] bg-transparent px-2 py-1.5 text-sm"
                value={bodies[block.id] ?? ''}
                onChange={event => setBodies(current => ({ ...current, [block.id]: event.target.value }))}
              />
            ) : (
              <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed">{block.body}</p>
            )}
            <CitationChips ids={block.evidence_ids} evidence={evidence} />
          </li>
        ))}
      </ol>

      <LessonEvidence courseId={courseId} lessonId={lesson.id} />

      {editing && (
        <div className="mt-3 grid gap-2">
          <input
            aria-label={t('Lesson title')}
            className="h-9 rounded-lg border border-[var(--border)] bg-transparent px-2 text-sm"
            value={title}
            onChange={event => setTitle(event.target.value)}
          />
          <textarea
            aria-label={t('Lesson summary')}
            className="min-h-16 rounded-lg border border-[var(--border)] bg-transparent px-2 py-1.5 text-sm"
            value={summary}
            onChange={event => setSummary(event.target.value)}
          />
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() =>
              void run(`save-${lesson.id}`, async () => {
                await updateLesson(courseId, lesson.id, {
                  title,
                  summary,
                  blocks: lesson.blocks.map(block => ({
                    id: block.id,
                    heading: block.heading,
                    body: bodies[block.id] ?? block.body,
                    evidence_ids: block.evidence_ids,
                  })),
                })
                setEditing(false)
              })
            }
            className="w-fit rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm disabled:opacity-40"
          >
            {t('Save lesson')}
          </button>
        </div>
      )}
    </li>
  )
}

function PublishedPreview({ modules }: { modules: LearnerModule[] }) {
  const { t } = useTranslation()
  if (!modules.length) {
    return (
      <p className="text-sm text-[var(--muted-foreground)]">
        {t('The published revision has no approved lesson yet.')}
      </p>
    )
  }
  return (
    <div className="grid gap-4">
      {modules.map(publishedModule => (
        <article key={publishedModule.id} className="rounded-xl border border-emerald-500/30 p-4">
          <h3 className="text-sm font-semibold">{publishedModule.title}</h3>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">{publishedModule.purpose}</p>
          {publishedModule.lesson.blocks.map(block => (
            <section key={block.id} className="mt-3">
              <h4 className="text-xs font-medium">{block.heading}</h4>
              <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed">{block.body}</p>
            </section>
          ))}
          <details className="mt-3 text-xs">
            <summary className="cursor-pointer">{t('Further reading from the source')}</summary>
            <ul className="mt-2 grid gap-1">
              {publishedModule.citations.map(citation => (
                <li key={citation.id}>
                  <span className="text-[var(--muted-foreground)]">
                    {t('page {{page}}', { page: citation.page })}:
                  </span>{' '}
                  <q>{citation.quote}</q>
                </li>
              ))}
            </ul>
          </details>
        </article>
      ))}
    </div>
  )
}

/**
 * The server's stable refusal codes, as localization keys.
 *
 * A code the browser does not know falls through to the server's own message,
 * which is deliberately generic and never claims the update succeeded.
 */
function revisionUpdateBlockerKey(code: string): string {
  switch (code) {
    case 'path_not_linked_to_course':
      return 'This learning path is not linked to this course.'
    case 'no_published_revision':
      return 'This course has no published revision yet.'
    case 'unknown_source_revision':
    case 'source_revision_missing':
      return 'The revision your path started from is no longer available, so the update cannot be compared safely.'
    case 'target_revision_missing':
      return 'That revision does not exist.'
    case 'target_revision_not_published':
      return 'Only the currently published revision can be applied. A draft or superseded revision cannot be chosen.'
    case 'target_revision_not_newer':
      return 'Your learning path is already on a newer revision than that one.'
    case 'published_revision_changed':
      return 'A newer revision was published while you were reviewing. Review the update again.'
    case 'ambiguous_continuity':
      return 'Some objectives changed in a way this update cannot resolve safely. Nothing was changed.'
    case 'objective_without_course_identity':
      return 'Some objectives no longer carry a course identity, so they cannot be matched safely. Nothing was changed.'
    case 'duplicate_course_identity':
      return 'This learning path has duplicate course identities, so the update was stopped. Nothing was changed.'
    case 'active_interaction':
      return 'Finish or leave the practice question in progress, then review the update again.'
    case 'pending_question':
      return 'Answer or skip the open question, then review the update again.'
    case 'stale_preview':
      return 'Your learning path changed while you were reviewing. Review the update again.'
    case 'identity_conflict':
      return 'Your saved objectives no longer match the course, so nothing was changed.'
    default:
      return ''
  }
}

function revisionUpdateOutcomeKey(outcome: RevisionUpdateOutcome): string {
  switch (outcome) {
    case 'retained':
      return 'Kept with your progress'
    case 'reset':
      return 'Starts over'
    case 'added':
      return 'New objectives'
    case 'removed':
      return 'Removed from the course'
    case 'unresolved':
      return 'Needs a decision'
    default:
      return outcome
  }
}

/**
 * The preview of a proposed update.
 *
 * It never implies that all progress carries over: retained and reset are
 * listed separately, and a blocked plan shows only the reasons, with no confirm
 * action at all.
 */
function RevisionUpdatePreview({
  plan,
  confirming,
  error,
  onConfirm,
  onCancel,
}: {
  plan: RevisionUpdatePlan
  confirming: boolean
  error: string
  onConfirm: () => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const blocked = plan.state === 'update_blocked'
  const order: RevisionUpdateOutcome[] = ['retained', 'reset', 'added', 'removed', 'unresolved']
  const groups = order
    .map(outcome => ({
      outcome,
      items: plan.objectives.filter(item => item.outcome === outcome),
    }))
    .filter(group => group.items.length > 0)

  return (
    <div className="mt-2 grid gap-2 rounded-lg border border-[var(--border)] p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[13px] font-semibold">
          {blocked
            ? t('This update cannot be applied yet')
            : t('Update to revision {{number}}', { number: plan.to_revision })}
        </h3>
        <span className="text-xs text-[var(--muted-foreground)]">
          {t('Revision {{from}} → {{to}}', {
            from: plan.from_revision,
            to: plan.to_revision,
          })}
        </span>
      </div>

      {blocked ? (
        <ul role="alert" className={`grid gap-1 text-xs ${toneClass('error')}`}>
          {plan.blockers.map(code => (
            <li key={code}>
              {t(
                revisionUpdateBlockerKey(code) ||
                  'The update was refused. Nothing was changed.'
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-[var(--muted-foreground)]">
          {t(
            'Progress is kept only for objectives whose content did not change. Anything else starts over, so some mastery may not transfer.'
          )}
        </p>
      )}

      <div className="grid gap-2">
        {groups.map(group => (
          <div key={group.outcome}>
            <p className="text-xs font-medium">
              {t(revisionUpdateOutcomeKey(group.outcome))} · {group.items.length}
            </p>
            <ul className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-[var(--muted-foreground)]">
              {group.items.map(item => (
                <li
                  key={`${group.outcome}:${item.objective_id || item.previous_objective_id}:${item.course_concept_id}`}
                >
                  {item.name || item.previous_name}
                  {item.previous_name && item.name && item.previous_name !== item.name
                    ? ` (${t('was: {{name}}', { name: item.previous_name })})`
                    : ''}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>

      {error && (
        <p role="alert" className={`text-xs ${toneClass('error')}`}>
          {error}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        {!blocked && (
          <button
            type="button"
            onClick={onConfirm}
            disabled={confirming}
            aria-busy={confirming}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-sm font-medium text-[var(--background)] disabled:opacity-40"
          >
            {confirming ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Check size={14} />
            )}
            {confirming ? t('Applying update…') : t('Confirm update')}
          </button>
        )}
        <button
          type="button"
          onClick={onCancel}
          disabled={confirming}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm disabled:opacity-40"
        >
          <X size={14} />
          {blocked ? t('Close') : t('Keep current version')}
        </button>
      </div>
    </div>
  )
}

function JobHistory({ course }: { course: Course }) {
  const { t } = useTranslation()
  if (!course.jobs.length) return null
  return (
    <details className="mt-10 rounded-xl border border-[var(--border)] p-3 text-xs">
      <summary className="cursor-pointer font-medium">{t('Generation history')}</summary>
      <ul className="mt-2 grid gap-1">
        {course.jobs.map(job => (
          <li key={job.id} className="flex flex-wrap gap-2">
            <span className="font-mono">{job.kind}</span>
            <span>{job.state}</span>
            <span className="text-[var(--muted-foreground)]">{job.stage}</span>
            {job.error_code && <span className="text-[var(--destructive)]">{job.error_code}</span>}
            <span className="text-[var(--muted-foreground)]">
              {new Date(job.created_at * 1000).toLocaleString()}
            </span>
          </li>
        ))}
      </ul>
    </details>
  )
}
