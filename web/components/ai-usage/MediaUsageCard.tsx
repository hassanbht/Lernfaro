"use client";

import type { MediaSummary } from "@/lib/ai-usage-api";

/**
 * Media usage, in provider units.
 *
 * Images and video seconds are not tokens, so this card deliberately never
 * renders a token figure and is never folded into the token totals above it.
 * A provider that reported no usage leaves the invocation marked "charge
 * unknown" instead of showing a zero.
 */
export function MediaUsageCard({
  media,
  locale,
  testId,
  t,
}: {
  media: MediaSummary;
  locale: string;
  testId: string;
  t: (key: string) => string;
}) {
  const rows = Object.values(media.by_capability ?? {});
  const nf = new Intl.NumberFormat(locale);

  return (
    <section
      data-testid={testId}
      className="mt-6 rounded-xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900"
    >
      <h2 className="text-sm font-medium">{t("Media generation")}</h2>
      {rows.length === 0 ? (
        <p
          data-testid={`${testId}-empty`}
          className="mt-2 text-sm text-neutral-500 dark:text-neutral-400"
        >
          {t("No image or video generation recorded for this period.")}
        </p>
      ) : (
        <ul className="mt-3 space-y-2 text-sm">
          {rows.map((row) => (
            <li
              key={row.capability}
              data-testid={`media-row-${row.capability}`}
              className="flex flex-wrap items-baseline justify-between gap-2 border-t border-neutral-100 pt-2 first:border-t-0 first:pt-0 dark:border-neutral-800"
            >
              <span className="font-medium">{t(row.capability)}</span>
              <span className="text-neutral-600 dark:text-neutral-300">
                {Object.entries(row.units ?? {}).map(([unit, counts]) => (
                  <span key={unit} className="mr-3 tabular-nums">
                    {t(unit)}: {nf.format(counts.observed)}
                    {counts.requested !== counts.observed
                      ? ` / ${nf.format(counts.requested)} ${t("requested")}`
                      : ""}
                  </span>
                ))}
                <span className="tabular-nums">
                  {t("Invocations")}: {nf.format(row.invocations)}
                </span>
              </span>
              {row.charge_unknown > 0 ? (
                <span
                  data-testid={`media-unknown-${row.capability}`}
                  className="rounded-full border border-amber-300 px-2 py-0.5 text-xs text-amber-800 dark:border-amber-800 dark:text-amber-200"
                >
                  {t("Charge unknown")}: {nf.format(row.charge_unknown)}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-neutral-500 dark:text-neutral-400">
        {t(
          "Media is counted in provider units, never in tokens. A provider that reports no usage leaves the charge unknown.",
        )}
      </p>
    </section>
  );
}
