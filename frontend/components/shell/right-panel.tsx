"use client";

import { cn } from "@/lib/cn";

import { RunTimeline } from "./run-timeline";
import { useShell, type RightPanelTabId } from "./shell-context";
import { SourcesList } from "./sources-list";

const TABS: Array<{ id: RightPanelTabId; label: string }> = [
  { id: "run", label: "Run" },
  { id: "sources", label: "Sources" },
  { id: "artifacts", label: "Artifacts" },
  { id: "files", label: "Files" },
];

export function RightPanel({
  collapsed,
  onToggle,
}: {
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
        <p className="text-sm font-medium text-text">Context</p>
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
        {rightPanelTab === "run" ? (
          <RunTimeline run={latestRun} events={streamEvents} />
        ) : rightPanelTab === "sources" ? (
          <SourcesList run={latestRun} />
        ) : rightPanelTab === "artifacts" ? (
          <p className="text-sm text-text-secondary">
            Hypotheses, study designs, and reports generated in this workspace will appear here.
          </p>
        ) : (
          <p className="text-sm text-text-secondary">
            Datasets and images uploaded to this workspace will appear here.
          </p>
        )}
      </div>
    </aside>
  );
}
