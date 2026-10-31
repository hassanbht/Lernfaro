import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ActivityBody } from "@/components/chat/home/SessionActivityPanel";
import { resetSupportedFormatsCache } from "@/lib/attachment-promotion";
import type { SessionActivity } from "@/lib/session-activity";
import enApp from "@/locales/en/app.json";
import faApp from "@/locales/fa-IR/app.json";

/**
 * The persisted-attachment list's "Learn from this file" action.
 *
 * The list is the second place a learner meets a file they uploaded: the
 * conversation has already ended, the bytes live on the server, and the row is
 * one click from a preview. Promotion from here must not change any of that —
 * so the tests check that rendering the list creates nothing, that the action
 * fetches through the server's own attachment route, that a refusal is phrased
 * from its code rather than the extractor's sentence (which once carried a
 * temporary path), and that the row survives a failure so the action can be
 * retried.
 */

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, apiFetch: vi.fn() };
});

// The real error class comes through: the row decides what to show by whether
// a refusal carries a code, so the mock must not flatten its type.
vi.mock("@/lib/reading-api", async () => {
  const actual =
    await vi.importActual<typeof import("@/lib/reading-api")>("@/lib/reading-api");
  return { ...actual, getSupportedFormats: vi.fn(), uploadMaterial: vi.fn() };
});

const { apiFetch } = await import("@/lib/api");
const { getSupportedFormats, uploadMaterial, ReadingApiError } = await import(
  "@/lib/reading-api"
);

const FORMATS = {
  extensions: [".pdf", ".docx", ".md"],
  max_bytes: 50 * 1024 * 1024,
  raw_view_extensions: [".pdf"],
};

const STORED_URL = "/files/attachments/session-a/attachment-1/chapter.pdf";

function material(overrides: Record<string, unknown> = {}) {
  return {
    material_id: "m-1",
    filename: "chapter.pdf",
    unit: "page",
    unit_count: 4,
    mime: "application/pdf",
    title: "chapter",
    byte_size: 21,
    char_count: 120,
    created_at: 1,
    has_raw_view: true,
    render_mode: "pdf",
    extractor: "pdf",
    annotation_count: 0,
    outline: [],
    outline_text: "",
    unit_refs: [],
    ...overrides,
  };
}

function activityFor(filename: string, extra: Record<string, unknown> = {}): SessionActivity {
  return {
    tools: [],
    knowledgeBases: [],
    space: {
      historySessionIds: [],
      bookPageCount: 0,
      bookIds: [],
      bookPages: new Map(),
      notebookRecordCount: 0,
      notebookIds: [],
      questionEntryIds: [],
      personas: [],
      memoryKinds: [],
    },
    attachments: [
      {
        messageIndex: 0,
        attachment: {
          type: filename.endsWith(".png") ? "image" : "pdf",
          filename,
          url: STORED_URL,
          mime_type: filename.endsWith(".png") ? "image/png" : "application/pdf",
          ...extra,
        },
      },
    ],
    artifacts: [],
    isEmpty: false,
  };
}

async function mount(activity: SessionActivity, language: "en" | "fa-IR" = "en") {
  const i18n = createInstance();
  await i18n.init({
    resources: { en: { app: enApp }, "fa-IR": { app: faApp } },
    lng: language,
    fallbackLng: "en",
    defaultNS: "app",
    ns: ["app"],
    keySeparator: false,
    interpolation: { escapeValue: false },
    initImmediate: false,
  });
  return render(
    <I18nextProvider i18n={i18n}>
      <ActivityBody activity={activity} open onOpenAttachment={() => {}} />
    </I18nextProvider>
  );
}

beforeEach(() => {
  resetSupportedFormatsCache();
  vi.mocked(getSupportedFormats).mockResolvedValue(FORMATS);
  vi.mocked(uploadMaterial).mockResolvedValue(material() as never);
  vi.mocked(apiFetch).mockResolvedValue(
    new Response(new Blob(["%PDF-1.4 synthetic\n"], { type: "application/pdf" }), {
      status: 200,
    })
  );
});

describe("promoting a persisted attachment into the learning library", () => {
  it("lists the file and creates nothing until the learner asks", async () => {
    await mount(activityFor("chapter.pdf"));

    // The row and its tooltip both carry the name, which is the point: the
    // list says which file this is without opening it.
    await waitFor(() => expect(screen.getAllByText("chapter.pdf").length).toBeGreaterThan(0));
    expect(
      await screen.findByRole("button", { name: 'Add "chapter.pdf" to the learning library' })
    ).toBeEnabled();
    // Opening the conversation's activity list is not an import.
    expect(uploadMaterial).not.toHaveBeenCalled();
    expect(apiFetch).not.toHaveBeenCalled();
  });

  it("fetches the stored bytes through the server's attachment route", async () => {
    await mount(activityFor("chapter.pdf"));
    fireEvent.click(
      await screen.findByRole("button", { name: 'Add "chapter.pdf" to the learning library' })
    );

    await waitFor(() => expect(uploadMaterial).toHaveBeenCalledTimes(1));
    expect(vi.mocked(apiFetch).mock.calls[0][0]).toBe(STORED_URL);
    // The bytes came from the attachment route, never from anything the caller
    // supplied. jsdom's File stringifies a Blob part, so the assertions the
    // browser can make here are the name, the type, and the source URL.
    const file = vi.mocked(uploadMaterial).mock.calls[0][0] as File;
    expect(file.name).toBe("chapter.pdf");
    expect(file.type).toBe("application/pdf");

    expect(
      await screen.findByText(/Added to the library: chapter\.pdf/)
    ).toBeInTheDocument();
    expect(screen.getByText("Ready to read.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open library" }).getAttribute("href")).toContain(
      "/learning/reading/materials"
    );
    // The row is still a row: the attachment itself was never consumed.
    expect(screen.getAllByText("chapter.pdf").length).toBeGreaterThan(0);
  });

  it("cannot be made to upload twice by a double click", async () => {
    let release: (value: unknown) => void = () => {};
    vi.mocked(uploadMaterial).mockReturnValue(
      new Promise((resolve) => {
        release = resolve;
      }) as never
    );
    await mount(activityFor("chapter.pdf"));
    const button = await screen.findByRole("button", {
      name: 'Add "chapter.pdf" to the learning library',
    });
    fireEvent.click(button);
    fireEvent.click(button);
    release(material());
    await waitFor(() => expect(uploadMaterial).toHaveBeenCalledTimes(1));
    expect(apiFetch).toHaveBeenCalledTimes(1);
  });

  it("shows the refusal's meaning, never the extractor's path", async () => {
    vi.mocked(uploadMaterial).mockRejectedValueOnce(
      new ReadingApiError(
        "chapter.pdf: failed to read PDF (Failed to open file " +
          "'C:\\Users\\ana\\AppData\\Local\\Temp\\dt-reading-9f1c0d7e\\chapter.pdf' as type pdf.)",
        400,
        "corrupt_document"
      )
    );
    await mount(activityFor("chapter.pdf"));
    fireEvent.click(
      await screen.findByRole("button", { name: 'Add "chapter.pdf" to the learning library' })
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This file could not be opened. It may be damaged or incomplete."
    );
    expect(alert.textContent).not.toMatch(/dt-reading|AppData|Users|failed to read PDF/);
    // The attachment is untouched, so the action is one click from a retry.
    expect(
      screen.getByRole("button", { name: 'Add "chapter.pdf" to the learning library' })
    ).toBeEnabled();
    expect(screen.getAllByText("chapter.pdf").length).toBeGreaterThan(0);
  });

  it("does not echo a refusal it has no wording for", async () => {
    vi.mocked(uploadMaterial).mockRejectedValueOnce(
      new ReadingApiError("internal staging failure", 400, "a_code_we_do_not_know")
    );
    await mount(activityFor("chapter.pdf"));
    fireEvent.click(
      await screen.findByRole("button", { name: 'Add "chapter.pdf" to the learning library' })
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "The library could not prepare this file. Nothing was added."
    );
    expect(alert.textContent).not.toContain("internal staging failure");
  });

  it("says the attachment could not be fetched without naming a location", async () => {
    vi.mocked(apiFetch).mockResolvedValueOnce(new Response(null, { status: 404 }));
    await mount(activityFor("chapter.pdf"));
    fireEvent.click(
      await screen.findByRole("button", { name: 'Add "chapter.pdf" to the learning library' })
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The attachment could not be downloaded.");
    expect(uploadMaterial).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: 'Add "chapter.pdf" to the learning library' })
    ).toBeEnabled();
  });

  it("offers nothing for a chat-only format", async () => {
    await mount(activityFor("scan.png"));
    await waitFor(() => expect(screen.getAllByText("scan.png").length).toBeGreaterThan(0));
    expect(
      screen.queryByRole("button", { name: /learning library/ })
    ).not.toBeInTheDocument();
  });

  it("says it in Persian when the reader's language is Persian", async () => {
    vi.mocked(uploadMaterial).mockRejectedValueOnce(
      new ReadingApiError(
        "chapter.pdf is encrypted and cannot be read",
        400,
        "encrypted_document"
      )
    );
    await mount(activityFor("chapter.pdf"), "fa-IR");
    fireEvent.click(await screen.findByRole("button", { name: /کتابخانه/ }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "این فایل با گذرواژه محافظت می‌شود، بنابراین متن آن خواندنی نیست."
    );
    expect(alert.textContent).not.toContain("is encrypted and cannot be read");
  });
});
