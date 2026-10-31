'use client'

import { useTranslation } from 'react-i18next'
import { formatCount } from '@/lib/datetime'

/**
 * How much of a reading collection has actually been opened.
 *
 * The ring above this line is the collection's weighted percentage; this is the
 * count behind it, which stays legible when the percentage is `null` (nothing
 * opened yet). It says "started", not "read", because a saved position is the
 * furthest point the learner reached — the same meaning the library's rows use.
 *
 * When the collection holds nothing readable (still processing, failed, or of
 * unknown length) the line says so instead of "0 of 0 started", which would
 * claim a measurement that does not exist.
 */
export function ReadingStartSummary({
  started,
  ready,
}: {
  started: number
  ready: number
}) {
  const { t, i18n } = useTranslation()
  if (ready <= 0) return <>{t('No material is ready to read yet')}</>
  return (
    <>
      {t('{{started}} of {{ready}} ready materials started', {
        started: formatCount(started, i18n.language),
        ready: formatCount(ready, i18n.language),
        // Selects the plural form; the sentence interpolates the localized
        // figure above, so the plural machinery never prints a Latin number.
        count: ready,
      })}
    </>
  )
}
