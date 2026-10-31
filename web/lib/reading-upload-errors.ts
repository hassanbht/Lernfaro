/**
 * Upload refusals, in the reader's language.
 *
 * The server answers a refused ingestion with `{code, message}`: the message is
 * an English sentence written for the log — and, before this module, it also
 * carried the extractor's own exception, which named a temporary file on the
 * server. The learner who chose the document read a path on a machine they do
 * not own, in a language they may not read.
 *
 * Two things follow, and both matter:
 *
 *  - the code is translated here, so `fa-IR`, `de` and `zh` say what happened
 *    in their own words rather than relaying English prose;
 *  - an unknown code gets a generic sentence instead of the server's text, so
 *    a future endpoint that forgets to classify cannot put internal detail on
 *    screen. The backend scrubs paths before serializing; this is the second
 *    reason a path cannot appear, not the only one.
 */

import { ReadingApiError } from "@/lib/reading-api";

type Translate = (key: string, options?: Record<string, unknown>) => string;

/** The codes the reading upload answers with, and what each means. */
const UPLOAD_ERROR_MESSAGE: Record<string, string> = {
  file_too_large: "This file is larger than the library accepts.",
  empty_file: "This file is empty, so there is nothing to read.",
  missing_filename: "This file has no name, so the library cannot store it.",
  unsupported_document: "The library cannot open files of this type.",
  not_a_document:
    "This file does not match its name — it is not a document the library can open.",
  corrupt_document: "This file could not be opened. It may be damaged or incomplete.",
  encrypted_document: "This file is password-protected, so its text cannot be read.",
  unreadable_document: "This file could not be read from the server.",
  no_readable_text:
    "No readable text was found in this file. A scanned document needs OCR before it can be read.",
  not_permitted: "Your account is not allowed to add materials to this library.",
  upgrade_conflict:
    "This edition has annotations the new version would invalidate. Export them before replacing it.",
  ingest_failed: "The library could not prepare this file. Nothing was added.",
};

/**
 * A location on the server, as it appears inside a message.
 *
 * Only a belt: the API scrubs paths before serializing, and every upload
 * refusal carries a code this module translates. This catches the remaining
 * case — a server that answers without a code — so an old backend cannot put a
 * path in front of a learner through code that is still ours.
 */
const LOOKS_LIKE_A_LOCATION =
  /(?:[A-Za-z]:[\\/]|\\\\[\w.$-]+[\\/]|(?:^|[\s'"([{<])\/(?:[\w.@+~-]+\/)+)/;

/**
 * What to show the learner for a failed upload.
 *
 * A coded `ReadingApiError` is phrased from its code — never from its message,
 * which is server prose written for the log. A refusal with no code (a
 * non-upload operation such as creating a collection, or a server that predates
 * the codes) keeps its message unless that message looks like a location.
 * Anything else is a client-side refusal written here, in the browser.
 */
export function uploadErrorMessage(error: unknown, t: Translate): string {
  if (error instanceof ReadingApiError) {
    if (error.code) {
      const known = UPLOAD_ERROR_MESSAGE[error.code];
      return t(known ?? UPLOAD_ERROR_MESSAGE.ingest_failed);
    }
    if (!error.message || LOOKS_LIKE_A_LOCATION.test(error.message)) {
      return t(UPLOAD_ERROR_MESSAGE.ingest_failed);
    }
    return error.message;
  }
  if (error instanceof Error && error.message) return error.message;
  return t(UPLOAD_ERROR_MESSAGE.ingest_failed);
}

/** The codes this module has wording for — exported for the test to assert on. */
export const KNOWN_UPLOAD_ERROR_CODES = Object.keys(UPLOAD_ERROR_MESSAGE);
