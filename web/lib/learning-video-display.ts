import type {
  ReviewStatus,
  RightsState,
  SegmentSupport,
  VideoBlocker,
  VideoJobStatus,
} from "@/lib/learning-video-api";

/**
 * Presentation-only helpers for the lesson-video screens.
 *
 * The server decides everything that matters — which scenes exist, what a scene
 * quotes, whether a job is finished, why a stage is blocked. Nothing here
 * recalculates any of it. These helpers only turn a stable server code into a
 * translatable label, because the server sends keys and numbers, never prose.
 *
 * Every function returns a translation key (an English sentence used as the key
 * in the locale catalogs); an unknown code means the client and server versions
 * disagree, which is why each one has a neutral fallback instead of echoing the
 * raw identifier at the learner.
 */

export const JOB_STATUS_LABEL: Record<VideoJobStatus, string> = {
  draft: "Awaiting review",
  approved: "Approved, not generated",
  running: "Generating",
  assembling: "Assembling",
  blocked: "Cannot be generated yet",
  ready: "Ready to watch",
  failed: "Generation failed",
  cancelled: "Cancelled",
};

/** Statuses that still hold an account's generation allowance. */
const ACTIVE_STATUSES: readonly VideoJobStatus[] = [
  "draft",
  "approved",
  "running",
  "assembling",
  "blocked",
];

export function jobStatusLabelKey(status: string): string {
  return JOB_STATUS_LABEL[status as VideoJobStatus] ?? "Unknown state";
}

export function isJobActive(status: string): boolean {
  return ACTIVE_STATUSES.includes(status as VideoJobStatus);
}

export function isJobTerminal(status: string): boolean {
  return status === "ready" || status === "failed" || status === "cancelled";
}

export const REVIEW_STATUS_LABEL: Record<ReviewStatus, string> = {
  pending: "Not reviewed",
  approved: "Approved",
  rejected: "Rejected",
};

export function reviewLabelKey(status: string): string {
  return REVIEW_STATUS_LABEL[status as ReviewStatus] ?? "Not reviewed";
}

export const SUPPORT_LABEL: Record<SegmentSupport, string> = {
  supported: "Supported by the material",
  partial: "Only partly supported by the material",
  unsupported: "Not supported by the material",
};

export function supportLabelKey(support: string): string {
  return SUPPORT_LABEL[support as SegmentSupport] ?? "Support unknown";
}

export function supportTone(support: string): string {
  if (support === "supported") return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400";
  if (support === "partial") return "bg-amber-500/10 text-amber-600 dark:text-amber-400";
  if (support === "unsupported") return "bg-red-500/10 text-red-600 dark:text-red-400";
  return "bg-[var(--muted)]/70 text-[var(--muted-foreground)]";
}

/** Colour for one pipeline step. Green only when the evidence says `done`. */
export function pipelineStateTone(state: PipelineState): string {
  if (state === "done") return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400";
  if (state === "current") return "bg-sky-500/10 text-sky-600 dark:text-sky-400";
  if (state === "blocked") return "bg-amber-500/10 text-amber-600 dark:text-amber-400";
  if (state === "failed") return "bg-red-500/10 text-red-600 dark:text-red-400";
  return "bg-[var(--muted)]/70 text-[var(--muted-foreground)]";
}

export const RIGHTS_LABEL: Record<RightsState, string> = {
  verified: "Rights verified",
  unchecked: "Rights not checked",
  rejected: "Rights rejected",
};

export function rightsLabelKey(state: string): string {
  return RIGHTS_LABEL[state as RightsState] ?? "Rights not checked";
}

export function rightsTone(state: string): string {
  if (state === "verified") return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400";
  if (state === "rejected") return "bg-red-500/10 text-red-600 dark:text-red-400";
  return "bg-[var(--muted)]/70 text-[var(--muted-foreground)]";
}

export const RIGHTS_BASIS_LABEL: Record<string, string> = {
  source_metadata: "Recorded on the material itself",
  not_recorded: "No licence decision has been recorded",
  explicitly_restricted: "The material is marked as restricted",
  source_unavailable: "The material is no longer available",
};

export function rightsBasisLabelKey(basis: string): string {
  return RIGHTS_BASIS_LABEL[basis] ?? "No licence decision has been recorded";
}

export const STAGE_LABEL: Record<string, string> = {
  script: "Script and storyboard",
  narration: "Narration",
  visuals: "Visuals",
  assembly: "Video assembly",
  cost: "Cost and budget",
  sources: "Source material",
  account: "Account limits",
};

export function stageLabelKey(stage: string): string {
  return STAGE_LABEL[stage] ?? "Pipeline stage";
}

/**
 * Why a stage cannot run.
 *
 * The wording separates the three situations that used to be one: nothing is
 * configured, something is configured but not approved, and something is
 * configured and approved but the tool is missing. They need different actions
 * from different people.
 */
export const BLOCKER_MESSAGE: Record<string, string> = {
  narration_provider_missing:
    "No text-to-speech provider is configured, so narration cannot be produced.",
  narration_provider_unapproved:
    "A text-to-speech provider is configured but this deployment has not approved it for outbound data.",
  visual_provider_missing:
    "No image-generation provider is configured, so scene visuals cannot be produced.",
  visual_provider_unapproved:
    "An image-generation provider is configured but this deployment has not approved it for outbound data.",
  assembly_tool_missing:
    "Video assembly needs FFmpeg on the server. The script and storyboard are complete and kept.",
  // FFmpeg is installed but this particular build may not encode. The sentence
  // is deliberately separate from "missing": the fix is a different build, not
  // an installation, and the five codes below say which property disqualified it.
  assembly_codec_unavailable:
    "Video assembly is installed but this build cannot encode: its licence or codec set is not permitted.",
  pricing_unverified:
    "No verified pricing is configured for the generation providers, so a paid request cannot be authorised.",
  budget_unconfigured: "No per-video budget ceiling is configured.",
  budget_exceeded: "This video would exceed the configured budget ceiling.",
  rights_rejected: "Some source material is marked as restricted, so this script cannot be generated.",
  rights_unverified: "This deployment requires verified rights for every source this script uses.",
  source_changed:
    "The material this script quotes has changed since it was reviewed, so the script must be prepared again.",
  source_unavailable:
    "The material this script quotes is no longer available, so the script cannot be generated.",
  evidence_insufficient: "At least one scene has no supporting passage in the material.",
  scene_limit_exceeded: "This lesson needs more scenes than the configured limit.",
  narration_limit_exceeded: "The narration is longer than the configured limit.",
  // Media-stage blockers reported by deeptutor.services.media.video_runner.
  providerNotConfigured: "No video-generation model is configured for this deployment.",
  providerNotApproved:
    "A video-generation provider is configured but this deployment has not approved it for outbound data.",
  noGroundedScene:
    "No scene in this script is backed by a source passage, so there is nothing a provider could render without inventing content.",
  catalogUnavailable:
    "The provider's model list could not be read, so the cost of this clip cannot be checked.",
  modelNotAvailable:
    "The configured video model is not in the provider's current catalog, so nothing was sent.",
  priceUnverified:
    "The provider publishes no per-second price for this model and resolution, so the cost cannot be checked before charging.",
  budgetExceeded: "One clip on this model would cost more than the allowed ceiling.",
  validationToolUnavailable:
    "The video was rendered but cannot be verified on this server, so it was not published.",
  // Media-stage blockers reported by deeptutor.services.media.lesson_runner.
  // The four provider codes reuse the sentences the policy stage already uses:
  // "narration cannot be produced" is the same fact whether the policy or the
  // runner discovered it, and one sentence per fact is one translation to keep.
  narrationProviderNotConfigured:
    "No text-to-speech provider is configured, so narration cannot be produced.",
  narrationProviderNotApproved:
    "A text-to-speech provider is configured but this deployment has not approved it for outbound data.",
  visualsProviderNotConfigured:
    "No image-generation provider is configured, so scene visuals cannot be produced.",
  visualsProviderNotApproved:
    "An image-generation provider is configured but this deployment has not approved it for outbound data.",
  toolMissing: "Video assembly needs FFmpeg and FFprobe on the server; no video was produced.",
  // Why an installed FFmpeg build is refused. These arrive as a blocker code
  // (stage "media") or as a job's status_reason_key, so the same sentence is
  // used in both maps: one fact, one translation.
  gplBuild: "The installed FFmpeg build enables GPL components, so it is not used for encoding.",
  nonfreeBuild:
    "The installed FFmpeg build enables nonfree components, so its output cannot be published.",
  gplEncoder:
    "This FFmpeg build offers an encoder that cannot be used as the default, so no video was encoded.",
  noCompatibleEncoder:
    "This FFmpeg build has none of the permitted encoder pairs, so no video was encoded.",
  buildNotVerified:
    "The installed FFmpeg build could not be identified, so its licence and encoders are unknown.",
  sceneUnsupported:
    "A scene in this script has no supporting passage, so the lesson cannot be rendered without inventing content.",
  sceneLimitExceeded: "This lesson has more scenes than one video may contain.",
  narrationFailed: "The speech provider could not produce the narration.",
  visualFailed: "The image provider could not produce the scene illustrations.",
  narrationInvalid: "The speech provider returned something that is not a readable audio file.",
  visualInvalid: "The image provider returned something that is not a readable image.",
  assemblyFailed: "The scenes could not be encoded into a video file.",
  assetWriteFailed: "The narration and scene images could not be stored on the server.",
  duration_limit_exceeded: "The planned video is longer than the configured limit.",
  active_job_limit: "You already have the maximum number of lesson videos in progress.",
  daily_job_limit: "You have reached the number of lesson videos allowed per day.",
};

export function blockerMessageKey(code: string): string {
  return BLOCKER_MESSAGE[code] ?? "This stage cannot run in the current configuration.";
}

export function blockerSummary(blockers: VideoBlocker[]): string[] {
  return blockers.map((blocker) => blockerMessageKey(blocker.code));
}

export const STAGE_REASON_LABEL: Record<string, string> = {
  providerNotConfigured: "No provider configured",
  providerNotApproved: "Provider not approved",
  toolMissing: "Tool not installed",
  // The narration stage distinguishes *why* it is off, because the operator
  // action differs: add credentials, turn the pilot on, set a ceiling, or fix a
  // malformed value. All three used to read as a generic "Unavailable".
  pilotDisabled:
    "The speech provider is configured, but the pilot is switched off, so no narration may be purchased.",
  budgetUnconfigured:
    "The speech provider has no spending ceiling configured, so narration is refused rather than charged without a limit.",
  invalidConfiguration:
    "The speech provider is configured with a value the service cannot use, so no narration was requested.",
  // Everything is configured and paid for except the one thing only a listener
  // can settle: which voice ships. Nothing is narrated until it is chosen.
  voiceNotSelected:
    "No narrator voice has been chosen yet, so this lesson will not be spoken until one is selected after listening to the voice samples.",
  // The readiness report forwards the codec gate's own reason key, so a stage
  // that is installed but refuses to encode says why instead of "Unavailable".
  gplBuild: "The installed FFmpeg build enables GPL components, so it is not used for encoding.",
  nonfreeBuild:
    "The installed FFmpeg build enables nonfree components, so its output cannot be published.",
  gplEncoder:
    "This FFmpeg build offers an encoder that cannot be used as the default, so no video was encoded.",
  noCompatibleEncoder:
    "This FFmpeg build has none of the permitted encoder pairs, so no video was encoded.",
  buildNotVerified:
    "The installed FFmpeg build could not be identified, so its licence and encoders are unknown.",
};

export function stageReasonKey(reasonKey: string): string {
  return STAGE_REASON_LABEL[reasonKey] ?? "Unavailable";
}

/**
 * Why a job stopped, as a sentence rather than the server's identifier.
 *
 * The server records a stable reason key on every terminal or blocked job. The
 * page used to print that key after "Reason:", which told the learner nothing.
 */
export const JOB_STATUS_REASON_LABEL: Record<string, string> = {
  reviewRejected: "The draft was rejected, so no video was generated.",
  cancelledByOwner: "You cancelled this job.",
  lessonUnavailable: "The lesson this video was planned from no longer exists.",
  mediaRunnerNotImplemented:
    "The script is ready, but this build has no media runner, so no video file was produced.",
  clipOnly:
    "This is a single generated clip of one grounded scene, not a narrated multi-scene lesson.",
  providerFailed: "The video provider could not complete the render.",
  emptyArtifact: "The provider reported success but returned no video data.",
  invalidArtifact:
    "The rendered file is not a valid video container, so it was not published.",
  artifactWriteFailed: "The rendered video could not be stored safely on the server.",
  mediaRunnerError: "The media runner stopped with an unexpected error.",
  blockedByProvider: "A generation provider is not available for this deployment.",
  blockedByCapability: "A stage needed to generate this video is unavailable.",
  sourceChanged:
    "The material this script quotes changed, so the script must be prepared again.",
  sourceUnavailable: "The material this script quotes is no longer available.",
  rightsRejected: "Some source material is marked as restricted.",
  rightsUnverified: "This deployment requires verified rights for every source this script uses.",
  // Media-stage reasons recorded as a job's status_reason_key.
  toolMissing: "Video assembly needs FFmpeg and FFprobe on the server; no video was produced.",
  gplBuild: "The installed FFmpeg build enables GPL components, so it is not used for encoding.",
  nonfreeBuild:
    "The installed FFmpeg build enables nonfree components, so its output cannot be published.",
  gplEncoder:
    "This FFmpeg build offers an encoder that cannot be used as the default, so no video was encoded.",
  noCompatibleEncoder:
    "This FFmpeg build has none of the permitted encoder pairs, so no video was encoded.",
  buildNotVerified:
    "The installed FFmpeg build could not be identified, so its licence and encoders are unknown.",
  priceUnverified: "The cost of this video could not be checked before charging, so it was not sent.",
  budgetExceeded: "This video would cost more than the allowed ceiling for one lesson.",
  sceneUnsupported: "A scene has no supporting passage, so the lesson was not rendered.",
  sceneLimitExceeded: "This lesson has more scenes than one video may contain.",
  noGroundedScene: "No scene in this script is backed by a source passage.",
  narrationFailed: "The speech provider could not produce the narration.",
  visualFailed: "The image provider could not produce the scene illustrations.",
  narrationInvalid: "The speech provider returned something that is not a readable audio file.",
  visualInvalid: "The image provider returned something that is not a readable image.",
  assemblyFailed: "The scenes could not be encoded into a video file.",
  assetWriteFailed: "The narration and scene images could not be stored on the server.",
  providerNotConfigured: "No video-generation model is configured for this deployment.",
  providerNotApproved:
    "A video-generation provider is configured but this deployment has not approved it for outbound data.",
};

export function jobStatusReasonKey(reasonKey: string): string {
  return JOB_STATUS_REASON_LABEL[reasonKey] ?? "No reason was recorded.";
}

/**
 * A refused request, described by its stable error code.
 *
 * The server sends a code and a human sentence; the sentence is for logs and
 * older clients, not for the interface. Rendering it directly mixed English
 * server prose into every locale, so the code is translated here instead.
 */
export const VIDEO_ERROR_MESSAGE: Record<string, string> = {
  invalid_lesson: "That lesson reference is not valid.",
  lesson_not_found: "That lesson was not found.",
  job_not_found: "That lesson video was not found.",
  account_generation_limit:
    "You already have the maximum number of lesson videos in progress. Finish or cancel one before starting another.",
  review_not_allowed:
    "This script cannot be reviewed in its current state. It may quote material that changed or is no longer usable.",
  review_required: "This script has not been approved.",
  generation_in_progress: "This video is already being generated.",
  job_not_generatable: "Approve the script before generating the video.",
  cancel_not_allowed: "This job cannot be cancelled in its current state.",
  delete_not_allowed: "This job cannot be deleted while it is still active.",
  video_not_ready: "This lesson video has not been generated.",
  video_missing: "The video file is no longer available for this job.",
  video_corrupted: "The video file no longer matches what was validated.",
  outline_missing:
    "This goal has no objectives yet, so there is nothing to teach. Design the outline first.",
  plan_unavailable: "This lesson cannot be turned into a script yet.",
  source_changed:
    "The material this script quotes has changed. Prepare the script again so every scene points at the current text.",
  source_unavailable:
    "The material this script quotes is no longer available. Reattach it or prepare the script again.",
};

export function videoErrorMessageKey(code: string): string {
  return VIDEO_ERROR_MESSAGE[code] ?? "The request could not be completed.";
}

export const VISUAL_DIRECTION_LABEL: Record<string, string> = {
  workedExample: "Work through the example from the source",
  diagramAndDefinition: "Show the definition and a diagram of the idea",
  keyTermsList: "Show the key terms side by side",
  structureSketch: "Sketch the structure being designed",
  sourceExcerptScene: "Show the passage this scene narrates",
};

export function visualDirectionLabelKey(key: string): string {
  return VISUAL_DIRECTION_LABEL[key] ?? "Show the passage this scene narrates";
}

export const PERSONALIZATION_LABEL: Record<string, string> = {
  adaptiveSupported: "Built around the objective your progress evidence points at",
  adaptiveLimited: "There is only one recorded attempt for this goal, so the order comes from the outline",
  noLearningEvidence: "No learning evidence for this goal yet, so this is the generic lesson video",
  pathComplete: "Every objective in this goal is already mastered, so this is a recap",
  evidenceUnavailable: "Your learning records could not be read, so this is the generic lesson video",
};

export function personalizationLabelKey(reasonKey: string): string {
  return PERSONALIZATION_LABEL[reasonKey] ?? "Generic lesson video";
}

export function evidenceBasisLabelKey(source: string): string {
  return (
    {
      mastery_gate: "Mastery gate",
      spaced_repetition: "Review schedule",
      quiz_attempts: "Recorded attempts",
      teaching_record: "Teaching record",
    }[source] ?? source
  );
}

/**
 * What kind of file was published.
 *
 * The distinction is not cosmetic: one is the lesson the script describes, the
 * other is a single shot a text-to-video model made of one scene. The server
 * records which, and the interface says which.
 */
export const ARTIFACT_KIND_LABEL: Record<string, string> = {
  lesson: "Narrated lesson",
  clip: "Single generated clip",
};

export function artifactKindKey(kind: string | null | undefined, clipOnly?: boolean): string {
  if (kind && ARTIFACT_KIND_LABEL[kind]) return ARTIFACT_KIND_LABEL[kind];
  return clipOnly ? "Single generated clip" : "Narrated lesson";
}

export function sceneNarrationSourceKey(source: string | null | undefined): string {
  return source === "planned"
    ? "Duration estimated from the script; the audio's own length could not be read."
    : "Duration follows the measured narration audio.";
}

/**
 * Where the lesson pipeline actually stands.
 *
 * A job status is a coarse fact ("ready", "blocked"); a learner needs to know
 * how far the lesson got. The two are not the same: a job can be `ready` with a
 * single provider clip, which is watchable but is not the narrated lesson the
 * script describes. This module used to leave that distinction to the page, and
 * the page rendered the status word alone.
 *
 * So the phases below are derived from *evidence*, never from optimism:
 *
 * - a phase is only `done` when the job records the artifact field that proves
 *   it (narration seconds, scene count, verified streams);
 * - "Complete and validated" is reachable only for a multi-scene lesson whose
 *   streams were read by a probe. A clip, or a lesson whose container was only
 *   inspected structurally, never reaches it;
 * - nothing here computes a number or decides that a stage ran — the server
 *   records every one of these fields, and an absent field stays `pending`.
 */
export type PipelineState = "done" | "current" | "pending" | "blocked" | "failed";

export interface PipelineStep {
  /** Stable identifier, used as a React key and by the tests. */
  id: "script" | "approval" | "narration" | "visuals" | "assembly" | "validation";
  labelKey: string;
  state: PipelineState;
}

/**
 * The facts these helpers are allowed to read.
 *
 * Deliberately structural rather than `Pick<VideoJob, …>`: the display layer
 * needs a handful of recorded fields, and stating them keeps the module usable
 * from a page that has a partial job, and testable without fabricating a whole
 * API response.
 */
export interface PipelineJobFacts {
  status: string;
  status_reason_key?: string | null;
  review?: { status?: string | null } | null;
  blockers?: readonly { code: string }[] | null;
  artifact?: {
    kind?: string | null;
    clip_only?: boolean | null;
    scene_count?: number | null;
    narration_seconds?: number | null;
    streams_verified?: boolean | null;
  } | null;
}

/** Blocker codes grouped by who can clear them, not by which stage raised them. */
const RIGHTS_BLOCK_CODES = new Set([
  "rights_rejected",
  "rights_unverified",
  "rightsRejected",
  "rightsUnverified",
  "source_changed",
  "source_unavailable",
  "sourceChanged",
  "sourceUnavailable",
  "evidence_insufficient",
  "sceneUnsupported",
]);

const COST_BLOCK_CODES = new Set([
  "pricing_unverified",
  "budget_unconfigured",
  "budget_exceeded",
  "priceUnverified",
  "budgetExceeded",
  "costUnavailable",
]);

const TOOL_BLOCK_CODES = new Set([
  "assembly_tool_missing",
  "assembly_codec_unavailable",
  "toolMissing",
  "validationToolUnavailable",
  "gplBuild",
  "nonfreeBuild",
  "gplEncoder",
  "noCompatibleEncoder",
  "buildNotVerified",
]);

const PROVIDER_BLOCK_CODES = new Set([
  "narration_provider_missing",
  "narration_provider_unapproved",
  "visual_provider_missing",
  "visual_provider_unapproved",
  "narrationProviderNotConfigured",
  "narrationProviderNotApproved",
  "visualsProviderNotConfigured",
  "visualsProviderNotApproved",
  "providerNotConfigured",
  "providerNotApproved",
  "blockedByProvider",
  "catalogUnavailable",
  "modelNotAvailable",
  "narrationFailed",
  "visualFailed",
]);

/**
 * Which kind of obstacle a blocked job hit, as a translation key.
 *
 * The first code the server recorded wins, because the server orders blockers
 * by the stage that raised them and the first one is the primary obstacle. A
 * code this build does not recognise is not guessed at: it falls through to the
 * neutral "cannot be generated" sentence rather than accusing a subsystem.
 */
export function blockedPhaseKey(codes: readonly string[]): string {
  for (const code of codes) {
    if (RIGHTS_BLOCK_CODES.has(code)) return "Blocked by rights";
    if (COST_BLOCK_CODES.has(code)) return "Blocked by cost";
    if (TOOL_BLOCK_CODES.has(code)) return "Blocked by tool";
    if (PROVIDER_BLOCK_CODES.has(code)) return "Blocked by provider";
  }
  return "Cannot be generated yet";
}

/** The job's own record of why it stopped, primary blocker first. */
function jobBlockerCodes(job: PipelineJobFacts): string[] {
  const codes = (job.blockers ?? []).map((blocker) => blocker.code).filter(Boolean);
  if (codes.length > 0) return codes;
  return job.status_reason_key ? [job.status_reason_key] : [];
}

/**
 * A published artifact that really is the narrated lesson.
 *
 * Three independent facts must agree: the server labelled it a lesson, it is
 * not a single clip, and a probe read both streams. Any one of them missing
 * means the interface may describe the file but may not call it validated.
 */
export function isValidatedLesson(artifact: PipelineJobFacts["artifact"]): boolean {
  if (!artifact) return false;
  if (artifact.kind !== "lesson") return false;
  if (artifact.clip_only) return false;
  if (!(Number(artifact.scene_count) > 0)) return false;
  return artifact.streams_verified === true;
}

/** The narration and visuals exist as measured media, not as a plan. */
function hasMeasuredMedia(artifact: PipelineJobFacts["artifact"]): boolean {
  if (!artifact) return false;
  if (!(Number(artifact.narration_seconds) > 0)) return false;
  return Number(artifact.scene_count) > 0;
}

/**
 * The ordered stages of one lesson job, each with the strongest state its
 * evidence supports.
 */
export function pipelineSteps(job: PipelineJobFacts): PipelineStep[] {
  const artifact = job.artifact ?? null;
  const lessonDone = isValidatedLesson(artifact);
  const mediaDone = hasMeasuredMedia(artifact);
  const status = job.status;
  const blocked = status === "blocked";
  const failed = status === "failed";
  const cancelled = status === "cancelled";
  const reviewStatus = job.review?.status ?? "pending";

  // The script is the draft itself: a job row exists, so the grounded script and
  // storyboard were produced. Nothing later is implied by that.
  const script: PipelineState = cancelled ? "pending" : "done";

  let approval: PipelineState;
  if (reviewStatus === "approved") approval = "done";
  else if (reviewStatus === "rejected") approval = "failed";
  else if (status === "draft") approval = "current";
  else approval = "pending";

  // Narration and visuals are produced together by the media runner, so the
  // evidence that separates them is the artifact: it records measured narration
  // seconds and a per-scene still count, and nothing earlier records either.
  let narration: PipelineState;
  let visuals: PipelineState;
  if (mediaDone) {
    narration = "done";
    visuals = "done";
  } else if (failed || blocked) {
    narration = "blocked";
    visuals = "blocked";
  } else if (status === "running") {
    narration = "current";
    visuals = "current";
  } else {
    narration = "pending";
    visuals = "pending";
  }

  let assembly: PipelineState;
  if (lessonDone) assembly = "done";
  else if (status === "assembling") assembly = "current";
  else if (mediaDone) assembly = "done";
  else if (failed) assembly = "failed";
  else if (blocked) assembly = "blocked";
  else assembly = "pending";

  let validation: PipelineState;
  if (lessonDone) validation = "done";
  else if (mediaDone) validation = "current";
  else if (failed) validation = "failed";
  else if (blocked) validation = "blocked";
  else validation = "pending";

  return [
    { id: "script", labelKey: "Script prepared", state: script },
    { id: "approval", labelKey: "Awaiting approval", state: approval },
    { id: "narration", labelKey: "Narration ready", state: narration },
    { id: "visuals", labelKey: "Visuals ready", state: visuals },
    { id: "assembly", labelKey: "Assembly in progress", state: assembly },
    { id: "validation", labelKey: "Complete and validated", state: validation },
  ];
}

/**
 * One sentence for where a job stands, for the places that show a single line.
 *
 * "Complete and validated" is reserved for a probe-verified multi-scene lesson.
 * A clip says so; a script that has not been generated says so.
 */
export function pipelinePhaseKey(job: PipelineJobFacts): string {
  const status = job.status;
  if (status === "ready") {
    if (isValidatedLesson(job.artifact)) return "Complete and validated";
    return "Single generated clip";
  }
  if (status === "failed") return "Generation failed";
  if (status === "cancelled") return "Cancelled";
  if (status === "blocked") return blockedPhaseKey(jobBlockerCodes(job));
  if (status === "assembling" || status === "running") return "Assembly in progress";
  if (status === "approved") return "Script prepared";
  if (status === "draft") {
    return job.review?.status === "rejected" ? "Script prepared" : "Awaiting approval";
  }
  return "Unknown state";
}

export function formatClock(seconds: number | null | undefined): string {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function formatSize(bytes: number | null | undefined): string {
  const value = Math.max(0, Number(bytes) || 0);
  if (value >= 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  if (value >= 1024) return `${Math.round(value / 1024)} KB`;
  return `${value} B`;
}

/** A scene's narration is a quotation, and the interface must say so. */
export const NARRATION_KIND_LABEL: Record<string, string> = {
  source_quote: "Quoted from your material",
};

export function narrationKindLabelKey(kind: string): string {
  return NARRATION_KIND_LABEL[kind] ?? "";
}
