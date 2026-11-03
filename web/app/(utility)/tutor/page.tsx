"use client";

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { FeaturePage, PageHeader } from "@/components/layout/FeaturePage";
import { Button } from "@/components/ui/Button";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { useRouter } from "next/navigation";
import { VisualRenderer } from "@/components/tutor/VisualRenderer";
import { fetchProviderStatus, postVisual, type ProviderStatus, type VisualSpec } from "@/lib/tutor-api";

export default function TutorPage() {
  const { t } = useTranslation();
  const router = useRouter();
  const { enabled, authenticated, loading: authLoading } = useAuthStatus();
  const [provider, setProvider] = useState<ProviderStatus | null>(null);
  const [visual, setVisual] = useState<VisualSpec | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (authLoading) return;
    if (enabled && !authenticated) {
      router.replace("/login");
      return;
    }
    void fetchProviderStatus().then(setProvider).catch(() => setProvider(null));
  }, [authLoading, enabled, authenticated, router]);

  const showDemoVisual = async () => {
    setBusy(true);
    try {
      const res = await postVisual({
        visual_type: "concept_map",
        title: "Sample concept map",
        concepts: [
          { id: "concept_a", label: "Concept A" },
          { id: "concept_b", label: "Concept B" },
        ],
        relations: [{ source: "concept_a", target: "concept_b", relation: "prerequisite" }],
      });
      setVisual(res.visual);
    } finally {
      setBusy(false);
    }
  };

  return (
    <FeaturePage>
      <PageHeader title={t("Visual Tutor")} description={t("Provider-independent tutoring foundation")} />
      <div className="space-y-4">
        <section className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6">
          <h2 className="text-sm font-semibold text-[var(--foreground)]">
            {t("Provider status")}
          </h2>
          <p className="mt-2 text-sm text-[var(--muted-foreground)]">
            {provider
              ? provider.available
                ? t("An approved AI provider is available.")
                : t("No approved AI provider is configured. AI-dependent explanations are unavailable.")
              : t("Loading provider status…")}
          </p>
        </section>

        <section className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-6">
          <h2 className="text-sm font-semibold text-[var(--foreground)]">
            {t("Deterministic visual example")}
          </h2>
          <p className="mt-2 text-sm text-[var(--muted-foreground)]">
            {t("This visualization is built from trusted course data, not from an AI provider.")}
          </p>
          <div className="mt-3">
            <Button onClick={() => void showDemoVisual()} disabled={busy}>
              {t("Show example visual")}
            </Button>
          </div>
          {visual && (
            <div className="mt-4">
              <VisualRenderer visual={visual} />
            </div>
          )}
        </section>
      </div>
    </FeaturePage>
  );
}
