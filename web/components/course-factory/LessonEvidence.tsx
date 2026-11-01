'use client'

import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertCircle, Loader2 } from 'lucide-react'
import {
  lessonEvidence,
  type EvidenceCitation,
  type LessonEvidence as LessonEvidencePayload,
} from '@/lib/course-factory-api'
import { toneClass } from '@/lib/course-factory-display'

/**
 * Which book passages actually support this lesson.
 *
 * The review surface already showed a page number per citation, which is not
 * enough once a course can combine documents: two books both have a page 7. So
 * each citation here names its source, and names the stored chunk that supplied
 * it - the same chunk identity the retrieval recorded, not something guessed
 * from the page number.
 *
 * The panel is collapsed by default and fetches only when opened, so opening a
 * long review page does not read the chunk store for every lesson at once.
 */
export function LessonEvidence({ courseId, lessonId }: { courseId: string; lessonId: string }) {
  const { t } = useTranslation()
  const [data, setData] = useState<LessonEvidencePayload | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  // Loaded on the owner's click, not on mount: a review page with twelve
  // lessons should not read the chunk store twelve times to render.
  const load = useCallback(async () => {
    setLoading(true)
    try {
      const next = await lessonEvidence(courseId, lessonId)
      setData(next)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [courseId, lessonId])

  const handleToggle = useCallback(
    (open: boolean) => {
      if (open && !data && !loading) void load()
    },
    [data, loading, load]
  )

  return (
    <details
      className="mt-3 rounded-xl border border-[var(--border)] p-3 text-xs"
      onToggle={event => handleToggle((event.currentTarget as HTMLDetailsElement).open)}
    >
      <summary className="cursor-pointer font-medium">
        {t('Which book passages support this lesson')}
      </summary>

      {error && (
        <p role="alert" className="mt-2 flex items-start gap-2 text-[var(--destructive)]">
          <AlertCircle size={13} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </p>
      )}

      {loading && !data && !error && (
        <p role="status" className="mt-2 flex items-center gap-2 text-[var(--muted-foreground)]">
          <Loader2 size={12} className="animate-spin" /> {t('Loading evidence…')}
        </p>
      )}

      {data && (
        <>
          <p className="mt-2 text-[var(--muted-foreground)]">
            {data.pack
              ? t('{{chunks}} chunks · {{pages}} pages in this lesson’s evidence pack', {
                  chunks: data.pack.chunk_ids.length,
                  pages: data.pack.pages,
                })
              : t('This lesson has no recorded evidence pack.')}
            {data.pack?.reduced
              ? ` · ${t('{{count}} chunks were left out to stay within the budget.', {
                  count: data.pack.omitted_chunks,
                })}`
              : ''}
          </p>

          {data.citations.length === 0 ? (
            <p className="mt-2">{t('This lesson has no citations.')}</p>
          ) : (
            <ul className="mt-2 grid gap-2">
              {data.citations.map(citation => (
                <CitationRow key={`${citation.block_id}:${citation.evidence_id}`} citation={citation} />
              ))}
            </ul>
          )}
        </>
      )}
    </details>
  )
}

function CitationRow({ citation }: { citation: EvidenceCitation }) {
  const { t } = useTranslation()
  const label = citation.source_title || citation.document
  return (
    <li className="flex gap-2">
      <span
        className={`mt-0.5 h-fit shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] ${
          citation.verified ? toneClass('approved') : toneClass('error')
        }`}
      >
        {t('page {{page}}', { page: citation.page })}
      </span>
      <span className="min-w-0">
        <span className="block font-medium">{label}</span>
        <span className="block text-[var(--muted-foreground)]">
          {citation.section_id
            ? t('Section {{section}} · {{count}} stored chunks', {
                section: citation.section_id,
                count: citation.chunk_ids.length,
              })
            : t('No stored chunk supports this citation.')}
        </span>
        {citation.quote && <q className="mt-1 block">{citation.quote}</q>}
        <span className="mt-1 block text-[10px] text-[var(--muted-foreground)]">
          {citation.verified
            ? t('Citation verified against the stored document')
            : `${t('This citation does not match the stored document')}${
                citation.problem ? ` · ${citation.problem}` : ''
              }`}
        </span>
      </span>
    </li>
  )
}
