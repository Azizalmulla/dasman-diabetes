"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import type { WorkspaceOverview } from "@/lib/api";
import { apiRequest, clearAuth, getAccessToken } from "@/lib/api";

export function ArtifactsPanel({
  workspaceId,
  refreshKey,
}: {
  workspaceId?: string;
  refreshKey?: string | null;
}) {
  const router = useRouter();
  const [overview, setOverview] = useState<WorkspaceOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!workspaceId) {
      return;
    }
    let cancelled = false;
    async function loadArtifacts() {
      const token = getAccessToken();
      if (!token) {
        clearAuth();
        router.replace("/login");
        return;
      }
      setError(null);
      try {
        const response = await apiRequest<WorkspaceOverview>(
          `/api/workspaces/${workspaceId}/overview`,
          { token },
        );
        if (!cancelled) {
          setOverview(response);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load artifacts");
        }
      }
    }
    loadArtifacts();
    return () => {
      cancelled = true;
    };
  }, [refreshKey, router, workspaceId]);

  if (!workspaceId) {
    return <p className="text-sm text-text-secondary">Open a workspace to see outputs.</p>;
  }
  if (error) {
    return <p className="text-sm text-danger">{error}</p>;
  }
  if (!overview) {
    return <p className="text-sm text-text-secondary">Loading outputs...</p>;
  }
  const outputs = [
    ...overview.saved_outputs.map((artifact) => ({
      id: artifact.id,
      label: artifact.source_label,
      title: artifact.title,
      excerpt: artifact.excerpt,
      agentRunId: artifact.agent_run_id,
      createdAt: artifact.created_at,
    })),
    ...overview.recent_agent_runs.map((run) => ({
      id: run.id,
      label: outputLabel(run.mode),
      title: run.prompt || outputLabel(run.mode),
      excerpt: [
        run.status,
        run.evidence_status ? `evidence: ${run.evidence_status}` : "",
      ]
        .filter(Boolean)
        .join(" · "),
      agentRunId: run.id,
      createdAt: run.started_at,
    })),
    ...overview.recent_reports.map((report) => ({
      id: report.id,
      label: "Report",
      title: report.title,
      excerpt: report.excerpt,
      agentRunId: null,
      createdAt: report.created_at,
    })),
    ...overview.recent_analysis_jobs.map((job) => ({
      id: job.id,
      label: "Dataset analysis",
      title: job.question,
      excerpt: job.status,
      agentRunId: null,
      createdAt: job.created_at,
    })),
  ].sort((left, right) => new Date(right.createdAt).getTime() - new Date(left.createdAt).getTime());

  if (!outputs.length) {
    return (
      <p className="text-sm text-text-secondary">
        Research briefs, novelty assessments, study designs, reports, and analyses will appear here.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      {outputs.slice(0, 14).map((output) => (
        <button
          key={`${output.label}-${output.id}`}
          type="button"
          onClick={() => focusRun(output.agentRunId)}
          className="w-full rounded-lg border border-line bg-card p-3 text-left hover:bg-surface-2"
        >
          <p className="text-xs uppercase tracking-wide text-text-muted">
            {output.label}
          </p>
          <h3 className="mt-1 line-clamp-2 text-sm font-medium text-text">{output.title}</h3>
          <p className="mt-1 text-xs leading-relaxed text-text-secondary">
            {output.excerpt}
          </p>
          {output.agentRunId ? (
            <p className="mt-2 text-[11px] text-text-muted">Click to focus in chat.</p>
          ) : null}
        </button>
      ))}
    </div>
  );
}

function outputLabel(mode: string) {
  if (mode === "discovery") return "Discovery Research Brief";
  if (mode === "novelty") return "Novelty assessment";
  if (mode === "experiment") return "Experiment design";
  if (mode === "report") return "Report";
  if (mode === "dataset") return "Dataset analysis";
  if (mode === "imaging") return "Imaging summary";
  if (mode === "pdf") return "PDF summary";
  if (mode === "combined") return "Combined summary";
  return mode.replaceAll("_", " ");
}

function focusRun(agentRunId: string | null) {
  if (!agentRunId) return;
  const element = document.getElementById(`run-${agentRunId}`);
  if (element) {
    element.scrollIntoView({ block: "start", behavior: "smooth" });
    return;
  }
  window.location.hash = `run-${agentRunId}`;
}
