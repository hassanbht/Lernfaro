import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { VisualRenderer } from "@/components/tutor/VisualRenderer";
import type { VisualSpec } from "@/lib/tutor-api";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) =>
      (params?.defaultValue ? String(params.defaultValue) : key).replace(
        /\{\{\s*(\w+)\s*\}\}/g,
        (_m, name: string) => String(params?.[name] ?? ""),
      ),
    i18n: { language: "en" },
  }),
}));

/**
 * A sanitized capture of a genuine `POST /api/tutor/visual` response for the
 * Phase 4.40 live course (one module, one objective, one concept). The shape is
 * what the backend actually returned — not a guess at the TypeScript type — so a
 * change that breaks the contract breaks these tests.
 */
const backendConceptMap: VisualSpec = {
  visual_type: "concept_map",
  title: "Explain what page 1 states about Photosynthesis converts light energy into chemical energy in plants.",
  description: "Concept relationships from the published course.",
  nodes: [
    {
      id: "c1",
      label: "Photosynthesis converts light energy into chemical energy in plants",
      kind: "concept",
      evidence_refs: ["8b0f1c0d5d0a4d0c9c0b7a1e2f3d4c5b"],
      citation: {
        chunk_id: "8b0f1c0d5d0a4d0c9c0b7a1e2f3d4c5b",
        document_title: "photosynthesis.pdf",
        document_key: "photosynthesis.pdf",
        source_digest: "a".repeat(64),
        section_title: "Photosynthesis converts light energy into chemical energy",
        page: 1,
      },
    },
  ],
  edges: [],
  steps: [],
  columns: [],
  rows: [],
  entities: [],
  dimensions: [],
  cells: [],
  accessibility_text: "Concept map with 1 concepts and 0 relationships.",
};

afterEach(() => cleanup());

describe("VisualRenderer contract", () => {
  it("renders the backend's own concept map with its stable concept ids", () => {
    render(<VisualRenderer visual={backendConceptMap} />);
    const nodes = screen.getAllByTestId("visual-node");
    expect(nodes).toHaveLength(1);
    expect(nodes[0].getAttribute("data-node-id")).toBe("c1");
    expect(screen.getAllByText(/Photosynthesis converts light energy/).length).toBeGreaterThan(0);
    expect(screen.getByTestId("visual-citation").getAttribute("data-chunk-id")).toBe(
      "8b0f1c0d5d0a4d0c9c0b7a1e2f3d4c5b",
    );
  });

  it("never renders source text: a node carries a citation identity, not a passage", () => {
    const { container } = render(<VisualRenderer visual={backendConceptMap} />);
    expect(container.textContent).not.toMatch(/absorb/i);
    expect(container.textContent).toContain("photosynthesis.pdf");
  });

  it("dispatches a process flow to the step renderer", () => {
    const flow: VisualSpec = {
      ...backendConceptMap,
      visual_type: "process_flow",
      nodes: [
        { id: "step_0", label: "Absorb light", kind: "step", evidence_refs: [] },
        { id: "step_1", label: "Split water", kind: "step", evidence_refs: [] },
      ],
      steps: ["Absorb light", "Split water"],
      edges: [{ source: "step_0", target: "step_1", label: "", relation: "next" }],
    };
    render(<VisualRenderer visual={flow} />);
    expect(screen.getAllByTestId("process-step")).toHaveLength(2);
    expect(screen.queryAllByTestId("visual-node")).toHaveLength(0);
  });

  it("dispatches a comparison matrix to the matrix renderer", () => {
    const matrix: VisualSpec = {
      ...backendConceptMap,
      visual_type: "comparison_matrix",
      nodes: [],
      entities: [
        { id: "c1", label: "Photosynthesis", evidence_refs: [] },
        { id: "c2", label: "Respiration", evidence_refs: [] },
      ],
      dimensions: [{ id: "d1", label: "Light" }],
      cells: [
        { entity_id: "c1", dimension_id: "d1", value: "Needs light", evidence_refs: [] },
        { entity_id: "c2", dimension_id: "d1", value: "No light", evidence_refs: [] },
      ],
    };
    render(<VisualRenderer visual={matrix} />);
    expect(screen.getAllByTestId("comparison-cell")).toHaveLength(2);
    expect(screen.queryAllByTestId("visual-node")).toHaveLength(0);
  });

  it("says so instead of drawing an empty map for an unsupported visual type", () => {
    const unsupported: VisualSpec = { ...backendConceptMap, visual_type: "chart" };
    render(<VisualRenderer visual={unsupported} />);
    expect(screen.getByTestId("visual-unsupported")).toBeTruthy();
    expect(screen.queryAllByTestId("visual-node")).toHaveLength(0);
  });

  it("shows an honest empty map when the objective owns no concepts", () => {
    const empty: VisualSpec = { ...backendConceptMap, nodes: [], edges: [] };
    render(<VisualRenderer visual={empty} />);
    expect(screen.queryAllByTestId("visual-node")).toHaveLength(0);
    // Nothing is invented to fill the space, and the accessibility text is kept.
    expect(screen.getByTestId("visual-accessibility").textContent).toContain("Concept map");
  });

  it("selects a node through its own control and exposes the practice action", () => {
    const onPracticeStart = vi.fn();
    render(
      <VisualRenderer visual={backendConceptMap} onPracticeStart={onPracticeStart} />,
    );
    const node = screen.getAllByTestId("visual-node")[0];
    const control = node.querySelector("button")!;
    expect(control.getAttribute("aria-label")).toBe(backendConceptMap.nodes[0].label);
    fireEvent.click(control);
    expect(screen.getByTestId("concept-detail-panel")).toBeTruthy();
    fireEvent.click(screen.getByText("Practice this concept"));
    expect(onPracticeStart).toHaveBeenCalledWith("c1", "concept");
  });
});
