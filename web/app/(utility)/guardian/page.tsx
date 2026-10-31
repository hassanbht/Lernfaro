"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import { ArrowLeft, Info, RefreshCw, ShieldCheck, UserRound } from "lucide-react";

import { FeaturePage, PageHeader } from "@/components/layout/FeaturePage";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { normalizeLanguage } from "@/i18n/languages";
import { copyText } from "@/lib/clipboard";
import { formatDate, type Language } from "@/lib/datetime";
import {
  GuardianDashboardError,
  acceptGuardianLink,
  acknowledgeFeedback,
  fetchLearnerFeedback,
  fetchLearnerProgress,
  fetchMyFeedback,
  fetchMyGuardianLinks,
  fetchMyLearners,
  requestGuardianLink,
  sendLearnerFeedback,
  withdrawGuardianLink,
  type GuardianFeedback,
  type GuardianRelationship,
  type GuardianRequestView,
  type LearnerProgress,
  type LinkedLearner,
} from "@/lib/guardian-dashboard-api";
import {
  type GuardianAction,
  guardianErrorMessageKey,
  linkIsWithdrawable,
  masteryPercent,
  mergeLearnerSources,
  permissionLabelKey,
  progressIsEmpty,
  unacknowledgedCount,
  viewerRole,
} from "@/lib/guardian-display";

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

function ScopeList({ permissions }: { permissions: string[] }) {
  const { t } = useTranslation();
  if (permissions.length === 0) {
    return <span className="text-xs text-[var(--muted-foreground)]">{t("No permissions")}</span>;
  }
  return (
    <ul className="flex flex-wrap gap-1.5">
      {permissions.map((permission) => (
        <li
          key={permission}
          className="rounded-full bg-[var(--muted)]/60 px-2.5 py-0.5 text-xs text-[var(--foreground)]"
        >
          {t(permissionLabelKey(permission))}
        </li>
      ))}
    </ul>
  );
}

function ProgressPanel({
  progress,
  locale,
}: {
  progress: LearnerProgress;
  locale: Language;
}) {
  const { t } = useTranslation();
  const sessions = progress.sessions;
  const mastery = progress.mastery;
  const journal = progress.journal;

  if (progressIsEmpty(progress)) {
    return (
      <p className="mt-4 rounded-lg border border-[var(--border)] bg-[var(--background)]/50 px-4 py-3 text-sm text-[var(--muted-foreground)]">
        {t("No learning activity has been recorded for this learner yet.")}
      </p>
    );
  }

  return (
    <div className="mt-4 space-y-5">
      {sessions && (
        <section aria-labelledby={`activity-${progress.learner.id}`}>
          <h3
            id={`activity-${progress.learner.id}`}
            className="text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]"
          >
            {t("Recent activity")}
          </h3>
          <dl className="mt-2 grid gap-3 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-xs text-[var(--muted-foreground)]">
                {t("Active in the last 7 days")}
              </dt>
              <dd className="mt-0.5 font-medium text-[var(--foreground)]">
                {t("{{count}} sessions", { count: sessions.active_last_7_days })}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--muted-foreground)]">{t("Last activity")}</dt>
              <dd className="mt-0.5 font-medium text-[var(--foreground)]">
                {formatIso(sessions.last_active_at, locale) ?? t("Not recorded")}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--muted-foreground)]">
                {t("Recent sessions reviewed")}
              </dt>
              <dd className="mt-0.5 font-medium text-[var(--foreground)]">
                {sessions.truncated
                  ? t("{{count}} (more exist)", { count: sessions.recent_count })
                  : sessions.recent_count}
              </dd>
            </div>
          </dl>
        </section>
      )}

      {journal && (journal.mission_topic || journal.insight_count > 0) && (
        <section aria-labelledby={`journal-${progress.learner.id}`}>
          <h3
            id={`journal-${progress.learner.id}`}
            className="text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]"
          >
            {t("Current focus")}
          </h3>
          <p className="mt-2 text-sm text-[var(--foreground)]">
            {journal.mission_topic || t("No topic recorded")}
            {journal.mission_level && (
              <span className="ms-2 text-xs text-[var(--muted-foreground)]">
                {journal.mission_level}
              </span>
            )}
          </p>
          {journal.insight_count > 0 && (
            <p className="mt-1 text-xs text-[var(--muted-foreground)]">
              {t("{{count}} saved insights", { count: journal.insight_count })}
            </p>
          )}
        </section>
      )}

      {mastery && mastery.topics.length > 0 && (
        <section aria-labelledby={`mastery-${progress.learner.id}`}>
          <h3
            id={`mastery-${progress.learner.id}`}
            className="text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]"
          >
            {t("Mastery paths")}
          </h3>
          <ul className="mt-2 space-y-3">
            {mastery.topics.map((topic) => {
              const percent = masteryPercent(topic);
              return (
                <li key={topic.path_id}>
                  <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
                    <span className="font-medium text-[var(--foreground)]">
                      {topic.name || t("Untitled path")}
                    </span>
                    <span className="text-xs text-[var(--muted-foreground)]">
                      {percent === null
                        ? t("No objectives yet")
                        : t("{{mastered}} of {{total}} objectives mastered", {
                            mastered: topic.mastered,
                            total: topic.total,
                          })}
                    </span>
                  </div>
                  {percent !== null && (
                    <div
                      className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-[var(--muted)]"
                      aria-hidden="true"
                    >
                      <div
                        className="h-full rounded-full bg-[var(--primary)]"
                        style={{ width: `${percent}%` }}
                      />
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {progress.unavailable.length > 0 && (
        <p className="flex items-start gap-2 rounded-lg bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-400">
          <Info size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>
            {t("Some learning records could not be read: {{sources}}", {
              sources: progress.unavailable.join(", "),
            })}
          </span>
        </p>
      )}
    </div>
  );
}

export default function GuardianPage() {
  const router = useRouter();
  const { t, i18n } = useTranslation();
  const locale = normalizeLanguage(i18n.language) as Language;
  const {
    enabled,
    authenticated,
    isAdmin,
    userId,
    loading: authLoading,
    learningPolicy,
    preset,
    audience,
  } = useAuthStatus();
  // An adult-only deployment offers no child supervision at all. The routes
  // refuse either way; this keeps the page from asking for data it may not have
  // and from explaining a refusal as a failure.
  const supervisionUnavailable = Boolean(audience?.policy?.adults_only);
  // The server's preset decides which half of this page an account sees. Inferring
  // it from a loaded learning policy misrouted a learner whose policy was
  // unavailable straight past the consent screen (§10 of the phase record).
  const isLearner =
    viewerRole({ preset, hasLearningPolicy: learningPolicy !== null }) === "learner";

  const [learners, setLearners] = useState<LinkedLearner[]>([]);
  const [outgoing, setOutgoing] = useState<GuardianRelationship[]>([]);
  const [progress, setProgress] = useState<Record<string, LearnerProgress>>({});
  const [notesUnavailable, setNotesUnavailable] = useState<string[]>([]);
  const [notes, setNotes] = useState<Record<string, GuardianFeedback[]>>({});
  const [guardians, setGuardians] = useState<GuardianRequestView[]>([]);
  const [requests, setRequests] = useState<GuardianRequestView[]>([]);
  const [inbox, setInbox] = useState<GuardianFeedback[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  const [learnerIdInput, setLearnerIdInput] = useState("");
  const [issuedCode, setIssuedCode] = useState<{ code: string; username: string } | null>(null);
  const [idCopied, setIdCopied] = useState(false);
  const [codes, setCodes] = useState<Record<string, string>>({});
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [confirm, setConfirm] = useState<{
    kind: "end" | "decline" | "withdraw";
    id: string;
  } | null>(null);

  const describeError = useCallback(
    (err: unknown, action?: GuardianAction) => {
      if (err instanceof GuardianDashboardError) {
        // A 400 means different things on the two sides of this page, so the
        // action that failed is part of the question (see guardian-display.ts).
        return t(guardianErrorMessageKey({ status: err.status, action }));
      }
      return t("The request could not be completed.");
    },
    [t],
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      if (isLearner) {
        const [links, feedback] = await Promise.all([fetchMyGuardianLinks(), fetchMyFeedback()]);
        setGuardians(links.guardians);
        setRequests(links.requests);
        setInbox(feedback.feedback);
      } else {
        const mine = await fetchMyLearners();
        setLearners(mine.learners);
        setOutgoing(mine.pending);
        // Progress and the note outbox are settled separately. Reading them as
        // one unit let an unreadable inbox blank out a progress report that had
        // loaded, which reports "nothing recorded" about a learner whose state
        // is simply unknown.
        const results = await Promise.all(
          mine.learners.map(async (entry) => {
            const id = entry.learner.id;
            const [progressResult, notesResult] = await Promise.allSettled([
              fetchLearnerProgress(id),
              fetchLearnerFeedback(id),
            ]);
            return { id, progressResult, notesResult };
          }),
        );
        const merged = mergeLearnerSources(results);
        setProgress(merged.progress);
        setNotes(merged.notes);
        setNotesUnavailable(merged.notesUnavailable);
      }
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [describeError, isLearner]);

  useEffect(() => {
    if (authLoading) return;
    if (enabled && !authenticated) {
      router.replace("/login");
      return;
    }
    if (supervisionUnavailable) {
      setLoading(false);
      return;
    }
    void load();
  }, [authLoading, enabled, authenticated, load, router, supervisionUnavailable]);

  const requestLink = useCallback(async () => {
    const target = learnerIdInput.trim();
    if (!target) return;
    setBusy(true);
    setError("");
    setIssuedCode(null);
    try {
      const created = await requestGuardianLink(target);
      setIssuedCode({ code: created.code, username: created.learner.username });
      setLearnerIdInput("");
      setStatus(t("Request sent. Give the code to the learner to confirm."));
      await load();
    } catch (err) {
      setError(describeError(err, "link"));
    } finally {
      setBusy(false);
    }
  }, [describeError, learnerIdInput, load, t]);

  const sendNote = useCallback(
    async (learnerUserId: string) => {
      const message = (drafts[learnerUserId] ?? "").trim();
      if (!message) return;
      setBusy(true);
      setError("");
      try {
        await sendLearnerFeedback(learnerUserId, message);
        setDrafts((current) => ({ ...current, [learnerUserId]: "" }));
        setStatus(t("Feedback sent."));
        await load();
      } catch (err) {
        setError(describeError(err));
      } finally {
        setBusy(false);
      }
    },
    [describeError, drafts, load, t],
  );

  const acceptRequest = useCallback(
    async (relationshipId: string) => {
      const code = (codes[relationshipId] ?? "").trim();
      if (!code) return;
      setBusy(true);
      setError("");
      try {
        await acceptGuardianLink(relationshipId, code);
        setCodes((current) => {
          const next = { ...current };
          delete next[relationshipId];
          return next;
        });
        setStatus(t("Access confirmed."));
        await load();
      } catch (err) {
        setError(describeError(err, "accept"));
      } finally {
        setBusy(false);
      }
    },
    [codes, describeError, load, t],
  );

  // A guardian has to send a request addressed to this account's id, and this is
  // the only place the learner can see that id. Copy is best-effort: the value
  // stays visible and selectable when the clipboard is refused.
  const copyAccountId = useCallback(async () => {
    if (!userId) return;
    try {
      await copyText(userId);
      setIdCopied(true);
      setStatus(t("Copied"));
    } catch {
      setError(t("The clipboard is not available in this browser."));
    }
  }, [t, userId]);

  const removeLink = useCallback(
    async (relationshipId: string, message: string) => {
      setBusy(true);
      setError("");
      try {
        await withdrawGuardianLink(relationshipId);
        setStatus(message);
        setConfirm(null);
        await load();
      } catch (err) {
        setError(describeError(err));
        setConfirm(null);
      } finally {
        setBusy(false);
      }
    },
    [describeError, load],
  );

  const markRead = useCallback(
    async (feedbackId: string) => {
      setBusy(true);
      setError("");
      try {
        await acknowledgeFeedback(feedbackId);
        await load();
      } catch (err) {
        setError(describeError(err));
      } finally {
        setBusy(false);
      }
    },
    [describeError, load],
  );

  const unread = useMemo(() => unacknowledgedCount(inbox), [inbox]);
  // The server lists open invitations; only an unanswered one can be withdrawn,
  // so the action is offered for exactly the records that accept it.
  const withdrawable = useMemo(() => outgoing.filter(linkIsWithdrawable), [outgoing]);

  if (supervisionUnavailable) {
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
            title={t("Learning support")}
            description={t("This deployment serves adults only.")}
          />
        </div>
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 text-sm text-[var(--muted-foreground)] shadow-sm">
          <p>
            {t(
              "Guardian and learner-supervision features are not available here. This product is offered to adults aged 18 and over, so accounts that supervise a child's learning are outside its scope.",
            )}
          </p>
          {audience?.policy?.detail && (
            <p className="mt-3 text-xs">{audience.policy.detail}</p>
          )}
        </div>
      </FeaturePage>
    );
  }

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
          title={isLearner ? t("Who can see my learning") : t("Learning support")}
          description={
            isLearner
              ? t("Review who is linked to your learning, and what they can see.")
              : t("Learners who confirmed you, their progress and your notes.")
          }
          action={
            <Button variant="secondary" size="sm" onClick={() => void load()} loading={loading}>
              <RefreshCw size={14} className="me-1.5" aria-hidden="true" />
              {t("Refresh")}
            </Button>
          }
        />
      </div>

      <p aria-live="polite" className={status ? "mb-4 text-sm text-[var(--foreground)]" : "sr-only"}>
        {status}
      </p>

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
      ) : isLearner ? (
        <div className="space-y-8">
          <section aria-labelledby="my-guardians-heading">
            <h2 id="my-guardians-heading" className="text-sm font-semibold text-[var(--foreground)]">
              {t("People with access")}
            </h2>
            {guardians.length === 0 ? (
              <p className="mt-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] px-5 py-8 text-center text-sm text-[var(--muted-foreground)]">
                {t("No one is linked to your learning yet.")}
              </p>
            ) : (
              <ul className="mt-3 space-y-3">
                {guardians.map((entry) => (
                  <li
                    key={entry.relationship.id}
                    className="flex flex-wrap items-start justify-between gap-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] px-5 py-4"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <ShieldCheck size={16} className="text-[var(--primary)]" aria-hidden="true" />
                        <span className="font-medium text-[var(--foreground)]">
                          {entry.guardian.username}
                        </span>
                      </div>
                      <div className="mt-2">
                        <ScopeList permissions={entry.relationship.permissions} />
                      </div>
                    </div>
                    <Button
                      variant="danger"
                      size="sm"
                      disabled={busy}
                      onClick={() => setConfirm({ kind: "end", id: entry.relationship.id })}
                    >
                      {t("End access")}
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {userId && (
            <section aria-labelledby="account-id-heading">
              <h2
                id="account-id-heading"
                className="text-sm font-semibold text-[var(--foreground)]"
              >
                {t("Your account id")}
              </h2>
              <div className="mt-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] px-5 py-4">
                <p className="text-sm text-[var(--muted-foreground)]">
                  {t(
                    "A guardian needs this id before they can ask for access. Sharing it only lets them send a request: you still enter their code, and you can end access at any time.",
                  )}
                </p>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <code
                    data-testid="account-id"
                    className="min-w-0 flex-1 break-all rounded-lg bg-[var(--muted)]/60 px-3 py-2 font-mono text-xs text-[var(--foreground)]"
                  >
                    {userId}
                  </code>
                  <Button variant="secondary" size="sm" onClick={() => void copyAccountId()}>
                    {t(idCopied ? "Copied" : "Copy")}
                  </Button>
                </div>
              </div>
            </section>
          )}

          {requests.length > 0 && (
            <section aria-labelledby="requests-heading">
              <h2 id="requests-heading" className="text-sm font-semibold text-[var(--foreground)]">
                {t("Requests waiting for you")}
              </h2>
              <ul className="mt-3 space-y-3">
                {requests.map((entry) => {
                  const inputId = `code-${entry.relationship.id}`;
                  return (
                    <li
                      key={entry.relationship.id}
                      className="rounded-2xl border border-amber-500/30 bg-amber-500/5 px-5 py-4"
                    >
                      <div className="flex items-center gap-2">
                        <UserRound size={16} className="text-amber-600" aria-hidden="true" />
                        <span className="font-medium text-[var(--foreground)]">
                          {entry.guardian.username}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                        {formatIso(entry.relationship.invite_expires_at, locale)
                          ? t("The code expires on {{date}}.", {
                              date: formatIso(entry.relationship.invite_expires_at, locale),
                            })
                          : t("Enter the code this person gave you.")}
                      </p>
                      <div className="mt-3">
                        <ScopeList permissions={entry.relationship.permissions} />
                      </div>
                      <div className="mt-3 flex flex-wrap items-end gap-2">
                        <div className="min-w-0 flex-1">
                          <label
                            htmlFor={inputId}
                            className="mb-1 block text-xs font-medium text-[var(--muted-foreground)]"
                          >
                            {t("Invitation code")}
                          </label>
                          <input
                            id={inputId}
                            type="text"
                            autoComplete="off"
                            value={codes[entry.relationship.id] ?? ""}
                            onChange={(event) =>
                              setCodes((current) => ({
                                ...current,
                                [entry.relationship.id]: event.target.value,
                              }))
                            }
                            className="w-full rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm text-[var(--foreground)]"
                          />
                        </div>
                        <Button
                          size="sm"
                          disabled={busy || !(codes[entry.relationship.id] ?? "").trim()}
                          onClick={() => void acceptRequest(entry.relationship.id)}
                        >
                          {t("Accept")}
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={busy}
                          onClick={() => setConfirm({ kind: "decline", id: entry.relationship.id })}
                        >
                          {t("Decline")}
                        </Button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          <section aria-labelledby="inbox-heading">
            <h2 id="inbox-heading" className="text-sm font-semibold text-[var(--foreground)]">
              {t("Feedback for me")}
              {unread > 0 && (
                <span className="ms-2 rounded-full bg-[var(--primary)]/10 px-2 py-0.5 text-xs font-medium text-[var(--primary)]">
                  {t("{{count}} new", { count: unread })}
                </span>
              )}
            </h2>
            {inbox.length === 0 ? (
              <p className="mt-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] px-5 py-8 text-center text-sm text-[var(--muted-foreground)]">
                {t("No feedback yet.")}
              </p>
            ) : (
              <ul className="mt-3 space-y-3">
                {inbox.map((entry) => (
                  <li
                    key={entry.id}
                    className="rounded-2xl border border-[var(--border)] bg-[var(--card)] px-5 py-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted-foreground)]">
                      <span className="font-medium text-[var(--foreground)]">
                        {entry.guardian_username || t("A linked guardian")}
                      </span>
                      <span>{formatIso(entry.created_at, locale)}</span>
                    </div>
                    <p className="mt-2 whitespace-pre-wrap break-words text-sm text-[var(--foreground)]">
                      {entry.message}
                    </p>
                    <div className="mt-3">
                      {entry.acknowledged_at ? (
                        <span className="inline-flex rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                          {t("Acknowledged")}
                        </span>
                      ) : (
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={busy}
                          onClick={() => void markRead(entry.id)}
                        >
                          {t("Mark as read")}
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      ) : (
        <div className="space-y-8">
          {isAdmin && (
            <p className="flex items-start gap-2 rounded-lg border border-[var(--border)] bg-[var(--muted)]/40 px-4 py-3 text-sm text-[var(--muted-foreground)]">
              <Info size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
              {t("Administrators link learner accounts from the user administration page.")}
            </p>
          )}

          {!isAdmin && (
          <section
            aria-labelledby="link-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
          >
            <h2 id="link-heading" className="text-sm font-semibold text-[var(--foreground)]">
              {t("Link a learner")}
            </h2>
            <p className="mt-1 text-sm text-[var(--muted-foreground)]">
              {t(
                "Ask the learner for their account id. They confirm the link with a code before you can see anything.",
              )}
            </p>
            <form
              className="mt-4 flex flex-wrap items-end gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                void requestLink();
              }}
            >
              <div className="min-w-0 flex-1">
                <label
                  htmlFor="learner-account-id"
                  className="mb-1 block text-xs font-medium text-[var(--muted-foreground)]"
                >
                  {t("Learner account id")}
                </label>
                <input
                  id="learner-account-id"
                  type="text"
                  autoComplete="off"
                  value={learnerIdInput}
                  onChange={(event) => setLearnerIdInput(event.target.value)}
                  className="w-full rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm text-[var(--foreground)]"
                />
              </div>
              <Button type="submit" size="sm" loading={busy} disabled={!learnerIdInput.trim()}>
                {t("Request link")}
              </Button>
            </form>
            {issuedCode && (
              <div className="mt-4 rounded-lg border border-[var(--primary)]/30 bg-[var(--primary)]/5 px-4 py-3">
                <p className="text-sm text-[var(--foreground)]">
                  {t("Share this code with {{username}}. It is shown only once.", {
                    username: issuedCode.username,
                  })}
                </p>
                <p className="mt-2 select-all break-all font-mono text-sm text-[var(--foreground)]">
                  {issuedCode.code}
                </p>
              </div>
            )}
          </section>
          )}

          {withdrawable.length > 0 && (
            <section aria-labelledby="outgoing-heading">
              <h2
                id="outgoing-heading"
                className="text-sm font-semibold text-[var(--foreground)]"
              >
                {t("Requests waiting for the learner")}
              </h2>
              <ul className="mt-3 space-y-3">
                {withdrawable.map((entry) => {
                  const expires = formatIso(entry.invite_expires_at, locale);
                  return (
                    <li
                      key={entry.id}
                      className="flex flex-wrap items-start justify-between gap-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] px-5 py-4"
                    >
                      <div className="min-w-0">
                        <p className="font-medium text-[var(--foreground)]">
                          {entry.learner_username || entry.learner_user_id}
                        </p>
                        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                          {expires
                            ? t("The learner has until {{date}} to confirm.", { date: expires })
                            : t("Waiting for the learner to confirm.")}
                        </p>
                        <div className="mt-2">
                          <ScopeList permissions={entry.permissions} />
                        </div>
                      </div>
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={busy}
                        onClick={() => setConfirm({ kind: "withdraw", id: entry.id })}
                      >
                        {t("Withdraw request")}
                      </Button>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          <section aria-labelledby="learners-heading">
            <h2 id="learners-heading" className="text-sm font-semibold text-[var(--foreground)]">
              {t("Learners I support")}
            </h2>
            {learners.length === 0 ? (
              <p className="mt-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] px-5 py-8 text-center text-sm text-[var(--muted-foreground)]">
                {t("No learner has confirmed a link with you yet.")}
              </p>
            ) : (
              <ul className="mt-3 space-y-4">
                {learners.map((entry) => {
                  const id = entry.learner.id;
                  const data = progress[id];
                  const learnerNotes = notes[id] ?? [];
                  const draft = drafts[id] ?? "";
                  const canReport = entry.relationship.permissions.includes("view_reports");
                  const feedbackId = `feedback-${id}`;
                  return (
                    <li
                      key={entry.relationship.id}
                      className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0">
                          <h3 className="text-base font-semibold text-[var(--foreground)]">
                            {entry.learner.username}
                          </h3>
                          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                            {t("Linked since {{date}}", {
                              date:
                                formatIso(entry.relationship.activated_at, locale) ??
                                t("an unknown date"),
                            })}
                          </p>
                        </div>
                        <ScopeList permissions={entry.relationship.permissions} />
                      </div>

                      {!canReport ? (
                        <p className="mt-4 text-sm text-[var(--muted-foreground)]">
                          {t("This link does not include progress reports.")}
                        </p>
                      ) : !data ? (
                        <p className="mt-4 text-sm text-[var(--muted-foreground)]">
                          {t("Progress could not be loaded.")}
                        </p>
                      ) : (
                        <ProgressPanel progress={data} locale={locale} />
                      )}

                      {canReport && (
                        <div className="mt-6 border-t border-[var(--border)] pt-4">
                          <label
                            htmlFor={feedbackId}
                            className="mb-1 block text-xs font-medium text-[var(--muted-foreground)]"
                          >
                            {t("Send educational feedback")}
                          </label>
                          <textarea
                            id={feedbackId}
                            rows={3}
                            maxLength={2000}
                            value={draft}
                            onChange={(event) =>
                              setDrafts((current) => ({ ...current, [id]: event.target.value }))
                            }
                            className="w-full rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm text-[var(--foreground)]"
                          />
                          <div className="mt-2 flex items-center justify-between gap-3">
                            <span className="text-xs text-[var(--muted-foreground)]">
                              {t("Up to 2000 characters")}
                            </span>
                            <Button
                              size="sm"
                              disabled={busy || !draft.trim()}
                              onClick={() => void sendNote(id)}
                            >
                              {t("Send")}
                            </Button>
                          </div>

                          {notesUnavailable.includes(id) ? (
                            <p className="mt-3 text-xs text-amber-700 dark:text-amber-400">
                              {t("Your notes could not be loaded.")}
                            </p>
                          ) : learnerNotes.length > 0 && (
                            <ul className="mt-4 space-y-2">
                              {learnerNotes.map((note) => (
                                <li
                                  key={note.id}
                                  className="rounded-lg border border-[var(--border)] bg-[var(--background)]/50 px-3 py-2"
                                >
                                  <p className="whitespace-pre-wrap break-words text-sm text-[var(--foreground)]">
                                    {note.message}
                                  </p>
                                  <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                                    {formatIso(note.created_at, locale)}
                                    {" · "}
                                    {note.acknowledged_at
                                      ? t("Read by the learner")
                                      : t("Not read yet")}
                                  </p>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <p className="flex items-start gap-2 text-xs text-[var(--muted-foreground)]">
            <Info size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
            {t(
              "A learner can end your access at any time. Only the learner can do that, and it takes effect immediately.",
            )}
          </p>
        </div>
      )}

      <ConfirmDialog
        open={confirm !== null}
        tone={confirm?.kind === "end" ? "danger" : "default"}
        busy={busy}
        title={
          confirm?.kind === "end"
            ? t("End this person's access?")
            : confirm?.kind === "withdraw"
              ? t("Withdraw this request?")
              : t("Decline this request?")
        }
        confirmLabel={
          confirm?.kind === "end"
            ? t("End access")
            : confirm?.kind === "withdraw"
              ? t("Withdraw request")
              : t("Decline")
        }
        onCancel={() => setConfirm(null)}
        onConfirm={() => {
          if (!confirm) return;
          void removeLink(
            confirm.id,
            confirm.kind === "end"
              ? t("Access ended.")
              : confirm.kind === "withdraw"
                ? t("Request withdrawn.")
                : t("Request declined."),
          );
        }}
      >
        {confirm?.kind === "end"
          ? t(
              "They stop seeing your learning activity immediately. You can link the account again later.",
            )
          : confirm?.kind === "withdraw"
            ? t("The invitation code stops working and the learner gets no access.")
            : t("The request is removed and the person gets no access to your learning.")}
      </ConfirmDialog>
    </FeaturePage>
  );
}
