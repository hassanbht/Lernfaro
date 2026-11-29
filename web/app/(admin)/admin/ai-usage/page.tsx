"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import { ArrowLeft, Info, RefreshCw, ShieldAlert, TriangleAlert } from "lucide-react";

import { MediaUsageCard } from "@/components/ai-usage/MediaUsageCard";
import { PolicyAuditCard } from "@/components/ai-usage/PolicyAuditCard";
import { fetchAuthStatus } from "@/lib/auth";
import {
  fetchAdminRequests,
  fetchDiagnostics,
  fetchInstallationUsage,
  fetchReconciliationDetail,
  fetchReconciliationQueue,
  fetchUsersUsage,
  newIdempotencyKey,
  reconcileReservation,
  type Diagnostics,
  type ReconciliationDetail,
  type ReconciliationProposal,
  type ReconciliationQueue,
  type UsageBucket,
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

const PAGE_SIZE = 20;

function nf(value: number, locale: string): string {
  return new Intl.NumberFormat(locale).format(value ?? 0);
}

function BucketCards({ bucket, locale }: { bucket: UsageBucket | undefined; locale: string }) {
  const { t } = useTranslation();
  const items = [
    { label: "Confirmed", value: bucket?.confirmed.total_tokens ?? 0, testId: "admin-confirmed" },
    { label: "Estimated", value: bucket?.estimated.total_tokens ?? 0, testId: "admin-estimated" },
    {
      label: "Active reserved capacity",
      value: bucket?.outstanding_reserved.total_tokens ?? 0,
      testId: "admin-reserved",
    },
    {
      label: "Conservatively held capacity",
      value: bucket?.held_conservative.total_tokens ?? 0,
      testId: "admin-held",
    },
    { label: "Released capacity", value: bucket?.released.total_tokens ?? 0, testId: "admin-released" },
  ];
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
      {items.map((item) => (
        <div
          key={item.testId}
          data-testid={item.testId}
          className="rounded-xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900"
        >
          <p className="text-xs font-medium uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
            {t(item.label)}
          </p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{nf(item.value, locale)}</p>
        </div>
      ))}
    </div>
  );
}

function Breakdown({
  title,
  entries,
  locale,
  testId,
}: {
  title: string;
  entries: Array<[string, UsageBucket]>;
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
      {entries.length === 0 ? (
        <p className="px-4 py-6 text-sm text-neutral-500 dark:text-neutral-400">
          {t("Nothing recorded in this period.")}
        </p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
              <th className="px-4 py-2 font-medium">{t("Name")}</th>
              <th className="px-4 py-2 text-right font-medium">{t("Requests")}</th>
              <th className="px-4 py-2 text-right font-medium">{t("Confirmed")}</th>
              <th className="px-4 py-2 text-right font-medium">{t("Held")}</th>
            </tr>
          </thead>
          <tbody>
            {entries.map(([name, bucket]) => (
              <tr key={name} className="border-t border-neutral-100 dark:border-neutral-800">
                <td className="px-4 py-2">{name || t("unknown")}</td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {nf(bucket.confirmed.requests, locale)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {nf(bucket.confirmed.total_tokens, locale)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {nf(bucket.held_conservative.total_tokens, locale)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export default function AdminAiUsagePage() {
  const router = useRouter();
  const { t, i18n } = useTranslation();
  const locale = i18n.language || "en";

  const [ready, setReady] = useState(false);
  const [tab, setTab] = useState<"overview" | "requests" | "reconciliation">("overview");
  const [period, setPeriod] = useState<UsagePeriod>("last30");
  const [summary, setSummary] = useState<UsageSummary | null>(null);
  const [users, setUsers] = useState<UsageSummary | null>(null);
  const [diagnostics, setDiagnostics] = useState<Diagnostics | null>(null);
  const [history, setHistory] = useState<UsageRequestPage | null>(null);
  const [queue, setQueue] = useState<ReconciliationQueue | null>(null);
  const [detail, setDetail] = useState<ReconciliationDetail | null>(null);
  // The queue row's own proposals: the server's verdict for *that* row, so the
  // buttons cannot follow a stale detail response from a previously reviewed one.
  const [rowProposals, setRowProposals] = useState<ReconciliationProposal[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [ownerFilter, setOwnerFilter] = useState("");
  const [capabilityFilter, setCapabilityFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [queueOffset, setQueueOffset] = useState(0);
  const [justification, setJustification] = useState("");
  const [reasonCode, setReasonCode] = useState("ambiguous_usage");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchAuthStatus().then((status) => {
      if (!status?.authenticated) {
        router.replace("/login");
        return;
      }
      if (status.role !== "admin") {
        router.replace("/");
        return;
      }
      setReady(true);
    });
  }, [router]);

  const load = useCallback(async () => {
    if (!ready) return;
    setBusy(true);
    setError("");
    try {
      const [installation, perUser, requests, diag] = await Promise.all([
        fetchInstallationUsage({ period }),
        fetchUsersUsage({ period }),
        fetchAdminRequests({
          period,
          limit: PAGE_SIZE,
          offset,
          user_id: ownerFilter || undefined,
          capability: capabilityFilter || undefined,
        }),
        fetchDiagnostics({ period }),
      ]);
      setSummary(installation);
      setUsers(perUser);
      setHistory(requests);
      setDiagnostics(diag);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Usage could not be loaded."));
    } finally {
      setBusy(false);
    }
  }, [capabilityFilter, offset, ownerFilter, period, ready, t]);

  const loadQueue = useCallback(async () => {
    if (!ready) return;
    setBusy(true);
    setError("");
    try {
      setQueue(
        await fetchReconciliationQueue({ period, limit: PAGE_SIZE, offset: queueOffset }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : t("The reconciliation queue could not be loaded."));
    } finally {
      setBusy(false);
    }
  }, [period, queueOffset, ready, t]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (tab === "reconciliation") void loadQueue();
  }, [tab, loadQueue]);

  const openDetail = useCallback(
    async (
      reservationId: string,
      ownerId: string,
      proposals: ReconciliationProposal[] = [],
    ) => {
      setSelected(reservationId);
      setRowProposals(proposals);
      setDetail(null);
      setError("");
      try {
        setDetail(
          await fetchReconciliationDetail(reservationId, { period, owner_id: ownerId }),
        );
      } catch (err) {
        setError(err instanceof Error ? err.message : t("The reservation could not be loaded."));
      }
    },
    [period, t],
  );

  async function applyDecision(action: ReconciliationProposal["action"]) {
    if (!detail || !selected) return;
    if (!justification.trim()) {
      setError(t("A reason is required for this decision."));
      return;
    }
    setBusy(true);
    setError("");
    try {
      await reconcileReservation(selected, {
        owner_id: detail.owner_id,
        action,
        reason_code: reasonCode,
        idempotency_key: newIdempotencyKey(),
        justification: justification.trim(),
      });
      setJustification("");
      await loadQueue();
      await openDetail(selected, detail.owner_id);
      await load();
    } catch (err) {
      // 409 carries the authoritative current state; reload rather than guess.
      setError(err instanceof Error ? err.message : t("The decision was refused."));
      await loadQueue();
      await openDetail(selected, detail.owner_id);
    } finally {
      setBusy(false);
    }
  }

  const userEntries = useMemo(() => Object.entries(users?.by_user || {}), [users]);
  const capabilityEntries = useMemo(() => Object.entries(summary?.by_capability || {}), [summary]);
  const modelEntries = useMemo(() => Object.entries(summary?.by_model || {}), [summary]);
  const providerEntries = useMemo(() => Object.entries(summary?.by_provider || {}), [summary]);
  const releaseAllowed = rowProposals.some(
    (item) => item.action === "release_proven_non_dispatched" && item.allowed,
  );
  const statusEntries = useMemo(
    () => Object.entries(summary?.totals.request_status || {}),
    [summary],
  );
  const rows = history?.requests || [];
  const queueRows = queue?.reservations || [];

  return (
    <div className="mx-auto w-full max-w-6xl px-4 py-8" data-testid="admin-ai-usage-page">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link
            href="/admin/users"
            className="mb-2 inline-flex items-center gap-1 text-sm text-neutral-500 hover:text-neutral-800 dark:text-neutral-400 dark:hover:text-neutral-200"
          >
            <ArrowLeft className="h-4 w-4" />
            {t("Administration")}
          </Link>
          <h1 className="text-2xl font-semibold">{t("Installation AI usage")}</h1>
          <p className="mt-1 max-w-2xl text-sm text-neutral-500 dark:text-neutral-400">
            {t(
              "Recorded AI usage across every account ledger on this installation. Read-only apart from the reviewed decisions below.",
            )}
          </p>
        </div>
        <button
          type="button"
          onClick={() => (tab === "reconciliation" ? void loadQueue() : void load())}
          disabled={busy}
          className="inline-flex items-center gap-2 rounded-lg border border-neutral-200 px-3 py-1.5 text-sm disabled:opacity-50 dark:border-neutral-700"
        >
          <RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} />
          {t("Refresh")}
        </button>
      </div>

      <div className="mb-4 flex flex-wrap gap-2" role="tablist">
        {(
          [
            ["overview", "Overview"],
            ["requests", "Request history"],
            ["reconciliation", "Reconciliation"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            data-testid={`tab-${id}`}
            onClick={() => setTab(id)}
            className={`rounded-lg border px-3 py-1.5 text-sm ${
              tab === id
                ? "border-neutral-900 bg-neutral-900 text-white dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900"
                : "border-neutral-200 hover:bg-neutral-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
            }`}
          >
            {t(label)}
          </button>
        ))}
      </div>

      <div className="mb-6 flex flex-wrap gap-2" role="group" aria-label={t("Reporting period")}>
        {PERIODS.map((item) => (
          <button
            key={item.id}
            type="button"
            data-testid={`admin-period-${item.id}`}
            aria-pressed={period === item.id}
            onClick={() => {
              setOffset(0);
              setQueueOffset(0);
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
          data-testid="admin-ai-usage-error"
          role="alert"
          className="mb-6 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200"
        >
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      {tab === "overview" ? (
        <div className="space-y-4">
          <BucketCards bucket={summary?.totals} locale={locale} />
          {statusEntries.length > 0 ? (
            <section
              data-testid="admin-status-distribution"
              className="rounded-xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900"
            >
              <h2 className="text-sm font-semibold">{t("Request status distribution")}</h2>
              <ul className="mt-2 flex flex-wrap gap-4 text-sm">
                {statusEntries.map(([status, count]) => (
                  <li key={status} className="flex items-baseline gap-2">
                    <span className="tabular-nums font-semibold">{nf(count, locale)}</span>
                    <span className="text-neutral-500 dark:text-neutral-400">
                      {t(status.replace(/_/g, " "))}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
          <Breakdown
            title={t("Usage by user")}
            entries={userEntries}
            locale={locale}
            testId="admin-by-user"
          />
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Breakdown
              title={t("Usage by capability")}
              entries={capabilityEntries}
              locale={locale}
              testId="admin-by-capability"
            />
            <Breakdown
              title={t("Usage by model")}
              entries={modelEntries}
              locale={locale}
              testId="admin-by-model"
            />
          </div>
          <Breakdown
            title={t("Usage by provider")}
            entries={providerEntries}
            locale={locale}
            testId="admin-by-provider"
          />
          {diagnostics ? (
            <section
              data-testid="admin-diagnostics"
              className="rounded-xl border border-neutral-200 bg-white p-4 text-sm dark:border-neutral-800 dark:bg-neutral-900"
            >
              <h2 className="font-semibold">{t("Ledger diagnostics")}</h2>
              <dl className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div>
                  <dt className="text-neutral-500 dark:text-neutral-400">{t("Ledgers read")}</dt>
                  <dd className="tabular-nums">{nf(diagnostics.ledgers?.length ?? 0, locale)}</dd>
                </div>
                <div>
                  <dt className="text-neutral-500 dark:text-neutral-400">
                    {t("Stale reservations")}
                  </dt>
                  <dd className="tabular-nums">
                    {nf(diagnostics.totals?.stale_reservations.requests ?? 0, locale)}
                  </dd>
                </div>
                <div>
                  <dt className="text-neutral-500 dark:text-neutral-400">{t("Unknown usage")}</dt>
                  <dd className="tabular-nums">
                    {nf(diagnostics.totals?.unknown_usage_requests ?? 0, locale)}
                  </dd>
                </div>
                <div>
                  <dt className="text-neutral-500 dark:text-neutral-400">{t("Truncated")}</dt>
                  <dd>{summary?.truncated ? t("yes") : t("no")}</dd>
                </div>
              </dl>
            </section>
          ) : null}
        </div>
      ) : null}

      {tab === "requests" ? (
        <section
          data-testid="admin-requests"
          className="rounded-xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div className="flex flex-wrap gap-2 border-b border-neutral-200 p-4 dark:border-neutral-800">
            <input
              data-testid="filter-owner"
              value={ownerFilter}
              onChange={(event) => {
                setOffset(0);
                setOwnerFilter(event.target.value);
              }}
              placeholder={t("Filter by account id")}
              className="rounded-lg border border-neutral-200 px-3 py-1.5 text-sm dark:border-neutral-700 dark:bg-neutral-950"
            />
            <input
              data-testid="filter-capability"
              value={capabilityFilter}
              onChange={(event) => {
                setOffset(0);
                setCapabilityFilter(event.target.value);
              }}
              placeholder={t("Filter by capability")}
              className="rounded-lg border border-neutral-200 px-3 py-1.5 text-sm dark:border-neutral-700 dark:bg-neutral-950"
            />
          </div>
          {rows.length === 0 ? (
            <p data-testid="admin-requests-empty" className="px-4 py-6 text-sm text-neutral-500 dark:text-neutral-400">
              {t("No requests recorded for this filter.")}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                    <th className="px-4 py-2 font-medium">{t("Owner")}</th>
                    <th className="px-4 py-2 font-medium">{t("Time")}</th>
                    <th className="px-4 py-2 font-medium">{t("Capability")}</th>
                    <th className="px-4 py-2 font-medium">{t("Model")}</th>
                    <th className="px-4 py-2 font-medium">{t("Category")}</th>
                    <th className="px-4 py-2 text-right font-medium">{t("Tokens")}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr
                      key={row.reservation_id}
                      data-testid="admin-request-row"
                      className="border-t border-neutral-100 dark:border-neutral-800"
                    >
                      <td className="px-4 py-2">{row.owner_id || "—"}</td>
                      <td className="whitespace-nowrap px-4 py-2 text-neutral-500 dark:text-neutral-400">
                        {row.created_at ? new Date(row.created_at).toLocaleString(locale) : "—"}
                      </td>
                      <td className="px-4 py-2">{row.capability || "—"}</td>
                      <td className="px-4 py-2">{row.model || "—"}</td>
                      <td className="px-4 py-2">{t(row.usage_category)}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{nf(row.tokens, locale)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex items-center justify-between border-t border-neutral-200 px-4 py-3 text-sm dark:border-neutral-800">
            <span className="text-neutral-500 dark:text-neutral-400">
              {history
                ? t("{{from}}–{{to}} of {{total}}", {
                    from: history.pagination.total === 0 ? 0 : history.pagination.offset + 1,
                    to: Math.min(history.pagination.offset + rows.length, history.pagination.total),
                    total: history.pagination.total,
                  })
                : ""}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                data-testid="admin-requests-prev"
                disabled={offset === 0 || busy}
                onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))}
                className="rounded-lg border border-neutral-200 px-3 py-1 disabled:opacity-40 dark:border-neutral-700"
              >
                {t("Previous")}
              </button>
              <button
                type="button"
                data-testid="admin-requests-next"
                disabled={!history?.pagination.has_more || busy}
                onClick={() => setOffset((value) => value + PAGE_SIZE)}
                className="rounded-lg border border-neutral-200 px-3 py-1 disabled:opacity-40 dark:border-neutral-700"
              >
                {t("Next")}
              </button>
            </div>
          </div>
        </section>
      ) : null}

      {tab === "reconciliation" ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <section
            data-testid="reconciliation-queue"
            className="rounded-xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900"
          >
            <h2 className="border-b border-neutral-200 px-4 py-3 text-sm font-semibold dark:border-neutral-800">
              {t("Unresolved reservations")}
            </h2>
            {queueRows.length === 0 ? (
              <p data-testid="queue-empty" className="px-4 py-6 text-sm text-neutral-500 dark:text-neutral-400">
                {t("Nothing needs review in this period.")}
              </p>
            ) : (
              <ul>
                {queueRows.map((row) => {
                  const release = row.proposals.find(
                    (item) => item.action === "release_proven_non_dispatched",
                  );
                  return (
                    <li
                      key={row.reservation_id}
                      className="border-t border-neutral-100 px-4 py-3 text-sm first:border-t-0 dark:border-neutral-800"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <p className="truncate font-mono text-xs text-neutral-500 dark:text-neutral-400">
                            {row.reservation_id}
                          </p>
                          <p className="mt-1">
                            {row.owner_id || t("unknown")} · {row.capability || "—"} ·{" "}
                            {row.model || "—"}
                          </p>
                          <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
                            {t(row.reservation_state)} · {t(row.usage_category)} ·{" "}
                            {row.dispatch_state === "not_attempted"
                              ? t("never attempted")
                              : t("dispatch may have occurred")}
                          </p>
                        </div>
                        <button
                          type="button"
                          data-testid="review-row"
                          onClick={() =>
                            void openDetail(row.reservation_id, row.owner_id, row.proposals)
                          }
                          className="shrink-0 rounded-lg border border-neutral-200 px-3 py-1 text-xs dark:border-neutral-700"
                        >
                          {t("Review")}
                        </button>
                      </div>
                      {release && !release.allowed ? (
                        <p className="mt-2 text-xs text-neutral-500 dark:text-neutral-400">
                          {t("Release unavailable")}: {release.reason}
                        </p>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            )}
            <div className="flex items-center justify-between border-t border-neutral-200 px-4 py-3 text-sm dark:border-neutral-800">
              <span className="text-neutral-500 dark:text-neutral-400">
                {queue
                  ? t("{{from}}–{{to}} of {{total}}", {
                      from: queue.pagination.total === 0 ? 0 : queue.pagination.offset + 1,
                      to: Math.min(
                        queue.pagination.offset + queueRows.length,
                        queue.pagination.total,
                      ),
                      total: queue.pagination.total,
                    })
                  : ""}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  data-testid="queue-prev"
                  disabled={queueOffset === 0 || busy}
                  onClick={() => setQueueOffset((value) => Math.max(0, value - PAGE_SIZE))}
                  className="rounded-lg border border-neutral-200 px-3 py-1 disabled:opacity-40 dark:border-neutral-700"
                >
                  {t("Previous")}
                </button>
                <button
                  type="button"
                  data-testid="queue-next"
                  disabled={!queue?.pagination.has_more || busy}
                  onClick={() => setQueueOffset((value) => value + PAGE_SIZE)}
                  className="rounded-lg border border-neutral-200 px-3 py-1 disabled:opacity-40 dark:border-neutral-700"
                >
                  {t("Next")}
                </button>
              </div>
            </div>
          </section>

          <section
            data-testid="reconciliation-detail"
            className="rounded-xl border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900"
          >
            <h2 className="text-sm font-semibold">{t("Decision")}</h2>
            {!detail ? (
              <p className="mt-2 text-sm text-neutral-500 dark:text-neutral-400">
                {t("Choose a reservation to review.")}
              </p>
            ) : (
              <div className="mt-3 space-y-3 text-sm">
                <dl className="grid grid-cols-2 gap-2">
                  <div>
                    <dt className="text-neutral-500 dark:text-neutral-400">{t("Owner")}</dt>
                    <dd className="font-mono text-xs">{detail.owner_id}</dd>
                  </div>
                  <div>
                    <dt className="text-neutral-500 dark:text-neutral-400">{t("State")}</dt>
                    <dd>{String(detail.reservation.reservation_state ?? "—")}</dd>
                  </div>
                  <div>
                    <dt className="text-neutral-500 dark:text-neutral-400">{t("Held capacity")}</dt>
                    <dd className="tabular-nums">
                      {nf(Number(detail.reservation.charged_tokens ?? 0), locale)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-neutral-500 dark:text-neutral-400">
                      {t("Reported usage")}
                    </dt>
                    <dd className="tabular-nums">
                      {detail.reservation.reported_tokens === null ||
                      detail.reservation.reported_tokens === undefined
                        ? t("none reported")
                        : nf(Number(detail.reservation.reported_tokens), locale)}
                    </dd>
                  </div>
                </dl>

                <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-100">
                  <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>
                    {t(
                      "Reviewed decisions are audited and cannot be edited. Capacity is only released when the ledger proves the request was never sent.",
                    )}
                  </span>
                </div>

                <label className="block">
                  <span className="text-neutral-500 dark:text-neutral-400">{t("Reason code")}</span>
                  <select
                    data-testid="reason-code"
                    value={reasonCode}
                    onChange={(event) => setReasonCode(event.target.value)}
                    className="mt-1 w-full rounded-lg border border-neutral-200 px-3 py-1.5 dark:border-neutral-700 dark:bg-neutral-950"
                  >
                    {(queue?.reason_codes || ["ambiguous_usage"]).map((code) => (
                      <option key={code} value={code}>
                        {t(code.replace(/_/g, " "))}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block">
                  <span className="text-neutral-500 dark:text-neutral-400">
                    {t("Reason (required)")}
                  </span>
                  <textarea
                    data-testid="justification"
                    value={justification}
                    onChange={(event) => setJustification(event.target.value)}
                    rows={3}
                    className="mt-1 w-full rounded-lg border border-neutral-200 px-3 py-1.5 dark:border-neutral-700 dark:bg-neutral-950"
                  />
                </label>

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    data-testid="action-review"
                    disabled={busy}
                    onClick={() => void applyDecision("mark_reviewed_hold_retained")}
                    className="rounded-lg border border-neutral-200 px-3 py-1.5 disabled:opacity-40 dark:border-neutral-700"
                  >
                    {t("Review and retain hold")}
                  </button>
                  <button
                    type="button"
                    data-testid="action-release"
                    disabled={busy || !releaseAllowed}
                    onClick={() => void applyDecision("release_proven_non_dispatched")}
                    className="rounded-lg border border-red-200 px-3 py-1.5 text-red-700 disabled:cursor-not-allowed disabled:opacity-40 dark:border-red-900 dark:text-red-300"
                  >
                    {t("Release capacity")}
                  </button>
                </div>
                {!releaseAllowed ? (
                  <p
                    data-testid="release-unavailable"
                    className="text-xs text-neutral-500 dark:text-neutral-400"
                  >
                    {t(
                      "Release is not available for this reservation: the ledger does not prove it was never sent.",
                    )}
                  </p>
                ) : null}

                {detail.audit_events.length > 0 ? (
                  <div>
                    <h3 className="text-neutral-500 dark:text-neutral-400">
                      {t("Reconciliation history")}
                    </h3>
                    <ul data-testid="audit-events" className="mt-1 space-y-1 text-xs">
                      {detail.audit_events.map((event, index) => (
                        <li key={String(event.audit_id ?? index)} className="font-mono">
                          {String(event.created_at ?? "")} · {String(event.action ?? "")} ·{" "}
                          {String(event.actor_username ?? "")} ·{" "}
                          {String(event.reason_code ?? "")}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            )}
          </section>
        </div>
      ) : null}

      {summary?.media ? (
        <MediaUsageCard
          media={summary.media}
          locale={locale}
          testId="admin-media-usage"
          t={t}
        />
      ) : null}

      {summary?.policy ? (
        <PolicyAuditCard
          policy={summary.policy}
          shadow={summary.shadow}
          locale={locale}
          testId="admin-policy-audit"
          t={t}
        />
      ) : null}

      {summary?.coverage ? (
        <aside
          data-testid="admin-coverage-notice"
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
            <p className="mt-1">
              {t("Hard quotas are not enabled on this installation.")}
            </p>
          </div>
        </aside>
      ) : null}
    </div>
  );
}
