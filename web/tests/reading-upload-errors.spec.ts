import { describe, expect, it } from "vitest";

import { ReadingApiError } from "@/lib/reading-api";
import {
  KNOWN_UPLOAD_ERROR_CODES,
  uploadErrorMessage,
} from "@/lib/reading-upload-errors";
import enApp from "@/locales/en/app.json";

/**
 * What a refused ingestion is allowed to say.
 *
 * The server once answered a damaged PDF with the extractor's own exception,
 * which named the temporary file it had written. The code is the contract now,
 * so these cases pin three things: a known code is translated, an unknown code
 * does not fall back to server prose, and a message that still names a location
 * cannot reach the learner through this path.
 */

const t = (key: string) => (enApp as Record<string, string>)[key] ?? key;

const english = (key: string): string => (enApp as Record<string, string>)[key];

describe("upload error copy", () => {
  it("translates a classified refusal instead of relaying the server sentence", () => {
    const error = new ReadingApiError(
      "chapter.pdf: failed to read PDF (Failed to open file '/tmp/dt-reading-9f1c0d7e/chapter.pdf')",
      400,
      "corrupt_document"
    );

    const message = uploadErrorMessage(error, t);

    expect(message).toBe(
      "This file could not be opened. It may be damaged or incomplete."
    );
    expect(message).not.toMatch(/tmp|dt-reading|failed to read PDF/);
  });

  it("answers a code it has no wording for with the generic sentence", () => {
    const error = new ReadingApiError("internal staging failure", 400, "brand_new_code");

    const message = uploadErrorMessage(error, t);

    expect(message).toBe("The library could not prepare this file. Nothing was added.");
    expect(message).not.toContain("internal staging failure");
  });

  it("refuses to show an uncoded message that names a location", () => {
    for (const path of [
      "could not read C:\\Users\\ana\\AppData\\Local\\Temp\\dt-reading-9f1c0d7e\\a.pdf",
      "could not read \\\\fileserver\\share\\a.pdf",
      "could not read /tmp/dt-reading-9f1c0d7e/a.pdf",
    ]) {
      const message = uploadErrorMessage(new ReadingApiError(path, 500), t);
      expect(message).toBe("The library could not prepare this file. Nothing was added.");
      expect(message).not.toContain("dt-reading");
    }
  });

  it("keeps a useful sentence when the refusal names no location", () => {
    // A non-upload operation such as creating a collection: its message is the
    // explanation, and the backend has already scrubbed it.
    const error = new ReadingApiError("workspace w_1 not found", 404);

    expect(uploadErrorMessage(error, t)).toBe("workspace w_1 not found");
  });

  it("keeps a client-side refusal, which never came from the server", () => {
    const message = uploadErrorMessage(
      new Error("This attachment is no longer available to add to the library."),
      t
    );

    expect(message).toBe("This attachment is no longer available to add to the library.");
  });

  it("falls back for a thrown value that is not an Error", () => {
    expect(uploadErrorMessage("something odd", t)).toBe(
      "The library could not prepare this file. Nothing was added."
    );
  });

  it("has English wording for every code the server can send", () => {
    for (const code of KNOWN_UPLOAD_ERROR_CODES) {
      const error = new ReadingApiError("server prose", 400, code);
      const message = uploadErrorMessage(error, t);
      // A translated sentence, not the raw key and not the server's prose.
      expect(message).not.toBe(code);
      expect(message).not.toBe("server prose");
      expect(english(message)).toBeTruthy();
    }
  });
});
