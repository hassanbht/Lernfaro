import { browserStorage } from "@/shared/storage";

/**
 * Hand a selected Notebook passage to Adaptive Practice's draft review.
 *
 * Only the page and block ids travel in the URL; the selected text stays in
 * this tab's session storage so it never lands in history, logs or referrers.
 * Neither is trusted: the server resolves the block and its source itself.
 */

const FOCUS_KEY = "deeptutor.practice.draft-focus";
const MAX_FOCUS = 1000;

export function draftQuestionsHref(docId: string, blockId: string): string {
  const query = new URLSearchParams({ draft: "notebook", doc: docId, block: blockId });
  return `/learning/adaptive-practice?${query.toString()}`;
}

export function stashDraftFocus(docId: string, blockId: string, focus: string): void {
  browserStorage.writeRaw(
    "session",
    FOCUS_KEY,
    JSON.stringify({ docId, blockId, focus: focus.slice(0, MAX_FOCUS) }),
  );
}

/**
 * The stashed passage for exactly this block. Reading does not remove it, so a
 * re-run effect (React StrictMode) sees the same value; call
 * {@link clearDraftFocus} when the draft panel closes.
 */
export function readDraftFocus(docId: string, blockId: string): string {
  const raw = browserStorage.readRaw("session", FOCUS_KEY);
  if (!raw) return "";
  try {
    const value = JSON.parse(raw) as { docId?: string; blockId?: string; focus?: string };
    return value.docId === docId && value.blockId === blockId && typeof value.focus === "string"
      ? value.focus.slice(0, MAX_FOCUS)
      : "";
  } catch {
    return "";
  }
}

export function clearDraftFocus(): void {
  browserStorage.removeRaw("session", FOCUS_KEY);
}
