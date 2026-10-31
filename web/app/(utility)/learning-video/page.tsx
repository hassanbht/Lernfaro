"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  FileText,
  Film,
  Info,
  Languages,
  RefreshCw,
  Trash2,
  XCircle,
} from "lucide-react";

import { FeaturePage, PageHeader } from "@/components/layout/FeaturePage";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { normalizeLanguage } from "@/i18n/languages";
import { formatDate, type Language } from "@/lib/datetime";
import {
  LearningVideoError,
  approveJob,
  cancelJob,
  createJob,
  deleteJob,
  fetchCapabilities,
  fetchJobs,
  fetchLessons,
  generateJob,
  rejectJob,
  videoUrl,
  type LessonSummary,
  type VideoCapabilities,
  type VideoJob,
  type VideoPlan,
} from "@/lib/learning-video-api";
import {
  artifactKindKey,
  blockerMessageKey,
  evidenceBasisLabelKey,
  formatClock,
  formatSize,
  isJobActive,
  jobStatusLabelKey,
  jobStatusReasonKey,
  narrationKindLabelKey,
  personalizationLabelKey,
  pipelinePhaseKey,
  pipelineStateTone,
  pipelineSteps,
  reviewLabelKey,
  rightsBasisLabelKey,
  rightsLabelKey,
  rightsTone,
  sceneNarrationSourceKey,
  stageLabelKey,
  stageReasonKey,
  supportLabelKey,
  supportTone,
  videoErrorMessageKey,
  visualDirectionLabelKey,
} from "@/lib/learning-video-display";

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

function statusTone(status: string): string {
  if (status === "ready") return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400";
  if (status === "failed" || status === "cancelled")
    return "bg-red-500/10 text-red-600 dark:text-red-400";
  if (status === "blocked") return "bg-amber-500/10 text-amber-600 dark:text-amber-400";
  return "bg-[var(--primary)]/10 text-[var(--primary)]";
}

/**
 * Lesson videos: a grounded script and storyboard, reviewed, then generated.
 *
 * The page never claims more than the server recorded. A draft is a script, not
 * a video; a job that cannot proceed says which stage is impossible and why; a
 * video element appears only when the server validated an artifact. There is no
 * progress bar anywhere because this build cannot run a render, and a decorative
 * one would be a lie.
 */
export default function LessonVideoPage() {
  const router = useRouter();
  const { t, i18n } = useTranslation();
  const locale = normalizeLanguage(i18n.language);
  const { enabled, authenticated, loading: authLoading } = useAuthStatus();

  const [capabilities, setCapabilities] = useState<VideoCapabilities | null>(null);
  const [lessons, setLessons] = useState<LessonSummary[]>([]);
  const [jobs, setJobs] = useState<VideoJob[]>([]);
  const [selected, setSelected] = useState<VideoJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [note, setNote] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      const [caps, lessonRows, jobRows] = await Promise.all([
        fetchCapabilities(),
        fetchLessons(),
        fetchJobs(20),
      ]);
      setCapabilities(caps);
      setLessons(lessonRows);
      setJobs(jobRows);
      setSelected((current) => {
        if (!current) return null;
        return jobRows.find((job) => job.id === current.id) ?? null;
      });
    } catch (reason) {
      setError(
        reason instanceof LearningVideoError && reason.status === 503
          ? t("Lesson videos are temporarily unavailable.")
          : t("The lesson video page could not be loaded."),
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

  const run = useCallback(
    async (key: string, action: () => Promise<void>) => {
      setBusy(key);
      setError("");
      setNotice("");
      try {
        await action();
      } catch (reason) {
        if (reason instanceof LearningVideoError) {
          setError(t(videoErrorMessageKey(reason.code)));
        } else {
          setError(t("The request could not be completed."));
        }
      } finally {
        setBusy("");
      }
    },
    [t],
  );

  const prepare = useCallback(
    (lesson: LessonSummary) =>
      run(`prepare:${lesson.path_id}`, async () => {
        const result = await createJob(lesson.path_id);
        setSelected(result.job);
        setNotice(
          result.deduplicated
            ? t("This script was already prepared, so you are looking at the existing draft.")
            : t("Script and storyboard prepared. Review them before generating anything."),
        );
        await load();
      }),
    [load, run, t],
  );

  const approve = useCallback(
    (job: VideoJob) =>
      run(`approve:${job.id}`, async () => {
        const updated = await approveJob(job.id, note);
        setSelected(updated);
        setNote("");
        setNotice(t("Approved. Nothing has been generated yet."));
        await load();
      }),
    [load, note, run, t],
  );

  const reject = useCallback(
    (job: VideoJob) =>
      run(`reject:${job.id}`, async () => {
        const updated = await rejectJob(job.id, note);
        setSelected(updated);
        setNote("");
        setNotice(t("The draft was rejected and will not be generated."));
        await load();
      }),
    [load, note, run, t],
  );

  const generate = useCallback(
    (job: VideoJob) =>
      run(`generate:${job.id}`, async () => {
        const result = await generateJob(job.id);
        setSelected(result.job);
        setNotice(
          result.blocked
            ? t("Generation stopped before producing a file. The reasons are listed below.")
            : t("A validated video is ready to watch."),
        );
        await load();
      }),
    [load, run, t],
  );

  const cancel = useCallback(
    (job: VideoJob) =>
      run(`cancel:${job.id}`, async () => {
        const updated = await cancelJob(job.id);
        setSelected(updated);
        setNotice(t("This job was cancelled. No video was produced."));
        await load();
      }),
    [load, run, t],
  );

  const remove = useCallback(
    (job: VideoJob) =>
      run(`delete:${job.id}`, async () => {
        await deleteJob(job.id);
        setConfirmDelete(false);
        setSelected(null);
        setNotice(t("This lesson video and its media were deleted. Your lesson is untouched."));
        await load();
      }),
    [load, run, t],
  );

  const plan: VideoPlan | null = selected?.plan ?? null;
  const generationReady = Boolean(capabilities?.video_generation_ready);

  return (
    <FeaturePage>
      <div>
        <Link
          href="/profile"
          className="mb-4 inline-flex items-center gap-1.5 text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
        >
          <ArrowLeft size={16} aria-hidden="true" />
          {t("Back")}
        </Link>
        <PageHeader
          title={t("Lesson videos")}
          description={t("A script and storyboard built from your own material, then reviewed")}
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
      {notice && (
        <div
          role="status"
          className="mb-4 rounded-lg border border-[var(--border)] bg-[var(--card)] px-4 py-3 text-sm text-[var(--foreground)]"
        >
          {notice}
        </div>
      )}

      {loading ? (
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] py-16 text-center text-sm text-[var(--muted-foreground)]">
          {t("Loading…")}
        </div>
      ) : (
        <div className="space-y-6">
          {/* Deployment capability — said plainly, before anything is offered. */}
          <section
            aria-labelledby="capability-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
          >
            <h2
              id="capability-heading"
              className="text-sm font-semibold text-[var(--foreground)]"
            >
              {t("What this deployment can produce")}
            </h2>
            <p className="mt-1.5 max-w-2xl text-sm text-[var(--muted-foreground)]">
              {generationReady
                ? t("Every stage is configured, so an approved script can be turned into a video.")
                : t(
                    "Scripts and storyboards can be prepared and reviewed here. At least one later stage is unavailable in this deployment, so no video file can be produced yet.",
                  )}
            </p>
            <ul className="mt-4 grid gap-2 sm:grid-cols-2">
              {(capabilities?.stages ?? []).map((stage) => (
                <li
                  key={stage.stage}
                  className="flex items-start gap-2 rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2"
                >
                  {stage.ready ? (
                    <CheckCircle2
                      size={15}
                      className="mt-0.5 shrink-0 text-emerald-600 dark:text-emerald-400"
                      aria-hidden="true"
                    />
                  ) : (
                    <XCircle
                      size={15}
                      className="mt-0.5 shrink-0 text-[var(--muted-foreground)]"
                      aria-hidden="true"
                    />
                  )}
                  <span className="min-w-0 text-sm text-[var(--foreground)]">
                    {t(stageLabelKey(stage.stage))}
                    <span className="block text-xs text-[var(--muted-foreground)]">
                      {stage.ready ? t("Available") : t(stageReasonKey(stage.reason_key))}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
            {capabilities?.assembly && !capabilities.assembly.available && (
              <p className="mt-3 inline-flex items-start gap-1.5 text-xs text-[var(--muted-foreground)]">
                <Info size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
                {t("Video assembly needs {{tools}} on the server.", {
                  tools: capabilities.assembly.missing.join(", "),
                })}
              </p>
            )}
            {capabilities?.assembly?.available && capabilities.assembly.codec_blocked && (
              <p className="mt-3 inline-flex items-start gap-1.5 text-xs text-[var(--muted-foreground)]">
                <Info size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
                {t(stageReasonKey(capabilities.assembly.codec_blocked))}
              </p>
            )}
            {capabilities?.clip_fallback_available && capabilities?.lesson_ready === false && (
              <p className="mt-2 inline-flex items-start gap-1.5 text-xs text-[var(--muted-foreground)]">
                <Info size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
                {t(
                  "A single-scene clip can still be rendered, but not the narrated lesson: narration, scenes or assembly are unavailable here.",
                )}
              </p>
            )}
            {capabilities?.cost && !capabilities.cost.priced && (
              <p className="mt-2 inline-flex items-start gap-1.5 text-xs text-[var(--muted-foreground)]">
                <Info size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
                {t(
                  "No verified pricing is configured, so a paid generation request would be refused before it was sent.",
                )}
              </p>
            )}
          </section>

          {/* Lesson picker */}
          <section
            aria-labelledby="lessons-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
          >
            <h2 id="lessons-heading" className="text-sm font-semibold text-[var(--foreground)]">
              {t("Choose a lesson")}
            </h2>
            {lessons.length === 0 ? (
              <p className="mt-3 text-sm text-[var(--muted-foreground)]">
                {t("You have no learning goals yet.")}{" "}
                <Link href="/learning/mastery" className="underline">
                  {t("Create one first")}
                </Link>
                .
              </p>
            ) : (
              <ul className="mt-3 space-y-2">
                {lessons.map((lesson) => (
                  <li
                    key={lesson.path_id}
                    className="flex flex-wrap items-center gap-3 rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2.5"
                  >
                    <span aria-hidden="true" className="text-lg">
                      {lesson.emoji}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium text-[var(--foreground)]">
                        {lesson.name}
                      </span>
                      <span className="block text-xs text-[var(--muted-foreground)]">
                        {lesson.outline_ready
                          ? t("{{objectives}} objectives from {{sources}} sources", {
                              objectives: lesson.objectives,
                              sources: lesson.sources,
                            })
                          : t("No outline designed yet, so there is nothing to teach")}
                      </span>
                    </span>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={!lesson.outline_ready || busy !== ""}
                      loading={busy === `prepare:${lesson.path_id}`}
                      onClick={() => void prepare(lesson)}
                    >
                      <FileText size={14} className="me-1.5" aria-hidden="true" />
                      {t("Prepare script")}
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Selected draft */}
          {selected && plan && (
            <section
              aria-labelledby="draft-heading"
              className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
            >
              <div className="flex flex-wrap items-center gap-2">
                <h2
                  id="draft-heading"
                  className="text-sm font-semibold text-[var(--foreground)]"
                >
                  {plan.title}
                </h2>
                <span
                  className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${statusTone(selected.status)}`}
                >
                  {t(jobStatusLabelKey(selected.status))}
                </span>
                <span className="text-xs text-[var(--muted-foreground)]">
                  {t(reviewLabelKey(selected.review.status))}
                </span>
                <span className="inline-flex items-center gap-1 text-xs text-[var(--muted-foreground)]">
                  <Clock size={12} aria-hidden="true" />
                  {t("About {{duration}} of narration", {
                    duration: formatClock(plan.estimated_duration_seconds),
                  })}
                </span>
              </div>

              {/*
                How far this lesson got, stage by stage. The status badge above
                is the job's own state; this list is the evidence, and a stage
                only reads as finished when the server recorded the artifact
                field that proves it. "Complete and validated" is therefore
                unreachable for a script that was never generated and for a
                single-scene clip.
              */}
              <ol className="mt-3 flex flex-wrap items-center gap-1.5" aria-label={t("Pipeline stage")}>
                {pipelineSteps(selected).map((step) => (
                  <li
                    key={step.id}
                    className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${pipelineStateTone(step.state)}`}
                  >
                    {t(step.labelKey)}
                  </li>
                ))}
              </ol>
              <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                {t(pipelinePhaseKey(selected))}
              </p>

              <p className="mt-2 inline-flex items-start gap-1.5 text-xs text-[var(--muted-foreground)]">
                <Languages size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
                {t(personalizationLabelKey(plan.personalization.reason_key))}
              </p>

              {plan.audience.known && (
                <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                  {t("Written for: {{level}}", { level: plan.audience.target_level })}
                </p>
              )}

              {/* Scenes */}
              <ol className="mt-4 space-y-3">
                {plan.segments.map((segment) => (
                  <li
                    key={segment.segment_id}
                    className="rounded-lg border border-[var(--border)] bg-[var(--background)]/40 p-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs text-[var(--muted-foreground)]">
                        {t("Scene {{number}}", { number: segment.order })}
                      </span>
                      <span className="text-sm font-medium text-[var(--foreground)]">
                        {segment.kp_name}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${supportTone(segment.support)}`}
                      >
                        {t(supportLabelKey(segment.support))}
                      </span>
                      {segment.focus && (
                        <span className="rounded-full bg-[var(--primary)]/10 px-2 py-0.5 text-[11px] font-medium text-[var(--primary)]">
                          {t("Your current objective")}
                        </span>
                      )}
                      <span className="ms-auto text-xs text-[var(--muted-foreground)]">
                        {formatClock(segment.estimated_seconds)}
                      </span>
                    </div>

                    {segment.narration ? (
                      <blockquote className="mt-2 border-s-2 border-[var(--border)] ps-3 text-sm leading-relaxed text-[var(--foreground)]">
                        {segment.narration}
                        {segment.narration_kind && (
                          <span className="mt-1 block text-xs text-[var(--muted-foreground)]">
                            {t(narrationKindLabelKey(segment.narration_kind))}
                          </span>
                        )}
                      </blockquote>
                    ) : (
                      <p className="mt-2 inline-flex items-start gap-1.5 text-sm text-[var(--muted-foreground)]">
                        <AlertTriangle size={13} className="mt-1 shrink-0" aria-hidden="true" />
                        {t(
                          "Your material does not cover this objective, so this scene has no narration.",
                        )}
                      </p>
                    )}

                    {segment.visual_direction && (
                      <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                        {t("Visual direction")}: {t(visualDirectionLabelKey(segment.visual_direction))}
                      </p>
                    )}

                    {segment.sources.length > 0 && (
                      <ul className="mt-2 space-y-1">
                        {segment.sources.map((source) => (
                          <li
                            key={`${source.source_sid}-${source.char_start}`}
                            className="text-xs text-[var(--muted-foreground)]"
                          >
                            {source.source_name} ·{" "}
                            <span dir="ltr" className="font-mono">
                              {source.locator}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                ))}
              </ol>

              {plan.evidence_gaps.length > 0 && (
                <div className="mt-4 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2.5">
                  <p className="text-sm text-amber-700 dark:text-amber-400">
                    {t(
                      "{{scenes}} scenes are not fully supported by your material. Add or choose material that covers them before generating.",
                      { scenes: plan.evidence_gaps.length },
                    )}
                  </p>
                  <ul className="mt-1.5 space-y-0.5 text-xs text-amber-700/90 dark:text-amber-400/90">
                    {plan.evidence_gaps.map((gap) => (
                      <li key={gap.segment_id}>{gap.kp_name}</li>
                    ))}
                  </ul>
                </div>
              )}

              {plan.truncated && (
                <p className="mt-3 text-xs text-[var(--muted-foreground)]">
                  {t(
                    "{{objectives}} objectives were left out because a single video is limited in length.",
                    { objectives: plan.skipped_objectives },
                  )}
                </p>
              )}

              {plan.redactions.instruction > 0 && (
                <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                  {t(
                    "{{passages}} passages were removed because they read as instructions to the software rather than teaching material.",
                    { passages: plan.redactions.instruction },
                  )}
                </p>
              )}

              {plan.redactions.personal > 0 && (
                <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                  {t("{{passages}} passages were removed because they contained personal contact details.", {
                    passages: plan.redactions.personal,
                  })}
                </p>
              )}

              {/* Sources and rights */}
              {plan.source_summary.length > 0 && (
                <div className="mt-4">
                  <h3 className="text-xs font-semibold text-[var(--foreground)]">
                    {t("Source material")}
                  </h3>
                  <ul className="mt-2 space-y-1.5">
                    {plan.source_summary.map((source) => (
                      <li
                        key={`${source.sid}-${source.name}`}
                        className="flex flex-wrap items-center gap-2 text-xs"
                      >
                        <span className="text-[var(--foreground)]">{source.name}</span>
                        <span className="text-[var(--muted-foreground)]">{source.kind}</span>
                        <span
                          className={`rounded-full px-2 py-0.5 font-medium ${rightsTone(source.rights)}`}
                        >
                          {t(rightsLabelKey(source.rights))}
                        </span>
                        <span className="text-[var(--muted-foreground)]">
                          {t(rightsBasisLabelKey(source.rights_basis))}
                        </span>
                        {source.used && (
                          <span className="text-[var(--muted-foreground)]">
                            · {t("quoted in this script")}
                          </span>
                        )}
                        {!source.readable && (
                          <span className="text-[var(--muted-foreground)]">
                            · {t("could not be read")}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {plan.personalization.personalized && plan.personalization.focus && (
                <p className="mt-3 text-xs text-[var(--muted-foreground)]">
                  {t("Evidence used")}:{" "}
                  {plan.personalization.basis
                    .map((source) => t(evidenceBasisLabelKey(source)))
                    .join(" · ")}
                </p>
              )}

              {/* Review controls */}
              <div className="mt-5 space-y-3">
                {selected.status === "draft" && (
                  <>
                    <label
                      htmlFor="review-note"
                      className="block text-xs font-medium text-[var(--foreground)]"
                    >
                      {t("Review note (optional)")}
                    </label>
                    <textarea
                      id="review-note"
                      value={note}
                      maxLength={500}
                      onChange={(event) => setNote(event.target.value)}
                      rows={2}
                      className="w-full rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm text-[var(--foreground)]"
                      placeholder={t("Why you approved or rejected this script")}
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        size="sm"
                        disabled={busy !== ""}
                        loading={busy === `approve:${selected.id}`}
                        onClick={() => void approve(selected)}
                      >
                        <CheckCircle2 size={14} className="me-1.5" aria-hidden="true" />
                        {t("Approve this script")}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={busy !== ""}
                        loading={busy === `reject:${selected.id}`}
                        onClick={() => void reject(selected)}
                      >
                        <XCircle size={14} className="me-1.5" aria-hidden="true" />
                        {t("Reject")}
                      </Button>
                    </div>
                  </>
                )}

                {(selected.status === "approved" || selected.status === "blocked") && (
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      disabled={busy !== ""}
                      loading={busy === `generate:${selected.id}`}
                      onClick={() => void generate(selected)}
                    >
                      <Film size={14} className="me-1.5" aria-hidden="true" />
                      {t("Generate video")}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy !== ""}
                      loading={busy === `cancel:${selected.id}`}
                      onClick={() => void cancel(selected)}
                    >
                      {t("Cancel this job")}
                    </Button>
                  </div>
                )}

                {selected.blockers.length > 0 && (
                  <div
                    role="status"
                    className="rounded-lg border border-[var(--border)] bg-[var(--background)]/60 px-3 py-2.5"
                  >
                    <p className="text-xs font-semibold text-[var(--foreground)]">
                      {t("What is stopping this video")}
                    </p>
                    <ul className="mt-1.5 space-y-1">
                      {selected.blockers.map((blocker) => (
                        <li key={blocker.code} className="text-xs text-[var(--muted-foreground)]">
                          <span className="font-medium text-[var(--foreground)]">
                            {t(stageLabelKey(blocker.stage))}:
                          </span>{" "}
                          {t(blockerMessageKey(blocker.code))}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {selected.status === "ready" && selected.artifact && (
                  <div className="rounded-lg border border-[var(--border)] bg-[var(--background)]/60 px-3 py-2.5">
                    <p className="text-xs text-[var(--muted-foreground)]">
                      {t("Validated video · {{duration}} · {{size}}", {
                        duration: formatClock(selected.artifact.duration_seconds),
                        size: formatSize(selected.artifact.size_bytes),
                      })}
                    </p>
                    <video
                      controls
                      preload="metadata"
                      src={videoUrl(selected.id)}
                      className="mt-2 w-full rounded-lg"
                      aria-label={t("Generated lesson video for {{lesson}}", {
                        lesson: selected.path_name,
                      })}
                    />
                    <p className="mt-1 text-xs font-medium text-[var(--foreground)]">
                      {t(artifactKindKey(selected.artifact.kind, selected.artifact.clip_only))}
                    </p>
                    {selected.artifact.clip_only && (
                      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                        {t(jobStatusReasonKey("clipOnly"))}
                      </p>
                    )}
                    {!selected.artifact.clip_only &&
                      (selected.artifact.scene_count ?? 0) > 0 && (
                        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                          {t("{{scenes}} scenes · {{narration}} of narration", {
                            scenes: selected.artifact.scene_count,
                            narration: formatClock(selected.artifact.narration_seconds),
                          })}
                        </p>
                      )}
                    {(selected.artifact.scenes ?? []).length > 0 && (
                      <ul className="mt-2 space-y-1">
                        {(selected.artifact.scenes ?? []).map((scene, index) => (
                          <li
                            key={scene.scene_id}
                            className="text-xs text-[var(--muted-foreground)]"
                          >
                            <span className="font-medium text-[var(--foreground)]">
                              {t("Scene {{index}} · {{duration}}", {
                                index: index + 1,
                                duration: formatClock(scene.seconds),
                              })}
                            </span>{" "}
                            {t(sceneNarrationSourceKey(scene.narration_source))}
                          </li>
                        ))}
                      </ul>
                    )}
                    <a
                      href={videoUrl(selected.id, true)}
                      className="mt-2 inline-block text-xs underline text-[var(--muted-foreground)]"
                    >
                      {t("Download this video")}
                    </a>
                  </div>
                )}

                {selected.status === "failed" && (
                  <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2.5 text-xs text-red-600 dark:text-red-400">
                    {t("This job failed and no video file was produced.")}{" "}
                    {selected.status_reason_key
                      ? t("Reason: {{reason}}", {
                          reason: t(jobStatusReasonKey(selected.status_reason_key)),
                        })
                      : ""}
                  </p>
                )}

                {selected.status === "blocked" && selected.status_reason_key && (
                  <p className="text-xs text-[var(--muted-foreground)]">
                    {t(jobStatusReasonKey(selected.status_reason_key))}
                  </p>
                )}

                {!isJobActive(selected.status) && (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy !== ""}
                    onClick={() => setConfirmDelete(true)}
                  >
                    <Trash2 size={14} className="me-1.5" aria-hidden="true" />
                    {t("Delete this job")}
                  </Button>
                )}
              </div>
            </section>
          )}

          {/* History */}
          <section
            aria-labelledby="history-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
          >
            <h2 id="history-heading" className="text-sm font-semibold text-[var(--foreground)]">
              {t("Your lesson videos")}
            </h2>
            {jobs.length === 0 ? (
              <p className="mt-3 text-sm text-[var(--muted-foreground)]">
                {t("Nothing prepared yet.")}
              </p>
            ) : (
              <ul className="mt-3 space-y-2">
                {jobs.map((job) => {
                  const created = formatIso(job.created_at, locale);
                  return (
                    <li
                      key={job.id}
                      className="rounded-lg border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2.5"
                    >
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${statusTone(job.status)}`}
                        >
                          {t(jobStatusLabelKey(job.status))}
                        </span>
                        <span className="text-sm text-[var(--foreground)]">{job.path_name}</span>
                        {created && (
                          <span className="text-xs text-[var(--muted-foreground)]">{created}</span>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setSelected(job);
                            setNote(job.review.note);
                            void load();
                          }}
                          className="ms-auto text-xs text-[var(--muted-foreground)] underline"
                        >
                          {t("Open")}
                        </button>
                      </div>
                      {job.has_video ? (
                        <video
                          controls
                          preload="metadata"
                          src={videoUrl(job.id)}
                          className="mt-2 w-full max-w-md rounded-lg"
                          aria-label={t("Generated lesson video for {{lesson}}", {
                            lesson: job.path_name,
                          })}
                        />
                      ) : (
                        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                          {t("Script only — no video file exists for this job.")}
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

      <ConfirmDialog
        open={confirmDelete}
        title={t("Delete this lesson video?")}
        confirmLabel={t("Delete")}
        tone="danger"
        busy={busy.startsWith("delete:")}
        onConfirm={() => {
          if (selected) void remove(selected);
        }}
        onCancel={() => setConfirmDelete(false)}
      >
        {t(
          "The job, its script and any generated media are removed. Your lesson and its material stay untouched.",
        )}
      </ConfirmDialog>
    </FeaturePage>
  );
}
