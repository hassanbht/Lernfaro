"use client";

import { useMemo } from "react";
import type { VisualSpec } from "@/lib/tutor-api";

export function VisualRenderer({ visual }: { visual: VisualSpec }) {
  const nodes = visual.nodes ?? [];
  const edges = visual.edges ?? [];
  const byId = useMemo(() => Object.fromEntries(nodes.map((n) => [n.id, n])), [nodes]);

  if (visual.visual_type === "process_flow") {
    return (
      <div className="space-y-2">
        {visual.steps.map((s, i) => (
          <div key={i} className="flex items-center gap-2">
            <span className="rounded-full bg-[var(--primary)]/10 px-2 py-0.5 text-xs font-medium text-[var(--primary)]">
              {i + 1}
            </span>
            <span className="text-sm text-[var(--foreground)]">{s}</span>
          </div>
        ))}
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">{visual.accessibility_text}</p>
      </div>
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

  // concept_map / hierarchy / comparison / timeline: render as node list + edges (safe, no SVG injection)
  return (
    <div className="space-y-3">
      <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {nodes.map((n) => (
          <li key={n.id} className="rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm">
            <span className="font-medium text-[var(--foreground)]">{n.label}</span>
            <span className="ml-2 text-xs text-[var(--muted-foreground)]">({n.kind})</span>
          </li>
        ))}
      </ul>
      {edges.length > 0 && (
        <ul className="space-y-1 text-xs text-[var(--muted-foreground)]">
          {edges.map((e, i) => (
            <li key={i}>
              {byId[e.source]?.label ?? e.source} → {byId[e.target]?.label ?? e.target}
              {e.label ? ` (${e.label})` : ""}
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-[var(--muted-foreground)]">{visual.accessibility_text}</p>
    </div>
  );
}
