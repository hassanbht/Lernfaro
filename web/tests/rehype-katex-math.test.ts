import test from "node:test";
import assert from "node:assert/strict";

import rehypeKatexMath, { splitMathSpans } from "@/lib/rehype-katex-math";

type Node = {
  type: string;
  value?: string;
  tagName?: string;
  children?: Node[];
  properties?: Record<string, unknown>;
};

const collectText = (node: Node): string =>
  node.type === "text"
    ? (node.value ?? "")
    : (node.children ?? []).map(collectText).join("");

const findElements = (node: Node, predicate: (n: Node) => boolean): Node[] => {
  const found: Node[] = [];
  const walk = (n: Node) => {
    if (n.type === "element" && predicate(n)) found.push(n);
    for (const child of n.children ?? []) walk(child);
  };
  walk(node);
  return found;
};

const run = (tree: Node): Node => {
  rehypeKatexMath()(tree as never);
  return tree;
};

const paragraph = (value: string): Node => ({
  type: "root",
  children: [{ type: "element", tagName: "p", children: [{ type: "text", value }] }],
});

test("splits an inline formula out of its sentence", () => {
  const pieces = splitMathSpans("函数 $f(x)$ 在 $x=2$ 处取值");
  assert.deepEqual(
    pieces.map((piece) => (piece.math ? `math:${piece.value}` : `text:${piece.value}`)),
    ["text:函数 ", "math:f(x)", "text: 在 ", "math:x=2", "text: 处取值"],
  );
});

test("reads $$…$$ as a display formula even when it contains a lone $", () => {
  const pieces = splitMathSpans("前 $$a$b$$ 后");
  assert.equal(pieces.length, 3);
  assert.deepEqual(pieces[1], { math: true, value: "a$b", display: true });
});

test("leaves currency and escaped dollars as text", () => {
  for (const value of ["价格 $5 和 $10", "价格 \\$5 与 \\$10", "cost $5"]) {
    const pieces = splitMathSpans(value);
    assert.equal(
      pieces.some((piece) => piece.math),
      false,
      `${value} must stay literal`,
    );
  }
});

test("does not treat a spaced span as math", () => {
  const pieces = splitMathSpans("$ x $");
  assert.equal(pieces.some((piece) => piece.math), false);
});

test("renders a formula the parser left as plain text into KaTeX markup", () => {
  const tree = run(paragraph("假设 $f(x)$ 在 $x=2$ 处"));
  const spans = findElements(tree, (n) => {
    const className = n.properties?.className;
    return Array.isArray(className) && className.includes("katex");
  });
  assert.equal(spans.length, 2);
  // The rendered markup must be real elements, not raw text the reader sees.
  assert.equal(collectText(tree).includes("$f(x)$"), false);
  assert.ok(collectText(tree).includes("x"));
});

test("keeps a formula inside a code span as source", () => {
  const tree: Node = {
    type: "root",
    children: [
      {
        type: "element",
        tagName: "p",
        children: [
          {
            type: "element",
            tagName: "code",
            children: [{ type: "text", value: "$x^2$" }],
          },
        ],
      },
    ],
  };
  run(tree);
  assert.equal(findElements(tree, (n) => n.tagName === "span").length, 0);
  assert.equal(collectText(tree), "$x^2$");
});

test("is a no-op when the content has no dollar signs", () => {
  const tree = run(paragraph("没有任何公式"));
  assert.equal(findElements(tree, (n) => n.tagName === "span").length, 0);
  assert.equal(collectText(tree), "没有任何公式");
});
