import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  DRAFT_LANGUAGES,
  canApprove,
  defaultDraftLanguage,
  disabledReasonKey,
  draftDirection,
  draftErrorKey,
  draftStatusKey,
  newRequestId,
  parsePages,
} from "../lib/question-draft-display";
import { draftQuestionsHref } from "../lib/question-draft-handoff";

test("page selections are parsed, de-duplicated and bounded", () => {
  assert.deepEqual(parsePages("2-3", 3), [2, 3]);
  assert.deepEqual(parsePages("3, 1 1", 3), [1, 3]);
  assert.equal(parsePages("1-4", 3), null);
  assert.equal(parsePages("1,2,3,4", 3), null);
  assert.equal(parsePages("0", 3), null);
  assert.equal(parsePages("3-1", 3), null);
  assert.equal(parsePages("two", 3), null);
  assert.equal(parsePages("", 3), null);
});

test("draft text direction follows the draft language, not the interface", () => {
  assert.equal(draftDirection("fa-IR"), "rtl");
  for (const language of DRAFT_LANGUAGES.filter((lang) => lang !== "fa-IR"))
    assert.equal(draftDirection(language), "ltr", language);
});

test("the default draft language follows the interface when the generator supports it", () => {
  const all = [...DRAFT_LANGUAGES];
  assert.equal(defaultDraftLanguage("fa-IR", all), "fa-IR");
  assert.equal(defaultDraftLanguage("de-AT", all), "de-AT");
  assert.equal(defaultDraftLanguage("de-CH", all), "de");
  assert.equal(defaultDraftLanguage("fa-IR", ["en", "de"]), "en");
  assert.equal(defaultDraftLanguage("fa-IR", ["de"]), "de");
});

test("unknown codes fall back to neutral sentences, never identifiers", () => {
  assert.equal(draftErrorKey("brand_new_code"), "Something went wrong. Please try again.");
  assert.match(disabledReasonKey("brand_new_reason"), /write questions yourself/);
  assert.match(draftErrorKey("hint_reveals_answer"), /must not contain the answer/);
});

test("request ids satisfy the server's idempotency-key pattern and differ", () => {
  const first = newRequestId();
  assert.match(first, /^[A-Za-z0-9_-]{8,64}$/);
  assert.notEqual(first, newRequestId());
});

test("only a saved, open draft can be approved", () => {
  assert.equal(canApprove({ status: "needs_review" }, false), true);
  assert.equal(canApprove({ status: "needs_review" }, true), false);
  assert.equal(canApprove({ status: "stale_source" }, false), false);
  assert.equal(canApprove({ status: "rejected" }, false), false);
});

test("the Notebook hands over ids only; the passage never enters the URL", () => {
  const href = draftQuestionsHref("abcdef0123456789", "block-1");
  assert.equal(
    href,
    "/learning/adaptive-practice?draft=notebook&doc=abcdef0123456789&block=block-1",
  );
  const workspace = fs.readFileSync(
    path.join(process.cwd(), "features/notes/components/NoteWorkspace.tsx"),
    "utf8",
  );
  assert.match(workspace, /stashDraftFocus\(docId, blockId, quote \?\? ''\)/);
  assert.match(workspace, /router\.push\(draftQuestionsHref\(docId, blockId\)\)/);
  // Embedded (side-panel) notebooks do not navigate away mid-conversation.
  assert.match(workspace, /onDraftQuestions=\{\s*embedded\s*\?\s*undefined/);
  const editor = fs.readFileSync(
    path.join(process.cwd(), "features/notes/components/NoteEditor.tsx"),
    "utf8",
  );
  assert.match(editor, /latest\.current\.onDraftQuestions &&/);
  assert.match(editor, /t\('Create practice questions'\)/);
});

test("limit, provider and expiry codes have their own sentences", () => {
  assert.match(draftErrorKey("rate_limited"), /drafting limit/);
  assert.match(draftErrorKey("generation_in_progress"), /still running/);
  assert.match(draftErrorKey("draft_expired"), /expired without review/);
  assert.match(draftErrorKey("provider_not_permitted"), /no generation provider has been approved/);
  assert.match(draftErrorKey("approved_model_mismatch"), /not the one approved/);
  assert.equal(draftStatusKey("expired"), "Expired");
  assert.equal(canApprove({ status: "expired" }, false), false);
});
