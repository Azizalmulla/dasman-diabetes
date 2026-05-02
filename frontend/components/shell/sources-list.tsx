"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import type { AgentRun, EvidenceSource, WorkspaceResearchBrain } from "@/lib/api";
import { apiRequest, clearAuth, getAccessToken } from "@/lib/api";

function evidenceSources(run: AgentRun | null): EvidenceSource[] {
  if (!run) return [];
  const step = run.steps.find(
    (item) => item.agent_name === "external_evidence" || item.agent_name === "stub_evidence",
  );
  const stepSources = step?.output_json?.sources;
  const finalStep = run.steps.find((item) => item.agent_name === "final_response");
  const finalSources =
    finalStep?.output_json?.sources_used ?? finalStep?.output_json?.references_or_sources_used;
  return [
    ...(Array.isArray(stepSources) ? (stepSources as EvidenceSource[]) : []),
    ...(Array.isArray(finalSources) ? (finalSources as EvidenceSource[]) : []),
  ];
}

export function SourcesList({
  workspaceId,
  run,
  refreshKey,
}: {
  workspaceId?: string;
  run: AgentRun | null;
  refreshKey?: string | null;
}) {
  const router = useRouter();
  const [workspaceSources, setWorkspaceSources] = useState<EvidenceSource[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!workspaceId) return;
    let cancelled = false;
    async function loadWorkspaceEvidence() {
      const token = getAccessToken();
      if (!token) {
        clearAuth();
        router.replace("/login");
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const brain = await apiRequest<WorkspaceResearchBrain>(
          `/api/workspaces/${workspaceId}/research-brain`,
          { token },
        );
        const sources = brain.research_state.evidence_map?.sources;
        if (!cancelled) {
          setWorkspaceSources(Array.isArray(sources) ? (sources as EvidenceSource[]) : []);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load evidence");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    loadWorkspaceEvidence();
    return () => {
      cancelled = true;
    };
  }, [refreshKey, router, workspaceId]);

  const sources = useMemo(
    () => dedupeSources([...evidenceSources(run), ...workspaceSources]),
    [run, workspaceSources],
  );

  if (loading && !sources.length) {
    return <p className="text-sm text-text-secondary">Loading evidence...</p>;
  }
  if (error && !sources.length) {
    return <p className="text-sm text-danger">{error}</p>;
  }
  if (!run && !workspaceSources.length) {
    return (
      <p className="text-sm text-text-secondary">
        Sources from completed research workflows will appear here.
      </p>
    );
  }
  if (sources.length === 0) {
    return (
      <p className="text-sm text-text-secondary">
        No source records have been captured yet.
      </p>
    );
  }
  return (
    <ul className="space-y-3">
      {sources.map((source) => (
        <li key={source.source_id} className="rounded-2xl border border-line bg-card px-3.5 py-3.5 shadow-sm">
          <div className="mb-2 flex flex-wrap gap-1.5">
            <EvidenceBadge>{sourceLabel(source)}</EvidenceBadge>
            {source.evidence_tier ? <EvidenceBadge>{cleanLabel(source.evidence_tier)}</EvidenceBadge> : null}
            {source.species_context ? <EvidenceBadge>{source.species_context}</EvidenceBadge> : null}
            {source.imaging_source_type ? <EvidenceBadge>{cleanLabel(source.imaging_source_type)}</EvidenceBadge> : null}
          </div>
          <p className="text-sm font-medium text-text">
            {source.url ? (
              <a
                href={source.url}
                target="_blank"
                rel="noreferrer"
                className="underline underline-offset-4"
              >
                {source.title}
              </a>
            ) : (
              source.title
            )}
          </p>
          <p className="mt-0.5 text-xs text-text-muted">
            {source.source_name}
            {source.year_or_date ? ` · ${source.year_or_date}` : ""}
            {source.journal_or_venue ? ` · ${source.journal_or_venue}` : ""}
          </p>
          {source.relevance_reason ? (
            <p className="mt-1 text-xs text-text-secondary">{source.relevance_reason}</p>
          ) : null}
          {source.translation_limitation ? (
            <p className="mt-2 text-xs leading-relaxed text-text-secondary">
              {source.translation_limitation}
            </p>
          ) : null}
          {source.dataset_reuse_opportunity ? (
            <p className="mt-2 text-xs leading-relaxed text-text-secondary">
              Dataset reuse: {source.dataset_reuse_opportunity}
            </p>
          ) : null}
          <details className="mt-2">
            <summary className="cursor-pointer text-xs text-text-muted">Source details</summary>
            <dl className="mt-2 space-y-1 text-xs text-text-muted">
              <div>
                <dt className="inline font-medium">Source ID: </dt>
                <dd className="inline break-all">{source.source_id}</dd>
              </div>
              {source.external_id ? (
                <div>
                  <dt className="inline font-medium">External ID: </dt>
                  <dd className="inline break-all">{source.external_id}</dd>
                </div>
              ) : null}
              {source.access_notes ? (
                <div>
                  <dt className="inline font-medium">Access: </dt>
                  <dd className="inline">{source.access_notes}</dd>
                </div>
              ) : null}
              {source.license_notes ? (
                <div>
                  <dt className="inline font-medium">License: </dt>
                  <dd className="inline">{source.license_notes}</dd>
                </div>
              ) : null}
            </dl>
          </details>
        </li>
      ))}
    </ul>
  );
}

function dedupeSources(sources: EvidenceSource[]) {
  const seen = new Set<string>();
  return sources.filter((source) => {
    const key = source.source_id || `${source.source_type}:${source.title}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function EvidenceBadge({ children }: { children: string }) {
  return (
    <span className="rounded-full border border-line bg-surface px-2.5 py-1 text-[11px] font-medium text-text-muted">
      {children}
    </span>
  );
}

function sourceLabel(source: EvidenceSource) {
  if (source.source_type === "clinical_trials") return "ClinicalTrials.gov";
  if (source.source_type === "semantic_scholar") return "Semantic Scholar";
  if (source.source_type === "open_targets") return "Open Targets";
  if (source.source_type === "imaging_dataset_registry") return "Imaging Dataset";
  if (source.source_type === "bioimage_archive") return "BioImage Archive";
  if (source.source_type === "mgi") return "MGI";
  if (source.source_type === "idr") return "IDR";
  if (source.source_type === "pubmed") return "PubMed";
  if (source.source_type === "monarch") return "Monarch";
  return cleanLabel(source.source_type);
}

function cleanLabel(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
