"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { BookPlus, Check, Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import {
  addAttachmentToLibrary,
  attachmentExtension,
  canAddToLibrary,
  loadSupportedFormats,
  readerExtensionSupported,
  type PromotableAttachment,
} from "@/lib/attachment-promotion";
import { READING_MATERIALS } from "@/lib/learning-routes";
import { uploadErrorMessage } from "@/lib/reading-upload-errors";
import type { MaterialDetail, SupportedFormats } from "@/lib/reading-api";
import Tooltip from "@/shared/ui/Tooltip";
import { scopedUrl } from "@/lib/workspace-scope";

type PromotionPhase = "busy" | "done" | "error";

interface PromotionState {
  phase: PromotionPhase;
  material?: MaterialDetail;
  message?: string;
}

/**
 * The one explicit way a chat attachment becomes a library material.
 *
 * It sits under the attachment chips, where the file is visible and still the
 * learner's to decide about — before the turn is sent. Attaching a file says
 * "use this in my message"; this button says "keep this and teach from it",
 * and only the second one creates a material.
 *
 * Files the reader cannot ingest are named rather than silently missing, so a
 * learner looking for the button on their image learns why it is not there. The
 * attachment itself keeps working in the chat either way: promotion adds a
 * material, it never converts or removes the attachment.
 */
export default function AttachmentLibraryActions({
  items,
}: {
  items: { key: string; attachment: PromotableAttachment }[];
}) {
  const { t, i18n } = useTranslation();
  const [formats, setFormats] = useState<SupportedFormats | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [states, setStates] = useState<Record<string, PromotionState>>({});
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    let alive = true;
    void loadSupportedFormats().then((value) => {
      if (!alive) return;
      setFormats(value);
      setLoaded(true);
    });
    return () => {
      alive = false;
      mounted.current = false;
    };
  }, []);

  // A promotion belongs to one set of bytes: when the learner removes a chip
  // (or swaps the file behind the same index), the old outcome is not theirs.
  const keys = useMemo(() => new Set(items.map((item) => item.key)), [items]);
  useEffect(() => {
    setStates((previous) => {
      const next: Record<string, PromotionState> = {};
      let changed = false;
      for (const [key, value] of Object.entries(previous)) {
        if (keys.has(key)) next[key] = value;
        else changed = true;
      }
      return changed ? next : previous;
    });
  }, [keys]);

  // Without the reader's format list there is no truthful thing to say: not the
  // action (it would be refused) and not a reason (it would be a guess).
  if (!items.length || !loaded || !formats) return null;

  const promote = async (key: string, attachment: PromotableAttachment) => {
    // A second click while the first is in flight must not start a second
    // upload; the server also collapses identical bytes onto one material.
    if (states[key]?.phase === "busy") return;
    setStates((previous) => ({ ...previous, [key]: { phase: "busy" } }));
    try {
      const material = await addAttachmentToLibrary(attachment);
      if (!mounted.current) return;
      setStates((previous) => ({ ...previous, [key]: { phase: "done", material } }));
    } catch (error) {
      if (!mounted.current) return;
      setStates((previous) => ({
        ...previous,
        [key]: {
          phase: "error",
          // Phrased from the server's code, not its sentence: the sentence is
          // for the log, and it once carried the extractor's temp-file path.
          message: uploadErrorMessage(error, t),
        },
      }));
    }
  };

  return (
    <div className="mt-1.5 flex flex-col gap-1 text-[11px]">
      {items.map(({ key, attachment }) => {
        const allowed = canAddToLibrary(attachment, formats);
        const state = states[key];
        if (!allowed) {
          const extension = attachmentExtension(attachment.filename);
          // A nameless blob (a pasted image, say) has no format to name; saying
          // nothing is better than a claim about the wrong thing.
          if (!extension) return null;
          const reason = readerExtensionSupported(attachment.filename, formats)
            ? t("Files this large stay in this chat; the library takes smaller ones.")
            : t("{{format}} files stay in this chat; the library opens documents.", {
                format: extension.replace(".", "").toUpperCase(),
              });
          return (
            <p
              key={key}
              className="truncate text-[var(--muted-foreground)]/80"
              title={`${attachment.filename} — ${reason}`}
            >
              {reason}
            </p>
          );
        }
        if (state?.phase === "done") {
          return (
            <p
              key={key}
              className="flex flex-wrap items-center gap-1.5 text-[var(--muted-foreground)]"
              role="status"
            >
              <Check size={12} className="shrink-0 text-[var(--primary)]" aria-hidden="true" />
              <span>
                {t("Added to the library: {{file}}", { file: attachment.filename })}
              </span>
              {/* Units extracted means the reader can open it now; a media
                  upload answers with none until transcription finishes. */}
              <span className="text-[var(--muted-foreground)]/80">
                {(state.material?.unit_count ?? 0) > 0
                  ? t("Ready to read.")
                  : t("Processing — it will be readable shortly.")}
              </span>
              <Link
                href={scopedUrl(READING_MATERIALS, "")}
                className="rounded text-[var(--primary)] underline underline-offset-2 hover:opacity-80"
              >
                {t("Open library")}
              </Link>
            </p>
          );
        }
        return (
          <div key={key} className="flex flex-wrap items-center gap-1.5">
            <Tooltip
              label={t(
                "Stores this file as a private learning material and starts document processing. Your chat attachment stays as it is."
              )}
              side="top"
            >
              <button
                type="button"
                onClick={() => void promote(key, attachment)}
                disabled={state?.phase === "busy"}
                aria-label={t('Add "{{file}}" to the learning library', {
                  file: attachment.filename,
                })}
                className="inline-flex items-center gap-1 rounded-md border border-[var(--border)] px-1.5 py-0.5 text-[11px] text-[var(--foreground)] transition hover:bg-[var(--muted)] disabled:cursor-progress disabled:opacity-70 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]"
              >
                {state?.phase === "busy" ? (
                  <Loader2 size={12} className="animate-spin" aria-hidden="true" />
                ) : (
                  <BookPlus size={12} aria-hidden="true" />
                )}
                <span>{t("Learn from this file")}</span>
              </button>
            </Tooltip>
            {state?.phase === "error" && (
              <span role="alert" className="text-[var(--destructive)]">
                {t("Could not add to library.")} {state.message}
              </span>
            )}
          </div>
        );
      })}
      {items.some((item) => canAddToLibrary(item.attachment, formats)) && (
        <p className="text-[var(--muted-foreground)]/70">
          {t("Keeping a file adds it to your private library and starts processing.")}
        </p>
      )}
    </div>
  );
}
