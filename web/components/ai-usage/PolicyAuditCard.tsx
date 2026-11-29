"use client";

import type { PolicyAudit, ShadowSummary } from "@/lib/ai-usage-api";

/**
 * The configured usage thresholds, evaluated for audit.
 *
 * Nothing here is enforced: the card says so before it says anything else. Each
 * row is stated in its own native unit, and a dimension whose number is derived
 * (rather than measured directly) is marked ineligible for enforcement, because
 * a limit built on a conversion would stack two estimates.
 */
export function PolicyAuditCard({
  policy,
  shadow,
  locale,
  testId,
  t,
}: {
  policy: PolicyAudit;
  shadow?: ShadowSummary;
  locale: string;
  testId: string;
  t: (key: string) => string;
}) {
  if (!policy?.configured) return null;

  const nf = new Intl.NumberFormat(locale);
  const rows = Object.values(policy.dimensions ?? {});
  // Bounded, but wide enough that a day holding one verdict per configured
  // dimension (images, video, characters, seconds, tokens, chat) is visible: a
  // sample that hides the only installation-wide verdict would hide the warning
  // that belongs with it.
  const shadowRows = (shadow?.recent ?? []).slice(0, 8);

  return (
    <section
      data-testid={testId}
      className="mt-6 rounded-xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900"
    >
      <h2 className="text-sm font-medium">{t("Usage policy")}</h2>
      <p
        data-testid={`${testId}-banner`}
        className="mt-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-100"
      >
        {t("Audit only — not an enforced spending limit")}
      </p>

      <ul className="mt-3 space-y-2 text-sm">
        {rows.map((row) => (
          <li
            key={row.dimension}
            data-testid={`policy-row-${row.dimension}`}
            className="border-t border-neutral-100 pt-2 first:border-t-0 first:pt-0 dark:border-neutral-800"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="font-medium">{t(row.dimension)}</span>
              <span className="tabular-nums text-neutral-600 dark:text-neutral-300">
                {nf.format(row.upper_bound)} / {nf.format(row.threshold)} {t(row.unit)}
                <span className="ml-2 text-xs">
                  {row.window === "hourly" ? t("per UTC hour") : t("per UTC day")}
                </span>
              </span>
            </div>
            <div className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
              <span className="mr-3">
                {t("Confirmed")}: {nf.format(row.confirmed)}
              </span>
              <span className="mr-3">
                {t("Estimated")}: {nf.format(row.estimated)}
              </span>
              <span className="mr-3">
                {t("Reserved")}: {nf.format(row.reserved)}
              </span>
              <span className="mr-3">
                {t("Held")}: {nf.format(row.held_conservative)}
              </span>
              {row.enforcement_eligible ? null : (
                <span className="mr-3 text-amber-700 dark:text-amber-300">
                  {t("Derived — not enforceable")}
                </span>
              )}
              {row.status !== "within_limit" ? (
                <span
                  data-testid={`policy-status-${row.dimension}`}
                  className="text-amber-700 dark:text-amber-300"
                >
                  {row.status === "exceeded_by_confirmed"
                    ? t("Over threshold")
                    : t("Within threshold only if unconfirmed usage is zero")}
                </span>
              ) : null}
            </div>
          </li>
        ))}
      </ul>

      <p className="mt-3 text-xs text-neutral-500 dark:text-neutral-400">{t(policy.statement)}</p>

      {shadow && shadow.evaluations > 0 ? (
        <div
          data-testid={`${testId}-shadow`}
          className="mt-4 border-t border-neutral-100 pt-3 dark:border-neutral-800"
        >
          <h3 className="text-sm font-medium">{t("Shadow evaluation")}</h3>
          <p
            data-testid={`${testId}-shadow-status`}
            className="mt-1 text-xs text-neutral-500 dark:text-neutral-400"
          >
            {t("Shadow only — no request was refused")}
          </p>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs tabular-nums">
            <span data-testid={`${testId}-shadow-evaluations`}>
              {t("Evaluations")}: {nf.format(shadow.evaluations)}
            </span>
            <span
              data-testid={`${testId}-shadow-would-deny`}
              className={
                shadow.would_deny > 0 ? "text-amber-700 dark:text-amber-300" : undefined
              }
            >
              {t("Would deny")}: {nf.format(shadow.would_deny)}
            </span>
            <span data-testid={`${testId}-shadow-indeterminate`}>
              {t("Indeterminate")}: {nf.format(shadow.indeterminate)}
            </span>

          </div>
          {shadow.atomic_across_owners === false ? (
            <p
              data-testid={`${testId}-shadow-atomicity`}
              className="mt-1 text-xs text-amber-700 dark:text-amber-300"
            >
              {t(
                "An installation-wide verdict is a report across independent per-owner databases, not an atomic installation-wide admission.",
              )}
            </p>
          ) : null}
          {shadowRows.length > 0 ? (
            <ul className="mt-2 space-y-1 text-xs text-neutral-600 dark:text-neutral-300">
              {shadowRows.map((row, index) => (
                <li
                  key={`${row.created_at}-${row.dimension}-${index}`}
                  data-testid={`${testId}-shadow-row-${index}`}
                  className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-3 gap-y-0.5 border-t border-neutral-100 pt-1 first:border-t-0 dark:border-neutral-800"
                >
                  <span className="min-w-0 break-words">
                    {row.dimension ? t(row.dimension) : t("Capability")}
                  </span>
                  <span className="tabular-nums text-right text-neutral-500 dark:text-neutral-400">
                    {row.dimension === ""
                      ? t("No verified native unit")
                      : row.projected === null
                        ? `${t("No bounded estimate")} / ${nf.format(row.threshold ?? 0)} ${t(row.unit)}`
                        : `${nf.format(row.projected)} / ${nf.format(row.threshold ?? 0)} ${t(row.unit)}`}
                  </span>
                  {/* The verdict leads its own line: at the right of the number it
                      is the word that gets clipped, and it is the word that
                      matters. Which rows it rests on, how far it reaches, and
                      whether one transaction could have covered that reach follow. */}
                  <div className="col-span-2 flex flex-wrap items-baseline gap-x-3 text-[11px]">
                    <span className="text-amber-700 dark:text-amber-300">
                      {t(
                        row.verdict === "would_admit"
                          ? "Within threshold"
                          : row.verdict === "would_deny"
                            ? "Projected over threshold"
                            : row.verdict === "not_enforceable"
                              ? "Not enforceable"
                              : "Indeterminate",
                      )}
                    </span>
                    <span
                      data-testid={`${testId}-shadow-scope-${index}`}
                      className="text-neutral-500 dark:text-neutral-400"
                    >
                      {row.atomic_across_owners ? t("This user") : t("Installation")}
                    </span>
                    <span
                      data-testid={`${testId}-shadow-contributors-${index}`}
                      className="text-neutral-500 dark:text-neutral-400"
                    >
                      {t("Reservations")}: {nf.format(row.contributing?.count ?? 0)}
                    </span>
                    {row.atomic_across_owners ? null : (
                      <span
                        data-testid={`${testId}-shadow-nonatomic-${index}`}
                        className="text-amber-700 dark:text-amber-300"
                      >
                        {t("Non-atomic across owners")}
                      </span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
