import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AttachmentLibraryActions from "@/components/chat/home/AttachmentLibraryActions";
import { resetSupportedFormatsCache } from "@/lib/attachment-promotion";
import enApp from "@/locales/en/app.json";
import faApp from "@/locales/fa-IR/app.json";

/**
 * The explicit "Learn from this file" action.
 *
 * Everything here is about the boundary the product owner chose: a chat
 * attachment is a chat attachment until the learner says otherwise, and the one
 * button is the only thing that turns it into a library material. So the tests
 * check that the button exists only for files the reader can ingest, that it
 * uploads the learner's exact bytes through the library's own endpoint, that a
 * double click cannot fork a second material, and that a failure leaves the
 * action (and the attachment) in place to try again.
 */

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

// The real error class comes through: the promotion UI decides what to show by
// whether a refusal carries a code, so the mock must not flatten its type.
vi.mock("@/lib/reading-api", async () => {
  const actual =
    await vi.importActual<typeof import("@/lib/reading-api")>("@/lib/reading-api");
  return { ...actual, getSupportedFormats: vi.fn(), uploadMaterial: vi.fn() };
});

const { getSupportedFormats, uploadMaterial, ReadingApiError } = await import(
  "@/lib/reading-api"
);

const FORMATS = {
  extensions: [".pdf", ".docx", ".md"],
  max_bytes: 50 * 1024 * 1024,
  raw_view_extensions: [".pdf"],
};

const PDF_BASE64 = Buffer.from("%PDF-1.4 synthetic\n").toString("base64");

const pdfItem = {
  key: "file-0",
  attachment: {
    filename: "chapter.pdf",
    mimeType: "application/pdf",
    base64: PDF_BASE64,
    size: 21,
  },
};

function material(overrides: Record<string, unknown> = {}) {
  return {
    material_id: "m-1",
    filename: "chapter.pdf",
    unit: "page",
    unit_count: 3,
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

async function mount(
  items: { key: string; attachment: typeof pdfItem.attachment }[],
  language: "en" | "fa-IR" = "en"
) {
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
      <AttachmentLibraryActions items={items} />
    </I18nextProvider>
  );
}

beforeEach(() => {
  resetSupportedFormatsCache();
  vi.mocked(getSupportedFormats).mockResolvedValue(FORMATS);
  vi.mocked(uploadMaterial).mockResolvedValue(material() as never);
});

describe("adding a chat attachment to the learning library", () => {
  it("offers the action for a document the reader can ingest", async () => {
    await mount([pdfItem]);
    expect(await screen.findByRole("button", { name: /chapter\.pdf/ })).toBeEnabled();
    expect(
      screen.getByText("Keeping a file adds it to your private library and starts processing.")
    ).toBeInTheDocument();
  });

  it("uploads the learner's exact bytes through the library's own endpoint", async () => {
    await mount([pdfItem]);
    fireEvent.click(await screen.findByRole("button", { name: /chapter\.pdf/ }));

    await waitFor(() => expect(uploadMaterial).toHaveBeenCalledTimes(1));
    const file = vi.mocked(uploadMaterial).mock.calls[0][0] as File;
    expect(file.name).toBe("chapter.pdf");
    expect(file.type).toBe("application/pdf");
    expect(Buffer.from(await file.arrayBuffer()).toString("utf8")).toBe("%PDF-1.4 synthetic\n");

    // The outcome names the material and the status the server reported.
    expect(await screen.findByText(/Added to the library: chapter\.pdf/)).toBeInTheDocument();
    expect(screen.getByText("Ready to read.")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Open library" });
    expect(link.getAttribute("href")).toContain("/learning/reading/materials");
  });

  it("cannot be made to upload twice by a double click", async () => {
    let release: (value: unknown) => void = () => {};
    vi.mocked(uploadMaterial).mockReturnValue(
      new Promise((resolve) => {
        release = resolve;
      }) as never
    );
    await mount([pdfItem]);
    const button = await screen.findByRole("button", { name: /chapter\.pdf/ });
    fireEvent.click(button);
    fireEvent.click(button);
    release(material());
    await waitFor(() => expect(uploadMaterial).toHaveBeenCalledTimes(1));
    // Content-addressing is the second guard: the same bytes resolve to the
    // material that already holds them, never a second copy.
    expect(vi.mocked(uploadMaterial).mock.calls[0][0].name).toBe("chapter.pdf");
  });

  it("explains a chat-only file instead of offering an upload the server would reject", async () => {
    await mount([
      {
        key: "file-1",
        attachment: {
          filename: "scan.png",
          mimeType: "image/png",
          base64: "iVBORw0KGgo=",
          size: 8,
        },
      } as never,
    ]);
    expect(
      await screen.findByText("PNG files stay in this chat; the library opens documents.")
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /learning library/ })).not.toBeInTheDocument();
  });

  it("keeps the action available after the server refuses the file", async () => {
    vi.mocked(uploadMaterial).mockRejectedValueOnce(
      new Error("chapter.pdf exceeds the 50 MB limit.")
    );
    await mount([pdfItem]);
    fireEvent.click(await screen.findByRole("button", { name: /chapter\.pdf/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "chapter.pdf exceeds the 50 MB limit."
    );
    // Retry is still possible; the attachment was never touched.
    expect(screen.getByRole("button", { name: /chapter\.pdf/ })).toBeEnabled();
  });

  it("shows the refusal's meaning, never the extractor's path", async () => {
    // Exactly what a damaged PDF used to produce: the server's own sentence
    // about the temporary file it wrote. The code is the contract now.
    vi.mocked(uploadMaterial).mockRejectedValueOnce(
      new ReadingApiError(
        "chapter.pdf: failed to read PDF (Failed to open file " +
          "'C:\\Users\\ana\\AppData\\Local\\Temp\\dt-reading-9f1c0d7e\\chapter.pdf' as type pdf.)",
        400,
        "corrupt_document"
      )
    );
    await mount([pdfItem]);
    fireEvent.click(await screen.findByRole("button", { name: /chapter\.pdf/ }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This file could not be opened. It may be damaged or incomplete."
    );
    // No path, no temporary directory, no server prose at all.
    expect(alert.textContent).not.toMatch(/dt-reading|AppData|Users|failed to read PDF/);
    // The attachment chip was never touched, so retry is one click away.
    expect(screen.getByRole("button", { name: /chapter\.pdf/ })).toBeEnabled();
  });

  it("does not echo a refusal it has no wording for", async () => {
    vi.mocked(uploadMaterial).mockRejectedValueOnce(
      new ReadingApiError("internal staging failure", 400, "a_code_we_do_not_know")
    );
    await mount([pdfItem]);
    fireEvent.click(await screen.findByRole("button", { name: /chapter\.pdf/ }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The library could not prepare this file. Nothing was added.");
    expect(alert.textContent).not.toContain("internal staging failure");
  });

  it("says it in Persian when the reader's language is Persian", async () => {
    vi.mocked(uploadMaterial).mockRejectedValueOnce(
      new ReadingApiError("chapter.pdf is encrypted and cannot be read", 400, "encrypted_document")
    );
    await mount([pdfItem], "fa-IR");
    fireEvent.click(await screen.findByRole("button", { name: /chapter\.pdf/ }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("این فایل با گذرواژه محافظت می‌شود، بنابراین متن آن خواندنی نیست.");
    // No English sentence from the server leaking into an RTL page.
    expect(alert.textContent).not.toContain("is encrypted and cannot be read");
  });

  it("says nothing at all when the reader's format list is unavailable", async () => {
    vi.mocked(getSupportedFormats).mockRejectedValueOnce(new Error("offline"));
    await mount([pdfItem]);
    await waitFor(() => expect(getSupportedFormats).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /learning library/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/stay in this chat/)).not.toBeInTheDocument();
  });
});
