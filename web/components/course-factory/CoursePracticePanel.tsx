'use client'

/**
 * Practice authoring inside Course Factory (Phase 4.42).
 *
 * The creator sees, per published concept, what actually exists: no practice, a
 * draft awaiting review, a published item pinned to this revision, or an item
 * that needs review because the course moved on. Drafts are generated from the
 * concept's own verified evidence — the server resolves which pages and refuses
 * when it cannot — then edited, approved or rejected here.
 *
 * Approval publishes a practice item on the creator's own learning path. It is
 * not an attempt: nothing is graded and no mastery or review state changes.
 */

import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertCircle, CheckCircle2, Loader2, RefreshCw } from 'lucide-react'

import {
  approveCoursePracticeDraft,
  coursePracticeReadiness,
  coursePracticeStatus,
  generateCoursePractice,
  listCoursePracticeDrafts,
  newRequestId,
  rejectCoursePracticeDraft,
  updateCoursePracticeDraft,
  type CoursePracticeDraft,
  type CoursePracticeStatus,
  type PracticeReadiness,
  type PracticeReadinessState,
  type PracticeUnit,
} from '@/lib/course-factory-api'

const STATE_KEY: Record<PracticeReadinessState, string> = {
  no_practice: 'No practice yet',
  no_evidence: 'No verified evidence',
  ambiguous: 'Ambiguous concept',
  draft_pending: 'Draft awaiting review',
  draft_rejected: 'Draft rejected',
  published: 'Published practice',
  needs_revision_review: 'Needs revision review',
}

const STATE_TONE: Record<PracticeReadinessState, string> = {
  published: 'border-emerald-500/40 text-emerald-600',
  draft_pending: 'border-amber-500/40 text-amber-600',
  draft_rejected: 'border-rose-500/40 text-rose-600',
  needs_revision_review: 'border-amber-500/40 text-amber-600',
  ambiguous: 'border-rose-500/40 text-rose-600',
  no_evidence: 'border-[var(--border)] text-[var(--muted-foreground)]',
  no_practice: 'border-[var(--border)] text-[var(--muted-foreground)]',
}

export function CoursePracticePanel({ courseId }: { courseId: string }) {
  const { t } = useTranslation()
  const [ready, setReady] = useState<PracticeReadiness | null>(null)
  const [status, setStatus] = useState<CoursePracticeStatus | null>(null)
  const [drafts, setDrafts] = useState<CoursePracticeDraft[]>([])
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [editing, setEditing] = useState<{ id: string; prompt: string; explanation: string } | null>(
    null
  )

  const refresh = useCallback(async () => {
    setError('')
    try {
      const [report, provider, listed] = await Promise.all([
        coursePracticeReadiness(courseId),
        coursePracticeStatus(courseId),
        listCoursePracticeDrafts(courseId),
      ])
      setReady(report)
      setStatus(provider)
      setDrafts(listed.drafts)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [courseId])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function run(name: string, action: () => Promise<string>) {
    setBusy(name)
    setError('')
    setNotice('')
    try {
      setNotice(await action())
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy('')
    }
  }

  function generate(unit: PracticeUnit) {
    void run(`generate:${unit.concept_id}`, async () => {
      const result = await generateCoursePractice(courseId, {
        module_id: unit.module_id,
        concept_id: unit.concept_id,
        language: 'en',
        count: 2,
        request_id: newRequestId('cfpractice'),
      })
      return t('{{count}} draft(s) ready for review', { count: result.drafts.length })
    })
  }

  function approve(draft: CoursePracticeDraft) {
    void run(`approve:${draft.draft_id}`, async () => {
      await approveCoursePracticeDraft(courseId, draft.draft_id)
      return t('Published practice for this concept')
    })
  }

  function reject(draft: CoursePracticeDraft) {
    void run(`reject:${draft.draft_id}`, async () => {
      await rejectCoursePracticeDraft(courseId, draft.draft_id)
      return t('Draft rejected')
    })
  }

  function save(draft: CoursePracticeDraft) {
    if (!editing || editing.id !== draft.draft_id) return
    void run(`save:${draft.draft_id}`, async () => {
      await updateCoursePracticeDraft(courseId, draft.draft_id, {
        revision: draft.revision,
        objective_id: draft.objective_id,
        prompt: editing.prompt,
        options: draft.options,
        explanation: editing.explanation,
        hints: draft.hints,
        difficulty: draft.difficulty,
        evidence: draft.evidence.map((item) => ({ page: item.page, quote: item.quote })),
      })
      setEditing(null)
      return t('Save changes')
    })
  }

  if (!ready && !error) {
    return (
      <section className="mt-10 rounded-xl border border-[var(--border)] p-4">
        <p className="flex items-center gap-2 text-sm text-[var(--muted-foreground)]">
          <Loader2 size={14} className="animate-spin" />
          {t('Practice readiness')}
        </p>
      </section>
    )
  }

  return (
    <section
      aria-labelledby="practice-authoring"
      data-testid="course-practice-panel"
      className="mt-10 rounded-xl border border-[var(--border)] p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="practice-authoring" className="text-[13.5px] font-semibold">
          {t('Practice authoring')}
        </h2>
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={Boolean(busy)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-2.5 py-1 text-xs hover:bg-[var(--muted)]/60 disabled:opacity-40"
        >
          <RefreshCw size={13} className={busy ? 'animate-spin' : ''} />
          {t('Practice readiness')}
        </button>
      </div>

      {status && !status.enabled && (
        <p
          role="status"
          data-testid="practice-unavailable"
          className="mt-3 flex items-start gap-2 rounded-lg border border-[var(--border)] p-3 text-sm"
        >
          <AlertCircle size={15} className="mt-0.5 shrink-0" />
          <span>
            {t('Practice is not enabled here.')} <code className="text-xs">{status.reason}</code>
          </span>
        </p>
      )}

      {status?.enabled && status.test_provider && (
        <p className="mt-3 text-xs text-[var(--muted-foreground)]" data-testid="practice-provider">
          {t('Generated by {{provider}}', { provider: status.provider })}
        </p>
      )}

      {error && (
        <p role="alert" className="mt-3 rounded-lg border border-rose-500/40 p-3 text-sm text-rose-600">
          {error}
        </p>
      )}
      {notice && (
        <p
          role="status"
          data-testid="practice-notice"
          className="mt-3 flex items-center gap-2 text-sm text-emerald-600"
        >
          <CheckCircle2 size={14} />
          {notice}
        </p>
      )}

      {ready && (
        <>
          <p className="mt-2 text-xs text-[var(--muted-foreground)]" data-testid="practice-summary">
            {t('Published practice')}: {ready.with_published}/{ready.total_concepts} ·{' '}
            {t('Draft awaiting review')}: {ready.awaiting_review} · {t('No verified evidence')}:{' '}
            {ready.without_evidence}
          </p>

          <ul className="mt-4 space-y-3">
            {ready.units.map((unit) => {
              const blocked =
                unit.state === 'no_evidence' || unit.state === 'ambiguous' || !status?.enabled
              return (
                <li
                  key={`${unit.module_id}:${unit.concept_id}`}
                  data-testid="practice-unit"
                  data-concept-id={unit.concept_id}
                  data-state={unit.state}
                  className="rounded-lg border border-[var(--border)] p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-sm font-medium">{unit.concept_name}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {unit.module_title}
                        {unit.objective_texts[0] ? ` · ${unit.objective_texts[0]}` : ''}
                      </p>
                    </div>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-xs ${STATE_TONE[unit.state]}`}
                    >
                      {t(STATE_KEY[unit.state])}
                    </span>
                  </div>

                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      data-testid="practice-generate"
                      disabled={blocked || Boolean(busy)}
                      onClick={() => generate(unit)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-xs font-medium text-[var(--background)] disabled:opacity-40"
                    >
                      {busy === `generate:${unit.concept_id}` && (
                        <Loader2 size={12} className="animate-spin" />
                      )}
                      {t('Generate practice')}
                    </button>
                    <span className="text-xs text-[var(--muted-foreground)]">
                      {t('Evidence')}: {unit.evidence_count}
                    </span>
                    {blocked && unit.state !== 'no_practice' && (
                      <span className="text-xs text-[var(--muted-foreground)]">
                        {t('Practice cannot be generated for this objective.')}
                      </span>
                    )}
                  </div>

                  {drafts
                    .filter(
                      (draft) =>
                        String(draft.course_context?.course_concept_id ?? '') === unit.concept_id
                    )
                    .map((draft) => (
                      <article
                        key={draft.draft_id}
                        data-testid="practice-draft"
                        data-draft-id={draft.draft_id}
                        data-draft-status={draft.status}
                        className="mt-3 rounded-lg border border-[var(--border)] bg-[var(--muted)]/20 p-3"
                      >
                        {editing?.id === draft.draft_id ? (
                          <div className="space-y-2">
                            <label className="block text-xs">
                              {t('Question')}
                              <textarea
                                data-testid="practice-edit-prompt"
                                value={editing.prompt}
                                onChange={(event) =>
                                  setEditing({ ...editing, prompt: event.target.value })
                                }
                                rows={2}
                                className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-sm"
                              />
                            </label>
                            <label className="block text-xs">
                              {t('Explanation')}
                              <textarea
                                data-testid="practice-edit-explanation"
                                value={editing.explanation}
                                onChange={(event) =>
                                  setEditing({ ...editing, explanation: event.target.value })
                                }
                                rows={2}
                                className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-sm"
                              />
                            </label>
                            <div className="flex gap-2">
                              <button
                                type="button"
                                data-testid="practice-save"
                                disabled={Boolean(busy)}
                                onClick={() => save(draft)}
                                className="rounded-lg border border-[var(--border)] px-2.5 py-1 text-xs disabled:opacity-40"
                              >
                                {t('Save changes')}
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditing(null)}
                                className="rounded-lg px-2.5 py-1 text-xs text-[var(--muted-foreground)]"
                              >
                                {t('Cancel')}
                              </button>
                            </div>
                          </div>
                        ) : (
                          <>
                            <p className="text-sm font-medium">{draft.prompt}</p>
                            <ul className="mt-2 space-y-1 text-sm">
                              {draft.options.map((option, index) => (
                                <li key={`${draft.draft_id}:${index}`} className="flex gap-2">
                                  <span className="text-[var(--muted-foreground)]">
                                    {String.fromCharCode(65 + index)}
                                  </span>
                                  <span>{option.text}</span>
                                  {option.correct && (
                                    <span className="rounded border border-emerald-500/40 px-1 text-xs text-emerald-600">
                                      {t('Answer key')}
                                    </span>
                                  )}
                                </li>
                              ))}
                            </ul>
                            <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                              {draft.explanation}
                            </p>
                            <ul className="mt-2 space-y-1 text-xs" data-testid="practice-evidence">
                              {draft.evidence.map((item, index) => (
                                <li key={`${draft.draft_id}:e${index}`}>
                                  {t('Evidence')} · {t('Page {{page}}', { page: item.page })} · “
                                  {item.quote}”
                                </li>
                              ))}
                            </ul>
                            <div className="mt-2 flex flex-wrap gap-2">
                              <button
                                type="button"
                                data-testid="practice-approve"
                                disabled={Boolean(busy) || draft.status !== 'needs_review'}
                                onClick={() => approve(draft)}
                                className="rounded-lg bg-[var(--foreground)] px-2.5 py-1 text-xs text-[var(--background)] disabled:opacity-40"
                              >
                                {t('Approve and publish')}
                              </button>
                              <button
                                type="button"
                                data-testid="practice-reject"
                                disabled={Boolean(busy) || draft.status !== 'needs_review'}
                                onClick={() => reject(draft)}
                                className="rounded-lg border border-[var(--border)] px-2.5 py-1 text-xs disabled:opacity-40"
                              >
                                {t('Reject draft')}
                              </button>
                              <button
                                type="button"
                                data-testid="practice-edit"
                                disabled={Boolean(busy) || draft.status !== 'needs_review'}
                                onClick={() =>
                                  setEditing({
                                    id: draft.draft_id,
                                    prompt: draft.prompt,
                                    explanation: draft.explanation,
                                  })
                                }
                                className="rounded-lg border border-[var(--border)] px-2.5 py-1 text-xs disabled:opacity-40"
                              >
                                {t('Edit')}
                              </button>
                            </div>
                          </>
                        )}
                      </article>
                    ))}
                </li>
              )
            })}
          </ul>
        </>
      )}
    </section>
  )
}
