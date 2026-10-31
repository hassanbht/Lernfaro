"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertCircle, CheckCircle2, Loader2, ShieldAlert } from "lucide-react";

import { SettingsPageHeader } from "@/components/settings/shared";
import {
  getNarrationRoutes,
  saveNarrationRoutes,
  validateNarrationRoutes,
  type NarrationProviderSpec,
  type NarrationRoute,
  type NarrationRouteState,
  type NarrationRoutesPayload,
} from "@/lib/narration-routes-api";

/**
 * Per-locale narration routing.
 *
 * The interface deliberately separates two questions that used to be answered by
 * one word: *what is selected here* and *what can actually speak now*. A route can
 * be saved and still be blocked by a missing credential, a disabled provider
 * switch, or an unapproved provider — and this page says which, because "not
 * ready" with no reason is what sends an operator looking in the wrong place.
 *
 * Nothing on this page contains, requests, or displays an API key. The only
 * credential fact available is whether one is present.
 */

/** Locale names are shown in their own language, as language pickers usually do. */
const LOCALE_LABELS: Record<string, string> = {
  "fa-IR": "فارسی (ایران) — Persian (Iran)",
  "de-AT": "Österreichisches Deutsch — Austrian German",
  "en-US": "English (United States)",
  en: "English",
};

/** Why a locale cannot speak yet, in the operator's language. */
const REASON_COPY: Record<string, string> = {
  credentialMissing: "The provider's credential is not set on this server.",
  providerDisabled: "The provider is switched off on this server.",
  providerEligibilityUnresolved:
    "No eligibility determination is recorded for this provider. Its terms must be confirmed to cover this product's audience — which includes users under 18 — before this route may narrate.",
  providerEligibilityProhibited:
    "The provider's terms were determined not to cover this product's audience, so this route may not narrate.",
  providerNotApproved:
    "This provider is not approved for production egress in this runtime.",
  providerNotConfigured: "No narration provider is configured for this locale.",
  routeDisabled: "This route is turned off.",
  invalidRoute: "The stored route is not valid and has been left unapplied.",
};

function voiceForProvider(
  spec: NarrationProviderSpec | undefined,
  locale: string,
  previous: string,
): string {
  if (!spec) return previous;
  // A voice from another vendor is never kept: a bare Gemini name is not an Azure
  // voice and the reverse is a different naming scheme entirely.
  if (previous && spec.voices.includes(previous)) return previous;
  if (spec.default_voice) return spec.default_voice;
  const prefix = `${locale.toLowerCase()}-`;
  return (
    spec.voices.find((voice) => voice.toLowerCase().startsWith(prefix)) ??
    spec.voices[0] ??
    ""
  );
}

export default function NarrationProvidersSettingsPage() {
  const { t } = useTranslation();
  const [payload, setPayload] = useState<NarrationRoutesPayload | null>(null);
  const [draft, setDraft] = useState<NarrationRoute[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<"" | "validate" | "save">("");
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const loaded = await getNarrationRoutes();
      setPayload(loaded);
      setDraft(loaded.routes);
      setMessage("");
      setFailed(false);
    } catch (error) {
      setFailed(true);
      setMessage(
        error instanceof Error
          ? error.message
          : t("Narration settings could not be loaded."),
      );
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    void load();
  }, [load]);

  const states = useMemo<Record<string, NarrationRouteState>>(() => {
    const map: Record<string, NarrationRouteState> = {};
    for (const state of payload?.states ?? []) map[state.locale] = state;
    return map;
  }, [payload]);

  const dirty = useMemo(() => {
    if (!payload) return false;
    return JSON.stringify(payload.routes) !== JSON.stringify(draft);
  }, [payload, draft]);

  const providers = useMemo(() => payload?.providers ?? [], [payload]);
  const specFor = useCallback(
    (provider: string) => providers.find((item) => item.provider === provider),
    [providers],
  );

  const update = (locale: string, patch: Partial<NarrationRoute>) => {
    setDraft((current) =>
      current.map((route) =>
        route.locale === locale ? { ...route, ...patch } : route,
      ),
    );
    setMessage("");
  };

  const changeProvider = (locale: string, provider: string) => {
    const spec = specFor(provider);
    const current = draft.find((route) => route.locale === locale);
    update(locale, {
      provider,
      model: spec?.default_model ?? "",
      voice: voiceForProvider(spec, locale, spec?.default_voice ?? ""),
      // Azure standard voices ignore a speaking style, so keeping one would let
      // the form claim an accent the provider silently drops.
      style: spec?.supports_style ? (current?.style ?? "") : "",
    });
  };

  const validate = async () => {
    setBusy("validate");
    setMessage("");
    try {
      const result = await validateNarrationRoutes(draft);
      setFailed(!result.valid);
      setMessage(
        result.valid
          ? t("Every route is valid. Nothing was saved and nothing was sent.")
          : result.results
              .filter((row) => !row.ok)
              .map((row) => `${row.locale}: ${row.detail || row.reason_key}`)
              .join(" · "),
      );
    } catch (error) {
      setFailed(true);
      setMessage(
        error instanceof Error ? error.message : t("Validation failed."),
      );
    } finally {
      setBusy("");
    }
  };

  const save = async () => {
    setBusy("save");
    setMessage("");
    try {
      // Validate first: the backend refuses a partially valid table anyway, and
      // doing it here turns one opaque 400 into the specific bad row.
      const result = await validateNarrationRoutes(draft);
      if (!result.valid) {
        setFailed(true);
        setMessage(
          result.results
            .filter((row) => !row.ok)
            .map((row) => `${row.locale}: ${row.detail || row.reason_key}`)
            .join(" · "),
        );
        return;
      }
      const saved = await saveNarrationRoutes(draft);
      setPayload(saved);
      setDraft(saved.routes);
      setFailed(false);
      setMessage(
        t("Saved. The next narration job uses these routes; finished audio is unchanged."),
      );
    } catch (error) {
      setFailed(true);
      setMessage(
        error instanceof Error ? error.message : t("Saving failed."),
      );
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="space-y-6">
      <SettingsPageHeader
        title={t("Narration providers")}
        description={t(
          "Choose which speech provider narrates each language. This stores routing only — provider credentials stay in the server environment.",
        )}
      />

      <div className="rounded-xl border border-[var(--border)] p-4 text-sm">
        <p className="flex items-start gap-2">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            {t(
              "A provider being selected here does not make it ready. A lesson speaks only when the route is valid, the credential is present, the provider is switched on, and your operator has approved it for external egress.",
            )}
          </span>
        </p>
        <p className="mt-2 flex items-start gap-2">
          <span>
            {t(
              "Some routes also need an eligibility determination: Google's terms for Gemini TTS exclude applications likely to be used by people under 18, and declaring an adult-only audience does not by itself remove that restriction. That determination is recorded on the server, not on this page.",
            )}
          </span>
        </p>
        {payload?.storage && (
          <p className="mt-2 font-mono text-xs text-[var(--muted-foreground)]">
            {t("Stored in")} {payload.storage}
          </p>
        )}
      </div>

      {loading ? (
        <p className="flex items-center gap-2 text-sm" role="status">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          {t("Loading narration routes…")}
        </p>
      ) : (
        <>
          <div className="space-y-4">
            {draft.map((route) => {
              const spec = specFor(route.provider);
              const state = states[route.locale];
              const issueKey = state?.reason_key ?? "";
              const id = `route-${route.locale}`;
              return (
                <fieldset
                  key={route.locale}
                  className="space-y-4 rounded-xl border border-[var(--border)] p-4"
                >
                  <legend className="px-1 text-sm font-medium">
                    {LOCALE_LABELS[route.locale] ?? route.locale}
                  </legend>

                  <div className="space-y-2">
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-xs ${
                        state?.ready
                          ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
                          : "bg-amber-500/10 text-amber-700 dark:text-amber-400"
                      }`}
                    >
                      {state?.ready
                        ? t("Ready to narrate")
                        : t("Cannot narrate yet")}
                    </span>
                    {/*
                      Independent checks, each named for what it is. A single "not
                      ready" would send an operator hunting in the wrong place: a
                      missing key, a disabled provider, an unresolved audience
                      determination and an unapproved provider are four different
                      problems with four different fixes.
                    */}
                    <ul
                      className="flex flex-wrap gap-x-3 gap-y-1 text-xs"
                      aria-label={t("Readiness checks")}
                    >
                      {[
                        {
                          ok: state?.configured,
                          yes: t("Route saved"),
                          no: t("No route saved"),
                        },
                        {
                          ok: state?.credential_present,
                          yes: t("Credential present"),
                          no: t("Credential missing"),
                        },
                        {
                          ok: state?.available,
                          yes: t("Provider switched on"),
                          no: t("Provider switched off"),
                        },
                        {
                          ok: state?.eligible,
                          yes: t("Eligibility determined"),
                          no: t("Audience eligibility unresolved"),
                        },
                        {
                          ok: state?.approved,
                          yes: t("Approved for external egress"),
                          no: t("Not approved for external egress"),
                        },
                      ].map((check) => (
                        <li
                          key={check.yes}
                          className={
                            check.ok
                              ? "text-emerald-700 dark:text-emerald-400"
                              : "text-[var(--muted-foreground)]"
                          }
                        >
                          {check.ok ? check.yes : check.no}
                        </li>
                      ))}
                    </ul>
                  </div>

                  {issueKey && REASON_COPY[issueKey] && (
                    <p className="text-xs text-[var(--muted-foreground)]">
                      {t(REASON_COPY[issueKey])}
                    </p>
                  )}

                  {/*
                    The outstanding work is listed, not merely summarised: an
                    unresolved determination is a legal question with a recorded
                    answer, and there is deliberately no control on this page that
                    could stand in for it.
                  */}
                  {(state?.eligibility_requirements?.length ?? 0) > 0 && (
                    <div className="rounded-lg border border-[var(--border)] p-3">
                      <p className="mb-1 text-xs font-medium">
                        {t("Before this route can narrate")}
                      </p>
                      <ol className="list-decimal space-y-1 ps-5 text-xs text-[var(--muted-foreground)]">
                        {(state?.eligibility_requirements ?? []).map((requirement) => (
                          <li key={requirement}>{requirement}</li>
                        ))}
                      </ol>
                      <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                        {t(
                          "A recorded determination is set on the server, not on this page: it cannot be granted by a setting here.",
                        )}
                      </p>
                    </div>
                  )}

                  <div className="grid gap-4 sm:grid-cols-2">
                    <label className="block text-sm" htmlFor={`${id}-provider`}>
                      <span className="mb-1 block">{t("Provider")}</span>
                      <select
                        id={`${id}-provider`}
                        value={route.provider}
                        onChange={(event) =>
                          changeProvider(route.locale, event.target.value)
                        }
                        className="w-full rounded-lg border border-[var(--border)] bg-transparent px-3 py-2"
                      >
                        {providers.map((item) => (
                          <option key={item.provider} value={item.provider}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label className="block text-sm" htmlFor={`${id}-model`}>
                      <span className="mb-1 block">{t("Model")}</span>
                      <select
                        id={`${id}-model`}
                        value={route.model}
                        onChange={(event) =>
                          update(route.locale, { model: event.target.value })
                        }
                        className="w-full rounded-lg border border-[var(--border)] bg-transparent px-3 py-2 font-mono text-xs"
                      >
                        {(spec?.models ?? []).map((model) => (
                          <option key={model} value={model}>
                            {model}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label className="block text-sm" htmlFor={`${id}-voice`}>
                      <span className="mb-1 block">{t("Voice")}</span>
                      <select
                        id={`${id}-voice`}
                        value={route.voice}
                        onChange={(event) =>
                          update(route.locale, { voice: event.target.value })
                        }
                        className="w-full rounded-lg border border-[var(--border)] bg-transparent px-3 py-2 font-mono text-xs"
                      >
                        {(spec?.voices ?? []).map((voice) => (
                          <option key={voice} value={voice}>
                            {voice}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label
                      className="flex items-center justify-between gap-4 self-end text-sm"
                      htmlFor={`${id}-enabled`}
                    >
                      <span>{t("Narrate this language")}</span>
                      <input
                        id={`${id}-enabled`}
                        type="checkbox"
                        checked={route.enabled}
                        onChange={(event) =>
                          update(route.locale, { enabled: event.target.checked })
                        }
                        className="h-5 w-5 rounded border-[var(--border)]"
                      />
                    </label>
                  </div>

                  {spec?.supports_style && (
                    <label className="block text-sm" htmlFor={`${id}-style`}>
                      <span className="mb-1 block">
                        {t("Speaking style (optional)")}
                      </span>
                      <textarea
                        id={`${id}-style`}
                        value={route.style}
                        dir="auto"
                        rows={3}
                        onChange={(event) =>
                          update(route.locale, { style: event.target.value })
                        }
                        className="w-full rounded-lg border border-[var(--border)] bg-transparent px-3 py-2 text-xs"
                      />
                      <span className="mt-1 block text-xs text-[var(--muted-foreground)]">
                        {t(
                          "Guidance, not a guarantee: the provider may not follow an accent instruction exactly.",
                        )}
                      </span>
                    </label>
                  )}
                </fieldset>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => void validate()}
              disabled={busy !== "" || !draft.length}
              className="rounded-lg border border-[var(--border)] px-3 py-2 text-sm disabled:opacity-50"
            >
              {busy === "validate" ? t("Checking…") : t("Check routes")}
            </button>
            <button
              type="button"
              onClick={() => void save()}
              disabled={busy !== "" || !dirty}
              className="rounded-lg bg-[var(--primary)] px-3 py-2 text-sm text-[var(--primary-foreground)] disabled:opacity-50"
            >
              {busy === "save" ? t("Saving…") : t("Save routes")}
            </button>
            <button
              type="button"
              onClick={() => void load()}
              disabled={busy !== ""}
              className="rounded-lg border border-[var(--border)] px-3 py-2 text-sm disabled:opacity-50"
            >
              {t("Reload")}
            </button>
            {dirty && (
              <span className="text-xs text-[var(--muted-foreground)]">
                {t("Unsaved changes")}
              </span>
            )}
          </div>

          {message && (
            <p
              role="status"
              aria-live="polite"
              className={`flex items-start gap-2 text-sm ${
                failed
                  ? "text-rose-600 dark:text-rose-400"
                  : "text-[var(--muted-foreground)]"
              }`}
            >
              {failed ? (
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              ) : (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              )}
              {message}
            </p>
          )}
        </>
      )}
    </div>
  );
}
