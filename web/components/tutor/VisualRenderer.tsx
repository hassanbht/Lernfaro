"use client";

import { useTranslation } from "react-i18next";

import { InteractiveConceptMap } from "@/components/tutor/InteractiveConceptMap";
import { InteractiveComparisonMatrix } from "@/components/tutor/InteractiveComparisonMatrix";
import { InteractiveProcessFlow } from "@/components/tutor/InteractiveProcessFlow";
import type { VisualSpec } from "@/lib/tutor-api";

export function VisualRenderer({
  visual,
  onPracticeStart,
}: {
  visual: VisualSpec;
  onPracticeStart?: (elementId: string, elementType: "concept" | "step" | "entity") => void;
}) {
  const { t } = useTranslation();

  if (visual.visual_type === "process_flow") {
    return (
      <InteractiveProcessFlow visual={visual} onPracticeStart={onPracticeStart} />
    );
  }

  if (visual.visual_type === "comparison_matrix") {
    return (
      <InteractiveComparisonMatrix visual={visual} onPracticeStart={onPracticeStart} />
    );
  }

  if (visual.visual_type === "table") {
    return (
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr>
              {visual.columns.map((c, i) => (
                <th key={i} className="border-b border-[var(--border)] px-2 py-1 text-left font-medium">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visual.rows.map((r, i) => (
              <tr key={i}>
                {r.map((cell, j) => (
                  <td key={j} className="border-b border-[var(--border)]/40 px-2 py-1">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">{visual.accessibility_text}</p>
      </div>
    );
  }

  // The concept map renders a concept_map, and the two other node-and-edge
  // shapes the backend can produce from a course (`hierarchy`, `timeline`).
  if (
    visual.visual_type === "concept_map" ||
    visual.visual_type === "hierarchy" ||
    visual.visual_type === "timeline"
  ) {
    return (
      <InteractiveConceptMap visual={visual} onPracticeStart={onPracticeStart} />
    );
  }

  // Anything else is a shape this renderer does not know how to draw. Saying so
  // is the honest answer: silently falling through to an empty concept map
  // would look like a visual the server refused to fill in.
  return (
    <div
      data-testid="visual-unsupported"
      role="note"
      className="rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm text-[var(--muted-foreground)]"
    >
      <p>
        {t("visual.unsupportedType", {
          defaultValue:
            "This visual type ({{type}}) cannot be displayed here yet. No concept was dropped: the server sent a visual this renderer does not support.",
          type: visual.visual_type,
        })}
      </p>
    </div>
  );
}
