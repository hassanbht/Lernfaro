"use client";

import { useCallback, useMemo, useState } from "react";
import type { VisualSpec } from "@/lib/tutor-api";
import { useTranslation } from "react-i18next";

type Node = NonNullable<VisualSpec["nodes"]>[number];

export function InteractiveConceptMap({
  visual,
  onPracticeStart,
}: {
  visual: VisualSpec;
  onPracticeStart?: (elementId: string, elementType: "concept" | "step" | "entity") => void;
}) {
  const { t } = useTranslation();
  const nodes = useMemo(() => visual.nodes ?? [], [visual.nodes]);
  const edges = useMemo(() => visual.edges ?? [], [visual.edges]);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const byId = useMemo(() => Object.fromEntries(nodes.map((n) => [n.id, n])), [nodes]);
  const neighbors = useMemo(() => {
    const set = new Set<string>();
    if (!selectedId) return set;
    for (const e of edges) {
      if (e.source === selectedId) set.add(e.target);
      if (e.target === selectedId) set.add(e.source);
    }
    return set;
  }, [edges, selectedId]);
  const connectedEdges = useMemo(() => {
    if (!selectedId) return new Set<number>();
    const set = new Set<number>();
    edges.forEach((e, i) => {
      if (e.source === selectedId || e.target === selectedId) set.add(i);
    });
    return set;
  }, [edges, selectedId]);

  const selected = selectedId ? byId[selectedId] : null;

  const clear = useCallback(() => setSelectedId(null), []);

  const handleKey = useCallback(
    (e: React.KeyboardEvent, id: string) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        setSelectedId((cur) => (cur === id ? null : id));
      } else if (e.key === "Escape") {
        e.preventDefault();
        clear();
      }
    },
    [clear],
  );

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-[var(--muted-foreground)]">
          {selected
            ? t("visual.conceptMap.selectedConcept", { defaultValue: "Selected concept" })
            : t("visual.conceptMap.selectConcept", { defaultValue: "Select a concept" })}
        </p>
        {selected && (
          <button
            type="button"
            onClick={clear}
            className="rounded border border-[var(--border)] px-2 py-0.5 text-xs"
            aria-label={t("visual.conceptMap.clearSelection", { defaultValue: "Clear selection" })}
          >
            {t("visual.conceptMap.clearSelection", { defaultValue: "Clear selection" })}
          </button>
        )}
      </div>

      <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2" role="list">
        {nodes.map((n) => {
          const isSelected = n.id === selectedId;
          const isNeighbor = neighbors.has(n.id);
          const isUnrelated = !!selectedId && !isSelected && !isNeighbor;
          return (
            <li
              key={n.id}
              data-testid="visual-node"
              data-node-id={n.id}
              className={`rounded-lg border bg-[var(--card)] px-3 py-2 text-sm transition-opacity ${
                isSelected
                  ? "border-[var(--primary)] ring-2 ring-[var(--primary)]/30"
                  : isNeighbor
                    ? "border-[var(--primary)]/60"
                    : "border-[var(--border)]"
              } ${isUnrelated ? "opacity-40" : "opacity-100"}`}
            >
              <button
                type="button"
                onClick={() => setSelectedId((cur) => (cur === n.id ? null : n.id))}
                onKeyDown={(e) => handleKey(e, n.id)}
                className="flex w-full flex-wrap items-start gap-2 text-start focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]"
                aria-pressed={isSelected}
                aria-label={n.label}
              >
                <span className="font-medium text-[var(--foreground)]">{n.label}</span>
                <span className="text-xs text-[var(--muted-foreground)]">({n.kind})</span>
              </button>
              {n.citation && (
                <div
                  data-testid="visual-citation"
                  data-chunk-id={n.citation.chunk_id}
                  aria-label={`Source: ${n.citation.document_title}${n.citation.page ? `, page ${n.citation.page}` : ""}${n.citation.section_title ? `, ${n.citation.section_title}` : ""}`}
                  className="mt-1 max-w-full break-words text-end text-[10px] text-[var(--muted-foreground)]"
                >
                  {n.citation.document_title && (
                    <span data-testid="citation-document">
                      {n.citation.page
                        ? `${n.citation.document_title} — p.${n.citation.page}`
                        : n.citation.document_title}
                    </span>
                  )}
                  {n.citation.section_title && (
                    <span data-testid="citation-section"> — {n.citation.section_title}</span>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>

      {edges.length > 0 && (
        <ul className="space-y-1 text-xs text-[var(--muted-foreground)]" data-testid="concept-edges">
          {edges.map((e, i) => (
            <li
              key={i}
              className={connectedEdges.has(i) ? "font-medium text-[var(--foreground)]" : "opacity-60"}
            >
              {byId[e.source]?.label ?? e.source} → {byId[e.target]?.label ?? e.target}
              {e.label ? ` (${e.label})` : ""}
            </li>
          ))}
        </ul>
      )}

      {selected && (
        <div
          data-testid="concept-detail-panel"
          className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 text-sm"
        >
          <h4 className="font-semibold text-[var(--foreground)]">{selected.label}</h4>
        {selected.description && (
          <p className="mt-1 text-[var(--muted-foreground)]">{selected.description}</p>
        )}
        {selected.attributes && Object.keys(selected.attributes).length > 0 && (
            <dl className="mt-2 space-y-1 text-xs">
              {Object.entries(selected.attributes).map(([k, v]) => (
                <div key={k} className="flex gap-2">
                  <dt className="font-medium text-[var(--foreground)]">{k}:</dt>
                  <dd className="text-[var(--muted-foreground)]">{String(v)}</dd>
                </div>
              ))}
            </dl>
          )}
          <p className="mt-2 text-xs font-medium text-[var(--foreground)]">
            {t("visual.conceptMap.relatedConcepts", { defaultValue: "Related concepts" })}
          </p>
          {neighbors.size === 0 ? (
            <p className="text-xs text-[var(--muted-foreground)]">
              {t("visual.conceptMap.noConnectedConcepts", { defaultValue: "No connected concepts" })}
            </p>
          ) : (
            <ul className="mt-1 list-disc ps-4 text-xs text-[var(--muted-foreground)]">
              {Array.from(neighbors).map((nid) => (
                <li key={nid}>{byId[nid]?.label ?? nid}</li>
              ))}
            </ul>
          )}
          {selected.citation && (
            <div className="mt-2 border-t border-[var(--border)] pt-2 text-xs text-[var(--muted-foreground)]">
              <p className="font-medium text-[var(--foreground)]">
                {t("visual.conceptMap.supportingCitations", { defaultValue: "Supporting citations" })}
              </p>
              <p>
                {selected.citation.document_title}
                {selected.citation.page ? ` — p.${selected.citation.page}` : ""}
                {selected.citation.section_title ? ` — ${selected.citation.section_title}` : ""}
              </p>
            </div>
          )}
          {onPracticeStart && (
            <button
              type="button"
              data-testid="practice-concept"
              onClick={() => {
                onPracticeStart(selected.id, "concept");
                setSelectedId(null);
              }}
              className="mt-3 w-full rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm text-left hover:bg-[var(--muted)]/30"
            >
              {t("visual.conceptMap.practiceThis", { defaultValue: "Practice this concept" })}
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
