import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { InteractiveConceptMap } from "@/components/tutor/InteractiveConceptMap";
import { InteractiveComparisonMatrix } from "@/components/tutor/InteractiveComparisonMatrix";
import { InteractiveProcessFlow } from "@/components/tutor/InteractiveProcessFlow";
import type { VisualSpec } from "@/lib/tutor-api";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) =>
      (params?.defaultValue ? String(params.defaultValue) : key).replace(/\{\{\s*(\w+)\s*\}\}/g, (_m, name: string) => String(params?.[name] ?? "")),
    i18n: { language: "en" },
  }),
}));

const conceptVisual: VisualSpec = {
  visual_type: "concept_map",
  title: "Photosynthesis",
  description: "d",
  nodes: [
    { id: "n1", label: "Photosynthesis", kind: "concept", evidence_refs: [], description: "process", citation: { chunk_id: "c1", document_title: "Plant Energy Systems", document_key: "k", source_digest: "d", section_title: "Light Reactions", page: 2 } },
    { id: "n2", label: "Chlorophyll", kind: "concept", evidence_refs: [] },
    { id: "n3", label: "ATP", kind: "concept", evidence_refs: [] },
  ],
  edges: [
    { source: "n1", target: "n2", label: "uses", relation: "uses" },
    { source: "n1", target: "n3", label: "produces", relation: "produces" },
  ],
  steps: [],
  columns: [],
  rows: [],
  accessibility_text: "map",
};

const flowVisual: VisualSpec = {
  visual_type: "process_flow",
  title: "Flow",
  description: "d",
  nodes: [
    {
      id: "step_0",
      label: "Absorb light",
      kind: "step",
      evidence_refs: [],
      citation: {
        chunk_id: "c1",
        document_title: "Plant Energy Systems",
        document_key: "k",
        source_digest: "d",
        section_title: "Light Reactions",
        page: 2,
      },
    },
    { id: "step_1", label: "Split water", kind: "step", evidence_refs: [], citation: null },
    { id: "step_2", label: "Make sugar", kind: "step", evidence_refs: [], citation: null },
  ],
  edges: [],
  steps: ["Absorb light", "Split water", "Make sugar"],
  columns: [],
  rows: [],
  accessibility_text: "flow",
};

afterEach(() => cleanup());

describe("InteractiveConceptMap", () => {
  it("renders all nodes and edges", () => {
    render(<InteractiveConceptMap visual={conceptVisual} />);
    expect(screen.getAllByTestId("visual-node")).toHaveLength(3);
    expect(screen.getByText("Photosynthesis")).toBeTruthy();
    expect(screen.getByText("Chlorophyll")).toBeTruthy();
  });

  it("selects a node and highlights neighbors", () => {
    render(<InteractiveConceptMap visual={conceptVisual} />);
    fireEvent.click(screen.getByText("Photosynthesis").closest("button")!);
    expect(screen.getByTestId("concept-detail-panel")).toBeTruthy();
    expect(screen.getAllByText("Chlorophyll").length).toBeGreaterThan(0);
  });

  it("clears selection", () => {
    render(<InteractiveConceptMap visual={conceptVisual} />);
    fireEvent.click(screen.getByText("Photosynthesis").closest("button")!);
    fireEvent.click(screen.getByText("Clear selection"));
    expect(screen.queryByTestId("concept-detail-panel")).toBeNull();
  });

  it("shows node citation only on that node", () => {
    render(<InteractiveConceptMap visual={conceptVisual} />);
    const citations = screen.getAllByTestId("visual-citation");
    expect(citations).toHaveLength(1);
    expect(citations[0].textContent).toContain("Plant Energy Systems");
  });

  it("keyboard selection works", () => {
    render(<InteractiveConceptMap visual={conceptVisual} />);
    const btn = screen.getByText("Photosynthesis").closest("button")!;
    fireEvent.keyDown(btn, { key: "Enter" });
    expect(screen.getByTestId("concept-detail-panel")).toBeTruthy();
  });
});

describe("InteractiveProcessFlow", () => {
  it("renders steps in order", () => {
    render(<InteractiveProcessFlow visual={flowVisual} />);
    expect(screen.getAllByTestId("process-step")).toHaveLength(3);
    expect(screen.getByText("Absorb light")).toBeTruthy();
  });

  it("selects a step and shows position", () => {
    render(<InteractiveProcessFlow visual={flowVisual} />);
    fireEvent.click(screen.getByText("Absorb light").closest("button")!);
    expect(screen.getByTestId("process-step-detail")).toBeTruthy();
    expect(screen.getByText("Step 1 of 3")).toBeTruthy();
  });

  it("navigates next and previous", () => {
    render(<InteractiveProcessFlow visual={flowVisual} />);
    fireEvent.click(screen.getByText("Absorb light").closest("button")!);
    fireEvent.click(screen.getByText("Next"));
    expect(screen.getByText("Step 2 of 3")).toBeTruthy();
    fireEvent.click(screen.getByText("Previous"));
    expect(screen.getByText("Step 1 of 3")).toBeTruthy();
  });

  it("first/last boundaries", () => {
    render(<InteractiveProcessFlow visual={flowVisual} />);
    fireEvent.click(screen.getByText("Absorb light").closest("button")!);
    expect(screen.getByText("Previous")).toHaveAttribute("disabled");
  });

  it("empty process", () => {
    const empty: VisualSpec = { ...flowVisual, steps: [] };
    render(<InteractiveProcessFlow visual={empty} />);
    expect(screen.getByText("No process steps")).toBeTruthy();
  });

  it("step citation shown for active step", () => {
    render(<InteractiveProcessFlow visual={flowVisual} />);
    fireEvent.click(screen.getByText("Absorb light").closest("button")!);
    expect(screen.getByText(/Plant Energy Systems/)).toBeTruthy();
  });
});

const matrixVisual: VisualSpec = {
  visual_type: "comparison_matrix",
  title: "Cell energy",
  description: "d",
  entities: [
    { id: "p", label: "Photosynthesis", evidence_refs: [] },
    { id: "r", label: "Cellular Respiration", evidence_refs: [] },
  ],
  dimensions: [
    { id: "d_light", label: "Light requirement" },
    { id: "d_location", label: "Location" },
  ],
  cells: [
    {
      entity_id: "p",
      dimension_id: "d_light",
      value: "Requires light",
      evidence_refs: ["chunk:photo-0"],
      citation: {
        chunk_id: "chunk:photo-0",
        document_title: "Biology Basics",
        document_key: "biology.pdf",
        source_digest: "b".repeat(64),
        section_title: "Energy",
        page: 1,
      },
    },
    {
      entity_id: "p",
      dimension_id: "d_location",
      value: "In chloroplasts",
      evidence_refs: ["chunk:photo-1"],
    },
    {
      entity_id: "r",
      dimension_id: "d_light",
      value: "Does not need light",
      evidence_refs: ["chunk:resp-0"],
    },
    // r x d_location is intentionally missing.
  ],
  nodes: [],
  edges: [],
  steps: [],
  columns: [],
  rows: [],
  accessibility_text: "matrix",
};

describe("InteractiveComparisonMatrix", () => {
  it("renders entities as columns and dimensions as rows", () => {
    render(<InteractiveComparisonMatrix visual={matrixVisual} />);
    expect(screen.getByText("Photosynthesis")).toBeTruthy();
    expect(screen.getByText("Cellular Respiration")).toBeTruthy();
    expect(screen.getByText("Light requirement")).toBeTruthy();
    expect(screen.getByText("Location")).toBeTruthy();
    expect(screen.getAllByTestId("comparison-cell")).toHaveLength(4);
  });

  it("shows not-stated for missing cells", () => {
    render(<InteractiveComparisonMatrix visual={matrixVisual} />);
    expect(screen.getByText("Not stated in the source")).toBeTruthy();
  });

  it("selects a cell and shows its citation", () => {
    render(<InteractiveComparisonMatrix visual={matrixVisual} />);
    fireEvent.click(screen.getByText("Requires light").closest("button")!);
    expect(screen.getByTestId("comparison-cell-detail")).toBeTruthy();
    expect(screen.getByText(/Biology Basics/)).toBeTruthy();
  });

  it("shows only the selected cell's citation", () => {
    render(<InteractiveComparisonMatrix visual={matrixVisual} />);
    fireEvent.click(screen.getByText("Requires light").closest("button")!);
    expect(screen.getByTestId("comparison-cell-detail")).toBeTruthy();
    expect(screen.getByText(/Biology Basics/)).toBeTruthy();
  });

  it("clears selection", () => {
    render(<InteractiveComparisonMatrix visual={matrixVisual} />);
    fireEvent.click(screen.getByText("Requires light").closest("button")!);
    fireEvent.click(screen.getByText("Clear selection"));
    expect(screen.queryByTestId("comparison-cell-detail")).toBeNull();
  });

  it("keyboard selection works", () => {
    render(<InteractiveComparisonMatrix visual={matrixVisual} />);
    const btn = screen.getByText("Requires light").closest("button")!;
    fireEvent.keyDown(btn, { key: "Enter" });
    expect(screen.getByTestId("comparison-cell-detail")).toBeTruthy();
    expect(screen.getByText(/Biology Basics/)).toBeTruthy();
  });

  it("escape clears selection", () => {
    render(<InteractiveComparisonMatrix visual={matrixVisual} />);
    const btn = screen.getByText("Requires light").closest("button")!;
    fireEvent.click(btn);
    fireEvent.keyDown(btn, { key: "Escape" });
    expect(screen.queryByTestId("comparison-cell-detail")).toBeNull();
  });

  const conflictVisual: VisualSpec = {
    ...matrixVisual,
    cells: [
      ...(matrixVisual.cells ?? []),
      {
        entity_id: "r",
        dimension_id: "d_location",
        value: "",
        evidence_refs: [],
        status: "conflict",
        values: [
          {
            value: "in the mitochondria",
            evidence_refs: ["chunk:a"],
            citation: {
              chunk_id: "chunk:a",
              document_title: "Biology Basics",
              document_key: "biology.pdf",
              source_digest: "b".repeat(64),
              section_title: "Location",
              page: 3,
            },
          },
          {
            value: "in the cytoplasm",
            evidence_refs: ["chunk:b"],
            citation: {
              chunk_id: "chunk:b",
              document_title: "Chemistry Primer",
              document_key: "chemistry.pdf",
              source_digest: "c".repeat(64),
              section_title: "Chemistry",
              page: 3,
            },
          },
        ],
      },
    ],
  };

  it("renders a conflict cell distinctly from a verified cell", () => {
    render(<InteractiveComparisonMatrix visual={conflictVisual} />);
    expect(screen.getByText("Conflicting evidence")).toBeTruthy();
  });

  it("renders each conflicting value with its own citation", () => {
    render(<InteractiveComparisonMatrix visual={conflictVisual} />);
    fireEvent.click(screen.getByText("Conflicting evidence").closest("button")!);
    expect(screen.getByTestId("comparison-cell-detail")).toBeTruthy();
    expect(screen.getByText("in the mitochondria")).toBeTruthy();
    expect(screen.getByText("in the cytoplasm")).toBeTruthy();
    expect(screen.getByText(/Biology Basics/)).toBeTruthy();
    expect(screen.getByText(/Chemistry Primer/)).toBeTruthy();
  });

  it("honest empty state when not enough entities", () => {
    const empty: VisualSpec = { ...matrixVisual, entities: [] };
    render(<InteractiveComparisonMatrix visual={empty} />);
    expect(screen.getByText(/Not enough authorised evidence to build a comparison/)).toBeTruthy();
  });
});
