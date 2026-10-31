"use client";

import { useCallback, useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { useTranslation } from "react-i18next";
import { ShieldCheck } from "lucide-react";

import { Button } from "@/components/ui/Button";
import {
  fetchAuthStatus,
  invalidateAuthStatusCache,
  logout,
  subscribeAuthBoundary,
} from "@/lib/auth";
import {
  acknowledgeAgeDeclaration,
  acknowledgementErrorMessage,
  declarationText,
  needsAgeDeclaration,
  type AudienceView,
} from "@/lib/audience";

/**
 * The age-declaration gate.
 *
 * Rendered above every route in the application. It asks nothing of a signed-out
 * visitor (there is no account to ask) and nothing while the answer is unknown:
 * the backend already refuses gated routes, so the only thing a delay costs is a
 * moment of chrome, while blocking on every page load would cost every user a
 * flash of a screen they do not need.
 *
 * What it is not: an enforcement layer. The refusal lives in `require_auth`, so
 * this component can be skipped, deleted or bypassed with a DOM edit and the
 * account still cannot read a page. Its job is to make the refusal legible and to
 * offer the one action that clears it.
 *
 * It sits in the root layout, above the routes, and that layout does not remount
 * when the router moves between pages. Reading the answer once on mount was
 * therefore a defect: signing in happens *without* leaving the layout (the login
 * page calls `router.replace`), so the gate kept the signed-out answer — no
 * account, nothing to ask — and a freshly signed-in account landed in a shell
 * where every request was refused with no explanation on screen. It now re-reads
 * when the route changes and when the auth boundary moves.
 *
 * The second defect was the moment *before* the answer arrived. While the read
 * was in flight the gate had no standing to show, so it rendered the application
 * — which mounted the workspace navigation and the route behind it, and both
 * fired their protected queries into a server that was already refusing. A cold
 * load therefore began with a burst of `403`s that nothing on screen explained.
 * Nothing protected mounts now until the answer is known: the answer is the same
 * one the server used, so this is the existing boundary applied earlier, not a
 * second gate. A read that never returns releases the shell at
 * `AUDIENCE_READ_DEADLINE_MS` — the server refuses on its own, so a slow answer
 * costs a burst of refusals, never access, and never a blank screen.
 */
const AUDIENCE_READ_DEADLINE_MS = 2_000;

export default function AudienceGate({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation();
  const pathname = usePathname();
  const [audience, setAudience] = useState<AudienceView | null>(null);
  /** Whether the audience question has been answered at all, even by silence. */
  const [answered, setAnswered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const status = await fetchAuthStatus();
    return status?.audience ?? null;
  }, []);

  useEffect(() => {
    let alive = true;
    void refresh().then((next) => {
      if (!alive) return;
      setAudience(next);
      setAnswered(true);
    });
    const deadline = window.setTimeout(() => {
      if (alive) setAnswered(true);
    }, AUDIENCE_READ_DEADLINE_MS);
    return () => {
      alive = false;
      window.clearTimeout(deadline);
    };
  }, [pathname, refresh]);

  // Sign-in and sign-out both move the boundary without changing the path on
  // some flows; this keeps the gate in step with whichever happened.
  useEffect(() => {
    let alive = true;
    const unsubscribe = subscribeAuthBoundary(() => {
      void refresh().then((next) => {
        if (!alive) return;
        setAudience(next);
        setAnswered(true);
      });
    });
    return () => {
      alive = false;
      unsubscribe();
    };
  }, [refresh]);

  const accept = useCallback(async () => {
    const policyVersion = audience?.policy?.policy_version ?? "";
    setBusy(true);
    setError(null);
    try {
      await acknowledgeAgeDeclaration(policyVersion);
      // Every provider in the shell cached requests made while the account was
      // gated; a reload is the one reset that cannot leave a stale 403 behind.
      invalidateAuthStatusCache();
      window.location.reload();
    } catch (err) {
      // Translated through the catalog when the server named a reason it can
      // explain; the raw sentence is the fallback, not the default.
      setError(acknowledgementErrorMessage(err, t));
      setBusy(false);
    }
  }, [audience, t]);

  const signOut = useCallback(async () => {
    await logout();
    invalidateAuthStatusCache();
    window.location.assign("/login");
  }, []);

  // Nothing protected mounts before the standing is known. The alternative —
  // rendering the shell and covering it — is what made a cold load begin with
  // refusals the person could not read.
  if (!answered) return null;
  if (!needsAgeDeclaration(audience)) return <>{children}</>;
  const policy = audience!.policy;
  const localInstall = audience!.account?.scope === "local_install";

  return (
    <div
      className="fixed inset-0 z-[9999] flex items-center justify-center bg-[var(--background)] px-4 py-10"
      role="dialog"
      aria-modal="true"
      aria-labelledby="audience-declaration-heading"
      aria-describedby="audience-declaration-body"
    >
      <div className="w-full max-w-lg rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6 shadow-sm">
        <div className="flex items-center gap-2.5">
          <ShieldCheck size={18} aria-hidden="true" className="text-[var(--foreground)]" />
          <h1
            id="audience-declaration-heading"
            className="text-lg font-semibold text-[var(--foreground)]"
          >
            {t("Adults only")}
          </h1>
        </div>

        <p
          id="audience-declaration-body"
          className="mt-3 text-sm text-[var(--muted-foreground)]"
        >
          {localInstall
            ? t(
                "This installation is offered to adults aged {{age}} and over. It needs to confirm this before it can be used.",
                { age: policy.min_age },
              )
            : t(
                "This deployment is offered to adults aged {{age}} and over. Your account needs to confirm this before you can continue.",
                { age: policy.min_age },
              )}
        </p>

        {/*
          The declaration is the server's sentence, rendered through the catalogs
          so it is read in the reader's language. A translation cannot change what
          is being agreed to without changing the version, and the version is what
          the record names — so the words on screen and the words on file stay the
          same promise.
        */}
        <blockquote className="mt-4 rounded-lg border border-[var(--border)] bg-[var(--background)]/60 px-4 py-3 text-sm text-[var(--foreground)]">
          {declarationText(policy, t)}
        </blockquote>

        <p className="mt-3 text-xs text-[var(--muted-foreground)]">
          {t(
            "This is a declaration, not age verification. Nothing else is collected to check it.",
          )}
        </p>

        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
          {t("Declaration version {{version}}", { version: policy.policy_version })}
        </p>

        {error && (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400"
          >
            {error}
          </div>
        )}

        <div className="mt-6 flex flex-wrap items-center gap-2">
          <Button onClick={() => void accept()} loading={busy} disabled={busy}>
            {t("I am {{age}} or older", { age: policy.min_age })}
          </Button>
          {/*
            A single-user install has no session to end, so offering "sign out"
            would be a button that navigates a person in a circle.
          */}
          {!localInstall && (
            <Button variant="secondary" onClick={() => void signOut()} disabled={busy}>
              {t("Sign out")}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
