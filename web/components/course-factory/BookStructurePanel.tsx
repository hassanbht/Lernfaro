'use client'

import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BookOpen, Check, Layers, Loader2, RefreshCw, ScanLine } from 'lucide-react'
import {
  approveBookStructure,
  detectBookStructure,
  extractPages,
  newRequestId,
  updateBookStructure,
  type BookSection,
  type Course,
} from '@/lib/course-factory-api'
import { toneClass } from '@/lib/course-factory-display'

type Run = (label: string, action: () => Promise<unknown>) => Promise<void>

/**
 * What the book actually is, before anything is generated from it.
 *
 * Three separate facts are shown, and none of them is allowed to imply another:
 * how much of the PDF has been processed, where its chapters are and how sure
 * that is, and how much of the outline draws on them. A page that was read is
 * not thereby taught, so processing and educational coverage are never merged
 * into one percentage.
 */
export function BookStructurePanel({
  course,
  busy,
  can,
  run,
}: {
  course: Course
  busy: string
  can: (action: string) => boolean
  run: Run
}) {
  const { t } = useTranslation()
  const document = course.documents?.[0]
  const structure = course.structure ?? { sections: [], unclassified_pages: [], page_count: 0 }
  const coverage = course.coverage
  const [draft, setDraft] = useState<BookSection[]>(structure.sections)

  const total = document?.page_count ?? course.sources[0]?.page_count ?? 0
  const accounted = document
    ? total - document.counts.pending
    : 0
  const percent = total > 0 ? Math.round((accounted / total) * 100) : 0
  const extracting = busy === 'extract'

  const update = (id: string, patch: Partial<BookSection>) =>
    setDraft((rows) => rows.map((row) => (row.id === id ? { ...row, ...patch } : row)))

  const detectionLabel = (section: BookSection) => {
    if (section.detection === 'bookmark' || section.detection === 'toc') {
      return t("Detected from the PDF's own bookmarks")
    }
    if (section.detection === 'heading') {
      return t('Detected from page headings — check the ranges before generating')
    }
    return t('Whole document, no chapters were found')
  }

  return (
    <div className="mt-4 space-y-4">
      <section
        aria-labelledby="book-processing"
        className="rounded-xl border border-[var(--border)] p-3 text-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="book-processing" className="flex items-center gap-2 font-semibold">
            <ScanLine size={15} className="text-[var(--muted-foreground)]" />
            {t('Book processing')}
          </h2>
          <span className="text-xs text-[var(--muted-foreground)]">
            {t('Pages accounted for')}: {accounted}/{total}
          </span>
        </div>

        <div
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-label={t('Pages accounted for')}
          className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[var(--muted)]"
        >
          <div
            className="h-full rounded-full bg-[var(--primary)] transition-[width]"
            style={{ width: `${percent}%` }}
          />
        </div>

        <p aria-live="polite" className="mt-2 text-xs text-[var(--muted-foreground)]">
          {document
            ? t('{{done}} of {{total}} pages processed', { done: accounted, total })
            : t('Pages have not been read yet.')}
          {extracting ? ` · ${t('Extracting pages…')}` : ''}
        </p>

        {document && document.unreadable_count > 0 && (
          <p className={`mt-2 rounded-lg border p-2 text-xs ${toneClass('review')}`}>
            {t('Unreadable pages')}: {document.unreadable_pages.join(', ')}
            {document.unreadable_count > document.unreadable_pages.length ? '…' : ''}
            {'. '}
            {t(
              'These pages could not be read as text. They are not counted as covered and are never presented as taught.'
            )}
          </p>
        )}

        {document?.complete && (
          <p className={`mt-2 flex items-center gap-1.5 text-xs ${toneClass('approved')}`}>
            <Check size={13} />
            {t('Every page of this book has an outcome.')}
          </p>
        )}

        {can('extract_pages') && (
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() =>
              void run('extract', () =>
                extractPages(course.id, { request_id: newRequestId('extract'), max_batches: 8 })
              )
            }
            className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm hover:bg-[var(--muted)]/60 disabled:opacity-50"
          >
            {extracting ? <Loader2 size={14} className="animate-spin" /> : <ScanLine size={14} />}
            {t('Extract remaining pages')}
          </button>
        )}
      </section>

      <section
        aria-labelledby="book-structure"
        className="rounded-xl border border-[var(--border)] p-3 text-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="book-structure" className="flex items-center gap-2 font-semibold">
            <Layers size={15} className="text-[var(--muted-foreground)]" />
            {t('Book structure')}
          </h2>
          <span
            className={`rounded-full border px-2 py-0.5 text-xs ${toneClass(
              course.structure_state === 'approved'
                ? 'approved'
                : course.structure_state === 'none'
                  ? 'draft'
                  : 'review'
            )}`}
          >
            {course.structure_state === 'approved'
              ? t('Structure approved')
              : course.structure_state === 'none'
                ? t('Structure not detected yet')
                : t('Structure needs review')}
          </span>
        </div>

        {draft.length === 0 ? (
          <p className="mt-2 text-xs text-[var(--muted-foreground)]">
            {t('Nothing has been detected from this document yet.')}
          </p>
        ) : (
          <>
            <p className="mt-1 text-xs text-[var(--muted-foreground)]">
              {detectionLabel(draft[0])}
            </p>
            <ul className="mt-2 space-y-2">
              {draft.map((section) => (
                <li
                  key={section.id}
                  className="grid grid-cols-1 gap-2 rounded-lg border border-[var(--border)] p-2 sm:grid-cols-[1fr_auto_auto_auto] sm:items-center"
                >
                  <label className="flex flex-col gap-1 text-xs">
                    <span className="sr-only">{t('Title')}</span>
                    <input
                      value={section.title}
                      onChange={(event) => update(section.id, { title: event.target.value })}
                      className="rounded-md border border-[var(--border)] bg-transparent px-2 py-1 text-sm"
                      aria-label={`${t('Title')} — ${section.id}`}
                    />
                  </label>
                  <label className="flex items-center gap-1 text-xs text-[var(--muted-foreground)]">
                    {t('From page')}
                    <input
                      type="number"
                      min={1}
                      max={total}
                      value={section.start_page}
                      onChange={(event) =>
                        update(section.id, { start_page: Number(event.target.value) })
                      }
                      className="w-16 rounded-md border border-[var(--border)] bg-transparent px-1 py-1 text-sm"
                    />
                  </label>
                  <label className="flex items-center gap-1 text-xs text-[var(--muted-foreground)]">
                    {t('To page')}
                    <input
                      type="number"
                      min={1}
                      max={total}
                      value={section.end_page}
                      onChange={(event) =>
                        update(section.id, { end_page: Number(event.target.value) })
                      }
                      className="w-16 rounded-md border border-[var(--border)] bg-transparent px-1 py-1 text-sm"
                    />
                  </label>
                  <label className="flex items-center gap-1.5 text-xs">
                    <input
                      type="checkbox"
                      checked={section.review !== 'excluded'}
                      onChange={(event) =>
                        update(section.id, {
                          review: event.target.checked ? 'reviewed' : 'excluded',
                        })
                      }
                    />
                    {t('Included')}
                  </label>
                </li>
              ))}
            </ul>
          </>
        )}

        {structure.unclassified_pages.length > 0 && (
          <p className={`mt-2 rounded-lg border p-2 text-xs ${toneClass('review')}`}>
            {t('Pages outside every section')}: {structure.unclassified_pages.slice(0, 20).join(', ')}
            {structure.unclassified_pages.length > 20 ? '…' : ''}
          </p>
        )}

        <div className="mt-3 flex flex-wrap gap-2">
          {can('detect_structure') && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => void run('detect', () => detectBookStructure(course.id))}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm hover:bg-[var(--muted)]/60 disabled:opacity-50"
            >
              <RefreshCw size={14} />
              {t('Detect structure')}
            </button>
          )}
          {can('edit_structure') && draft.length > 0 && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() =>
                void run('structure', () =>
                  updateBookStructure(
                    course.id,
                    draft.map((section) => ({
                      id: section.id,
                      title: section.title,
                      start_page: section.start_page,
                      end_page: section.end_page,
                      review: section.review,
                    }))
                  )
                )
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-sm hover:bg-[var(--muted)]/60 disabled:opacity-50"
            >
              <BookOpen size={14} />
              {t('Save structure')}
            </button>
          )}
          {can('approve_structure') && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => void run('approve-structure', () => approveBookStructure(course.id))}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--primary)] px-3 py-1.5 text-sm text-[var(--primary-foreground)] hover:opacity-90 disabled:opacity-50"
            >
              <Check size={14} />
              {t('Approve structure')}
            </button>
          )}
        </div>
      </section>

      {coverage && (
        <section
          aria-labelledby="book-coverage"
          className="rounded-xl border border-[var(--border)] p-3 text-sm"
        >
          <h2 id="book-coverage" className="font-semibold">
            {t('Coverage')}
          </h2>
          <dl className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div className="rounded-lg border border-[var(--border)] p-2">
              <dt className="text-xs text-[var(--muted-foreground)]">
                {t('Processing coverage')}
              </dt>
              <dd className="text-sm font-medium">
                {coverage.processing.accounted}/{coverage.processing.page_count}
                <span className="ms-2 text-xs text-[var(--muted-foreground)]">
                  {Math.round(coverage.processing.ratio * 100)}%
                </span>
              </dd>
            </div>
            <div className="rounded-lg border border-[var(--border)] p-2">
              <dt className="text-xs text-[var(--muted-foreground)]">
                {t('Educational coverage')}
              </dt>
              <dd className="text-sm font-medium">
                {t('{{covered}} of {{total}} sections are used by the outline', {
                  covered: coverage.educational.sections_covered,
                  total: coverage.educational.sections_considered,
                })}
              </dd>
            </div>
          </dl>
          {coverage.educational.sections_excluded > 0 && (
            <p className="mt-2 text-xs text-[var(--muted-foreground)]">
              {t('{{count}} excluded', { count: coverage.educational.sections_excluded })}
            </p>
          )}
          <p className="mt-2 text-xs text-[var(--muted-foreground)]">
            {t('Reading every page is not the same as teaching every section.')}
          </p>
        </section>
      )}
    </div>
  )
}
