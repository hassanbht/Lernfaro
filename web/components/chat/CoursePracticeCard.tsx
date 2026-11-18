"use client";

import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import {
  PracticeError,
  fetchChatPracticeCard,
  startTutorPractice,
  submitPracticeAnswer,
  type ChatPracticeContext,
  type ChatPracticeCard,
  type PracticeSession,
} from "@/lib/adaptive-practice-api";
import type { CoursePracticeCardData } from "@/components/chat/home/AskUserOptions";

/**
 * CoursePracticeCard — the learner's published course practice item, inside Chat.
 *
 * Rendered from a persisted ``course_practice`` MessageSegment in the
 * conversation timeline. The card never renders a question it constructed
 * itself: the question comes from the canonical practice session, so the
 * answer key stays server-side. Opening the card is read-only; a session is
 * created only when the learner explicitly starts, and grading only through
 * the existing answer route.
 *
 * ``data`` carries the safe server-resolved reference (identifiers only). The
 * live pending/graded session is re-resolved server-side on every render via
 * ``fetchChatPracticeCard``, so a reloaded conversation restores the same card
 * identity and its graded state without duplicating anything.
 */
export default function CoursePracticeCard({
  data,
}: {
  data: CoursePracticeCardData;
}) {
  const { t } = useTranslation();
  const context: ChatPracticeContext = data;

  const [card, setCard] = useState<ChatPracticeCard | null>(null);
  const [session, setSession] = useState<PracticeSession | null>(null);
  const [selected, setSelected] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const next = await fetchChatPracticeCard({
        course_id: context.course_id,
        concept_id: context.concept_id,
      });
      setCard(next);
      setSession(next.session ?? null);
    } catch (reason) {
      setError(reason);
    } finally {
      setLoading(false);
    }
  }, [context.course_id, context.concept_id]);

  useEffect(() => {
    void load();
  }, [load, data.card_id]);

  const describe = (reason: unknown): string => {
    if (reason instanceof PracticeError) {
      if (reason.code === "not_enrolled")
        return t("You are not enrolled in this course yet.", {
          defaultValue: "You are not enrolled in this course yet.",
        });
      if (reason.code === "not_published")
        return t("This course is not published yet.");
      if (reason.code === "ambiguous_concept")
        return t(
          "This concept matches more than one objective, so practice is unavailable.",
        );
      if (reason.code === "concept_not_found" || reason.code === "not_learnable")
        return t("Practice is not available for this concept yet.");
      if (reason.code === "pending_elsewhere")
        return t(
          "You have an unfinished practice question for another objective. Complete or resume that practice first.",
        );
      if (reason.status === 401 || reason.status === 403)
        return t("Sign in again to continue.");
      return reason.message || t("Practice could not be loaded.");
    }
    return t("Practice could not be loaded.");
  };

  const start = async () => {
    if (!context.course_id || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await startTutorPractice({
        course_id: context.course_id,
        revision_id: String(context.course_revision),
        objective_id: context.objective_id,
        visual_element_id: context.concept_id,
        visual_element_type: "concept",
      });
      setSession(result.session ?? null);
      if (!result.session) setError(new PracticeError("No practice item", 404, "needs_question"));
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(false);
    }
  };

  const submit = async () => {
    if (!session || !selected || busy) return;
    setBusy(true);
    setError(null);
    try {
      setSession(await submitPracticeAnswer(session, selected));
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(false);
    }
  };

  const feedback = session?.feedback;
  const question = session?.question;
  const available = card?.available ?? false;

  return (
    <section
      data-testid="chat-practice-card"
      // The persisted segment's own references, so a browser test can prove the
      // card it re-opened after a reload is the same persisted card (identity,
      // not a re-created one) without reading the store directly.
      data-card-id={data.card_id}
      data-course-id={context.course_id}
      data-course-revision={String(context.course_revision)}
      data-concept-id={context.concept_id}
      data-objective-id={context.objective_id}
      data-practice-item-id={data.practice_item_id}
      data-learning-path-id={data.learning_path_id}
      className="mx-4 mt-4 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 shadow-sm"
      aria-label={t("Course practice")}
    >
      {loading ? (
        <p className="text-[13px] text-[var(--muted-foreground)]">{t("Loading practice…")}</p>
      ) : card ? (
        <div className="flex flex-col gap-3">
          <header className="flex flex-col gap-0.5">
            <span className="text-[11px] uppercase tracking-wide text-[var(--muted-foreground)]">
              {context.course_title}
            </span>
            <h3 className="text-[15px] font-medium text-[var(--foreground)]">
              {context.concept_name} · {context.objective_name}
            </h3>
          </header>

          {question ? (
            <div className="flex flex-col gap-3">
              <p data-testid="chat-practice-prompt" className="text-[14px] leading-relaxed">
                {question.prompt}
              </p>
              <fieldset className="flex flex-col gap-2">
                <legend className="sr-only">{t("Choose one option")}</legend>
                {question.options.map(option => (
                  <label
                    key={option.label}
                    data-testid="chat-practice-option"
                    className="flex cursor-pointer items-start gap-2 rounded-xl border border-[var(--border)] px-3 py-2 text-[13.5px]"
                  >
                    <input
                      type="radio"
                      name="chat-practice"
                      value={option.label}
                      checked={selected === option.label}
                      disabled={Boolean(feedback) || busy}
                      onChange={() => setSelected(option.label)}
                      className="mt-0.5"
                    />
                    <span>{option.body}</span>
                  </label>
                ))}
              </fieldset>
              {!feedback ? (
                <Button
                  type="button"
                  data-testid="chat-practice-submit"
                  disabled={!selected || busy}
                  onClick={() => void submit()}
                >
                  {busy ? t("Submitting…") : t("Submit answer")}
                </Button>
              ) : null}
            </div>
          ) : available ? (
            <Button
              type="button"
              data-testid="chat-practice-start"
              disabled={busy}
              onClick={() => void start()}
            >
              {busy ? t("Starting…") : t("Start practice")}
            </Button>
          ) : (
            <p data-testid="chat-practice-reason" className="text-[13px] text-[var(--muted-foreground)]">
              {t("This concept has no published practice item yet.")}
            </p>
          )}

          {feedback ? (
            <div
              data-testid="chat-practice-result"
              // The authoritative result is announced to assistive technology
              // when it replaces the submit control after an explicit submit.
              role="status"
              aria-live="polite"
              className="flex flex-col gap-1 text-[13px]"
            >
              <strong>
                {feedback.outcome === "correct" ? t("Correct") : t("Not correct yet")}
              </strong>
              <span>{feedback.explanation}</span>
              <span className="text-[var(--muted-foreground)]">
                {t("Mastery")}: {feedback.mastery.value ?? "—"} · {t("Attempts")}:{" "}
                {feedback.mastery.attempts}
              </span>
            </div>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <p data-testid="chat-practice-error" role="alert" className="mt-2 text-[13px] text-[var(--destructive)]">
          {describe(error)}
        </p>
      ) : null}
    </section>
  );
}
