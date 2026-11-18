"use client";

import { useCallback, useState } from "react";
import type { VisualSpec } from "@/lib/tutor-api";
import { useTranslation } from "react-i18next";

export function InteractiveProcessFlow({
  visual,
  onPracticeStart,
}: {
  visual: VisualSpec;
  onPracticeStart?: (elementId: string, elementType: "concept" | "step" | "entity") => void;
}) {
  const { t } = useTranslation();
  const steps = visual.steps ?? [];
  const nodes = visual.nodes ?? [];
  const [active, setActive] = useState<number | null>(null);

  const clamp = (i: number) => Math.max(0, Math.min(steps.length - 1, i));
  const safeActive = active === null ? null : clamp(active);
  const activeStep = safeActive === null ? null : steps[safeActive];
  const activeCitation = safeActive === null ? undefined : nodes[safeActive]?.citation ?? null;

  const goPrev = useCallback(() => {
    setActive((cur) => {
      if (cur === null) return steps.length ? 0 : null;
      return Math.max(0, cur - 1);
    });
  }, [steps.length]);
  const goNext = useCallback(() => {
    setActive((cur) => {
      if (cur === null) return steps.length ? 0 : null;
      return Math.min(steps.length - 1, cur + 1);
    });
  }, [steps.length]);
  const clear = useCallback(() => setActive(null), []);

  const handleKey = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === "ArrowRight") {
        e.preventDefault();
        goNext();
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        goPrev();
      } else if (e.key === "Escape") {
        e.preventDefault();
        clear();
      }
    },
    [goNext, goPrev, clear],
  );

  if (steps.length === 0) {
    return (
      <div className="space-y-2" data-testid="process-flow">
        <p className="text-sm text-[var(--muted-foreground)]">
          {t("visual.processFlow.empty", { defaultValue: "No process steps" })}
        </p>
        <p data-testid="visual-accessibility" className="text-xs text-[var(--muted-foreground)]">
          {visual.accessibility_text}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3" data-testid="process-flow" onKeyDown={handleKey} tabIndex={0}>
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-[var(--muted-foreground)]">
          {activeStep === null
            ? t("visual.processFlow.showComplete", { defaultValue: "Complete process" })
            : t("visual.processFlow.stepPosition", {
                defaultValue: "Step {{current}} of {{total}}",
                current: (safeActive ?? 0) + 1,
                total: steps.length,
              })}
        </p>
        <div className="flex gap-1">
          <button
            type="button"
            onClick={goPrev}
            disabled={safeActive === 0 || safeActive === null}
            className="rounded border border-[var(--border)] px-2 py-0.5 text-xs disabled:opacity-40"
            aria-label={t("visual.processFlow.previousStep", { defaultValue: "Previous step" })}
          >
            {t("visual.processFlow.previous", { defaultValue: "Previous" })}
          </button>
          <button
            type="button"
            onClick={goNext}
            disabled={safeActive === steps.length - 1}
            className="rounded border border-[var(--border)] px-2 py-0.5 text-xs disabled:opacity-40"
            aria-label={t("visual.processFlow.nextStep", { defaultValue: "Next step" })}
          >
            {t("visual.processFlow.next", { defaultValue: "Next" })}
          </button>
          {active !== null && (
            <button
              type="button"
              onClick={clear}
              className="rounded border border-[var(--border)] px-2 py-0.5 text-xs"
              aria-label={t("visual.processFlow.showComplete", { defaultValue: "Show complete process" })}
            >
              {t("visual.processFlow.showComplete", { defaultValue: "Show complete process" })}
            </button>
          )}
        </div>
      </div>

      <ol className="space-y-2" role="list">
        {steps.map((s, i) => {
          const isActive = safeActive === i;
          return (
            <li
              key={i}
              data-testid="process-step"
              data-step-index={i}
              className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-sm ${
                isActive
                  ? "border-[var(--primary)] bg-[var(--primary)]/10 ring-2 ring-[var(--primary)]/30"
                  : "border-[var(--border)] bg-[var(--card)]"
              }`}
            >
              <button
                type="button"
                onClick={() => setActive((cur) => (cur === i ? null : i))}
                className="flex w-full items-center gap-2 text-start focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]"
                aria-pressed={isActive}
                aria-label={`${i + 1}. ${s}`}
              >
                <span className="rounded-full bg-[var(--primary)]/10 px-2 py-0.5 text-xs font-medium text-[var(--primary)]">
                  {i + 1}
                </span>
                <span className="text-[var(--foreground)]">{s}</span>
              </button>
            </li>
          );
        })}
      </ol>

      {activeStep !== null && (
        <div data-testid="process-step-detail" className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 text-sm">
          <p className="font-semibold text-[var(--foreground)]">{activeStep}</p>
          {activeCitation && (
            <div className="mt-2 border-t border-[var(--border)] pt-2 text-xs text-[var(--muted-foreground)]">
              <p className="font-medium text-[var(--foreground)]">
                {t("visual.processFlow.stepCitations", { defaultValue: "Step citations" })}
              </p>
              <p>
                {activeCitation.document_title}
                {activeCitation.page ? ` — p.${activeCitation.page}` : ""}
                {activeCitation.section_title ? ` — ${activeCitation.section_title}` : ""}
              </p>
            </div>
          )}
          {!activeCitation && (
            <p className="mt-2 text-xs text-[var(--muted-foreground)]">
              {t("visual.processFlow.noCitations", { defaultValue: "No supporting citations" })}
            </p>
          )}
          {onPracticeStart && (
            <button
              type="button"
              onClick={() => {
                onPracticeStart(activeStep, "step");
                setActive(null);
              }}
              className="mt-3 w-full rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm text-left hover:bg-[var(--muted)]/30"
            >
              {t("visual.processFlow.practiceThis", { defaultValue: "Practice this step" })}
            </button>
          )}
        </div>
      )}

      <p data-testid="visual-accessibility" className="text-xs text-[var(--muted-foreground)]">
        {visual.accessibility_text}
      </p>
    </div>
  );
}
