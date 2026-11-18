"use client";

import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import Link from "next/link";
import { ArrowLeft, Check, X } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { type Language } from "@/lib/datetime";
import { normalizeLanguage } from "@/i18n/languages";
import {
  PracticeError,
  submitPracticeAnswer,
  type EmptyReason,
  type PracticeFeedback,
  type PracticeSession,
  type StartResult,
  type StartTutorPracticeInput,
  startTutorPractice,
} from "@/lib/adaptive-practice-api";
import {
  difficultyKey,
  kindLabelKey,
  originKey,
  outcomeKey,
  reasonKey,
} from "@/lib/adaptive-practice-display";

/**
 * GuidedPracticePanel — a lightweight practice overlay launched from a Visual
 * Tutor element (concept map node, process flow step or comparison matrix
 * cell).
 *
 * The panel resolves the visual element to a knowledge point on the learner's
 * own path through the server-authoritative ``POST /api/tutor/practice/start``
 * endpoint, renders the question (without the answer key), submits the
 * learner's choice, and shows the verified result.  It computes no grade,
 * schedule or mastery of its own — everything is the server's reading of the
 * learner's own Mastery Path records.
 */
export function GuidedPracticePanel({
  courseId,
  revisionId,
  objectiveId,
  visualElementId,
  visualElementType,
  onClose,
}: {
  courseId: string;
  revisionId: string;
  objectiveId: string;
  visualElementId: string;
  visualElementType: "concept" | "step" | "entity";
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const locale = normalizeLanguage(i18n.language) as Language;

  const [session, setSession] = useState<PracticeSession | null>(null);
  const [emptyReason, setEmptyReason] = useState<EmptyReason | null>(null);
  const [selected, setSelected] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  // The raw failure is kept so ``describe`` (which depends on the active
  // translator) runs at render time instead of inside the loader. That keeps
  // ``load`` stable across renders and the mount effect firing exactly once.
  const [error, setError] = useState<unknown>(null);

  const describe = useCallback(
    (reason: unknown): string => {
      const status = reason instanceof PracticeError ? reason.status : 0;
      if (reason instanceof PracticeError && reason.code === "needs_question")
        return t("This objective has no practice question yet. Add one first.");
      if (reason instanceof PracticeError && reason.code === "source_changed")
        return t("The cited source changed or is unavailable, so no grade was saved.");
      if (reason instanceof PracticeError && reason.code === "pending_elsewhere")
        return t("visual.practice.pendingElsewhere", {
          defaultValue:
            "You have an unfinished practice question for another objective. Complete or resume that practice before starting a new one.",
        });
      if (reason instanceof PracticeError && reason.code === "pending_ambiguous")
        return t("visual.practice.pendingAmbiguous", {
          defaultValue:
            "An unfinished practice question on this path cannot be matched to an objective, so it was not resumed. Finish it in Adaptive Practice before starting a new one.",
        });
      if (status === 401 || status === 403)
        return t("visual.practice.signInRequired", {
          defaultValue: "Your session has expired. Sign in again to start practice.",
        });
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
    setError(null);
    setLoading(true);
    setBusy(true);
    try {
      const input: StartTutorPracticeInput = {
        course_id: courseId,
        revision_id: revisionId,
        objective_id: objectiveId,
        visual_element_id: visualElementId,
        visual_element_type: visualElementType,
      };
      const result: StartResult = await startTutorPractice(input);
      setSession(result.session ?? null);
      setEmptyReason(result.session ? null : (result.empty_reason ?? "nothingToPractice"));
    } catch (reason) {
      setError(reason);
    } finally {
      setLoading(false);
      setBusy(false);
    }
  }, [courseId, revisionId, objectiveId, visualElementId, visualElementType]);

  // Auto-start on mount: the panel is opened per visual element, so loading a
  // question is the first thing it must do.
  useEffect(() => {
    void load();
  }, [load]);

  const submit = useCallback(async () => {
    if (!session || !selected || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await submitPracticeAnswer(session, selected);
      setSession(result);
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(false);
    }
  }, [busy, selected, session]);

  const retry = useCallback(() => {
    setSelected("");
    setError(null);
    void load();
  }, [load]);

  const leave = useCallback(() => {
    setSession(null);
    setEmptyReason(null);
    setSelected("");
    setError(null);
    onClose();
  }, [onClose]);

  const feedback = session?.feedback ?? null;
  const card = session?.question;
  const nextReview = feedback?.review.next_review_at
    ? new Date(feedback.review.next_review_at * 1000).toLocaleDateString(locale)
    : null;
  const mastery = feedback?.mastery.value != null ? feedback.mastery.value * 100 : null;
  const threshold =
    feedback?.mastery.threshold != null ? feedback.mastery.threshold * 100 : null;

  if (loading) {
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] py-16 text-center text-sm text-[var(--muted-foreground)]">
        {t("Loading…")}
      </div>
    );
  }

  const isPendingConflict =
    error instanceof PracticeError &&
    (error.code === "pending_elsewhere" || error.code === "pending_ambiguous");

  if (error) {
    if (isPendingConflict) {
      // A deterministic cross-objective conflict. Retrying would only repeat the
      // same refusal, so this state offers a way out instead of a Retry button —
      // and it never renders the other objective's question.
      const conflict = error as PracticeError;
      return (
        <div
          data-testid="practice-conflict"
          className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
        >
          <h2 className="text-sm font-semibold text-[var(--foreground)]">
            {t("visual.practice.pendingTitle", {
              defaultValue: "Practice already in progress",
            })}
          </h2>
          <p
            role="alert"
            className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-700 dark:text-amber-300"
          >
            {describe(error)}
          </p>
          {(conflict.activeObjective?.name || conflict.selectedObjective?.name) && (
            <dl className="mt-4 space-y-1 text-sm">
              {conflict.activeObjective?.name && (
                <div data-testid="conflict-active-objective">
                  <dt className="text-xs text-[var(--muted-foreground)]">
                    {t("visual.practice.activeObjective", {
                      defaultValue: "Unfinished practice: {{name}}",
                      name: conflict.activeObjective.name,
                    })}
                  </dt>
                </div>
              )}
              {conflict.selectedObjective?.name && (
                <div data-testid="conflict-selected-objective">
                  <dt className="text-xs text-[var(--muted-foreground)]">
                    {t("visual.practice.selectedObjective", {
                      defaultValue: "Selected: {{name}}",
                      name: conflict.selectedObjective.name,
                    })}
                  </dt>
                </div>
              )}
            </dl>
          )}
          <div className="mt-5 flex flex-wrap items-center gap-2">
            <Link
              data-testid="go-to-adaptive"
              href="/adaptive"
              className="inline-flex min-h-8 items-center justify-center gap-2 rounded-lg bg-[var(--primary)] px-3 text-xs font-medium text-[var(--primary-foreground)] shadow-sm transition-[filter] duration-[var(--motion-fast)] hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--background)]"
            >
              {t("visual.practice.goToAdaptive", {
                defaultValue: "Go to Adaptive Practice",
              })}
            </Link>
            <Button variant="ghost" size="sm" onClick={leave}>
              {t("Back to visual")}
            </Button>
          </div>
        </div>
      );
    }
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm">
        <div role="alert" className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400">
          {describe(error)}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" size="sm" onClick={load}>
            {t("Retry")}
          </Button>
          <Button variant="ghost" size="sm" onClick={leave}>
            {t("Back to visual")}
          </Button>
        </div>
      </div>
    );
  }

  if (!session || emptyReason) {
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm">
        <h2 className="text-sm font-semibold text-[var(--foreground)]">
          {t("visual.practice.unavailable", { defaultValue: "Practice not available" })}
        </h2>
        <p className="mt-2 text-sm text-[var(--muted-foreground)]">
          {emptyReason === "nothingToPractice"
            ? t("visual.practice.nothingToPractice", {
                defaultValue: "No practice question exists for this element yet.",
              })
            : emptyReason === "noQuestionYet"
              ? t("visual.practice.noQuestionYet", {
                  defaultValue: "This element has no practice question yet.",
                })
              : emptyReason === "dueWithoutQuestion"
                ? t("visual.practice.dueWithoutQuestion", {
                    defaultValue: "This element is due for review but has no question yet.",
                  })
                : emptyReason === "sourceChanged"
                  ? t("The cited source changed or is unavailable, so no grade was saved.")
                  : emptyReason === "pendingElsewhere"
                    ? t("visual.practice.pendingElsewhere", {
                        defaultValue:
                          "You have an unfinished practice question for another objective. Complete or resume that practice before starting a new one.",
                      })
                    : t("visual.practice.blocked", {
                        defaultValue: "Practice is blocked for this element.",
                      })}
        </p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="ghost" size="sm" onClick={load}>
            {t("Retry")}
          </Button>
          <Button variant="ghost" size="sm" onClick={leave}>
            {t("Back to visual")}
          </Button>
        </div>
      </div>
    );
  }

  if (!card) {
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm">
        <p className="text-sm text-[var(--muted-foreground)]">
          {t("Practice could not be loaded.")}
        </p>
        <Button variant="ghost" size="sm" onClick={leave}>
          {t("Back to visual")}
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <section
        aria-labelledby="guided-practice-heading"
        className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
      >
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={leave}
            className="inline-flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft size={15} />
            {t("Back to visual")}
          </button>
          <span className="rounded-full bg-[var(--primary)]/10 px-2.5 py-0.5 text-xs font-medium text-[var(--primary)]">
            {t(kindLabelKey(session.kind))}
          </span>
        </div>
        {session.resumed && (
          <p
            data-testid="practice-resumed"
            className="mt-2 text-xs font-medium text-[var(--primary)]"
          >
            {t("visual.practice.resumed", {
              defaultValue: "Resumed your unfinished question for this objective.",
            })}
          </p>
        )}
        <span className="text-xs text-[var(--muted-foreground)]">
          {session.path_name} · {session.objective.name}
        </span>

        <ul className="mt-3 space-y-1 text-xs text-[var(--muted-foreground)]">
          {session.reason && (
            <li>{t(reasonKey(session.reason.key), { objective: session.reason.params.objective })}</li>
          )}
          {session.difficulty && (
            <li>
              {t(difficultyKey(session.difficulty.reason_key))}
              {session.difficulty.applied === "unlabeled"
                ? ` ${t("visual.practice.noDifficulty", {
                    defaultValue: "This question has no stored difficulty label.",
                  })}`
                : ""}
            </li>
          )}
          {session.origin && (
            <li>{t(originKey(session.origin))}</li>
          )}
        </ul>

        <h2
          id="guided-practice-heading"
          className="mt-4 whitespace-pre-wrap text-base font-semibold text-[var(--foreground)]"
        >
          {card.prompt}
        </h2>

        <fieldset className="mt-4 space-y-2" disabled={busy || feedback !== null}>
          <legend className="sr-only">{t("visual.practice.answerOptions", { defaultValue: "Answer options" })}</legend>
          {card.options.map((option) => (
            <label
              key={option.label}
              className="flex cursor-pointer items-start gap-3 rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2.5 text-sm has-[:checked]:border-[var(--primary)] has-[:disabled]:cursor-default"
            >
              <input
                type="radio"
                name="guided-practice-option"
                value={option.label}
                checked={selected === option.label || feedback?.learner_label === option.label}
                onChange={() => setSelected(option.label)}
                className="mt-0.5 accent-primary"
              />
              <span>
                <span className="me-2 font-medium">{option.label}.</span>
                {option.body}
              </span>
            </label>
          ))}
        </fieldset>

        {!feedback && (
          <div className="mt-5 flex flex-wrap gap-2">
            <Button size="sm" data-testid="practice-submit" disabled={busy || !selected} onClick={submit}>
              {busy ? t("Checking…") : t("Submit answer")}
            </Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={leave}>
              {t("Back to visual")}
            </Button>
          </div>
        )}
      </section>

      {feedback && (
        <section
          aria-labelledby="guided-practice-feedback-heading"
          role="status"
          className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
        >
          <h2
            id="guided-practice-feedback-heading"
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
                <dt className="text-xs text-[var(--muted-foreground)]">
                  {t("visual.practice.yourAnswer", { defaultValue: "Your answer" })}
                </dt>
                <dd>{feedback.learner_body}</dd>
              </div>
              {feedback.outcome === "incorrect" && (
                <div>
                  <dt className="text-xs text-[var(--muted-foreground)]">
                    {t("visual.practice.correctAnswer", { defaultValue: "Correct answer" })}
                  </dt>
                  <dd>{feedback.correct_body}</dd>
                </div>
              )}
              {feedback.explanation && (
                <div>
                  <dt className="text-xs text-[var(--muted-foreground)]">{t("visual.practice.why", { defaultValue: "Why" })}</dt>
                  <dd className="whitespace-pre-wrap">{feedback.explanation}</dd>
                </div>
              )}
            </dl>
          )}

          {session.citation && (
            <div className="mt-4 text-sm">
              <p className="text-xs text-[var(--muted-foreground)]">
                {session.citation.status === "available"
                  ? t("visual.practice.citationAvailable", { defaultValue: "Citation available" })
                  : t("visual.practice.citationChanged", { defaultValue: "Citation changed" })}
              </p>
              {session.citation.status === "available" && session.citation.url && (
                <a
                  href={session.citation.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1 inline-block text-[var(--primary)] underline"
                >
                  {t("visual.practice.openCitation", { defaultValue: "Open the cited page" })}
                  {session.citation.page ? `: p.${session.citation.page}` : ""}
                </a>
              )}
            </div>
          )}

          <p className="mt-4 text-sm text-[var(--foreground)]">
            {feedback.next_step === "continue"
              ? t("visual.practice.nextContinue", { defaultValue: "Continue to the next question." })
              : feedback.next_step === "reviewThenRetry"
                ? t("visual.practice.nextReviewThenRetry", { defaultValue: "Review then retry." })
                : t("visual.practice.nextRetry", { defaultValue: "Try again." })}
          </p>

          <ul className="mt-3 space-y-1 text-xs text-[var(--muted-foreground)]">
            <li>{t("visual.practice.recordedAttempts", { count: feedback.mastery.attempts })}</li>
            {feedback.hints_used > 0 && (
              <li>{t("visual.practice.hintsUsed", { count: feedback.hints_used })}</li>
            )}
            {mastery !== null && threshold !== null && (
              <li>
                {t("visual.practice.masteryProgress", {
                  value: Math.round(mastery),
                  threshold: Math.round(threshold),
                })}
              </li>
            )}
            <li>
              {t(
                feedback.mastery.verified_mastered
                  ? "visual.practice.mastered"
                  : "visual.practice.notYetMastered",
                {
                  defaultValue: feedback.mastery.verified_mastered
                    ? "Mastered"
                    : "Not yet mastered",
                },
              )}
            </li>
            {nextReview && <li>{t("visual.practice.nextReview", { date: nextReview })}</li>}
          </ul>

          <div className="mt-5 flex flex-wrap gap-2">
            <Button size="sm" disabled={busy} onClick={retry}>
              {t("visual.practice.retry", { defaultValue: "Try this objective again" })}
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={busy}
              onClick={() => {
                setSelected("");
                void load();
              }}
            >
              {t("visual.practice.nextPractice", { defaultValue: "Next practice" })}
            </Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={leave}>
              {t("Back to visual")}
            </Button>
          </div>
        </section>
      )}
    </div>
  );
}
