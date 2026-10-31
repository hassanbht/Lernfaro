"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useTranslation } from "react-i18next";
import { ArrowRight, Check, Info, RefreshCw, Sparkles, X } from "lucide-react";

import { LearningShell } from "@/components/learning/LearningShell";
import { PracticeAuthor } from "@/components/learning/PracticeAuthor";
import { QuestionDrafts, type NotebookDraftSource } from "@/components/learning/QuestionDrafts";
import { Button } from "@/components/ui/Button";
import { normalizeLanguage } from "@/i18n/languages";
import { apiUrl } from "@/lib/api";
import { formatDate, type Language } from "@/lib/datetime";
import { clearDraftFocus, readDraftFocus } from "@/lib/question-draft-handoff";
import {
  PracticeError,
  fetchPracticeOverview,
  requestPracticeHint,
  startPractice,
  submitPracticeAnswer,
  type EmptyReason,
  type PracticeItemSummary,
  type PracticeOverview,
  type PracticeSession,
  type PracticeTarget,
  type StartPracticeInput,
} from "@/lib/adaptive-practice-api";
import {
  availabilityKey,
  canAuthorFor,
  canRetry,
  citationLabel,
  citationStatusKey,
  difficultyKey,
  emptyCopy,
  entryMode,
  epochToDate,
  groundingSources,
  hintButtonKey,
  hintHeadingKey,
  kindLabelKey,
  masteryStateKey,
  nextHintLevel,
  nextStepKey,
  originKey,
  outcomeKey,
  overviewEmptyReason,
  percent,
  reasonKey,
  unlabeledDifficulty,
} from "@/lib/adaptive-practice-display";

/**
 * `apiUrl` may append workspace scoping to the query string, so the `#page=N`
 * fragment the PDF viewer reads must be re-attached after it (as the knowledge
 * base coverage links do), never passed through it.
 */
function citationHref(url: string): string {
  const [base, fragment] = url.split("#");
  return fragment ? `${apiUrl(base)}#${fragment}` : apiUrl(base);
}

/** Plan fields only the planning response carries; a graded response drops them. */
function keepPlan(next: PracticeSession, previous: PracticeSession): PracticeSession {
  return {
    ...next,
    kind: previous.kind,
    reason: previous.reason,
    difficulty: previous.difficulty,
    interleaved: previous.interleaved,
    evidence: previous.evidence,
  };
}

/**
 * Adaptive Practice & Review.
 *
 * Everything shown is the server's reading of the learner's own Mastery Path
 * records: which review is due, why this item, how hard, and whether an answer
 * was correct. The page renders a question that carries no answer key, submits
 * one choice, and shows the verified result. It computes no grade, schedule or
 * mastery of its own.
 */
export function AdaptivePractice() {
  const { t, i18n } = useTranslation();
  const locale = normalizeLanguage(i18n.language) as Language;

  const [overview, setOverview] = useState<PracticeOverview | null>(null);
  const [session, setSession] = useState<PracticeSession | null>(null);
  const [emptyReason, setEmptyReason] = useState<EmptyReason | null>(null);
  const [selected, setSelected] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [authoring, setAuthoring] = useState<PracticeTarget | null>(null);
  const [saved, setSaved] = useState<{ target: PracticeTarget; item: PracticeItemSummary } | null>(
    null,
  );
  const [drafting, setDrafting] = useState<{
    target: { path_id: string; objective_id: string } | null;
    notebook: NotebookDraftSource | null;
  } | null>(null);

  // The Notebook's "Create practice questions" action links here with the
  // selected block; the server resolves its source, so these are only hints.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("draft") !== "notebook") return;
    const doc = params.get("doc") ?? "";
    const block = params.get("block") ?? "";
    if (!doc || !block) return;
    setDrafting({
      target: null,
      notebook: { doc_id: doc, block_id: block, focus: readDraftFocus(doc, block) },
    });
  }, []);

  const describe = useCallback(
    (reason: unknown): string => {
      const status = reason instanceof PracticeError ? reason.status : 0;
      if (reason instanceof PracticeError && reason.code === "needs_question")
        return t("This objective has no practice question yet. Add one first.");
      if (reason instanceof PracticeError && reason.code === "source_changed")
        return t("The cited source changed or is unavailable, so no grade was saved.");
      if (status === 422) return t("Choose one option. Nothing was recorded.");
      if (status === 409)
        return t("This question could not be graded, so no grade was saved. Please try again.");
      if (status === 410 || status === 404)
        return t("This practice session is no longer available. Start a new one.");
      return t("Practice could not be loaded. Please try again.");
    },
    [t],
  );

  const load = useCallback(async () => {
    setError("");
    setLoading(true);
    try {
      setOverview(await fetchPracticeOverview());
    } catch (reason) {
      setError(describe(reason));
    } finally {
      setLoading(false);
    }
  }, [describe]);

  useEffect(() => {
    void load();
  }, [load]);

  const begin = useCallback(
    async (input: StartPracticeInput = {}) => {
      setBusy(true);
      setError("");
      try {
        const result = await startPractice(input);
        setSession(result.session);
        setSelected("");
        setEmptyReason(result.session ? null : (result.empty_reason ?? "nothingToPractice"));
        if (!result.session) await load();
      } catch (reason) {
        setError(describe(reason));
      } finally {
        setBusy(false);
      }
    },
    [describe, load],
  );

  const submit = useCallback(async () => {
    if (!session || !selected) return;
    setBusy(true);
    setError("");
    try {
      const result = await submitPracticeAnswer(session, selected);
      setSession((current) => (current ? keepPlan(result, current) : result));
    } catch (reason) {
      setError(describe(reason));
    } finally {
      setBusy(false);
    }
  }, [describe, selected, session]);

  const leave = useCallback(() => {
    setSession(null);
    setEmptyReason(null);
    setSelected("");
    setAuthoring(null);
    setSaved(null);
    setDrafting(null);
    clearDraftFocus();
    void load();
  }, [load]);

  const hint = useCallback(
    async (level: number) => {
      if (!session) return;
      setError("");
      try {
        const result = await requestPracticeHint(session, level);
        setSession((current) =>
          current
            ? { ...current, hints: { available: current.hints.available, revealed: result.revealed } }
            : current,
        );
      } catch (reason) {
        setError(describe(reason));
      }
    },
    [describe, session],
  );

  const previous = session
    ? { previous_path_id: session.path_id, previous_session_id: session.session_id }
    : {};

  return (
    <LearningShell
      title={t("Adaptive Practice & Review")}
      subtitle={t("Recall what you learned, then see exactly what to do next")}
      action={
        !session && (
          <Button variant="secondary" size="sm" onClick={() => void load()} loading={loading}>
            <RefreshCw size={14} className="me-1.5" aria-hidden="true" />
            {t("Refresh")}
          </Button>
        )
      }
    >
      {error && (
        <div
          role="alert"
          className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400"
        >
          {error}
        </div>
      )}

      {drafting ? (
        <QuestionDrafts
          initialTarget={drafting.target}
          notebookSource={drafting.notebook}
          onClose={leave}
          onWriteManually={(target) => {
            const known = [...(overview?.authorable ?? []), ...(overview?.due ?? [])].find(
              (row) => row.path_id === target.path_id && row.objective_id === target.objective_id,
            );
            setDrafting(null);
            setAuthoring(
              known ?? {
                ...target,
                path_name: "",
                objective_name: "",
                kind: "authorable",
                due_at: null,
                practicable: false,
                availability: "needs_question",
              },
            );
          }}
        />
      ) : authoring ? (
        <PracticeAuthor
          target={authoring}
          onCancel={() => setAuthoring(null)}
          onSaved={(item) => {
            setSaved({ target: authoring, item });
            setAuthoring(null);
          }}
        />
      ) : saved ? (
        <section
          aria-labelledby="saved-heading"
          className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
        >
          <h2 id="saved-heading" className="text-lg font-semibold text-[var(--foreground)]">
            {t("Question saved")}
          </h2>
          <p role="status" className="mt-2 text-sm text-[var(--muted-foreground)]">
            {t(
              "It is labelled as written by you. Nothing about your progress or review schedule changed.",
            )}
          </p>
          <div className="mt-5 flex flex-wrap gap-2">
            <Button
              size="sm"
              disabled={busy}
              onClick={() => {
                const target = saved.target;
                setSaved(null);
                void begin({ path_id: target.path_id, objective_id: target.objective_id });
              }}
            >
              {t("Practise this objective now")}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setAuthoring(saved.target);
                setSaved(null);
              }}
            >
              {t("Add another question")}
            </Button>
            <Button variant="ghost" size="sm" onClick={leave}>
              {t("Back to overview")}
            </Button>
          </div>
        </section>
      ) : session ? (
        <SessionView
          session={session}
          selected={selected}
          busy={busy}
          locale={locale}
          onHint={(level) => void hint(level)}
          onSelect={setSelected}
          onSubmit={() => void submit()}
          onRetry={() =>
            void begin({
              path_id: session.path_id,
              objective_id: session.objective.id,
              ...previous,
            })
          }
          onNext={() => void begin(previous)}
          onLeave={leave}
        />
      ) : loading ? (
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] py-16 text-center text-sm text-[var(--muted-foreground)]">
          {t("Loading…")}
        </div>
      ) : overview ? (
        <OverviewView
          overview={overview}
          emptyReason={emptyReason}
          busy={busy}
          locale={locale}
          onStart={() => void begin()}
          onAuthor={setAuthoring}
          onDraft={(target) =>
            setDrafting({
              target: target ? { path_id: target.path_id, objective_id: target.objective_id } : null,
              notebook: null,
            })
          }
        />
      ) : null}
    </LearningShell>
  );
}

function OverviewView({
  overview,
  emptyReason,
  busy,
  locale,
  onStart,
  onAuthor,
  onDraft,
}: {
  overview: PracticeOverview;
  emptyReason: EmptyReason | null;
  busy: boolean;
  locale: Language;
  onStart: () => void;
  onAuthor: (target: PracticeTarget) => void;
  onDraft: (target: PracticeTarget | null) => void;
}) {
  const { t } = useTranslation();
  const mode = entryMode(overview);
  const first =
    mode === "due" ? overview.due.find((item) => item.practicable) : overview.recommended;
  const empty = emptyCopy(emptyReason ?? overviewEmptyReason(overview));

  return (
    <div className="space-y-6">
      <section
        aria-labelledby="practice-entry-heading"
        className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
      >
        <h2 id="practice-entry-heading" className="text-lg font-semibold text-[var(--foreground)]">
          {mode === "empty"
            ? t(empty.title)
            : mode === "resume"
              ? t("You have a practice question in progress")
              : mode === "due"
                ? t("Reviews are due")
                : t("Recommended practice")}
        </h2>

        {mode === "empty" ? (
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-[var(--muted-foreground)]">
            {t(empty.body)}
          </p>
        ) : (
          first && (
            <p className="mt-2 max-w-2xl text-sm leading-relaxed text-[var(--muted-foreground)]">
              {t(reasonKey(mode === "due" ? "reviewDue" : "practiceBelowGate"), {
                objective: first.objective_name,
              })}
            </p>
          )
        )}

        <p className="mt-3 text-sm text-[var(--foreground)]">
          {t("Reviews due: {{count}}", { count: overview.due_count })}
        </p>

        <div className="mt-5 flex flex-wrap items-center gap-2">
          {mode !== "empty" && (
            <Button size="sm" disabled={busy} onClick={onStart}>
              {mode === "resume"
                ? t("Resume practice")
                : mode === "due"
                  ? t("Start due review")
                  : t("Start recommended practice")}
              <ArrowRight size={14} className="ms-1.5 rtl:rotate-180" aria-hidden="true" />
            </Button>
          )}
          <Button variant="secondary" size="sm" disabled={busy} onClick={() => onDraft(null)}>
            <Sparkles size={14} className="me-1.5" aria-hidden="true" />
            {t("Draft questions from a source")}
          </Button>
          <Link
            href="/learning/mastery"
            className="ms-auto text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
          >
            {t("Open my learning goals")}
          </Link>
        </div>
      </section>

      {overview.due.length > 0 && (
        <section
          aria-labelledby="practice-due-heading"
          className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
        >
          <h2 id="practice-due-heading" className="text-sm font-semibold text-[var(--foreground)]">
            {t("Due for review")}
          </h2>
          <ul className="mt-3 space-y-2">
            {overview.due.slice(0, 8).map((item) => {
              const due = epochToDate(item.due_at);
              return (
                <li
                  key={`${item.path_id}:${item.objective_id}`}
                  className="rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2"
                >
                  <span className="text-sm text-[var(--foreground)]">{item.objective_name}</span>
                  <span className="ms-2 text-xs text-[var(--muted-foreground)]">
                    {item.path_name}
                    {due ? ` · ${t("Due since {{date}}", { date: formatDate(due, locale) })}` : ""}
                  </span>
                  {!item.practicable && (
                    <span className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
                      <span>{t(availabilityKey(item.availability))}</span>
                      {canAuthorFor(item) && (
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={busy}
                          onClick={() => onAuthor(item)}
                        >
                          {t("Add a practice question")}
                        </Button>
                      )}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {(() => {
        const dueKeys = new Set(overview.due.map((item) => `${item.path_id}:${item.objective_id}`));
        const open = (overview.authorable ?? []).filter(
          (item) => !dueKeys.has(`${item.path_id}:${item.objective_id}`),
        );
        if (open.length === 0) return null;
        return (
          <section
            aria-labelledby="practice-authorable-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
          >
            <h2
              id="practice-authorable-heading"
              className="text-sm font-semibold text-[var(--foreground)]"
            >
              {t("Objectives without a practice question")}
            </h2>
            <ul className="mt-3 space-y-2">
              {open.map((item) => (
                <li
                  key={`${item.path_id}:${item.objective_id}`}
                  className="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2"
                >
                  <span className="text-sm text-[var(--foreground)]">{item.objective_name}</span>
                  <span className="text-xs text-[var(--muted-foreground)]">
                    {item.path_name} · {t(availabilityKey(item.availability))}
                  </span>
                  {canAuthorFor(item) && (
                    <span className="ms-auto flex flex-wrap gap-2">
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={busy}
                        onClick={() => onAuthor(item)}
                      >
                        {t("Add a practice question")}
                      </Button>
                      <Button variant="ghost" size="sm" disabled={busy} onClick={() => onDraft(item)}>
                        <Sparkles size={14} className="me-1.5" aria-hidden="true" />
                        {t("Draft with AI")}
                      </Button>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        );
      })()}

      {overview.unavailable.length > 0 && (
        <p className="rounded-lg border border-[var(--border)] bg-[var(--background)]/50 px-3 py-2 text-xs text-[var(--muted-foreground)]">
          {t(
            "Some learning records could not be read, so they were left out instead of being treated as zero.",
          )}
        </p>
      )}
    </div>
  );
}

function SessionView({
  session,
  selected,
  busy,
  locale,
  onHint,
  onSelect,
  onSubmit,
  onRetry,
  onNext,
  onLeave,
}: {
  session: PracticeSession;
  selected: string;
  busy: boolean;
  locale: Language;
  onHint: (level: number) => void;
  onSelect: (label: string) => void;
  onSubmit: () => void;
  onRetry: () => void;
  onNext: () => void;
  onLeave: () => void;
}) {
  const { t } = useTranslation();
  const feedback = session.feedback ?? null;
  const card = session.question;
  const nextReview = epochToDate(feedback?.review.next_review_at);
  const mastery = feedback ? percent(feedback.mastery.value) : null;
  const threshold = feedback ? percent(feedback.mastery.threshold) : null;

  return (
    <div className="space-y-6">
      <section
        aria-labelledby="practice-question-heading"
        className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-full bg-[var(--primary)]/10 px-2.5 py-0.5 text-xs font-medium text-[var(--primary)]">
            {t(kindLabelKey(session.kind))}
          </span>
          <span className="text-xs text-[var(--muted-foreground)]">
            {session.path_name} · {session.objective.name}
          </span>
        </div>

        <ul className="mt-3 space-y-1 text-xs text-[var(--muted-foreground)]">
          {session.reason && (
            <li>{t(reasonKey(session.reason.key), { objective: session.reason.params.objective })}</li>
          )}
          {session.difficulty && (
            <li>
              {t(difficultyKey(session.difficulty.reason_key))}
              {unlabeledDifficulty(session.difficulty.applied)
                ? ` ${t("This question has no stored difficulty label.")}`
                : ""}
            </li>
          )}
          {session.interleaved && (
            <li>{t("Mixed with a related objective you already know, to practise telling them apart.")}</li>
          )}
          {session.evidence?.strength === "limited" && (
            <li className="inline-flex items-center gap-1.5">
              <Info size={13} aria-hidden="true" />
              {t("Based on limited evidence: fewer than two recorded attempts.")}
            </li>
          )}
          <li>{t(originKey(session.origin))}</li>
          <li>
            {session.citation
              ? t("Cited source: {{source}}", { source: citationLabel(session.citation) })
              : session.grounding.status === "source_verified"
                ? t("Based on your selected source: {{sources}}", {
                    sources: groundingSources(session.grounding),
                  })
                : t(
                    "This question was written for the objective and is not tied to a source page.",
                  )}
          </li>
          {session.citation && !feedback && (
            <li>{t("The page link opens after you answer.")}</li>
          )}
        </ul>

        <h2
          id="practice-question-heading"
          className="mt-4 whitespace-pre-wrap text-base font-semibold text-[var(--foreground)]"
        >
          {card.prompt}
        </h2>

        <fieldset className="mt-4 space-y-2" disabled={busy || feedback !== null}>
          <legend className="sr-only">{t("Answer options")}</legend>
          {card.options.map((option) => (
            <label
              key={option.label}
              className="flex cursor-pointer items-start gap-3 rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2.5 text-sm has-[:checked]:border-[var(--primary)] has-[:disabled]:cursor-default"
            >
              <input
                type="radio"
                name="practice-option"
                value={option.label}
                checked={selected === option.label || feedback?.learner_label === option.label}
                onChange={() => onSelect(option.label)}
                className="mt-0.5"
              />
              <span>
                <span className="me-2 font-medium">{option.label}.</span>
                {option.body}
              </span>
            </label>
          ))}
        </fieldset>

        {!feedback && (
          <div className="mt-4 space-y-2" aria-live="polite">
            {session.hints.revealed.map((text, index) => (
              <p
                key={index}
                className="rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2 text-sm"
              >
                <span className="block text-xs text-[var(--muted-foreground)]">
                  {t(hintHeadingKey(index + 1))}
                </span>
                {text}
              </p>
            ))}
            {session.hints.available === 0 ? (
              <p className="text-xs text-[var(--muted-foreground)]">
                {t("No hint is available for this question.")}
              </p>
            ) : (
              (() => {
                const level = nextHintLevel(session.hints);
                return level === null ? null : (
                  <div className="flex flex-wrap items-center gap-2">
                    <Button variant="secondary" size="sm" disabled={busy} onClick={() => onHint(level)}>
                      {t(hintButtonKey(level))}
                    </Button>
                    {session.hints.revealed.length === 0 && (
                      <span className="text-xs text-[var(--muted-foreground)]">
                        {t("Using a hint is allowed, but the attempt is then recorded as assisted.")}
                      </span>
                    )}
                  </div>
                );
              })()
            )}
          </div>
        )}

        {!feedback && (
          <div className="mt-5 flex flex-wrap gap-2">
            <Button size="sm" disabled={busy || !selected} onClick={onSubmit}>
              {busy ? t("Checking…") : t("Submit answer")}
            </Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={onLeave}>
              {t("Back to overview")}
            </Button>
          </div>
        )}
      </section>

      {feedback && (
        <section
          aria-labelledby="practice-feedback-heading"
          role="status"
          className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
        >
          <h2
            id="practice-feedback-heading"
            className="inline-flex items-center gap-2 text-base font-semibold text-[var(--foreground)]"
          >
            {feedback.outcome === "correct" ? (
              <Check size={16} aria-hidden="true" />
            ) : feedback.outcome === "incorrect" ? (
              <X size={16} aria-hidden="true" />
            ) : null}
            {t(outcomeKey(feedback.outcome))}
          </h2>

          {feedback.outcome !== "ungraded" && (
            <dl className="mt-3 space-y-2 text-sm">
              <div>
                <dt className="text-xs text-[var(--muted-foreground)]">{t("Your answer")}</dt>
                <dd>{feedback.learner_body}</dd>
              </div>
              {feedback.outcome === "incorrect" && (
                <div>
                  <dt className="text-xs text-[var(--muted-foreground)]">{t("Correct answer")}</dt>
                  <dd>{feedback.correct_body}</dd>
                </div>
              )}
              {feedback.explanation && (
                <div>
                  <dt className="text-xs text-[var(--muted-foreground)]">{t("Why")}</dt>
                  <dd className="whitespace-pre-wrap">{feedback.explanation}</dd>
                </div>
              )}
            </dl>
          )}

          {session.citation && (
            <div className="mt-4 text-sm">
              <p className="text-xs text-[var(--muted-foreground)]">
                {t(citationStatusKey(session.citation.status))}
              </p>
              {session.citation.status === "available" && session.citation.url && (
                <>
                  <a
                    href={citationHref(session.citation.url)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-1 inline-block text-[var(--primary)] underline"
                  >
                    {t("Open the cited page: {{source}}", {
                      source: citationLabel(session.citation),
                    })}
                  </a>
                  {session.citation.preview_url && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={apiUrl(session.citation.preview_url)}
                      alt={t("Preview of the cited PDF page")}
                      className="mt-2 max-h-72 rounded-lg border border-[var(--border)]"
                    />
                  )}
                </>
              )}
            </div>
          )}

          <p className="mt-4 text-sm text-[var(--foreground)]">{t(nextStepKey(feedback.next_step))}</p>

          <ul className="mt-3 space-y-1 text-xs text-[var(--muted-foreground)]">
            <li>{t("Recorded attempts: {{count}}", { count: feedback.mastery.attempts })}</li>
            {feedback.hints_used > 0 && (
              <li>{t("Hints used: {{count}}", { count: feedback.hints_used })}</li>
            )}
            {mastery !== null && threshold !== null && (
              <li>
                {t("Mastery {{value}}% of {{threshold}}% required", {
                  value: mastery,
                  threshold,
                })}
              </li>
            )}
            <li>{t(masteryStateKey(feedback.mastery))}</li>
            {nextReview && (
              <li>{t("Next review: {{date}}", { date: formatDate(nextReview, locale) })}</li>
            )}
          </ul>

          <div className="mt-5 flex flex-wrap gap-2">
            {canRetry(session) && (
              <Button size="sm" disabled={busy} onClick={onRetry}>
                {t("Try this objective again")}
              </Button>
            )}
            <Button
              variant={canRetry(session) ? "secondary" : "primary"}
              size="sm"
              disabled={busy}
              onClick={onNext}
            >
              {t("Next practice")}
              <ArrowRight size={14} className="ms-1.5 rtl:rotate-180" aria-hidden="true" />
            </Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={onLeave}>
              {t("Back to overview")}
            </Button>
          </div>
        </section>
      )}
    </div>
  );
}
