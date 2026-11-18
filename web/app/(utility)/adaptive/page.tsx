"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import { ArrowLeft, ArrowRight, Info, RefreshCw } from "lucide-react";

import { FeaturePage, PageHeader } from "@/components/layout/FeaturePage";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { normalizeLanguage } from "@/i18n/languages";
import { formatDate, type Language } from "@/lib/datetime";
import {
  AdaptiveError,
  acceptRecommendation,
  dismissRecommendation,
  fetchNextRecommendation,
  fetchRecommendationHistory,
  fetchAdaptiveDashboard,
  type AdaptiveNext,
  type AdaptiveRecommendation,
  type AdaptiveDashboard,
} from "@/lib/adaptive-api";
import {
  confidenceLabelKey,
  evidenceRows,
  hasOutcome,
  isActiveStatus,
  outcomeLabelKey,
  percent,
  reasonBodyKey,
  reasonParams,
  reasonTitleKey,
  recommendationRoute,
  sourceLabelKey,
  statusLabelKey,
  typeLabelKey,
} from "@/lib/adaptive-display";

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

/**
 * The learner's own next step.
 *
 * Everything on this page is the server's decision over the learner's recorded
 * evidence. The page does not compute a recommendation, does not score the
 * learner, and does not claim a difficulty change the product cannot make: it
 * names the objective, the measured numbers behind the advice, and the existing
 * surface where the work happens.
 */
export default function AdaptiveStudyPage() {
  const router = useRouter();
  const { t, i18n } = useTranslation();
  const locale = normalizeLanguage(i18n.language);
  const { enabled, authenticated, loading: authLoading } = useAuthStatus();

  const [data, setData] = useState<AdaptiveNext | null>(null);
  const [dashboard, setDashboard] = useState<AdaptiveDashboard | null>(null);
  const [history, setHistory] = useState<AdaptiveRecommendation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDismiss, setConfirmDismiss] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      const [next, past, dash] = await Promise.all([
        fetchNextRecommendation(),
        fetchRecommendationHistory(8),
        fetchAdaptiveDashboard(),
      ]);
      setData(next);
      setHistory(past);
      setDashboard(dash);
    } catch (reason) {
      setError(
        reason instanceof AdaptiveError && reason.status === 503
          ? t("Study recommendations are temporarily unavailable.")
          : t("The recommendation could not be loaded."),
      );
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    if (authLoading) return;
    if (enabled && !authenticated) {
      router.replace("/login");
      return;
    }
    void load();
  }, [authLoading, enabled, authenticated, router, load]);

  const recommendation = data?.recommendation ?? null;

  const start = useCallback(async () => {
    if (!recommendation) return;
    setBusy(true);
    setError("");
    try {
      await acceptRecommendation(recommendation.id);
      router.push(recommendationRoute(recommendation));
    } catch {
      setError(t("Could not record your choice. Please try again."));
      setBusy(false);
    }
  }, [recommendation, router, t]);

  const setAside = useCallback(async () => {
    if (!recommendation) return;
    setBusy(true);
    setError("");
    try {
      await dismissRecommendation(recommendation.id);
      setConfirmDismiss(false);
      await load();
    } catch {
      setError(t("Could not record your choice. Please try again."));
    } finally {
      setBusy(false);
    }
  }, [recommendation, load, t]);

  const rows = useMemo(
    () => (recommendation ? evidenceRows(recommendation) : []),
    [recommendation],
  );

  const stateReasonKey =
    recommendation?.reason_key ?? data?.reason_key ?? "";
  // The reason copy is a sentence with the server's own measured values in it
  // ("Continue with {{objective}}"). Interpolating the title with the same
  // params as the body is what turns that into a sentence: without them the
  // learner reads the raw placeholder.
  const stateParams = reasonParams(
    recommendation?.reason_params ?? data?.reason_params,
  );
  const title = t(reasonTitleKey(stateReasonKey), stateParams);
  const body = reasonBodyKey(stateReasonKey)
    ? t(reasonBodyKey(stateReasonKey), stateParams)
    : "";

  const guardianFocus = Boolean(recommendation?.sources?.includes("guardian_focus"));
  const mastery = percent(recommendation?.evidence?.mastery);

  return (
    <FeaturePage>
      <div>
        <Link
          href="/profile"
          className="mb-4 inline-flex items-center gap-1.5 text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
        >
          {/* Mirrored in RTL: in a right-to-left layout "back" points right. */}
          <ArrowLeft size={16} className="rtl:rotate-180" aria-hidden="true" />
          {t("Back")}
        </Link>
        <PageHeader
          title={t("Study plan")}
          description={t("What to study next, and the evidence behind it")}
          action={
            <Button variant="secondary" size="sm" onClick={() => void load()} loading={loading}>
              <RefreshCw size={14} className="me-1.5" aria-hidden="true" />
              {t("Refresh")}
            </Button>
          }
        />
      </div>

      {error && (
        <div
          role="alert"
          className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400"
        >
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] py-16 text-center text-sm text-[var(--muted-foreground)]">
          {t("Loading…")}
        </div>
      ) : (
        <div className="space-y-6">
          <section
            aria-labelledby="next-step-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-[var(--primary)]/10 px-2.5 py-0.5 text-xs font-medium text-[var(--primary)]">
                {t(typeLabelKey(recommendation?.type ?? "general"))}
              </span>
              {recommendation?.path_name && (
                <span className="text-xs text-[var(--muted-foreground)]">
                  {recommendation.path_name}
                  {recommendation.kp_name ? ` · ${recommendation.kp_name}` : ""}
                </span>
              )}
            </div>

            <h2
              id="next-step-heading"
              className="mt-3 text-lg font-semibold text-[var(--foreground)]"
            >
              {title}
            </h2>
            {body && (
              <p className="mt-2 max-w-2xl text-sm leading-relaxed text-[var(--muted-foreground)]">
                {body}
              </p>
            )}

            {recommendation && recommendation.confidence === "limited" && (
              <p className="mt-2 inline-flex items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
                <Info size={13} aria-hidden="true" />
                {t(confidenceLabelKey(recommendation.confidence))}
              </p>
            )}

            {guardianFocus && (
              <p className="mt-2 inline-flex items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
                <Info size={13} aria-hidden="true" />
                {t(sourceLabelKey("guardian_focus"))}
              </p>
            )}

            {rows.length > 0 && (
              <dl className="mt-4 grid max-w-xl gap-3 text-sm sm:grid-cols-3">
                {rows.map((row) => (
                  <div key={row.labelKey}>
                    <dt className="text-xs text-[var(--muted-foreground)]">{t(row.labelKey)}</dt>
                    <dd className="mt-0.5 font-medium text-[var(--foreground)]">{row.value}</dd>
                  </div>
                ))}
              </dl>
            )}

            {dashboard && dashboard.objectives && dashboard.objectives.length > 0 && (
              <section className="mt-6">
                <h2 className="text-sm font-semibold">{t("Learning objectives")}</h2>
                <ul className="mt-2 space-y-2">
                  {dashboard.objectives.map((o: any, i: number) => (
                    <li key={i} className="rounded border p-3 text-sm">
                      <div className="font-medium">{o.objective_name}</div>
                      <div className="text-xs text-[var(--muted-foreground)]">
                        {o.module_name} — {o.adaptive_state} — {t("Current mastery")} {Math.round((o.mastery || 0) * 100)}%
                      </div>
                      {o.evidence_summary && (
                        <div className="text-xs text-[var(--muted-foreground)]">
                          {t("Attempts recorded")}: {o.evidence_summary.total_attempts}, {t("Current mastery")}: {Math.round((o.evidence_summary.accuracy || 0) * 100)}%, {t("Based on your learning records")}: {o.evidence_summary.confidence}
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {mastery !== null && (
              <div
                className="mt-4 max-w-xl"
                role="img"
                aria-label={t("Current mastery: {{value}}%", { value: mastery })}
              >
                <div className="h-1.5 overflow-hidden rounded-full bg-[var(--muted)]">
                  <div
                    className="h-full rounded-full bg-[var(--primary)]"
                    style={{ width: `${mastery}%` }}
                  />
                </div>
              </div>
            )}

            {recommendation && (
              <div className="mt-5 flex flex-wrap items-center gap-2">
                <Button size="sm" disabled={busy} onClick={() => void start()}>
                  {recommendation.route_mode === "review"
                    ? t("Start review")
                    : recommendation.route_mode === "outline"
                      ? t("Design the outline")
                      : t("Start studying")}
                  <ArrowRight size={14} className="ms-1.5 rtl:rotate-180" aria-hidden="true" />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => setConfirmDismiss(true)}
                >
                  {t("Set this aside")}
                </Button>
                <Link
                  href="/learning/adaptive-practice"
                  className="text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
                >
                  {t("Adaptive Practice & Review")}
                </Link>
                <Link
                  href="/learning/mastery"
                  className="ms-auto text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
                >
                  {t("Open my learning goals")}
                </Link>
              </div>
            )}

            {!recommendation && (
              <div className="mt-5">
                <Link
                  href="/learning/mastery"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-sm font-medium text-[var(--background)] transition-opacity hover:opacity-90"
                >
                  {t("Open my learning goals")}
                  <ArrowRight size={14} className="ms-0.5 rtl:rotate-180" aria-hidden="true" />
                </Link>
              </div>
            )}

            {data && data.unavailable.length > 0 && (
              <p className="mt-4 rounded-lg border border-[var(--border)] bg-[var(--background)]/50 px-3 py-2 text-xs text-[var(--muted-foreground)]">
                {t(
                  "Some learning records could not be read, so they were left out of this recommendation instead of being treated as zero.",
                )}
              </p>
            )}
          </section>

          {dashboard &&
            dashboard.course_objectives &&
            dashboard.course_objectives.length > 0 && (
              <section
                aria-labelledby="course-objectives-heading"
                className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
              >
                <h2
                  id="course-objectives-heading"
                  className="text-sm font-semibold text-[var(--foreground)]"
                >
                  {t("Course objectives")}
                </h2>
                <p className="mt-2 max-w-2xl text-xs text-[var(--muted-foreground)]">
                  {t(
                    "Published objectives from your own courses. A visual is drawn from the source that was published with them.",
                  )}
                </p>
                <ul className="mt-3 space-y-2">
                  {dashboard.course_objectives.map((objective) => (
                    <li
                      key={`${objective.course_id}:${objective.objective_id}`}
                      data-testid="course-objective-card"
                      data-course-id={objective.course_id}
                      data-objective-id={objective.objective_id}
                      className="rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2.5"
                    >
                      <div className="flex flex-wrap items-start gap-2">
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-medium text-[var(--foreground)]">
                            {objective.objective_text}
                          </p>
                          <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">
                            {objective.course_title} · {objective.module_name}
                          </p>
                        </div>
                        <Link
                          data-testid="open-visual-tutor"
                          href={{
                            pathname: "/tutor",
                            query: {
                              course_id: objective.course_id,
                              revision_id: String(objective.revision_id),
                              objective_id: objective.objective_id,
                              from: "adaptive",
                            },
                          }}
                          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-[var(--border)] px-2.5 py-1 text-xs font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/60"
                        >
                          {t("Open Visual Tutor")}
                          <ArrowRight
                            size={12}
                            className="rtl:rotate-180"
                            aria-hidden="true"
                          />
                        </Link>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            )}

          {recommendation && recommendation.sources.length > 0 && (
            <section
              aria-labelledby="evidence-heading"
              className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
            >
              <h2 id="evidence-heading" className="text-sm font-semibold text-[var(--foreground)]">
                {t("Evidence used")}
              </h2>
              <ul className="mt-3 flex flex-wrap gap-1.5">
                {recommendation.sources.map((source) => (
                  <li
                    key={source}
                    className="rounded-full bg-[var(--muted)]/60 px-2.5 py-0.5 text-xs text-[var(--foreground)]"
                  >
                    {t(sourceLabelKey(source))}
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-xs text-[var(--muted-foreground)]">
                {t("Rules version {{version}}", { version: recommendation.policy_version })}
              </p>
            </section>
          )}

          <section
            aria-labelledby="history-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
          >
            <h2 id="history-heading" className="text-sm font-semibold text-[var(--foreground)]">
              {t("Recent suggestions")}
            </h2>
            {history.length === 0 ? (
              <p className="mt-3 text-sm text-[var(--muted-foreground)]">
                {t("No suggestions yet.")}
              </p>
            ) : (
              <ul className="mt-3 space-y-3">
                {history.map((entry) => {
                  const created = formatIso(entry.created_at, locale);
                  const outcome = hasOutcome(entry) ? entry.outcome : null;
                  return (
                    <li
                      key={entry.id}
                      className="rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2.5"
                    >
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                            isActiveStatus(entry.status)
                              ? "bg-[var(--primary)]/10 text-[var(--primary)]"
                              : "bg-[var(--muted)]/70 text-[var(--muted-foreground)]"
                          }`}
                        >
                          {t(statusLabelKey(entry.status))}
                        </span>
                        <span className="text-sm text-[var(--foreground)]">
                          {t(reasonTitleKey(entry.reason_key), reasonParams(entry.reason_params))}
                        </span>
                        {created && (
                          <span className="text-xs text-[var(--muted-foreground)]">{created}</span>
                        )}
                      </div>
                      {outcome && (
                        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                          {t(outcomeLabelKey(outcome.change))}
                          {" · "}
                          {t("Mastery {{before}}% to {{after}}%", {
                            before: percent(outcome.mastery_before) ?? 0,
                            after: percent(outcome.mastery_after) ?? 0,
                          })}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>
      )}

      {/* The confirmation carries the same label as the button that opened it:
          a dialog whose confirm reads as a past-tense state ("was set aside")
          is not a command the learner can be asked to give. */}
      <ConfirmDialog
        open={confirmDismiss}
        title={t("Set this suggestion aside?")}
        confirmLabel={t("Set this aside")}
        busy={busy}
        onConfirm={() => void setAside()}
        onCancel={() => setConfirmDismiss(false)}
      >
        {t(
          "It will not be suggested again for a while. Nothing in your learning progress changes.",
        )}
      </ConfirmDialog>
    </FeaturePage>
  );
}
