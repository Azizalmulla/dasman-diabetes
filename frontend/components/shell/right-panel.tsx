"use client";

import { cn } from "@/lib/cn";

import { ArtifactsPanel } from "./artifacts-panel";
import { FilesPanel } from "./files-panel";
import { ResearchBrainPanel } from "./research-brain-panel";
import { RunTimeline } from "./run-timeline";
import { useShell, type RightPanelTabId } from "./shell-context";
import { SourcesList } from "./sources-list";

const TABS: Array<{ id: RightPanelTabId; label: string }> = [
  { id: "brain", label: "Brain" },
  { id: "sources", label: "Sources" },
  { id: "artifacts", label: "Artifacts" },
  { id: "files", label: "Files" },
  { id: "run", label: "Run" },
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
        <p className="text-sm font-medium text-text">Research Brain</p>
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
          <ResearchBrainPanel workspaceId={workspaceId} refreshKey={latestRun?.id ?? null} />
        ) : rightPanelTab === "sources" ? (
          <SourcesList run={latestRun} />
        ) : rightPanelTab === "artifacts" ? (
          <ArtifactsPanel workspaceId={workspaceId} refreshKey={latestRun?.id ?? null} />
        ) : rightPanelTab === "files" ? (
          <FilesPanel workspaceId={workspaceId} />
        ) : (
          <RunTimeline run={latestRun} events={streamEvents} />
        )}
      </div>
    </aside>
  );
}
