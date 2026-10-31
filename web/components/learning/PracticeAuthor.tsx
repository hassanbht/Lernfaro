"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Plus, X } from "lucide-react";

import { Button } from "@/components/ui/Button";
import {
  listKnowledgeBaseFiles,
  listKnowledgeBases,
  type KnowledgeBaseFile,
  type KnowledgeBaseSummary,
} from "@/features/knowledge/api/client";
import {
  PracticeError,
  authorPracticeItem,
  type AuthorInput,
  type PracticeItemSummary,
  type PracticeTarget,
} from "@/lib/adaptive-practice-api";
import { authoringErrorKey, draftProblem } from "@/lib/adaptive-practice-display";

const MAX_OPTIONS = 6;
const MIN_OPTIONS = 2;

interface OptionDraft {
  text: string;
  correct: boolean;
}

const emptyOptions = (): OptionDraft[] => [
  { text: "", correct: false },
  { text: "", correct: false },
];

const fieldClass =
  "w-full rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]";

/**
 * Add one multiple-choice question to an objective the learner owns.
 *
 * Everything entered here is learner-authored and is labelled that way when it
 * is practised. The server validates it again; nothing in this form carries
 * mastery, review state or an outcome, and saving it is not an attempt.
 */
export function PracticeAuthor({
  target,
  onSaved,
  onCancel,
}: {
  target: PracticeTarget;
  onSaved: (item: PracticeItemSummary) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [prompt, setPrompt] = useState("");
  const [options, setOptions] = useState<OptionDraft[]>(emptyOptions);
  const [explanation, setExplanation] = useState("");
  const [hintOne, setHintOne] = useState("");
  const [hintTwo, setHintTwo] = useState("");
  const [difficulty, setDifficulty] = useState<"" | "easy" | "medium" | "hard">("");
  const [cite, setCite] = useState(false);
  const [kbs, setKbs] = useState<KnowledgeBaseSummary[]>([]);
  const [kb, setKb] = useState("");
  const [files, setFiles] = useState<KnowledgeBaseFile[]>([]);
  const [documentKey, setDocumentKey] = useState("");
  const [page, setPage] = useState("1");
  const [quote, setQuote] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorKey, setErrorKey] = useState("");
  const errorRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!cite || kbs.length > 0) return;
    let live = true;
    listKnowledgeBases()
      .then((rows) => live && setKbs(rows))
      .catch(() => live && setKbs([]));
    return () => {
      live = false;
    };
  }, [cite, kbs.length]);

  useEffect(() => {
    if (!kb) return;
    let live = true;
    listKnowledgeBaseFiles(kb)
      .then((rows) => {
        if (!live) return;
        setFiles(rows.filter((row) => row.type !== "folder" && /\.pdf$/i.test(row.name)));
      })
      .catch(() => live && setFiles([]));
    return () => {
      live = false;
    };
  }, [kb]);

  useEffect(() => {
    if (errorKey) errorRef.current?.focus();
  }, [errorKey]);

  const setOption = useCallback((index: number, patch: Partial<OptionDraft>) => {
    setOptions((rows) => rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  }, []);

  const markCorrect = useCallback((index: number) => {
    setOptions((rows) => rows.map((row, i) => ({ ...row, correct: i === index })));
  }, []);

  const submit = useCallback(async () => {
    const hints = [hintOne, hintTwo].map((value) => value.trim()).filter(Boolean);
    const filled = options.filter((option) => option.text.trim());
    const problem = draftProblem({ prompt, options: filled, explanation, hints });
    if (problem) {
      setErrorKey(problem);
      return;
    }
    const input: AuthorInput = {
      path_id: target.path_id,
      objective_id: target.objective_id,
      prompt: prompt.trim(),
      options: filled.map((option) => ({ text: option.text.trim(), correct: option.correct })),
      explanation: explanation.trim(),
      hints,
      difficulty: difficulty || null,
      source:
        cite && kb && documentKey
          ? { kb_ref: kb, document_key: documentKey, page: Number(page) || 1, quote: quote.trim() }
          : null,
    };
    setBusy(true);
    setErrorKey("");
    try {
      onSaved(await authorPracticeItem(input));
    } catch (reason) {
      setErrorKey(reason instanceof PracticeError && reason.code ? reason.code : "unknown");
    } finally {
      setBusy(false);
    }
  }, [cite, difficulty, documentKey, explanation, hintOne, hintTwo, kb, onSaved, options, page, prompt, quote, target]);

  return (
    <section
      aria-labelledby="author-heading"
      className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm"
    >
      <h2 id="author-heading" className="text-lg font-semibold text-[var(--foreground)]">
        {t("Add a practice question")}
      </h2>
      <p className="mt-1 text-sm text-[var(--muted-foreground)]">
        {target.objective_name} · {target.path_name}
      </p>
      <p className="mt-2 max-w-2xl text-xs text-[var(--muted-foreground)]">
        {t(
          "Questions you write are labelled as written by you and are not independently verified. Saving a question does not count as an attempt.",
        )}
      </p>

      {errorKey && (
        <div
          ref={errorRef}
          tabIndex={-1}
          role="alert"
          className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400"
        >
          {t(authoringErrorKey(errorKey))}
        </div>
      )}

      <form
        className="mt-4 space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <div>
          <label htmlFor="author-prompt" className="text-sm font-medium">
            {t("Question")}
          </label>
          <textarea
            id="author-prompt"
            className={`${fieldClass} mt-1 min-h-20`}
            value={prompt}
            maxLength={1500}
            onChange={(event) => setPrompt(event.target.value)}
          />
        </div>

        <fieldset>
          <legend className="text-sm font-medium">{t("Answer options")}</legend>
          <p className="text-xs text-[var(--muted-foreground)]">
            {t("Choose the one correct option.")}
          </p>
          <ul className="mt-2 space-y-2">
            {options.map((option, index) => (
              <li key={index} className="flex items-center gap-2">
                <input
                  type="radio"
                  name="author-correct"
                  checked={option.correct}
                  onChange={() => markCorrect(index)}
                  aria-label={t("Mark option {{number}} as correct", { number: index + 1 })}
                />
                <input
                  type="text"
                  className={fieldClass}
                  value={option.text}
                  maxLength={300}
                  aria-label={t("Option {{number}}", { number: index + 1 })}
                  onChange={(event) => setOption(index, { text: event.target.value })}
                />
                {options.length > MIN_OPTIONS && (
                  <button
                    type="button"
                    className="rounded-md p-1.5 text-[var(--muted-foreground)] hover:bg-[var(--muted)]"
                    aria-label={t("Remove option {{number}}", { number: index + 1 })}
                    onClick={() => setOptions((rows) => rows.filter((_, i) => i !== index))}
                  >
                    <X size={14} aria-hidden="true" />
                  </button>
                )}
              </li>
            ))}
          </ul>
          {options.length < MAX_OPTIONS && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="mt-2"
              onClick={() => setOptions((rows) => [...rows, { text: "", correct: false }])}
            >
              <Plus size={14} className="me-1.5" aria-hidden="true" />
              {t("Add option")}
            </Button>
          )}
        </fieldset>

        <div>
          <label htmlFor="author-explanation" className="text-sm font-medium">
            {t("Explanation")}
          </label>
          <p className="text-xs text-[var(--muted-foreground)]">
            {t("Shown only after you answer.")}
          </p>
          <textarea
            id="author-explanation"
            className={`${fieldClass} mt-1 min-h-16`}
            value={explanation}
            maxLength={1500}
            onChange={(event) => setExplanation(event.target.value)}
          />
        </div>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t("Hints (optional)")}</legend>
          <p className="text-xs text-[var(--muted-foreground)]">
            {t(
              "Shown only when you ask. A hint must not contain the answer, name the correct option, or copy the explanation.",
            )}
          </p>
          <div>
            <label htmlFor="author-hint-1" className="text-xs">
              {t("Hint 1: the idea")}
            </label>
            <input
              id="author-hint-1"
              type="text"
              className={`${fieldClass} mt-1`}
              value={hintOne}
              maxLength={400}
              onChange={(event) => setHintOne(event.target.value)}
            />
          </div>
          <div>
            <label htmlFor="author-hint-2" className="text-xs">
              {t("Hint 2: the next step")}
            </label>
            <input
              id="author-hint-2"
              type="text"
              className={`${fieldClass} mt-1`}
              value={hintTwo}
              maxLength={400}
              disabled={!hintOne.trim()}
              onChange={(event) => setHintTwo(event.target.value)}
            />
          </div>
        </fieldset>

        <div>
          <label htmlFor="author-difficulty" className="text-sm font-medium">
            {t("Difficulty (optional)")}
          </label>
          <select
            id="author-difficulty"
            className={`${fieldClass} mt-1`}
            value={difficulty}
            onChange={(event) => setDifficulty(event.target.value as typeof difficulty)}
          >
            <option value="">{t("Not specified")}</option>
            <option value="easy">{t("Easy")}</option>
            <option value="medium">{t("Medium")}</option>
            <option value="hard">{t("Hard")}</option>
          </select>
        </div>

        <fieldset className="space-y-2">
          <legend className="sr-only">{t("Source")}</legend>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={cite}
              onChange={(event) => setCite(event.target.checked)}
            />
            {t("Cite a PDF page from my materials")}
          </label>
          {cite && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="author-kb" className="text-xs">
                  {t("Knowledge base")}
                </label>
                <select
                  id="author-kb"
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
                <label htmlFor="author-document" className="text-xs">
                  {t("PDF document")}
                </label>
                <select
                  id="author-document"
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
                <label htmlFor="author-page" className="text-xs">
                  {t("Page number")}
                </label>
                <input
                  id="author-page"
                  type="number"
                  min={1}
                  className={`${fieldClass} mt-1`}
                  value={page}
                  onChange={(event) => setPage(event.target.value)}
                />
              </div>
              <div>
                <label htmlFor="author-quote" className="text-xs">
                  {t("Excerpt on that page (optional, checked by the server)")}
                </label>
                <input
                  id="author-quote"
                  type="text"
                  className={`${fieldClass} mt-1`}
                  value={quote}
                  maxLength={300}
                  onChange={(event) => setQuote(event.target.value)}
                />
              </div>
            </div>
          )}
        </fieldset>

        <div className="flex flex-wrap gap-2">
          <Button type="submit" size="sm" disabled={busy}>
            {busy ? t("Saving…") : t("Save question")}
          </Button>
          <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={onCancel}>
            {t("Cancel")}
          </Button>
        </div>
      </form>
    </section>
  );
}
