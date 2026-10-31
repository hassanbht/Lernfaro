import katex from "katex";
import { raw } from "hast-util-raw";

/**
 * Render `$…$` and `$$…$$` spans that survived the Markdown parse.
 *
 * `remark-math@3` and `rehype-katex@1` are pinned in `package.json`, but the
 * Markdown pipeline is `react-markdown@10` / unified 11 / micromark 4. The old
 * extension declares its syntax for micromark 1, so it silently contributes
 * nothing: the paragraph stays one `text` node, rehype-katex finds no math node
 * to visit, and the reader gets the raw `$…$` source (this is what produced
 * eight failing render tests, and raw formulas in the tutor's trace bubbles).
 *
 * This plugin closes that gap without touching the dependency tree: it walks
 * the hast text nodes the parser *did* produce, splits them on math delimiters,
 * and renders each span with the installed `katex` build. KaTeX output is
 * trusted markup generated here, so it is turned into real hast elements with
 * `hast-util-raw` — the document's own HTML is untouched (`rehype-raw` still
 * decides that separately).
 *
 * Delimiter rules mirror remark-math's tight inline rule: the opening `$` may
 * not be escaped or followed by whitespace, the closing `$` may not be escaped
 * or preceded by whitespace, and an empty span is left as text. `$$…$$` is a
 * display block. Text inside `code`/`pre` is never treated as math.
 */

type HastNode = {
  type: string;
  value?: string;
  tagName?: string;
  children?: HastNode[];
  properties?: Record<string, unknown>;
};

type Piece = { math: false; value: string } | { math: true; value: string; display: boolean };

const isEscaped = (source: string, index: number): boolean => {
  let backslashes = 0;
  for (let i = index - 1; i >= 0 && source[i] === "\\"; i -= 1) backslashes += 1;
  return backslashes % 2 === 1;
};

/** Split one text value into literal text and math spans. */
export function splitMathSpans(value: string): Piece[] {
  const pieces: Piece[] = [];
  let literal = "";
  let i = 0;

  while (i < value.length) {
    if (value[i] !== "$" || isEscaped(value, i)) {
      literal += value[i];
      i += 1;
      continue;
    }

    const display = value[i + 1] === "$";
    const open = display ? 2 : 1;
    const bodyStart = i + open;

    // `$$` must close with `$$`; `$` must close with `$` (and not with the first
    // half of a `$$` pair).
    let close = -1;
    for (let j = bodyStart; j < value.length; j += 1) {
      if (value[j] !== "$" || isEscaped(value, j)) continue;
      if (display) {
        if (value[j + 1] === "$") {
          close = j;
          break;
        }
        continue;
      }
      if (value[j + 1] === "$") continue;
      close = j;
      break;
    }

    const body = close >= 0 ? value.slice(bodyStart, close) : "";
    const tight = body.length > 0 && !/^\s/.test(body) && !/\s$/.test(body);
    // A `$` followed by a digit that never closes is almost always currency; the
    // tight rule already rejects "$5 and $10", this keeps the intent explicit.
    if (close < 0 || !tight) {
      literal += value[i];
      i += 1;
      continue;
    }

    if (literal) {
      pieces.push({ math: false, value: literal });
      literal = "";
    }
    pieces.push({ math: true, value: body, display });
    i = close + open;
  }

  if (literal) pieces.push({ math: false, value: literal });
  return pieces;
}

function renderMath(tex: string, display: boolean): HastNode[] {
  const html = katex.renderToString(tex, {
    displayMode: display,
    throwOnError: false,
    strict: false,
    output: "htmlAndMathml",
  });
  const parsed = raw({
    type: "root",
    children: [{ type: "raw", value: html }],
  } as never) as { children: HastNode[] };
  return parsed.children;
}

/**
 * The rehype plugin itself. Runs after `rehype-katex`, which contributes nothing
 * with the pinned versions, and is a no-op when the content has no math.
 */
const CODE_LIKE = /^(code|pre|script|style)$/;

/** Replace math spans in one parent's text children, in place. */
function renderChildren(parent: HastNode): void {
  const children = parent.children;
  if (!children) return;

  for (let index = 0; index < children.length; index += 1) {
    const child = children[index];
    if (child.type !== "text") {
      if (!(child.type === "element" && CODE_LIKE.test(child.tagName ?? ""))) {
        renderChildren(child);
      }
      continue;
    }
    if (!child.value?.includes("$")) continue;

    const pieces = splitMathSpans(child.value);
    if (!pieces.some((piece) => piece.math)) continue;

    const replacement: HastNode[] = pieces.flatMap((piece) =>
      piece.math ? renderMath(piece.value, piece.display) : [{ type: "text", value: piece.value }],
    );
    children.splice(index, 1, ...replacement);
    // Skip past the nodes just inserted, so their text is not re-scanned.
    index += replacement.length - 1;
  }
}

export default function rehypeKatexMath() {
  return (tree: HastNode) => {
    renderChildren(tree);
  };
}
