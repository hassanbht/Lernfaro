"use client";

import { useCallback, useMemo, useState } from "react";
import type {
  ComparisonCell,
  ComparisonDimension,
  ComparisonEntity,
  VisualSpec,
} from "@/lib/tutor-api";
import { useTranslation } from "react-i18next";

type Cell = NonNullable<VisualSpec["cells"]>[number];
type Entity = NonNullable<VisualSpec["entities"]>[number];
type Dimension = NonNullable<VisualSpec["dimensions"]>[number];

interface SelectedCell {
  entity_id: string;
  dimension_id: string;
}

const NOT_STATED = "Not stated in the source";
const CONFLICT_LABEL = "Conflicting evidence";

export function InteractiveComparisonMatrix({
  visual,
  onPracticeStart,
}: {
  visual: VisualSpec;
  onPracticeStart?: (elementId: string, elementType: "concept" | "step" | "entity") => void;
}) {
  const { t } = useTranslation();
  const entities = useMemo(() => visual.entities ?? [], [visual.entities]);
  const dimensions = useMemo(() => visual.dimensions ?? [], [visual.dimensions]);
  const cells = useMemo(() => visual.cells ?? [], [visual.cells]);

  const byCell = useMemo(() => {
    const map = new Map<string, Cell>();
    for (const cell of cells) {
      map.set(`${cell.entity_id}|${cell.dimension_id}`, cell);
    }
    return map;
  }, [cells]);

  const entityById = useMemo(
    () => Object.fromEntries(entities.map((e) => [e.id, e])),
    [entities],
  );
  const dimensionById = useMemo(
    () => Object.fromEntries(dimensions.map((d) => [d.id, d])),
    [dimensions],
  );

  const [selected, setSelected] = useState<SelectedCell | null>(null);

  const selectedCell = useMemo(() => {
    if (!selected) return null;
    return byCell.get(`${selected.entity_id}|${selected.dimension_id}`) ?? null;
  }, [byCell, selected]);

  const clear = useCallback(() => setSelected(null), []);

  const select = useCallback(
    (entity_id: string, dimension_id: string) => {
      setSelected((cur) =>
        cur && cur.entity_id === entity_id && cur.dimension_id === dimension_id
          ? null
          : { entity_id, dimension_id },
      );
    },
    [],
  );

  const handleCellKey = useCallback(
    (e: React.KeyboardEvent, entity_id: string, dimension_id: string) => {
      if (e.key === "Escape") {
        e.preventDefault();
        clear();
      } else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        select(entity_id, dimension_id);
      }
    },
    [select, clear],
  );

  const isSelected = (entity_id: string, dimension_id: string) =>
    Boolean(
      selected &&
        selected.entity_id === entity_id &&
        selected.dimension_id === dimension_id,
    );

  const cellContent = (cell: Cell | null | undefined) => {
    if (!cell) return t("visual.comparisonMatrix.notStated", { defaultValue: NOT_STATED });
    if (cell.status === "conflict")
      return t("visual.comparisonMatrix.conflictCell", { defaultValue: CONFLICT_LABEL });
    return cell.value || t("visual.comparisonMatrix.notStated", { defaultValue: NOT_STATED });
  };

  const isConflict = (cell: Cell | null | undefined): cell is Cell & { status: "conflict"; values: NonNullable<Cell["values"]> } =>
    Boolean(cell && cell.status === "conflict" && Array.isArray(cell.values) && cell.values.length > 0);

  const conflictStyle = (chosen: boolean) =>
    `w-full text-left break-words rounded border px-2 py-1.5 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)] transition-colors ${
      chosen
        ? "border-[var(--primary)] bg-[var(--primary)]/10 ring-[var(--primary)]/20"
        : "border-[var(--warn)]/40 bg-[var(--warn)]/5 hover:bg-[var(--warn)]/10"
    }`;

  const supportedStyle = (chosen: boolean) =>
    `w-full text-left break-words rounded border px-2 py-1.5 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)] transition-colors ${
      chosen
        ? "border-[var(--primary)] bg-[var(--primary)]/10 ring-[var(--primary)]/20"
        : "border-transparent bg-[var(--card)] hover:bg-[var(--muted)]/30"
    }`;

  const entityCount = entities.length;
  const dimensionCount = dimensions.length;

  if (entityCount < 2 || dimensionCount === 0) {
    return (
      <div className="space-y-2" data-testid="comparison-matrix">
        <p className="text-sm text-[var(--muted-foreground)]">
          {t(
            "visual.comparisonMatrix.insufficient",
            {
              defaultValue:
                "Not enough authorised evidence to build a comparison. Missing facts stay missing.",
            },
          )}
        </p>
        <p data-testid="visual-accessibility" className="text-xs text-[var(--muted-foreground)]">
          {visual.accessibility_text}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3" data-testid="comparison-matrix">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-[var(--muted-foreground)]">
          {selectedCell
            ? t("visual.comparisonMatrix.selectedCell", {
                defaultValue: "Selected cell",
              })
            : t("visual.comparisonMatrix.selectCell", {
                defaultValue: "Select a cell",
              })}
        </p>
        {selectedCell && (
          <button
            type="button"
            onClick={clear}
            className="rounded border border-[var(--border)] px-2 py-0.5 text-xs"
            aria-label={t("visual.comparisonMatrix.clearSelection", {
              defaultValue: "Clear selection",
            })}
          >
            {t("visual.comparisonMatrix.clearSelection", {
              defaultValue: "Clear selection",
            })}
          </button>
        )}
      </div>

      <div className="overflow-x-auto max-w-full">
        <table
          className="w-full text-sm border-collapse"
          role="grid"
          aria-label={t("visual.comparisonMatrix.matrixLabel", {
            defaultValue: "Comparison matrix",
          })}
        >
          <thead>
            <tr className="[&_th]:first:border-b-0">
              <th
                scope="col"
                className="sticky top-0 bg-[var(--card)] z-10 border-b border-[var(--border)] px-2 py-1.5 text-left text-xs font-medium text-[var(--foreground)]"
              >
                {t("visual.comparisonMatrix.dimension", {
                  defaultValue: "Dimension",
                })}
              </th>
              {entities.map((entity) => (
                <th
                  key={entity.id}
                  scope="col"
                  className="sticky top-0 bg-[var(--card)] z-10 border-b border-[var(--border)]/40 px-2 py-1.5 text-left text-xs font-medium text-[var(--foreground)]"
                  title={entity.label}
                >
                  <span className="truncate max-w-[14rem] block">{entity.label}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {dimensions.map((dimension) => (
              <tr key={dimension.id}>
                <th
                  scope="row"
                  className="sticky left-0 bg-[var(--card)] z-10 border-r border-[var(--border)]/40 px-2 py-1.5 text-left text-xs font-medium text-[var(--foreground)]"
                  title={dimension.label}
                >
                  <span className="truncate max-w-[14rem] block">{dimension.label}</span>
                </th>
                {entities.map((entity) => {
                  const cell = byCell.get(`${entity.id}|${dimension.id}`);
                  const chosen = isSelected(entity.id, dimension.id);
                  const conflict = isConflict(cell);
                  return (
                    <td key={entity.id} className="px-2 py-1.5 border-b border-[var(--border)]/40">
                      <button
                        type="button"
                        data-testid="comparison-cell"
                        onClick={() => select(entity.id, dimension.id)}
                        onKeyDown={(e) => handleCellKey(e, entity.id, dimension.id)}
                        className={conflict ? conflictStyle(chosen) : supportedStyle(chosen)}
                        aria-pressed={chosen}
                        aria-label={
                          conflict
                            ? `${entity.label}, ${dimension.label}: ${t(
                                "visual.comparisonMatrix.conflictAria",
                                { defaultValue: "Conflicting evidence" },
                              )}`
                            : cell
                              ? `${entity.label}, ${dimension.label}: ${cell.value || NOT_STATED}`
                              : `${entity.label}, ${dimension.label}: ${NOT_STATED}`
                        }
                      >
                        <span
                          className="text-[var(--foreground)]"
                          title={cellContent(cell)}
                        >
                          {cellContent(cell)}
                        </span>
                        {!cell && (
                          <span className="ml-1 text-[10px] text-[var(--muted-foreground)] font-medium" aria-hidden="true">
                            —
                          </span>
                        )}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {selectedCell && (
        <div
          data-testid="comparison-cell-detail"
          className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 text-sm"
        >
          <h4 className="font-semibold text-[var(--foreground)]">
            {entityById[selectedCell.entity_id]?.label ?? selectedCell.entity_id}
          </h4>
          <p className="mt-1 text-[var(--muted-foreground)] text-xs">
            {t("visual.comparisonMatrix.againstDimension", {
              defaultValue: "Dimension {{dimension}}",
              dimension: dimensionById[selectedCell.dimension_id]?.label ?? "",
            })}
          </p>
          <p className="mt-2 text-[var(--foreground)]">{selectedCell.value}</p>
          {isConflict(selectedCell) ? (
            <div className="mt-3 border-t border-[var(--border)] pt-2 text-xs text-[var(--muted-foreground)]">
              <p className="font-medium text-[var(--foreground)]">
                {t("visual.comparisonMatrix.conflictingValues", {
                  defaultValue: "Conflicting values reported by the sources",
                })}
              </p>
              {selectedCell.values.map((entry, index) => (
                <div key={index} className="mt-2">
                  <p className="text-[var(--foreground)]">{entry.value}</p>
                  {entry.citation && (
                    <p className="text-xs text-[var(--muted-foreground)]">
                      {entry.citation.document_title}
                      {entry.citation.page ? ` — p.${entry.citation.page}` : ""}
                      {entry.citation.section_title
                        ? ` — ${entry.citation.section_title}`
                        : ""}
                    </p>
                  )}
                </div>
              ))}
            </div>
          ) : selectedCell.citation && (
            <div className="mt-3 border-t border-[var(--border)] pt-2 text-xs text-[var(--muted-foreground)]">
              <p className="font-medium text-[var(--foreground)]">
                {t("visual.comparisonMatrix.supportingCitation", {
                  defaultValue: "Supporting citation",
                })}
              </p>
              <p>
                {selectedCell.citation.document_title}
                {selectedCell.citation.page ? ` — p.${selectedCell.citation.page}` : ""}
                {selectedCell.citation.section_title
                  ? ` — ${selectedCell.citation.section_title}`
                  : ""}
              </p>
            </div>
          )}
          {!isConflict(selectedCell) && !selectedCell.citation && (
            <p className="mt-3 text-xs text-[var(--muted-foreground)]">
              {t("visual.comparisonMatrix.noCitation", {
                defaultValue: "No supporting citation",
              })}
            </p>
          )}
          {onPracticeStart && (
            <button
              type="button"
              onClick={() => {
                onPracticeStart(selectedCell.entity_id, "entity");
                setSelected(null);
              }}
              className="mt-3 w-full rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-sm text-left hover:bg-[var(--muted)]/30"
            >
              {t("visual.comparisonMatrix.practiceThis", {
                defaultValue: "Practice this comparison",
              })}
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
