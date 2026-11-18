"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useTranslation } from "react-i18next";
import { ArrowLeft, RefreshCw } from "lucide-react";
import { FeaturePage, PageHeader } from "@/components/layout/FeaturePage";
import { Button } from "@/components/ui/Button";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { useRouter, useSearchParams } from "next/navigation";
import { GuidedPracticePanel } from "@/components/tutor/GuidedPracticePanel";
import { VisualRenderer } from "@/components/tutor/VisualRenderer";
import {
  TutorError,
  fetchProviderStatus,
  postContext,
  postVisual,
  type ProviderStatus,
  type TutorContext,
  type VisualSpec,
} from "@/lib/tutor-api";

const MAX_LABEL = 120;

/**
 * Visual Tutor.
 *
 * Two different things live on this page and they must not be confused:
 *
 * * the **objective visual**, built from a published course objective. The
 *   concepts and the evidence references come from the server (`/context`),
 *   the server re-validates them against retrieval, and the citations it
 *   attaches name the persisted document, page and section;
 * * the **sample visual**, a fixed two-node demonstration that proves the
 *   renderer works and has no evidence behind it. It is labelled as a sample
 *   so nobody mistakes it for course evidence.
 *
 * Visual exploration is read-only: opening a visual, selecting a node, step
 * or cell, and inspecting citations change nothing.  The only operation that
 * writes learner progress is an explicit answer submission through Guided
 * Practice, which goes through the existing Adaptive Practice &
 * Review path (server-authoritative grading, attempt record, mastery
 * projection and review schedule).
 */
export default function TutorPage() {
  const { t } = useTranslation();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { enabled, authenticated, loading: authLoading } = useAuthStatus();
  const [provider, setProvider] = useState<ProviderStatus | null>(null);
  const [visual, setVisual] = useState<VisualSpec | null>(null);
  const [busy, setBusy] = useState(false);
  const [demoVisual, setDemoVisual] = useState<VisualSpec | null>(null);
  const [demoBusy, setDemoBusy] = useState(false);
  const [visualType, setVisualType] = useState<"concept_map" | "process_flow" | "comparison_matrix">(
    "concept_map",
  );

  const courseId = searchParams.get("course_id") || "";
  const revisionId = searchParams.get("revision_id") || "";
  const objectiveId = searchParams.get("objective_id") || undefined;
  const fromAdaptive = searchParams.get("from") === "adaptive";

  const [context, setContext] = useState<TutorContext | null>(null);
  const [contextState, setContextState] = useState<"idle" | "loading" | "ready" | "error">(
    "idle",
  );
  const [contextError, setContextError] = useState("");
  const [visualError, setVisualError] = useState("");

  const [practiceElement, setPracticeElement] = useState<{
    elementId: string;
    elementType: "concept" | "step" | "entity";
  } | null>(null);

  const handlePracticeStart = useCallback(
    (elementId: string, elementType: "concept" | "step" | "entity") => {
      setPracticeElement({ elementId, elementType });
    },
    [],
  );

  const loadContext = useCallback(async () => {
    if (!courseId || !objectiveId || !revisionId) return;
    setContextState("loading");
    setContextError("");
    setVisual(null);
    setVisualError("");
    try {
      const result = await postContext({
        course_id: courseId,
        revision_id: revisionId,
        objective_id: objectiveId,
      });
      setContext(result.context);
      setContextState("ready");
    } catch (reason) {
      setContext(null);
      setContextState("error");
      setContextError(
        reason instanceof TutorError && reason.status === 404
          ? t("This course could not be found in your account.")
          : reason instanceof TutorError && reason.status === 422
            ? t("This objective does not belong to the selected course revision.")
            : t("The objective context could not be loaded."),
      );
    }
  }, [courseId, objectiveId, revisionId, t]);

  useEffect(() => {
    if (authLoading) return;
    if (enabled && !authenticated) {
      router.replace("/login");
      return;
    }
    void fetchProviderStatus()
      .then(setProvider)
      .catch(() => setProvider(null));
    void loadContext();
  }, [authLoading, enabled, authenticated, router, loadContext]);

  const generateObjectiveVisual = useCallback(async () => {
    if (!context) return;
    setBusy(true);
    setVisualError("");
    try {
      if (visualType === "comparison_matrix") {
        // Comparison matrices are built entirely server-side from the authorised
        // course material: the client names the objective only; the server picks
        // entities, dimensions and cells and resolves every citation.
        const result = await postVisual({
          course_id: courseId,
          revision_id: revisionId,
          objective_id: objectiveId,
          visual_type: "comparison_matrix",
          title: (context.objective_text || t("Objective comparison matrix")).slice(0, MAX_LABEL),
        });
        setVisual(result.visual);
        return;
      }
      const concepts = (context.concepts ?? [])
        .filter((concept) => concept.name)
        .map((concept) => ({
          id: concept.id,
          label: concept.name.slice(0, MAX_LABEL),
          evidence_refs: concept.evidence_refs,
        }));
      if (concepts.length === 0) {
        // No authored concepts: the objective itself is the one node, and the
        // objective-level evidence is what its citation may name.
        concepts.push({
          id: "objective",
          label: (context.objective_text || t("Objective")).slice(0, MAX_LABEL),
          evidence_refs: context.evidence_refs ?? [],
        });
      }
      const result = await postVisual({
        course_id: courseId,
        revision_id: revisionId,
        objective_id: objectiveId,
        visual_type: visualType,
        title: (context.objective_text || t("Objective concept map")).slice(0, MAX_LABEL),
        concepts,
        steps:
          visualType === "process_flow"
            ? concepts.map((concept) => concept.label)
            : undefined,
        evidence_refs: context.evidence_refs ?? [],
      });
      setVisual(result.visual);
    } catch (reason) {
      setVisual(null);
      setVisualError(
        reason instanceof TutorError && reason.status === 404
          ? t("This course could not be found in your account.")
          : reason instanceof TutorError && reason.status === 422
            ? t("The server refused this objective context.")
            : t("The visual could not be generated."),
      );
    } finally {
      setBusy(false);
    }
  }, [context, courseId, revisionId, objectiveId, t, visualType]);

  const showDemoVisual = async () => {
    setDemoBusy(true);
    try {
      // Deliberately sample data with no evidence refs: this proves the renderer,
      // not that the course grounds anything.
      const res = await postVisual({
        course_id: courseId,
        visual_type: "concept_map",
        title: "Sample concept map",
        concepts: [
          { id: "concept_a", label: "Concept A" },
          { id: "concept_b", label: "Concept B" },
        ],
        relations: [{ source: "concept_a", target: "concept_b", relation: "prerequisite" }],
      });
      setDemoVisual(res.visual);
    } finally {
      setDemoBusy(false);
    }
  };

  const objectiveCited =
    (visual?.nodes ?? []).some((node) => Boolean(node.citation)) ||
    (visual?.cells ?? []).some((cell) => Boolean(cell.citation));
  const evidenceCount = context?.evidence_refs?.length ?? 0;

  return (
    <FeaturePage>
      <div>
        {fromAdaptive && (
          <Link
            href="/adaptive"
            className="mb-4 inline-flex items-center gap-1.5 text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
          >
            <ArrowLeft size={16} className="rtl:rotate-180" aria-hidden="true" />
            {t("Back to study plan")}
          </Link>
        )}
        <PageHeader
          title={t("Visual Tutor")}
          description={t("Provider-independent tutoring foundation")}
        />
      </div>

      <div className="space-y-4">
        <section className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6">
          <h2 className="text-sm font-semibold text-[var(--foreground)]">
            {t("Provider status")}
          </h2>
          <p className="mt-2 text-sm text-[var(--muted-foreground)]">
            {provider
              ? provider.available
                ? t("An approved AI provider is available.")
                : t("No approved AI provider is configured. AI-dependent explanations are unavailable.")
              : t("Loading provider status…")}
          </p>
        </section>

        {!courseId && (
          <section className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6">
            <h2 className="text-sm font-semibold text-[var(--foreground)]">
              {t("Course context required")}
            </h2>
            <p className="mt-2 text-sm text-[var(--muted-foreground)]">
              {t("Open Visual Tutor from a course to generate source-grounded visualizations.")}
            </p>
          </section>
        )}

        {courseId && (
          <section
            aria-labelledby="objective-visual-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
          >
            <h2
              id="objective-visual-heading"
              className="text-sm font-semibold text-[var(--foreground)]"
            >
              {t("Objective visual")}
            </h2>

            {contextState === "loading" && (
              <p className="mt-2 text-sm text-[var(--muted-foreground)]">
                {t("Loading objective context…")}
              </p>
            )}

            {contextState === "error" && (
              <div className="mt-3 space-y-3">
                <p role="alert" className="text-sm text-red-600 dark:text-red-400">
                  {contextError}
                </p>
                <Button variant="secondary" size="sm" onClick={() => void loadContext()}>
                  <RefreshCw size={14} className="me-1.5" aria-hidden="true" />
                  {t("Retry")}
                </Button>
              </div>
            )}

            {contextState === "ready" && context && (
              <div className="mt-3 space-y-3">
                <p
                  data-testid="objective-text"
                  className="text-sm font-medium text-[var(--foreground)]"
                >
                  {context.objective_text || t("Objective")}
                </p>
                <p className="text-xs text-[var(--muted-foreground)]">
                  {t("Course {{course}} · revision {{revision}}", {
                    course: context.course_id,
                    revision: context.revision_id,
                  })}
                </p>
                <p data-testid="evidence-count" className="text-xs text-[var(--muted-foreground)]">
                  {evidenceCount > 0
                    ? t("Source passages found for this objective: {{count}}", {
                        count: evidenceCount,
                      })
                    : t(
                        "No source passage supports this objective yet, so a visual cannot cite one.",
                      )}
                </p>
                <div
                  role="group"
                  aria-label={t("Visual type", { defaultValue: "Visual type" })}
                  className="inline-flex border border-[var(--border)] rounded-md"
                >
                  <button
                    role="menuitemradio"
                    aria-checked={visualType === "concept_map"}
                    onClick={() => setVisualType("concept_map")}
                    className={`border-r border-[var(--border)] px-3 py-1 text-xs ${
                      visualType === "concept_map"
                        ? "bg-[var(--primary)] text-[var(--primary-foreground)]"
                        : "bg-[var(--card)] text-[var(--foreground)]"
                    }`}
                  >
                    {t("Concept map", { defaultValue: "Concept map" })}
                  </button>
                  <button
                    role="menuitemradio"
                    aria-checked={visualType === "process_flow"}
                    onClick={() => setVisualType("process_flow")}
                    className={`px-3 py-1 text-xs ${
                      visualType === "process_flow"
                        ? "bg-[var(--primary)] text-[var(--primary-foreground)]"
                        : "bg-[var(--card)] text-[var(--foreground)]"
                    }`}
                  >
                    {t("Process flow", { defaultValue: "Process flow" })}
                  </button>
                  <button
                    role="menuitemradio"
                    aria-checked={visualType === "comparison_matrix"}
                    onClick={() => setVisualType("comparison_matrix")}
                    className={`px-3 py-1 text-xs ${
                      visualType === "comparison_matrix"
                        ? "bg-[var(--primary)] text-[var(--primary-foreground)]"
                        : "bg-[var(--card)] text-[var(--foreground)]"
                    }`}
                  >
                    {t("Comparison matrix", { defaultValue: "Comparison matrix" })}
                  </button>
                </div>
                <Button
                  data-testid="generate-objective-visual"
                  onClick={() => void generateObjectiveVisual()}
                  disabled={busy}
                >
                  {t("Generate visual for this objective")}
                </Button>
                {visualError && (
                  <p role="alert" className="text-sm text-red-600 dark:text-red-400">
                    {visualError}
                  </p>
                )}
                {visual && (
                  <div className="mt-4" data-testid="objective-visual">
                    <VisualRenderer visual={visual} onPracticeStart={handlePracticeStart} />
                    <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                      {objectiveCited
                        ? t("Every citation below was resolved from your course's own sources.")
                        : t(
                            "This visual has no citation: no source passage supports this objective.",
                          )}
                    </p>
                  </div>
                )}
                {practiceElement && (
                  <GuidedPracticePanel
                    courseId={courseId}
                    revisionId={revisionId}
                    objectiveId={objectiveId!}
                    visualElementId={practiceElement.elementId}
                    visualElementType={practiceElement.elementType}
                    onClose={() => setPracticeElement(null)}
                  />
                )}
                {!objectiveId && (
                  <p className="text-xs text-[var(--muted-foreground)]">
                    {t("Select an objective in Adaptive Learning to build a grounded visual.")}
                  </p>
                )}
              </div>
            )}
          </section>
        )}

        {courseId && (
          <section
            aria-labelledby="sample-visual-heading"
            className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
          >
            <h2
              id="sample-visual-heading"
              className="text-sm font-semibold text-[var(--foreground)]"
            >
              {t("Deterministic visual example")}
            </h2>
            <p className="mt-2 text-sm text-[var(--muted-foreground)]">
              {t(
                "Sample content drawn from two fixed labels. It shows how the renderer works and it is not evidence from your course.",
              )}
            </p>
            <div className="mt-3">
              <Button
                variant="secondary"
                onClick={() => void showDemoVisual()}
                disabled={demoBusy}
              >
                {t("Show example visual")}
              </Button>
            </div>
            {demoVisual && (
              <div className="mt-4" data-testid="sample-visual">
                <VisualRenderer visual={demoVisual} />
              </div>
            )}
          </section>
        )}
      </div>
    </FeaturePage>
  );
}
