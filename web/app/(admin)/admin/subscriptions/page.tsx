"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import { ArrowLeft, ChevronLeft, ChevronRight, RefreshCw } from "lucide-react";

import { FeaturePage, PageHeader } from "@/components/layout/FeaturePage";
import { Button } from "@/components/ui/Button";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { normalizeLanguage } from "@/i18n/languages";
import { accountRoleLabelKey } from "@/lib/account-role";
import { formatDate, type Language } from "@/lib/datetime";
import {
  CommerceApiError,
  extendEntitlement,
  fetchAdminDirectory,
  fetchCommerceAudit,
  grantEntitlement,
  revokeEntitlement,
  type AdminAccountRow,
  type AdminDirectoryResponse,
  type CommerceAuditEntry,
} from "@/lib/commerce-api";
import { STATUS_LABEL_KEYS, statusTone } from "@/lib/commerce-display";

const PAGE_SIZE = 10;

const TONE_CLASSES: Record<string, string> = {
  positive: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400",
  pending: "bg-amber-500/15 text-amber-700 dark:text-amber-400",
  muted: "bg-[var(--muted)]/70 text-[var(--muted-foreground)]",
  negative: "bg-red-500/15 text-red-700 dark:text-red-400",
};

/**
 * Resolve a failure to a catalog key when the code is one we explain, else to
 * the server's own message. Call sites pass the result through `t()`, so a
 * known code is localized and an unknown one is shown verbatim rather than
 * replaced by a generic sentence that hides what went wrong.
 */
function messageKey(error: unknown, fallback: string): string {
  if (error instanceof CommerceApiError) {
    if (error.code === "catalog-unconfigured") {
      return "No plan catalog is configured. Plans, prices and grantable entitlements stay unavailable until one is approved.";
    }
    if (error.code === "entitlement-storage-unavailable") {
      return "Subscription records are temporarily unavailable.";
    }
    if (error.code === "entitlement-exists") {
      return "This account already holds an active entitlement for that plan.";
    }
    return error.message || fallback;
  }
  return error instanceof Error ? error.message : fallback;
}

function formatIso(value: string | null, lang: Language): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  try {
    return formatDate(date, lang);
  } catch {
    return "—";
  }
}

/**
 * Administrator entitlement console.
 *
 * The backend enforces `require_admin` on every operation reached from here;
 * hiding the page from non-admins is convenience, not the boundary. Each
 * privileged change requires a written reason, which is stored with the actor
 * in the audit log and shown in the "recent changes" list.
 */
export default function AdminSubscriptionsPage() {
  const router = useRouter();
  const { t, i18n } = useTranslation();
  const locale = normalizeLanguage(i18n.language) as Language;
  const { isAdmin, loading: authLoading, authenticated } = useAuthStatus();

  const [directory, setDirectory] = useState<AdminDirectoryResponse | null>(null);
  const [audit, setAudit] = useState<CommerceAuditEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);

  const [panel, setPanel] = useState<{ accountId: string; kind: "grant" | "revoke" | "extend"; entitlementId?: string } | null>(null);
  const [planId, setPlanId] = useState("");
  const [periodDays, setPeriodDays] = useState("30");
  const [reason, setReason] = useState("");
  const [newExpiry, setNewExpiry] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [data, entries] = await Promise.all([
        fetchAdminDirectory({ query, limit: PAGE_SIZE, offset, locale }),
        fetchCommerceAudit({ limit: 15 }),
      ]);
      setDirectory(data);
      setAudit(entries);
      if (!planId && data.plans.length > 0) setPlanId(data.plans[0].id);
    } catch (err) {
      setError(t(messageKey(err, "Failed to load subscriptions")));
    } finally {
      setLoading(false);
    }
  }, [query, offset, locale, planId, t]);

  useEffect(() => {
    if (authLoading) return;
    if (!authenticated) {
      router.replace("/login");
      return;
    }
    if (!isAdmin) {
      router.replace("/");
      return;
    }
    void load();
    // `load` is intentionally re-run only when the query or page changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authLoading, authenticated, isAdmin, router, query, offset]);

  function openPanel(accountId: string, kind: "grant" | "revoke" | "extend", entitlementId?: string) {
    setActionError("");
    setReason("");
    setNewExpiry("");
    setPanel((current) =>
      current !== null &&
      current.accountId === accountId &&
      current.kind === kind &&
      current.entitlementId === entitlementId
        ? null
        : { accountId, kind, entitlementId },
    );
  }

  async function submit(account: AdminAccountRow) {
    if (reason.trim().length < 3) {
      setActionError(t("A reason of at least 3 characters is required."));
      return;
    }
    setBusy(true);
    setActionError("");
    try {
      if (panel?.kind === "grant") {
        if (!planId) {
          setActionError(t("Choose a plan first."));
          return;
        }
        await grantEntitlement({
          userId: account.id,
          planId,
          periodDays: Number(periodDays) || 30,
          reason: reason.trim(),
        });
      } else if (panel?.kind === "revoke" && panel.entitlementId) {
        await revokeEntitlement(panel.entitlementId, {
          userId: account.id,
          reason: reason.trim(),
        });
      } else if (panel?.kind === "extend" && panel.entitlementId) {
        if (!newExpiry) {
          setActionError(t("Choose the new expiry date."));
          return;
        }
        await extendEntitlement(panel.entitlementId, {
          userId: account.id,
          expiresAt: new Date(`${newExpiry}T00:00:00Z`).toISOString(),
          reason: reason.trim(),
        });
      }
      setPanel(null);
      await load();
    } catch (err) {
      setActionError(t(messageKey(err, "The change could not be saved")));
    } finally {
      setBusy(false);
    }
  }

  const total = directory?.total ?? 0;
  const canGoBack = offset > 0;
  const canGoNext = offset + PAGE_SIZE < total;

  return (
    <FeaturePage>
      <div>
        <Link
          href="/admin/users"
          className="mb-4 inline-flex items-center gap-1.5 text-sm text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
        >
          <ArrowLeft size={16} />
          {t("Back")}
        </Link>
        <PageHeader
          title={t("Subscriptions")}
          description={t("Review plans and entitlements for each account")}
          action={
            <Button variant="secondary" size="sm" onClick={() => void load()} loading={loading}>
              <RefreshCw size={14} className="me-1.5" aria-hidden="true" />
              {t("Refresh")}
            </Button>
          }
        />
      </div>

      {directory && !directory.catalog_configured && (
        <div className="mb-4 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-700 dark:text-amber-400">
          {t(
            "No plan catalog is configured. Plans, prices and grantable entitlements stay unavailable until one is approved.",
          )}
        </div>
      )}

      {error && (
        <div role="alert" className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400">
          {error}
        </div>
      )}

      <form
        className="mb-4 flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          setOffset(0);
          void load();
        }}
      >
        <div className="min-w-0 flex-1">
          <label
            htmlFor="entitlement-search"
            className="mb-1 block text-xs font-medium text-[var(--muted-foreground)]"
          >
            {t("Search accounts")}
          </label>
          <input
            id="entitlement-search"
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t("Username or account id")}
            className="w-full rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm text-[var(--foreground)]"
          />
        </div>
        <Button type="submit" variant="secondary" size="sm">
          {t("Search")}
        </Button>
      </form>

      {actionError && (
        <div role="alert" className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400">
          {actionError}
        </div>
      )}

      <div className="overflow-x-auto rounded-2xl border border-[var(--border)] bg-[var(--card)]">
        <table className="w-full text-sm">
          <caption className="sr-only">{t("Accounts and their entitlements")}</caption>
          <thead>
            <tr className="border-b border-[var(--border)] text-start text-xs uppercase tracking-wider text-[var(--muted-foreground)]">
              <th scope="col" className="px-5 py-3 text-start font-medium">
                {t("Account")}
              </th>
              <th scope="col" className="px-5 py-3 text-start font-medium">
                {t("Subscription")}
              </th>
              <th scope="col" className="px-5 py-3 text-end font-medium">
                {t("Actions")}
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border)]">
            {loading && !directory ? (
              <tr>
                <td colSpan={3} className="px-5 py-10 text-center text-[var(--muted-foreground)]">
                  {t("Loading…")}
                </td>
              </tr>
            ) : directory && directory.rows.length === 0 ? (
              <tr>
                <td colSpan={3} className="px-5 py-10 text-center text-[var(--muted-foreground)]">
                  {t("No accounts match this search")}
                </td>
              </tr>
            ) : (
              directory?.rows.map((account) => {
                const current = account.entitlements.find((item) => item.status === "active");
                const isOpen = panel?.accountId === account.id;
                return (
                  <tr key={account.id} className="align-top">
                    <td className="px-5 py-3.5">
                      <span className="font-medium text-[var(--foreground)]">{account.username}</span>
                      <span className="mt-0.5 block text-xs text-[var(--muted-foreground)]">
                        {t(accountRoleLabelKey(account.role))}
                        {account.disabled ? ` · ${t("Disabled")}` : ""}
                      </span>
                    </td>
                    <td className="px-5 py-3.5">
                      {account.error ? (
                        <span className="text-xs text-red-600 dark:text-red-400">
                          {t("These records could not be read")}
                        </span>
                      ) : current ? (
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                              TONE_CLASSES[statusTone(current.status)]
                            }`}
                          >
                            {t(STATUS_LABEL_KEYS[current.status])}
                          </span>
                          <span className="text-[var(--foreground)]">
                            {current.plan?.name ?? current.plan_id}
                          </span>
                          <span className="text-xs text-[var(--muted-foreground)]">
                            {t("until {{date}}", { date: formatIso(current.expires_at, locale) })}
                          </span>
                        </div>
                      ) : (
                        <span className="text-xs text-[var(--muted-foreground)]">
                          {t("No active entitlement")}
                        </span>
                      )}
                      {account.entitlements.length > 1 && (
                        <span className="mt-1 block text-xs text-[var(--muted-foreground)]">
                          {t("{{count}} records", { count: account.entitlements.length })}
                        </span>
                      )}
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <Button
                          variant="secondary"
                          size="sm"
                          aria-expanded={isOpen && panel?.kind === "grant"}
                          onClick={() => openPanel(account.id, "grant")}
                          disabled={!directory.catalog_configured}
                        >
                          {t("Grant plan")}
                        </Button>
                        {current && (
                          <>
                            <Button
                              variant="ghost"
                              size="sm"
                              aria-expanded={isOpen && panel?.kind === "extend"}
                              onClick={() => openPanel(account.id, "extend", current.id)}
                              disabled={panel?.kind !== "extend" && isOpen}
                            >
                              {t("Extend")}
                            </Button>
                            <Button
                              variant="danger"
                              size="sm"
                              aria-expanded={isOpen && panel?.kind === "revoke"}
                              onClick={() => openPanel(account.id, "revoke", current.id)}
                              disabled={panel?.kind !== "revoke" && isOpen}
                            >
                              {t("Revoke")}
                            </Button>
                          </>
                        )}
                      </div>

                      {isOpen && panel && (
                        <div className="mt-3 rounded-xl border border-[var(--border)] bg-[var(--background)]/60 p-4 text-start">
                          <p className="text-xs font-medium text-[var(--foreground)]">
                            {panel.kind === "grant"
                              ? t("Grant a plan to {{username}}", { username: account.username })
                              : panel.kind === "revoke"
                                ? t("Revoke the current entitlement of {{username}}", {
                                    username: account.username,
                                  })
                                : t("Extend the current entitlement of {{username}}", {
                                    username: account.username,
                                  })}
                          </p>

                          {panel.kind === "grant" && (
                            <div className="mt-3 grid gap-3 sm:grid-cols-2">
                              <div>
                                <label
                                  htmlFor={`plan-${account.id}`}
                                  className="mb-1 block text-xs text-[var(--muted-foreground)]"
                                >
                                  {t("Plan")}
                                </label>
                                <select
                                  id={`plan-${account.id}`}
                                  value={planId}
                                  onChange={(event) => setPlanId(event.target.value)}
                                  className="w-full rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm"
                                >
                                  {(directory?.plans ?? []).map((plan) => (
                                    <option key={plan.id} value={plan.id}>
                                      {plan.name}
                                    </option>
                                  ))}
                                </select>
                              </div>
                              <div>
                                <label
                                  htmlFor={`period-${account.id}`}
                                  className="mb-1 block text-xs text-[var(--muted-foreground)]"
                                >
                                  {t("Period in days")}
                                </label>
                                <input
                                  id={`period-${account.id}`}
                                  type="number"
                                  min={1}
                                  max={3660}
                                  value={periodDays}
                                  onChange={(event) => setPeriodDays(event.target.value)}
                                  className="w-full rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm"
                                />
                              </div>
                            </div>
                          )}

                          {panel.kind === "extend" && (
                            <div className="mt-3">
                              <label
                                htmlFor={`expiry-${account.id}`}
                                className="mb-1 block text-xs text-[var(--muted-foreground)]"
                              >
                                {t("New expiry date")}
                              </label>
                              <input
                                id={`expiry-${account.id}`}
                                type="date"
                                value={newExpiry}
                                onChange={(event) => setNewExpiry(event.target.value)}
                                className="w-full rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm"
                              />
                            </div>
                          )}

                          <div className="mt-3">
                            <label
                              htmlFor={`reason-${account.id}`}
                              className="mb-1 block text-xs text-[var(--muted-foreground)]"
                            >
                              {t("Reason for this change")}
                            </label>
                            <input
                              id={`reason-${account.id}`}
                              type="text"
                              value={reason}
                              maxLength={500}
                              onChange={(event) => setReason(event.target.value)}
                              className="w-full rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm"
                            />
                            <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                              {t("Stored with your account in the audit log.")}
                            </p>
                          </div>

                          <div className="mt-3 flex flex-wrap gap-2">
                            <Button size="sm" loading={busy} onClick={() => void submit(account)}>
                              {t("Save change")}
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setPanel(null)}
                              disabled={busy}
                            >
                              {t("Cancel")}
                            </Button>
                          </div>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted-foreground)]">
        <span>
          {t("Showing {{shown}} of {{total}} accounts", {
            shown: directory?.rows.length ?? 0,
            total,
          })}
        </span>
        <div className="flex items-center gap-1.5">
          <Button
            variant="secondary"
            size="sm"
            disabled={!canGoBack || loading}
            onClick={() => setOffset((current) => Math.max(0, current - PAGE_SIZE))}
          >
            <ChevronLeft size={14} className="me-1 dt-flip-rtl" aria-hidden="true" />
            {t("Previous")}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            disabled={!canGoNext || loading}
            onClick={() => setOffset((current) => current + PAGE_SIZE)}
          >
            {t("Next")}
            <ChevronRight size={14} className="ms-1 dt-flip-rtl" aria-hidden="true" />
          </Button>
        </div>
      </div>

      <section aria-labelledby="recent-changes-heading" className="mt-8">
        <h2 id="recent-changes-heading" className="text-sm font-semibold text-[var(--foreground)]">
          {t("Recent changes")}
        </h2>
        {audit.length === 0 ? (
          <p className="mt-2 text-sm text-[var(--muted-foreground)]">{t("No recent changes")}</p>
        ) : (
          <ul className="mt-3 divide-y divide-[var(--border)] rounded-2xl border border-[var(--border)] bg-[var(--card)]">
            {audit.map((entry, index) => (
              <li
                key={`${entry.time}-${index}`}
                className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-sm"
              >
                <div className="min-w-0">
                  <p className="text-[var(--foreground)]">
                    {entry.action.replace("commerce.entitlement.", "")} —{" "}
                    {entry.actor_username ?? "—"}
                  </p>
                  {typeof entry.summary?.reason === "string" && (
                    <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">
                      {entry.summary.reason}
                    </p>
                  )}
                </div>
                <span className="text-xs text-[var(--muted-foreground)]">
                  {formatIso(entry.time, locale)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </FeaturePage>
  );
}
