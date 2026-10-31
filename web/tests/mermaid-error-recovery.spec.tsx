import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Mermaid } from "@/components/Mermaid";

const renderer = vi.hoisted(() => ({ render: vi.fn(), initialize: vi.fn() }));
// One stable translator object for the whole file. Returning a fresh `{ t }`
// from every `useTranslation()` call gave the component a new callback on each
// render, which re-ran its render effect (it lists `t` as a dependency) and
// produced a third, unscripted `mermaid.render` call that rejected — an
// intermittent failure with nothing wrong in the component.
const translation = vi.hoisted(() => ({ t: (value: string) => value }));
vi.mock("mermaid", () => ({ default: renderer }));
vi.mock("react-i18next", () => ({ useTranslation: () => translation }));

describe("Mermaid rendering recovery", () => {
  it("renders a corrected chart after a renderer error", async () => {
    const corrected = { svg: '<svg aria-label="corrected diagram"></svg>' };
    // The first attempt fails, every attempt after that succeeds. Pinning the
    // *second* call only made the test depend on how many times the component
    // happens to re-render the same chart (a theme subscription is one reason),
    // and a third call then failed to destructure `undefined`.
    renderer.render
      .mockReset()
      .mockRejectedValueOnce(new Error("Parse error"))
      .mockResolvedValue(corrected);
    const { rerender } = render(<Mermaid chart="flowchart TD; A[" />);
    await screen.findByText("Diagram rendering error", {}, { timeout: 2500 });
    rerender(<Mermaid chart="flowchart TD; A-->B" />);
    await waitFor(() => expect(renderer.render.mock.calls.length).toBeGreaterThan(1), {
      timeout: 2500,
    });
    // The second render resolves on a promise, so the SVG lands a microtask (and
    // a React commit) after the call count does. Asserting synchronously here
    // made the test fail under load without proving anything extra.
    expect(
      await screen.findByLabelText("corrected diagram", {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Diagram rendering error")).not.toBeInTheDocument();
  });
});
