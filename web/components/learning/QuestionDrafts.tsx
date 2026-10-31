"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertTriangle, ExternalLink, Plus, Sparkles, X } from "lucide-react";

import { Button } from "@/components/ui/Button";
import {
  listKnowledgeBaseFiles,
  listKnowledgeBases,
  type KnowledgeBaseFile,
  type KnowledgeBaseSummary,
} from "@/features/knowledge/api/client";
import { apiUrl } from "@/lib/api";
import {
  PracticeError,
  approveDraft,
  deleteDraft,
  fetchDraftObjectives,
  fetchDraftingStatus,
  generateDrafts,
  listDrafts,
  rejectDraft,
  updateDraft,
  type DraftObjective,
  type DraftSourceInput,
  type DraftingStatus,
  type QuestionDraft,
} from "@/lib/adaptive-practice-api";
import { citationLabel, citationStatusKey, draftProblem } from "@/lib/adaptive-practice-display";
import {
  DRAFT_LANGUAGE_LABELS,
  canApprove,
  defaultDraftLanguage,
  disabledReasonKey,
  draftDirection,
  draftErrorKey,
  draftStatusKey,
  newRequestId,
  parsePages,
} from "@/lib/question-draft-display";

const MAX_OPTIONS = 6;
const MIN_OPTIONS = 2;

const fieldClass =
  "w-full rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]";

export interface NotebookDraftSource {
  doc_id: string;
  block_id: string;
  focus?: string;
}

function errorCode(reason: unknown): string {
  if (reason instanceof PracticeError)
    return reason.code || (reason.status === 404 ? "draft_not_found" : "unknown");
  return "unknown";
}

const targetKey = (pathId: string, objectiveId: string) => `${pathId}::${objectiveId}`;

/**
 * Draft practice questions from a source the learner can read, then review them.
 *
 * Generation runs only on an explicit click, only when an operator has approved
 * a generator, and only from a source the server resolves itself. Every draft
 * is labelled as unverified and stays out of practice until the learner edits
 * and approves it; approving is not an attempt and changes no progress.
 */
export function QuestionDrafts({
  initialTarget,
  notebookSource,
  onClose,
  onWriteManually,
}: {
  initialTarget: { path_id: string; objective_id: string } | null;
  notebookSource: NotebookDraftSource | null;
  onClose: () => void;
  /** Open the manual authoring form for a target (the always-available path). */
  onWriteManually?: (target: { path_id: string; objective_id: string }) => void;
}) {
  const { t, i18n } = useTranslation();
  const [status, setStatus] = useState<DraftingStatus | null>(null);
  const [objectives, setObjectives] = useState<DraftObjective[]>([]);
  const [target, setTarget] = useState(
    initialTarget ? targetKey(initialTarget.path_id, initialTarget.objective_id) : "",
  );
  const [language, setLanguage] = useState("");
  const [count, setCount] = useState(3);
  const [mode, setMode] = useState<"notebook" | "pdf">(notebookSource ? "notebook" : "pdf");
  const [kbs, setKbs] = useState<KnowledgeBaseSummary[]>([]);
  const [kb, setKb] = useState("");
  const [files, setFiles] = useState<KnowledgeBaseFile[]>([]);
  const [documentKey, setDocumentKey] = useState("");
  const [pagesText, setPagesText] = useState("1");
  const [generating, setGenerating] = useState(false);
  const [errorKey, setErrorKey] = useState("");
  const [notice, setNotice] = useState("");
  const [drafts, setDrafts] = useState<QuestionDraft[]>([]);
  const [loadingDrafts, setLoadingDrafts] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  // Reused only when the previous attempt never got an answer, so a retry is idempotent.
  const retryIdRef = useRef("");
  const errorRef = useRef<HTMLDivElement>(null);

  const [pathId, objectiveId] = target ? target.split("::") : ["", ""];

  useEffect(() => {
    let live = true;
    fetchDraftingStatus()
      .then((value) => live && setStatus(value))
      .catch(
        () =>
          live &&
          setStatus({
            enabled: false,
            reason: "",
            provider: "",
            model: "",
            languages: [],
            test_provider: false,
            max_questions: 0,
            max_pages: 0,
          }),
      );
    fetchDraftObjectives()
      .then((rows) => live && setObjectives(rows))
      .catch(() => live && setObjectives([]));
    return () => {
      live = false;
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (status?.enabled && !language)
      setLanguage(defaultDraftLanguage(i18n.language || "en", status.languages));
  }, [i18n.language, language, status]);

  useEffect(() => {
    if (!status?.enabled || mode !== "pdf" || kbs.length > 0) return;
    let live = true;
    listKnowledgeBases()
      .then((rows) => live && setKbs(rows))
      .catch(() => live && setKbs([]));
    return () => {
      live = false;
    };
  }, [kbs.length, mode, status?.enabled]);

  useEffect(() => {
    if (!kb) return;
    let live = true;
    listKnowledgeBaseFiles(kb)
      .then((rows) => {
        if (live) setFiles(rows.filter((row) => row.type !== "folder" && /\.pdf$/i.test(row.name)));
      })
      .catch(() => live && setFiles([]));
    return () => {
      live = false;
    };
  }, [kb]);

  const reload = useCallback(async () => {
    if (!pathId) {
      setDrafts([]);
      return;
    }
    setLoadingDrafts(true);
    try {
      setDrafts(await listDrafts(pathId));
    } catch (reason) {
      setErrorKey(t(draftErrorKey(errorCode(reason))));
    } finally {
      setLoadingDrafts(false);
    }
  }, [pathId, t]);

  useEffect(() => {
    void reload();
  }, [reload]);

  useEffect(() => {
    if (errorKey) errorRef.current?.focus();
  }, [errorKey]);

  const pathObjectives = useMemo(
    () => objectives.filter((row) => row.path_id === pathId),
    [objectives, pathId],
  );

  const generate = useCallback(async () => {
    if (!status?.enabled || !pathId || !objectiveId) {
      setErrorKey(t("Choose the objective these questions are for."));
      return;
    }
    let source: DraftSourceInput;
    if (mode === "notebook" && notebookSource) {
      source = { kind: "notebook_block", ...notebookSource };
    } else {
      const pages = parsePages(pagesText, status.max_pages || 3);
      if (!kb || !documentKey || !pages) {
        setErrorKey(t(draftErrorKey("page_count")));
        return;
      }
      source = { kind: "pdf_pages", kb_ref: kb, document_key: documentKey, pages };
    }
    const requestId = retryIdRef.current || newRequestId();
    retryIdRef.current = requestId;
    const controller = new AbortController();
    abortRef.current = controller;
    setGenerating(true);
    setErrorKey("");
    setNotice("");
    try {
      const result = await generateDrafts(
        {
          path_id: pathId,
          objective_id: objectiveId,
          language,
          count,
          request_id: requestId,
          source,
        },
        controller.signal,
      );
      retryIdRef.current = "";
      if (result.batch.status === "generation_failed") {
        setErrorKey(t(draftErrorKey(result.batch.error_code)));
      } else {
        const rejected = result.batch.generation.validation?.rejected.length ?? 0;
        setNotice(
          rejected
            ? t("Drafts ready for review: {{count}}. Discarded by validation: {{rejected}}.", {
                count: result.drafts.length,
                rejected,
              })
            : t("Drafts ready for review: {{count}}.", { count: result.drafts.length }),
        );
      }
      await reload();
    } catch (reason) {
      if (controller.signal.aborted) {
        setNotice(t("Drafting was cancelled. Nothing was added."));
      } else if (reason instanceof PracticeError) {
        retryIdRef.current = "";
        setErrorKey(t(draftErrorKey(reason.code)));
      } else {
        setErrorKey(
          t("Drafting could not be reached. Try again; a retry will not duplicate drafts."),
        );
      }
    } finally {
      abortRef.current = null;
      setGenerating(false);
    }
  }, [
    count,
    documentKey,
    kb,
    language,
    mode,
    notebookSource,
    objectiveId,
    pagesText,
    pathId,
    reload,
    status,
    t,
  ]);

  return (
    <section
      aria-labelledby="drafts-heading"
      className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
    >
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <h2
            id="drafts-heading"
            className="flex items-center gap-2 text-lg font-semibold text-[var(--foreground)]"
          >
            <Sparkles size={18} aria-hidden="true" />
            {t("Draft practice questions from a source")}
          </h2>
          <p className="mt-1 max-w-2xl text-xs text-[var(--muted-foreground)]">
            {t(
              "Drafts are suggestions. Nothing is added to practice until you review and approve it, and approving does not count as an attempt.",
            )}
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={onClose}>
          {t("Back to overview")}
        </Button>
      </div>

      {errorKey && (
        <div
          ref={errorRef}
          tabIndex={-1}
          role="alert"
          className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400"
        >
          {errorKey}
        </div>
      )}
      {notice && (
        <p
          role="status"
          className="mt-4 rounded-lg border border-[var(--border)] px-4 py-3 text-sm"
        >
          {notice}
        </p>
      )}

      {status === null ? (
        <p className="mt-4 text-sm text-[var(--muted-foreground)]">{t("Loading…")}</p>
      ) : !status.enabled ? (
        <div
          className="mt-4 rounded-lg border border-[var(--border)] bg-[var(--background)]/50 px-4 py-3 text-sm"
          role="note"
        >
          <p>{t(disabledReasonKey(status.reason))}</p>
          {onWriteManually && pathId && objectiveId && (
            <Button
              size="sm"
              variant="secondary"
              className="mt-3"
              onClick={() => onWriteManually({ path_id: pathId, objective_id: objectiveId })}
            >
              {t("Write a question yourself")}
            </Button>
          )}
        </div>
      ) : (
        <form
          className="mt-4 grid gap-3 sm:grid-cols-2"
          onSubmit={(event) => {
            event.preventDefault();
            void generate();
          }}
        >
          {status.test_provider && (
            <p
              className="sm:col-span-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs"
              role="note"
            >
              {t(
                "Test generator: these drafts are built mechanically from the source text and say nothing about real AI quality.",
              )}
            </p>
          )}
          <div className="sm:col-span-2">
            <label htmlFor="draft-target" className="text-xs">
              {t("Objective")}
            </label>
            <select
              id="draft-target"
              className={`${fieldClass} mt-1`}
              value={target}
              onChange={(event) => setTarget(event.target.value)}
            >
              <option value="">{t("Choose…")}</option>
              {objectives.map((row) => (
                <option
                  key={targetKey(row.path_id, row.objective_id)}
                  value={targetKey(row.path_id, row.objective_id)}
                >
                  {row.objective_name} · {row.path_name}
                </option>
              ))}
            </select>
          </div>

          {notebookSource && (
            <fieldset className="sm:col-span-2 flex flex-wrap gap-4 text-sm">
              <legend className="sr-only">{t("Source")}</legend>
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name="draft-source"
                  checked={mode === "notebook"}
                  onChange={() => setMode("notebook")}
                />
                {t("The selected Notebook passage")}
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name="draft-source"
                  checked={mode === "pdf"}
                  onChange={() => setMode("pdf")}
                />
                {t("Pages of a PDF")}
              </label>
            </fieldset>
          )}
          {mode === "notebook" && notebookSource ? (
            <p className="sm:col-span-2 text-xs text-[var(--muted-foreground)]">
              {notebookSource.focus ? (
                <span
                  dir="auto"
                  className="block border-s-2 border-[var(--border)] ps-2 text-[var(--foreground)]"
                >
                  {notebookSource.focus}
                </span>
              ) : null}
              {t(
                "Questions are grounded in the PDF pages this passage was clipped from. The server checks that you can still read them.",
              )}
            </p>
          ) : (
            <>
              <div>
                <label htmlFor="draft-kb" className="text-xs">
                  {t("Knowledge base")}
                </label>
                <select
                  id="draft-kb"
                  className={`${fieldClass} mt-1`}
                  value={kb}
                  onChange={(event) => {
                    setKb(event.target.value);
                    setDocumentKey("");
                    setFiles([]);
                  }}
                >
                  <option value="">{t("Choose…")}</option>
                  {kbs.map((row) => (
                    <option key={row.name} value={row.name}>
                      {row.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="draft-document" className="text-xs">
                  {t("PDF document")}
                </label>
                <select
                  id="draft-document"
                  className={`${fieldClass} mt-1`}
                  value={documentKey}
                  disabled={!kb}
                  onChange={(event) => setDocumentKey(event.target.value)}
                >
                  <option value="">{t("Choose…")}</option>
                  {files.map((row) => (
                    <option key={row.name} value={row.name}>
                      {row.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="draft-pages" className="text-xs">
                  {t("Pages (up to {{count}}, e.g. 2-3)", { count: status.max_pages })}
                </label>
                <input
                  id="draft-pages"
                  type="text"
                  inputMode="numeric"
                  className={`${fieldClass} mt-1`}
                  value={pagesText}
                  onChange={(event) => setPagesText(event.target.value)}
                />
              </div>
            </>
          )}

          <div>
            <label htmlFor="draft-language" className="text-xs">
              {t("Question language")}
            </label>
            <select
              id="draft-language"
              className={`${fieldClass} mt-1`}
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
            >
              {status.languages.map((lang) => (
                <option key={lang} value={lang}>
                  {DRAFT_LANGUAGE_LABELS[lang] ?? lang}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="draft-count" className="text-xs">
              {t("Number of questions")}
            </label>
            <select
              id="draft-count"
              className={`${fieldClass} mt-1`}
              value={count}
              onChange={(event) => setCount(Number(event.target.value))}
            >
              {Array.from({ length: status.max_questions }, (_, i) => i + 1).map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-2 flex flex-wrap gap-2">
            <Button type="submit" size="sm" loading={generating}>
              {generating ? t("Drafting questions…") : t("Create practice questions")}
            </Button>
            {generating && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => abortRef.current?.abort()}
              >
                {t("Cancel")}
              </Button>
            )}
          </div>
        </form>
      )}

      <div className="mt-6">
        <h3 className="text-sm font-semibold text-[var(--foreground)]">
          {t("Drafts waiting for review")}
        </h3>
        {!pathId ? (
          <p className="mt-2 text-xs text-[var(--muted-foreground)]">
            {t("Choose an objective to see its learning path's drafts.")}
          </p>
        ) : loadingDrafts && drafts.length === 0 ? (
          <p className="mt-2 text-xs text-[var(--muted-foreground)]">{t("Loading…")}</p>
        ) : drafts.length === 0 ? (
          <p className="mt-2 text-xs text-[var(--muted-foreground)]">
            {t("No drafts are waiting for review.")}
          </p>
        ) : (
          <ul className="mt-3 space-y-4">
            {drafts.map((draft) => (
              <li key={draft.draft_id}>
                <DraftCard
                  draft={draft}
                  pathId={pathId}
                  objectives={pathObjectives}
                  onChanged={(next) =>
                    setDrafts((rows) =>
                      next.status === "needs_review" || next.status === "stale_source"
                        ? rows.map((row) => (row.draft_id === next.draft_id ? next : row))
                        : rows.filter((row) => row.draft_id !== next.draft_id),
                    )
                  }
                  onRemoved={(id) => setDrafts((rows) => rows.filter((row) => row.draft_id !== id))}
                  onApproved={() =>
                    setNotice(
                      t(
                        "Approved. The question is now part of Adaptive Practice; nothing about your progress changed.",
                      ),
                    )
                  }
                />
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

interface EditState {
  prompt: string;
  options: { text: string; correct: boolean }[];
  explanation: string;
  hintOne: string;
  hintTwo: string;
  difficulty: string;
  objectiveId: string;
  evidence: { page: number; quote: string }[];
}

function editStateOf(draft: QuestionDraft): EditState {
  return {
    prompt: draft.prompt,
    options: draft.options.map((option) => ({ ...option })),
    explanation: draft.explanation,
    hintOne: draft.hints[0] ?? "",
    hintTwo: draft.hints[1] ?? "",
    difficulty: draft.difficulty,
    objectiveId: draft.objective_id,
    evidence: draft.evidence.map((row) => ({ page: row.page ?? 1, quote: row.quote })),
  };
}

function DraftCard({
  draft,
  pathId,
  objectives,
  onChanged,
  onRemoved,
  onApproved,
}: {
  draft: QuestionDraft;
  pathId: string;
  objectives: DraftObjective[];
  onChanged: (draft: QuestionDraft) => void;
  onRemoved: (draftId: string) => void;
  onApproved: () => void;
}) {
  const { t } = useTranslation();
  const [edit, setEdit] = useState<EditState>(() => editStateOf(draft));
  const [busy, setBusy] = useState("");
  const [errorKey, setErrorKey] = useState("");
  const errorRef = useRef<HTMLDivElement>(null);
  const baseline = useMemo(() => JSON.stringify(editStateOf(draft)), [draft]);
  const dirty = JSON.stringify(edit) !== baseline;
  const stale = draft.status === "stale_source";
  const dir = draftDirection(draft.language);
  const id = draft.draft_id;

  useEffect(() => {
    setEdit(editStateOf(draft));
  }, [draft]);

  useEffect(() => {
    if (errorKey) errorRef.current?.focus();
  }, [errorKey]);

  const act = useCallback(async (name: string, work: () => Promise<void>) => {
    setBusy(name);
    setErrorKey("");
    try {
      await work();
    } catch (reason) {
      setErrorKey(draftErrorKey(errorCode(reason)));
    } finally {
      setBusy("");
    }
  }, []);

  const save = () =>
    act("save", async () => {
      const hints = [edit.hintOne, edit.hintTwo].map((hint) => hint.trim()).filter(Boolean);
      const options = edit.options.filter((option) => option.text.trim());
      const problem = draftProblem({
        prompt: edit.prompt,
        options,
        explanation: edit.explanation,
        hints,
      });
      if (problem) throw new PracticeError("invalid", 422, problem);
      onChanged(
        await updateDraft(pathId, id, {
          revision: draft.revision,
          objective_id: edit.objectiveId,
          prompt: edit.prompt.trim(),
          options: options.map((option) => ({ text: option.text.trim(), correct: option.correct })),
          explanation: edit.explanation.trim(),
          hints,
          difficulty: edit.difficulty || null,
          evidence: edit.evidence.map((row) => ({ page: row.page, quote: row.quote.trim() })),
        }),
      );
    });

  const setOption = (index: number, patch: Partial<{ text: string; correct: boolean }>) =>
    setEdit((state) => ({
      ...state,
      options: state.options.map((row, i) =>
        i === index ? { ...row, ...patch } : patch.correct ? { ...row, correct: false } : row,
      ),
    }));

  return (
    <article
      aria-labelledby={`draft-${id}-title`}
      className="rounded-xl border border-[var(--border)] bg-[var(--background)]/40 p-4"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-700 dark:text-amber-300">
          {t("AI-generated draft — not yet verified")}
        </span>
        <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-xs">
          {t(draftStatusKey(draft.status))}
        </span>
        {draft.edited && (
          <span className="text-xs text-[var(--muted-foreground)]">{t("Edited by you")}</span>
        )}
        <span className="ms-auto text-xs text-[var(--muted-foreground)]">
          {DRAFT_LANGUAGE_LABELS[draft.language] ?? draft.language}
        </span>
      </div>
      <h4 id={`draft-${id}-title`} className="sr-only">
        {draft.prompt}
      </h4>

      {stale && (
        <p
          role="alert"
          className="mt-3 flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs"
        >
          <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          {t(
            "The source changed or is no longer available, so this draft cannot be approved. Reject it and draft again from the current version.",
          )}
        </p>
      )}
      {errorKey && (
        <div
          ref={errorRef}
          tabIndex={-1}
          role="alert"
          className="mt-3 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-600 dark:text-red-400"
        >
          {t(errorKey)}
        </div>
      )}

      <div className="mt-3 space-y-3" lang={draft.language} dir={dir}>
        <div>
          <label htmlFor={`draft-${id}-prompt`} className="text-xs font-medium">
            {t("Question")}
          </label>
          <textarea
            id={`draft-${id}-prompt`}
            className={`${fieldClass} mt-1 min-h-16 text-start`}
            value={edit.prompt}
            maxLength={1500}
            disabled={stale}
            onChange={(event) => setEdit((state) => ({ ...state, prompt: event.target.value }))}
          />
        </div>
        <fieldset>
          <legend className="text-xs font-medium">
            {t("Answer options (proposed correct answer marked)")}
          </legend>
          <ul className="mt-1 space-y-2">
            {edit.options.map((option, index) => (
              <li key={index} className="flex items-center gap-2">
                <input
                  type="radio"
                  name={`draft-${id}-correct`}
                  checked={option.correct}
                  disabled={stale}
                  onChange={() => setOption(index, { correct: true })}
                  aria-label={t("Mark option {{number}} as correct", { number: index + 1 })}
                />
                <input
                  type="text"
                  className={fieldClass}
                  value={option.text}
                  maxLength={300}
                  disabled={stale}
                  aria-label={t("Option {{number}}", { number: index + 1 })}
                  onChange={(event) => setOption(index, { text: event.target.value })}
                />
                {edit.options.length > MIN_OPTIONS && !stale && (
                  <button
                    type="button"
                    className="rounded-md p-1.5 text-[var(--muted-foreground)] hover:bg-[var(--muted)]"
                    aria-label={t("Remove option {{number}}", { number: index + 1 })}
                    onClick={() =>
                      setEdit((state) => ({
                        ...state,
                        options: state.options.filter((_, i) => i !== index),
                      }))
                    }
                  >
                    <X size={14} aria-hidden="true" />
                  </button>
                )}
              </li>
            ))}
          </ul>
          {edit.options.length < MAX_OPTIONS && !stale && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="mt-1"
              onClick={() =>
                setEdit((state) => ({
                  ...state,
                  options: [...state.options, { text: "", correct: false }],
                }))
              }
            >
              <Plus size={14} className="me-1.5" aria-hidden="true" />
              {t("Add option")}
            </Button>
          )}
        </fieldset>
        <div>
          <label htmlFor={`draft-${id}-explanation`} className="text-xs font-medium">
            {t("Explanation")}
          </label>
          <textarea
            id={`draft-${id}-explanation`}
            className={`${fieldClass} mt-1 min-h-14 text-start`}
            value={edit.explanation}
            maxLength={1500}
            disabled={stale}
            onChange={(event) =>
              setEdit((state) => ({ ...state, explanation: event.target.value }))
            }
          />
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <div>
            <label htmlFor={`draft-${id}-hint1`} className="text-xs">
              {t("Hint 1: the idea")}
            </label>
            <input
              id={`draft-${id}-hint1`}
              type="text"
              className={`${fieldClass} mt-1`}
              value={edit.hintOne}
              maxLength={400}
              disabled={stale}
              onChange={(event) => setEdit((state) => ({ ...state, hintOne: event.target.value }))}
            />
          </div>
          <div>
            <label htmlFor={`draft-${id}-hint2`} className="text-xs">
              {t("Hint 2: the next step")}
            </label>
            <input
              id={`draft-${id}-hint2`}
              type="text"
              className={`${fieldClass} mt-1`}
              value={edit.hintTwo}
              maxLength={400}
              disabled={stale || !edit.hintOne.trim()}
              onChange={(event) => setEdit((state) => ({ ...state, hintTwo: event.target.value }))}
            />
          </div>
        </div>
      </div>

      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <div>
          <label htmlFor={`draft-${id}-difficulty`} className="text-xs">
            {t("Proposed difficulty")}
          </label>
          <select
            id={`draft-${id}-difficulty`}
            className={`${fieldClass} mt-1`}
            value={edit.difficulty}
            disabled={stale}
            onChange={(event) => setEdit((state) => ({ ...state, difficulty: event.target.value }))}
          >
            <option value="">{t("Not specified")}</option>
            <option value="easy">{t("Easy")}</option>
            <option value="medium">{t("Medium")}</option>
            <option value="hard">{t("Hard")}</option>
          </select>
        </div>
        <div>
          <label htmlFor={`draft-${id}-objective`} className="text-xs">
            {t("Objective")}
          </label>
          <select
            id={`draft-${id}-objective`}
            className={`${fieldClass} mt-1`}
            value={edit.objectiveId}
            disabled={stale}
            onChange={(event) =>
              setEdit((state) => ({ ...state, objectiveId: event.target.value }))
            }
          >
            {!objectives.some((row) => row.objective_id === edit.objectiveId) && (
              <option value={edit.objectiveId}>{edit.objectiveId}</option>
            )}
            {objectives.map((row) => (
              <option key={row.objective_id} value={row.objective_id}>
                {row.objective_name}
              </option>
            ))}
          </select>
        </div>
      </div>

      <section
        aria-label={t("Supporting evidence")}
        className="mt-3 rounded-lg border border-[var(--border)] p-3"
      >
        <h5 className="text-xs font-semibold">{t("Supporting evidence")}</h5>
        <ul className="mt-2 space-y-2">
          {draft.evidence.map((row, index) => (
            <li key={index} className="text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{citationLabel(row)}</span>
                <span className="text-[var(--muted-foreground)]">
                  {t(citationStatusKey(row.status))}
                </span>
                {row.preview_url && (
                  <a
                    href={apiUrl(row.preview_url)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[var(--primary)] underline"
                  >
                    <ExternalLink size={12} aria-hidden="true" />
                    {t("View the cited page")}
                  </a>
                )}
              </div>
              <label htmlFor={`draft-${id}-quote-${index}`} className="sr-only">
                {t("Quoted evidence on page {{page}}", { page: row.page })}
              </label>
              <textarea
                id={`draft-${id}-quote-${index}`}
                className={`${fieldClass} mt-1 min-h-12 text-start`}
                dir="auto"
                value={edit.evidence[index]?.quote ?? ""}
                maxLength={300}
                disabled={stale}
                onChange={(event) =>
                  setEdit((state) => ({
                    ...state,
                    evidence: state.evidence.map((item, i) =>
                      i === index ? { ...item, quote: event.target.value } : item,
                    ),
                  }))
                }
              />
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">
          {t(
            "The server checked that each quote is on the cited page. Check yourself that it supports the proposed answer.",
          )}
        </p>
      </section>

      <div className="mt-4 flex flex-wrap gap-2">
        {dirty && !stale && (
          <Button
            size="sm"
            variant="secondary"
            loading={busy === "save"}
            disabled={Boolean(busy)}
            onClick={() => void save()}
          >
            {t("Save changes")}
          </Button>
        )}
        <Button
          size="sm"
          loading={busy === "approve"}
          disabled={Boolean(busy) || !canApprove(draft, dirty)}
          title={dirty ? t("Save your changes before approving.") : undefined}
          onClick={() =>
            void act("approve", async () => {
              const result = await approveDraft(pathId, id, draft.revision);
              onChanged(result.draft);
              onApproved();
            })
          }
        >
          {t("Approve and add to practice")}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          loading={busy === "reject"}
          disabled={Boolean(busy)}
          onClick={() => void act("reject", async () => onChanged(await rejectDraft(pathId, id)))}
        >
          {t("Reject")}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          loading={busy === "delete"}
          disabled={Boolean(busy)}
          onClick={() =>
            void act("delete", async () => {
              await deleteDraft(pathId, id);
              onRemoved(id);
            })
          }
        >
          {t("Delete")}
        </Button>
      </div>
    </article>
  );
}
