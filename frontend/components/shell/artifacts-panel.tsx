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
    return <p className="text-sm text-text-secondary">Open a workspace to see artifacts.</p>;
  }
  if (error) {
    return <p className="text-sm text-danger">{error}</p>;
  }
  if (!overview) {
    return <p className="text-sm text-text-secondary">Loading artifacts...</p>;
  }
  if (!overview.saved_outputs.length) {
    return (
      <p className="text-sm text-text-secondary">
        Hypotheses, study designs, and reports generated in this workspace will appear here.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      {overview.saved_outputs.slice(0, 10).map((artifact) => (
        <article key={artifact.id} className="rounded-lg border border-line bg-card p-3">
          <p className="text-xs uppercase tracking-wide text-text-muted">
            {artifact.source_label}
          </p>
          <h3 className="mt-1 text-sm font-medium text-text">{artifact.title}</h3>
          <p className="mt-1 text-xs leading-relaxed text-text-secondary">
            {artifact.excerpt}
          </p>
        </article>
      ))}
    </div>
  );
}
