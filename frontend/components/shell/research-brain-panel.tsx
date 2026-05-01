"use client";

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { useRouter } from "next/navigation";

import type { WorkspaceResearchBrain } from "@/lib/api";
import { apiRequest, clearAuth, getAccessToken } from "@/lib/api";

export function ResearchBrainPanel({
  workspaceId,
  refreshKey,
}: {
  workspaceId?: string;
  refreshKey?: string | null;
}) {
  const router = useRouter();
  const [brain, setBrain] = useState<WorkspaceResearchBrain | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!workspaceId) {
      return;
    }
    let cancelled = false;
    async function loadBrain() {
      const token = getAccessToken();
      if (!token) {
        clearAuth();
        router.replace("/login");
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const response = await apiRequest<WorkspaceResearchBrain>(
          `/api/workspaces/${workspaceId}/research-brain`,
          { token },
        );
        if (!cancelled) {
          setBrain(response);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load Research Brain");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    loadBrain();
    return () => {
      cancelled = true;
    };
  }, [refreshKey, router, workspaceId]);

  if (!workspaceId) {
    return <p className="text-sm text-text-secondary">Open a workspace to see Research Brain.</p>;
  }
  if (loading && !brain) {
    return <p className="text-sm text-text-secondary">Loading Research Brain...</p>;
  }
  if (error) {
    return <p className="text-sm text-danger">{error}</p>;
  }

  const state = brain?.research_state;
  if (!state?.has_memory) {
    return (
      <div className="space-y-3">
        <PanelSection title="Research Brain">
          <p className="text-sm text-text-secondary">
            Run Discovery Lab or another workflow to build workspace-scoped research memory.
          </p>
        </PanelSection>
        <SafetyNote />
      </div>
    );
  }

  const strongest = state.strongest_direction ?? {};
  const strongestHypothesis = firstText(
    strongest,
    ["direction", "hypothesis", "short_title"],
    firstHypothesisText(state.active_hypotheses),
  );
  const rationale = firstText(strongest, [
    "why_this_direction_wins",
    "background_rationale",
    "recommended_first_study",
    "recommendation",
  ]);
  const evidence = state.evidence_map ?? {};
  const liveCounts = brain?.live_counts ?? {};

  return (
    <div className="space-y-4">
      <PanelSection title="Current Objective">
        <p className="text-sm leading-relaxed text-text-secondary">
          {state.current_research_goal || "No objective captured yet."}
        </p>
      </PanelSection>

      <PanelSection title="Strongest Hypothesis">
        <p className="text-sm font-medium leading-relaxed text-text">
          {strongestHypothesis || "No strongest hypothesis captured yet."}
        </p>
        {rationale ? (
          <p className="mt-2 text-sm leading-relaxed text-text-secondary">{rationale}</p>
        ) : null}
      </PanelSection>

      <PanelSection title="Mechanisms / Open Targets">
        <CompactList
          items={[
            ...objectListToStrings(state.mechanisms, ["mechanism", "source"]),
            ...objectListToStrings(valueAsList(evidence.open_targets), ["title", "external_id"]),
          ]}
          empty="No mechanisms or Open Targets captured yet."
        />
      </PanelSection>

      <PanelSection title="Evidence Map">
        <CompactList
          items={[
            ...objectListToStrings(valueAsList(evidence.supporting_claims), [
              "claim",
              "confidence",
            ]),
            ...objectListToStrings(valueAsList(evidence.limitations_or_weak_evidence), [
              "gap",
              "why_it_matters",
            ]),
          ]}
          empty="No evidence map captured yet."
        />
      </PanelSection>

      <PanelSection title="Evidence Gaps">
        <CompactList
          items={[
            ...objectListToStrings(valueAsList(evidence.limitations_or_weak_evidence), [
              "gap",
              "why_it_matters",
            ]),
            ...valueAsList(evidence.translation_limitations).map(String),
            ...objectListToStrings(valueAsList(evidence.dataset_reuse_opportunities), [
              "dataset_reuse_opportunity",
              "translation_limitation",
            ]),
          ]}
          empty="No evidence gaps captured yet."
        />
      </PanelSection>

      <PanelSection title="Open Questions">
        <CompactList
          items={objectListToStrings(state.open_questions, ["question", "why_it_matters"])}
          empty="No open questions captured yet."
        />
      </PanelSection>

      <PanelSection title="Next Steps">
        <CompactList items={state.next_steps ?? []} empty="No next steps captured yet." />
      </PanelSection>

      <PanelSection title="Workspace Counts">
        <div className="space-y-2 text-xs text-text-secondary">
          <p>{countLabel(valueAsList(evidence.sources).length, "source")}</p>
          <p>{countLabel(numberCount(liveCounts.runs), "run")}</p>
          <p>{countLabel(numberCount(liveCounts.reports), "report")}</p>
          <p>{countLabel(numberCount(liveCounts.files), "file")}</p>
          <p>{countLabel(numberCount(liveCounts.datasets), "dataset")}</p>
          <p>{countLabel(numberCount(liveCounts.images), "image")}</p>
        </div>
      </PanelSection>

      <SafetyNote updatedAt={state.updated_at} />
    </div>
  );
}

function PanelSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-line bg-card p-3">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-text-muted">{title}</h3>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function CompactList({ items, empty }: { items: string[]; empty: string }) {
  const visible = items.filter(Boolean).slice(0, 5);
  if (!visible.length) {
    return <p className="text-sm text-text-secondary">{empty}</p>;
  }
  return (
    <ul className="space-y-1.5">
      {visible.map((item, index) => (
        <li key={`${item}-${index}`} className="text-sm leading-relaxed text-text-secondary">
          {item}
        </li>
      ))}
    </ul>
  );
}

function SafetyNote({ updatedAt }: { updatedAt?: string }) {
  return (
    <p className="text-xs leading-relaxed text-text-muted">
      Workspace scoped only. Uses backend-owned summaries and metadata; no raw dataset rows or
      image bytes. {updatedAt ? `Updated ${new Date(updatedAt).toLocaleString()}.` : null}
    </p>
  );
}

function firstHypothesisText(items: Array<Record<string, unknown>> | undefined) {
  const first = items?.[0];
  return firstText(first, ["hypothesis", "short_title"]);
}

function firstText(
  value: Record<string, unknown> | undefined,
  keys: string[],
  fallback = "",
) {
  if (!value) {
    return fallback;
  }
  for (const key of keys) {
    const text = value[key];
    if (typeof text === "string" && text.trim()) {
      return text.trim();
    }
  }
  return fallback;
}

function objectListToStrings(value: unknown, keys: string[]) {
  return valueAsList(value)
    .map((item) => {
      if (typeof item === "string") {
        return item;
      }
      if (!item || typeof item !== "object") {
        return "";
      }
      return keys
        .map((key) => (item as Record<string, unknown>)[key])
        .filter((part): part is string => typeof part === "string" && Boolean(part.trim()))
        .join(": ");
    })
    .filter(Boolean);
}

function valueAsList(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function countLabel(count: number, singular: string) {
  return `${count} ${singular}${count === 1 ? "" : "s"}`;
}

function numberCount(value: unknown) {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}
