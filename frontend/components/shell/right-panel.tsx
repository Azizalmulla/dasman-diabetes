"use client";

import { useEffect, useState } from "react";

import { cn } from "@/lib/cn";
import type { AgentRun, WorkspaceOverview } from "@/lib/api";
import { apiRequest, getAccessToken } from "@/lib/api";

import { ArtifactsPanel } from "./artifacts-panel";
import { FilesPanel } from "./files-panel";
import { ResearchBrainPanel } from "./research-brain-panel";
import { RunTimeline } from "./run-timeline";
import { useShell, type RightPanelTabId } from "./shell-context";
import { SourcesList } from "./sources-list";

const TABS: Array<{ id: RightPanelTabId; label: string }> = [
  { id: "brain", label: "Brain" },
  { id: "evidence", label: "Evidence" },
  { id: "outputs", label: "Outputs" },
  { id: "files", label: "Files" },
  { id: "activity", label: "Activity" },
];

export function RightPanel({
  workspaceId,
  collapsed,
  onToggle,
}: {
  workspaceId?: string;
  collapsed?: boolean;
  onToggle?: () => void;
}) {
  const { rightPanelTab, setRightPanelTab, latestRun, streamEvents } = useShell();
  const hydratedRun = useLatestWorkspaceRun(workspaceId, latestRun?.id ?? null);
  const visibleRun = latestRun ?? hydratedRun;

  if (collapsed) {
    return (
      <div className="flex h-screen w-10 shrink-0 flex-col border-l border-line bg-surface">
        <button
          type="button"
          onClick={onToggle}
          className="m-2 rounded-md border border-line bg-card px-2 py-2 text-xs text-text-secondary hover:bg-surface-2"
          aria-label="Show context panel"
        >
          {"<"}
        </button>
      </div>
    );
  }

  return (
    <aside className="flex h-screen w-[380px] shrink-0 flex-col border-l border-line bg-surface">
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <p className="text-sm font-medium text-text">Workspace Context</p>
        <button
          type="button"
          onClick={onToggle}
          className="rounded-md px-2 py-1 text-xs text-text-secondary hover:bg-surface-2"
          aria-label="Hide context panel"
        >
          Hide
        </button>
      </div>

      <div className="flex border-b border-line px-2">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setRightPanelTab(tab.id)}
            className={cn(
              "px-3 py-2 text-sm",
              rightPanelTab === tab.id
                ? "border-b-2 border-text font-medium text-text"
                : "border-b-2 border-transparent text-text-secondary hover:text-text",
            )}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto p-4">
        {rightPanelTab === "brain" ? (
          <ResearchBrainPanel workspaceId={workspaceId} refreshKey={visibleRun?.id ?? null} />
        ) : rightPanelTab === "evidence" ? (
          <SourcesList workspaceId={workspaceId} run={visibleRun} refreshKey={visibleRun?.id ?? null} />
        ) : rightPanelTab === "outputs" ? (
          <ArtifactsPanel workspaceId={workspaceId} refreshKey={visibleRun?.id ?? null} />
        ) : rightPanelTab === "files" ? (
          <FilesPanel workspaceId={workspaceId} />
        ) : (
          <RunTimeline run={visibleRun} events={streamEvents} />
        )}
      </div>
    </aside>
  );
}

function useLatestWorkspaceRun(workspaceId: string | undefined, refreshKey: string | null) {
  const [run, setRun] = useState<AgentRun | null>(null);

  useEffect(() => {
    if (!workspaceId) {
      return;
    }
    let cancelled = false;
    async function loadRun() {
      const token = getAccessToken();
      if (!token) return;
      try {
        const overview = await apiRequest<WorkspaceOverview>(
          `/api/workspaces/${workspaceId}/overview`,
          { token },
        );
        const latestRunId = overview.recent_agent_runs[0]?.id;
        if (!latestRunId) {
          if (!cancelled) setRun(null);
          return;
        }
        const response = await apiRequest<{ agent_run: AgentRun }>(
          `/api/agent-runs/${latestRunId}`,
          { token },
        );
        if (!cancelled) setRun(response.agent_run);
      } catch {
        if (!cancelled) setRun(null);
      }
    }
    loadRun();
    return () => {
      cancelled = true;
    };
  }, [refreshKey, workspaceId]);

  return run;
}
