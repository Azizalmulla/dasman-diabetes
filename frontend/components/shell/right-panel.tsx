"use client";

import { useEffect, useState } from "react";

import { cn } from "@/lib/cn";
import type { AgentRun, WorkspaceOverview } from "@/lib/api";
import { apiRequest, getAccessToken } from "@/lib/api";

import { FilesPanel } from "./files-panel";
import { ResearchBrainPanel } from "./research-brain-panel";
import { RunTimeline } from "./run-timeline";
import { useShell, type RightPanelTabId } from "./shell-context";
import { SourcesList } from "./sources-list";

const TABS: Array<{ id: RightPanelTabId; label: string }> = [
  { id: "brain", label: "Memory" },
  { id: "evidence", label: "Sources" },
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
      <div className="flex h-screen w-12 shrink-0 flex-col border-l border-line bg-surface">
        <button
          type="button"
          onClick={onToggle}
          className="m-2 rounded-xl border border-line bg-card px-2 py-2 text-xs text-text-secondary shadow-sm hover:bg-surface-2"
          aria-label="Show context panel"
        >
          {"<"}
        </button>
      </div>
    );
  }

  return (
    <aside className="flex h-screen w-[410px] shrink-0 flex-col border-l border-line bg-surface/90">
      <div className="border-b border-line px-4 py-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-sm font-semibold text-text">Workspace Context</p>
            <p className="mt-0.5 text-xs leading-5 text-text-muted">
              Memory, sources, files, and current run status.
            </p>
          </div>
        <button
          type="button"
          onClick={onToggle}
          className="rounded-xl px-2.5 py-1.5 text-xs text-text-secondary hover:bg-card"
          aria-label="Hide context panel"
        >
          Hide
        </button>
        </div>
      </div>

      <div className="border-b border-line px-3 py-2">
        <div className="grid grid-cols-4 gap-1 rounded-2xl bg-card/70 p-1 ring-1 ring-line">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setRightPanelTab(tab.id)}
            className={cn(
              "rounded-xl px-2 py-1.5 text-xs font-medium transition-colors",
              rightPanelTab === tab.id
                ? "bg-accent text-accent-foreground shadow-sm"
                : "text-text-secondary hover:bg-surface hover:text-text",
            )}
          >
            {tab.label}
          </button>
        ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-5">
        {rightPanelTab === "brain" ? (
          <ResearchBrainPanel workspaceId={workspaceId} refreshKey={visibleRun?.id ?? null} />
        ) : rightPanelTab === "evidence" ? (
          <SourcesList workspaceId={workspaceId} run={visibleRun} refreshKey={visibleRun?.id ?? null} />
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
