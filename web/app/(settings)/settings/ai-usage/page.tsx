"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import { ArrowLeft, Info, RefreshCw, TriangleAlert } from "lucide-react";

import { MediaUsageCard } from "@/components/ai-usage/MediaUsageCard";
import { PolicyAuditCard } from "@/components/ai-usage/PolicyAuditCard";
import { fetchAuthStatus } from "@/lib/auth";
import {
  fetchMyRequests,
  fetchMyUsage,
  type UsageCounts,
  type UsagePeriod,
  type UsageRequestPage,
  type UsageSummary,
} from "@/lib/ai-usage-api";

const PERIODS: Array<{ id: UsagePeriod; label: string }> = [
  { id: "today", label: "Today" },
  { id: "last7", label: "Last 7 days" },
  { id: "last30", label: "Last 30 days" },
  { id: "all", label: "All time" },
];

const PAGE_SIZE = 10;

function nf(value: number, locale: string): string {
  return new Intl.NumberFormat(locale).format(value ?? 0);
}

function Card({
  label,
  children,
  hint,
  testId,
}: {
  label: string;
  children: React.ReactNode;
  hint?: string;
  testId?: string;
}) {
  return (
    <div
      data-testid={testId}
      className="rounded-xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900"
    >
      <p className="text-xs font-medium uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
        {label}
      </p>
      <div className="mt-1 text-2xl font-semibold text-neutral-900 dark:text-neutral-100">
        {children}
      </div>
      {hint ? (
        <p className="mt-1 text-xs leading-relaxed text-neutral-500 dark:text-neutral-400">{hint}</p>
      ) : null}
    </div>
  );
}

function CountsTable({
  title,
  empty,
  rows,
  locale,
  testId,
}: {
  title: string;
  empty: string;
  rows: Array<{ key: string; counts: UsageCounts }>;
  locale: string;
  testId: string;
}) {
  const { t } = useTranslation();
  return (
    <section
      data-testid={testId}
      className="rounded-xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900"
    >
      <h2 className="border-b border-neutral-200 px-4 py-3 text-sm font-semibold dark:border-neutral-800">
        {title}
      </h2>
      {rows.length === 0 ? (
        <p className="px-4 py-6 text-sm text-neutral-500 dark:text-neutral-400">{empty}</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
              <th className="px-4 py-2 font-medium">{title}</th>
              <th className="px-4 py-2 text-right font-medium">{t("Requests")}</th>
              <th className="px-4 py-2 text-right font-medium">{t("Confirmed tokens")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key} className="border-t border-neutral-100 dark:border-neutral-800">
                <td className="px-4 py-2">{row.key || "unknown"}</td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {nf(row.counts.requests, locale)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {nf(row.counts.total_tokens, locale)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export default function AiUsagePage() {
  const router = useRouter();
  const { t, i18n } = useTranslation();
  const locale = i18n.language || "en";

  const [ready, setReady] = useState(false);
  const [period, setPeriod] = useState<UsagePeriod>("last30");
  const [summary, setSummary] = useState<UsageSummary | null>(null);
  const [history, setHistory] = useState<UsageRequestPage | null>(null);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchAuthStatus().then((status) => {
      if (!status?.authenticated) {
        router.replace("/login");
        return;
      }
      setReady(true);
    });
  }, [router]);

  const load = useCallback(async () => {
    if (!ready) return;
    setLoading(true);
    setError("");
    try {
      const [usage, requests] = await Promise.all([
        fetchMyUsage({ period }),
        fetchMyRequests({ period, limit: PAGE_SIZE, offset }),
      ]);
      setSummary(usage);
      setHistory(requests);
    } catch (err) {
      // Sanitized message from the server, never a raw body or stack.
      setError(err instanceof Error ? err.message : t("Usage could not be loaded."));
    } finally {
      setLoading(false);
    }
  }, [period, offset, ready, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const totals = summary?.totals;
  const confirmed = totals?.confirmed;
  const byModel = useMemo(
    () =>
      Object.entries(summary?.by_model || {}).map(([key, bucket]) => ({
        key,
        counts: bucket.confirmed,
      })),
    [summary],
  );
  const byCapability = useMemo(
    () =>
      Object.entries(summary?.by_capability || {}).map(([key, bucket]) => ({
        key,
        counts: bucket.confirmed,
      })),
    [summary],
  );
  const statusRows = useMemo(() => Object.entries(totals?.request_status || {}), [totals]);
  const requests = history?.requests || [];
  const pagination = history?.pagination;

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-8" data-testid="ai-usage-page">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link
            href="/settings"
            className="mb-2 inline-flex items-center gap-1 text-sm text-neutral-500 hover:text-neutral-800 dark:text-neutral-400 dark:hover:text-neutral-200"
          >
            <ArrowLeft className="h-4 w-4" />
            {t("Settings")}
          </Link>
          <h1 className="text-2xl font-semibold">{t("AI usage")}</h1>
          <p className="mt-1 max-w-2xl text-sm text-neutral-500 dark:text-neutral-400">
            {t(
              "Token usage recorded for your account. Confirmed figures are what the provider reported; everything else is labelled separately and is never added to them.",
            )}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-lg border border-neutral-200 px-3 py-1.5 text-sm disabled:opacity-50 dark:border-neutral-700"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          {t("Refresh")}
        </button>
      </div>

      <div className="mb-6 flex flex-wrap gap-2" role="group" aria-label={t("Reporting period")}>
        {PERIODS.map((item) => (
          <button
            key={item.id}
            type="button"
            data-testid={`period-${item.id}`}
            aria-pressed={period === item.id}
            onClick={() => {
              setOffset(0);
              setPeriod(item.id);
            }}
            className={`rounded-lg border px-3 py-1.5 text-sm ${
              period === item.id
                ? "border-neutral-900 bg-neutral-900 text-white dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900"
                : "border-neutral-200 hover:bg-neutral-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
            }`}
          >
            {t(item.label)}
          </button>
        ))}
      </div>

      {error ? (
        <div
          data-testid="ai-usage-error"
          role="alert"
          className="mb-6 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200"
        >
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card
          label={t("Confirmed input tokens")}
          testId="confirmed-input"
          hint={t("Reported by the provider for requests that completed.")}
        >
          {nf(confirmed?.input_tokens ?? 0, locale)}
        </Card>
        <Card label={t("Confirmed output tokens")} testId="confirmed-output">
          {nf(confirmed?.output_tokens ?? 0, locale)}
        </Card>
        <Card
          label={t("Confirmed total tokens")}
          testId="confirmed-total"
          hint={t("This is measured usage, not an estimate.")}
        >
          {nf(confirmed?.total_tokens ?? 0, locale)}
        </Card>
        <Card
          label={t("Estimated usage")}
          testId="estimated-usage"
          hint={t("The provider reported nothing, so these tokens are an estimate.")}
        >
          {nf(totals?.estimated.total_tokens ?? 0, locale)}
        </Card>
        <Card
          label={t("Active reserved capacity")}
          testId="reserved-capacity"
          hint={t("Requests in flight. Not consumption — it has not settled yet.")}
        >
          {nf(totals?.outstanding_reserved.total_tokens ?? 0, locale)}
        </Card>
        <Card
          label={t("Conservatively held capacity")}
          testId="held-capacity"
          hint={t("The result is unknown, so the full reservation stays charged.")}
        >
          {nf(totals?.held_conservative.total_tokens ?? 0, locale)}
        </Card>
        <Card
          label={t("Released capacity")}
          testId="released-capacity"
          hint={t("Provably never sent to a provider.")}
        >
          {nf(totals?.released.total_tokens ?? 0, locale)}
        </Card>
        <Card
          label={t("Unknown-usage requests")}
          testId="unknown-usage"
          hint={t("Finished without a usable usage figure.")}
        >
          {nf(totals?.unknown_usage_requests ?? 0, locale)}
        </Card>
      </div>

      <section className="mt-6 rounded-xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <h2 className="text-sm font-semibold">{t("Request outcomes")}</h2>
        {statusRows.length === 0 ? (
          <p className="mt-2 text-sm text-neutral-500 dark:text-neutral-400">
            {t("No requests in this period.")}
          </p>
        ) : (
          <ul data-testid="status-counts" className="mt-2 flex flex-wrap gap-4 text-sm">
            {statusRows.map(([status, count]) => (
              <li key={status} className="flex items-baseline gap-2">
                <span className="tabular-nums font-semibold">{nf(count, locale)}</span>
                <span className="text-neutral-500 dark:text-neutral-400">
                  {t(status.replace(/_/g, " "))}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-2">
        <CountsTable
          title={t("Confirmed usage by model")}
          empty={t("No model usage in this period.")}
          rows={byModel}
          locale={locale}
          testId="by-model"
        />
        <CountsTable
          title={t("Confirmed usage by capability")}
          empty={t("No capability usage in this period.")}
          rows={byCapability}
          locale={locale}
          testId="by-capability"
        />
      </div>

      <section
        data-testid="request-history"
        className="mt-6 rounded-xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900"
      >
        <h2 className="border-b border-neutral-200 px-4 py-3 text-sm font-semibold dark:border-neutral-800">
          {t("Request history")}
        </h2>
        {requests.length === 0 ? (
          <p data-testid="history-empty" className="px-4 py-6 text-sm text-neutral-500 dark:text-neutral-400">
            {t("No requests recorded yet.")}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                  <th className="px-4 py-2 font-medium">{t("Time")}</th>
                  <th className="px-4 py-2 font-medium">{t("Capability")}</th>
                  <th className="px-4 py-2 font-medium">{t("Model")}</th>
                  <th className="px-4 py-2 font-medium">{t("Category")}</th>
                  <th className="px-4 py-2 text-right font-medium">{t("Tokens")}</th>
                </tr>
              </thead>
              <tbody>
                {requests.map((row) => (
                  <tr
                    key={row.reservation_id}
                    data-testid="history-row"
                    className="border-t border-neutral-100 dark:border-neutral-800"
                  >
                    <td className="whitespace-nowrap px-4 py-2 text-neutral-500 dark:text-neutral-400">
                      {row.created_at ? new Date(row.created_at).toLocaleString(locale) : "—"}
                    </td>
                    <td className="px-4 py-2">{row.capability || "—"}</td>
                    <td className="px-4 py-2">{row.model || "—"}</td>
                    <td className="px-4 py-2">{t(row.usage_category)}</td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {nf(row.tokens, locale)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="flex items-center justify-between border-t border-neutral-200 px-4 py-3 text-sm dark:border-neutral-800">
          <span data-testid="history-range" className="text-neutral-500 dark:text-neutral-400">
            {pagination
              ? t("{{from}}–{{to}} of {{total}}", {
                  from: pagination.total === 0 ? 0 : pagination.offset + 1,
                  to: Math.min(pagination.offset + requests.length, pagination.total),
                  total: pagination.total,
                })
              : ""}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              data-testid="history-prev"
              disabled={offset === 0 || loading}
              onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))}
              className="rounded-lg border border-neutral-200 px-3 py-1 disabled:opacity-40 dark:border-neutral-700"
            >
              {t("Previous")}
            </button>
            <button
              type="button"
              data-testid="history-next"
              disabled={!pagination?.has_more || loading}
              onClick={() => setOffset((value) => value + PAGE_SIZE)}
              className="rounded-lg border border-neutral-200 px-3 py-1 disabled:opacity-40 dark:border-neutral-700"
            >
              {t("Next")}
            </button>
          </div>
        </div>
      </section>

      {summary?.media ? (
        <MediaUsageCard
          media={summary.media}
          locale={locale}
          testId="media-usage"
          t={t}
        />
      ) : null}

      {summary?.policy ? (
        <PolicyAuditCard
          policy={summary.policy}
          shadow={summary.shadow}
          locale={locale}
          testId="policy-audit"
          t={t}
        />
      ) : null}

      {summary?.coverage ? (
        <aside
          data-testid="coverage-notice"
          className="mt-6 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-100"
        >
          <Info className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p>{t(summary.coverage.statement)}</p>
            {summary.coverage.unmetered.length > 0 ? (
              <p className="mt-1">
                {t("Not measured")}:{" "}
                {summary.coverage.unmetered.map((item) => t(item.capability)).join(", ")}
              </p>
            ) : null}
          </div>
        </aside>
      ) : null}
    </div>
  );
}
