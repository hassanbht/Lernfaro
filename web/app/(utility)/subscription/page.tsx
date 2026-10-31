"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import { ArrowLeft, Info, RefreshCw } from "lucide-react";

import {
  FeaturePage,
  PageHeader,
  pageActionClass,
} from "@/components/layout/FeaturePage";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { normalizeLanguage } from "@/i18n/languages";
import { formatDate, type Language } from "@/lib/datetime";
import {
  CommerceApiError,
  fetchMySubscription,
  type EntitlementSummary,
  type SubscriptionResponse,
} from "@/lib/commerce-api";
import {
  STATUS_LABEL_KEYS,
  activeEntitlement,
  renewalLabelKey,
  sourceLabelKey,
  statusTone,
} from "@/lib/commerce-display";

const TONE_CLASSES: Record<string, string> = {
  positive: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400",
  pending: "bg-amber-500/15 text-amber-700 dark:text-amber-400",
  muted: "bg-[var(--muted)]/70 text-[var(--muted-foreground)]",
  negative: "bg-red-500/15 text-red-700 dark:text-red-400",
};

function formatIso(value: string | null, lang: Language): string | null {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  try {
    return formatDate(date, lang);
  } catch {
    return null;
  }
}

function StatusBadge({ status }: { status: EntitlementSummary["status"] }) {
  const { t } = useTranslation();
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
        TONE_CLASSES[statusTone(status)]
      }`}
    >
      {t(STATUS_LABEL_KEYS[status])}
    </span>
  );
}

/**
 * The account's own subscription.
 *
 * Everything shown is server state: the effective status, the dates and the
 * renewal mode. An account with no records sees an explanation, never a
 * simulated subscription.
 */
export default function SubscriptionPage() {
  const router = useRouter();
  const { t, i18n } = useTranslation();
  const locale = normalizeLanguage(i18n.language) as Language;
  const { enabled, authenticated, loading: authLoading } = useAuthStatus();

  const [data, setData] = useState<SubscriptionResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (authLoading) return;
    if (enabled && !authenticated) {
      router.replace("/login");
      return;
    }
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError("");
      try {
        const subscription = await fetchMySubscription(locale);
        if (!cancelled) setData(subscription);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof CommerceApiError && err.code === "entitlement-storage-unavailable"
            ? t("Subscription records are temporarily unavailable.")
            : t("Failed to load subscription"),
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [authLoading, enabled, authenticated, locale, router, t]);

  const entitlements = data?.entitlements ?? [];
  const current = activeEntitlement(entitlements);
  const history = entitlements.filter((item) => item.id !== current?.id);

  return (
    <FeaturePage>
      <div>
        <Link
          href="/profile"
          className="mb-4 inline-flex items-center gap-1.5 text-sm text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
        >
          <ArrowLeft size={16} />
          {t("Back")}
        </Link>
        <PageHeader
          title={t("My subscription")}
          description={t("Your plan, its validity and its renewal state")}
          action={
            <Link href="/plans" className={pageActionClass("secondary")}>
              {t("See available plans")}
            </Link>
          }
        />
      </div>

      {error && (
        <div
          role="alert"
          className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-red-500/40 px-3 py-1.5 transition-colors hover:bg-red-500/10"
          >
            <RefreshCw size={14} aria-hidden="true" />
            {t("Retry")}
          </button>
        </div>
      )}

      {loading ? (
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] py-16 text-center text-sm text-[var(--muted-foreground)]">
          {t("Loading…")}
        </div>
      ) : (
        <>
          {!current ? (
            <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] px-6 py-12 text-center">
              <h2 className="text-base font-semibold text-[var(--foreground)]">
                {t("No active subscription")}
              </h2>
              <p className="mx-auto mt-2 max-w-xl text-sm text-[var(--muted-foreground)]">
                {t(
                  "This account has no active plan. A plan granted by your administrator or purchased later will appear here.",
                )}
              </p>
            </div>
          ) : (
            <section
              aria-labelledby="current-plan-heading"
              className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h2
                    id="current-plan-heading"
                    className="text-lg font-semibold text-[var(--foreground)]"
                  >
                    {current.plan?.name ?? current.plan_id}
                  </h2>
                  {current.plan?.description && (
                    <p className="mt-1 text-sm text-[var(--muted-foreground)]">
                      {current.plan.description}
                    </p>
                  )}
                </div>
                <StatusBadge status={current.status} />
              </div>

              <dl className="mt-5 grid gap-4 text-sm sm:grid-cols-2">
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]">
                    {t("Starts")}
                  </dt>
                  <dd className="mt-1 text-[var(--foreground)]">
                    {formatIso(current.starts_at, locale) ?? t("Not set")}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]">
                    {t("Expires")}
                  </dt>
                  <dd className="mt-1 text-[var(--foreground)]">
                    {formatIso(current.expires_at, locale) ?? t("Not set")}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]">
                    {t("Renewal")}
                  </dt>
                  <dd className="mt-1 text-[var(--foreground)]">
                    {t(renewalLabelKey(current.renewal))}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]">
                    {t("Source")}
                  </dt>
                  <dd className="mt-1 text-[var(--foreground)]">
                    {t(sourceLabelKey(current.source))}
                  </dd>
                </div>
              </dl>

              {current.cancel_at_period_end && (
                <p className="mt-4 flex items-start gap-2 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400">
                  <Info size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
                  {t("This plan ends at the end of the current period and will not renew.")}
                </p>
              )}

              {current.features.length > 0 && (
                <>
                  <h3 className="mt-5 text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]">
                    {t("Features included")}
                  </h3>
                  <ul className="mt-2 flex flex-wrap gap-2">
                    {current.features.map((feature) => (
                      <li
                        key={feature}
                        className="rounded-full bg-[var(--muted)]/60 px-2.5 py-1 text-xs text-[var(--foreground)]"
                      >
                        {feature}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>
          )}

          {!data?.catalog_configured && (
            <p className="mt-4 flex items-start gap-2 text-sm text-[var(--muted-foreground)]">
              <Info size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
              {t("No plan catalog is configured on this deployment yet.")}
            </p>
          )}

          {history.length > 0 && (
            <section aria-labelledby="subscription-history-heading" className="mt-8">
              <h2
                id="subscription-history-heading"
                className="text-sm font-semibold text-[var(--foreground)]"
              >
                {t("Subscription history")}
              </h2>
              <ul className="mt-3 divide-y divide-[var(--border)] rounded-2xl border border-[var(--border)] bg-[var(--card)]">
                {history.map((item) => (
                  <li
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-sm"
                  >
                    <div className="min-w-0">
                      <p className="font-medium text-[var(--foreground)]">
                        {item.plan?.name ?? item.plan_id}
                      </p>
                      <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">
                        {formatIso(item.starts_at, locale) ?? t("Not set")}
                        {" – "}
                        {formatIso(item.expires_at, locale) ?? t("Not set")}
                      </p>
                    </div>
                    <StatusBadge status={item.status} />
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </FeaturePage>
  );
}
