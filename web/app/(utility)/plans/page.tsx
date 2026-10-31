"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import { ArrowLeft, Check, Info } from "lucide-react";

import {
  FeaturePage,
  PageHeader,
  pageActionClass,
  pageGridClass,
} from "@/components/layout/FeaturePage";
import { Button } from "@/components/ui/Button";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { normalizeLanguage } from "@/i18n/languages";
import {
  CommerceApiError,
  fetchCatalog,
  fetchMySubscription,
  startCheckout,
  type CatalogResponse,
  type SubscriptionResponse,
} from "@/lib/commerce-api";
import { checkoutReasonKey, formatPrice, intervalLabelKey } from "@/lib/commerce-display";

/**
 * Plan catalog.
 *
 * Every value shown here comes from the operator catalog. When no plan or price
 * has been approved the page says so — it never renders a sample offer, an
 * invented price or a purchase button that cannot work.
 */
export default function PlansPage() {
  const router = useRouter();
  const { t, i18n } = useTranslation();
  const locale = normalizeLanguage(i18n.language);
  const { enabled, authenticated, loading: authLoading } = useAuthStatus();

  const [catalog, setCatalog] = useState<CatalogResponse | null>(null);
  const [subscription, setSubscription] = useState<SubscriptionResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>("");
  const [busyPlan, setBusyPlan] = useState<string | null>(null);

  useEffect(() => {
    if (authLoading) return;
    if (enabled && !authenticated) {
      router.replace("/login");
      return;
    }
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError("");
      try {
        const [catalogData, subscriptionData] = await Promise.all([
          fetchCatalog(locale),
          fetchMySubscription(locale),
        ]);
        if (cancelled) return;
        setCatalog(catalogData);
        setSubscription(subscriptionData);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof CommerceApiError && err.code === "entitlement-storage-unavailable"
            ? t("Subscription records are temporarily unavailable.")
            : t("Failed to load plans"),
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [authLoading, enabled, authenticated, locale, router, t]);

  const beginCheckout = useCallback(
    async (planId: string) => {
      setBusyPlan(planId);
      setError("");
      try {
        const session = await startCheckout(planId, locale);
        window.location.assign(session.redirect_url);
      } catch (err) {
        setError(
          err instanceof CommerceApiError
            ? t(checkoutReasonKey(err.code) ?? "Purchasing is not open yet.")
            : t("Purchasing is not open yet."),
        );
        setBusyPlan(null);
      }
    },
    [locale, t],
  );

  const checkoutOpen = Boolean(catalog?.checkout.available);
  const closedReason = checkoutReasonKey(catalog?.checkout.reason);
  const activePlans = subscription?.active_plan_ids ?? [];

  return (
    <FeaturePage>
      <div>
        <Link
          href="/profile"
          className="mb-4 inline-flex items-center gap-1.5 text-sm text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
        >
          <ArrowLeft size={16} />
          {t("Back")}
        </Link>
        <PageHeader
          title={t("Plans")}
          description={t("Approved plans and what each one includes")}
          action={
            <Link href="/subscription" className={pageActionClass("secondary")}>
              {t("My subscription")}
            </Link>
          }
        />
      </div>

      {error && (
        <div
          role="alert"
          className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400"
        >
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] py-16 text-center text-sm text-[var(--muted-foreground)]">
          {t("Loading…")}
        </div>
      ) : !catalog?.configured ? (
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] px-6 py-12 text-center">
          <h2 className="text-base font-semibold text-[var(--foreground)]">
            {t("No plans are available yet")}
          </h2>
          <p className="mx-auto mt-2 max-w-xl text-sm text-[var(--muted-foreground)]">
            {t(
              "No plan or price has been approved for sale yet. When plans are configured they will be listed here.",
            )}
          </p>
        </div>
      ) : (
        <>
          {!checkoutOpen && closedReason && (
            <div
              id="checkout-note"
              className="mb-4 flex items-start gap-2 rounded-lg border border-[var(--border)] bg-[var(--muted)]/40 px-4 py-3 text-sm text-[var(--muted-foreground)]"
            >
              <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
              <span>{t(closedReason)}</span>
            </div>
          )}

          <ul className={`${pageGridClass(2)} list-none`}>
            {catalog.plans.map((plan) => {
              const price = formatPrice(plan.price, locale);
              const intervalKey = intervalLabelKey(plan.price?.interval);
              const isCurrent = activePlans.includes(plan.id);
              const headingId = `plan-${plan.id}-heading`;
              return (
                <li
                  key={plan.id}
                  className="flex flex-col rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6"
                >
                  <div className="flex items-start justify-between gap-3">
                    <h2
                      id={headingId}
                      className="text-base font-semibold text-[var(--foreground)]"
                    >
                      {plan.name}
                    </h2>
                    {isCurrent && (
                      <span className="shrink-0 rounded-full bg-[var(--primary)]/10 px-2.5 py-0.5 text-xs font-medium text-[var(--primary)]">
                        {t("Current plan")}
                      </span>
                    )}
                  </div>

                  <p className="mt-2 text-sm text-[var(--muted-foreground)]">
                    {price ? (
                      <>
                        <span className="text-lg font-semibold text-[var(--foreground)]">
                          {price}
                        </span>
                        {intervalKey && <span className="ms-1.5">{t(intervalKey)}</span>}
                      </>
                    ) : (
                      t("Price not configured")
                    )}
                  </p>

                  {plan.description && (
                    <p className="mt-2 text-sm text-[var(--muted-foreground)]">
                      {plan.description}
                    </p>
                  )}

                  {typeof plan.trial_days === "number" && plan.trial_days > 0 && (
                    <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                      {t("Free trial: {{days}} days", { days: plan.trial_days })}
                    </p>
                  )}

                  {plan.features.length > 0 && (
                    <>
                      <h3 className="mt-4 text-xs font-medium uppercase tracking-wider text-[var(--muted-foreground)]">
                        {t("Included")}
                      </h3>
                      <ul className="mt-2 space-y-1.5 text-sm text-[var(--foreground)]">
                        {plan.features.map((feature) => (
                          <li key={feature} className="flex items-start gap-2">
                            <Check
                              size={15}
                              className="mt-0.5 shrink-0 text-[var(--primary)]"
                              aria-hidden="true"
                            />
                            <span>{feature}</span>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}

                  <div className="mt-5">
                    {isCurrent ? (
                      <Button variant="secondary" disabled className="w-full">
                        {t("Current plan")}
                      </Button>
                    ) : checkoutOpen ? (
                      <Button
                        className="w-full"
                        loading={busyPlan === plan.id}
                        onClick={() => void beginCheckout(plan.id)}
                      >
                        {t("Subscribe")}
                      </Button>
                    ) : (
                      <Button
                        variant="secondary"
                        disabled
                        className="w-full"
                        aria-describedby="checkout-note"
                      >
                        {t("Purchasing is not open yet")}
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </FeaturePage>
  );
}
