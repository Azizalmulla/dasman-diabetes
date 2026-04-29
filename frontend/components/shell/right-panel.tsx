"use client";

import { useState, type ReactNode } from "react";

import { cn } from "@/lib/cn";

type TabId = "run" | "sources" | "artifacts" | "files";

const TABS: Array<{ id: TabId; label: string }> = [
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
  const [active, setActive] = useState<TabId>("run");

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
            onClick={() => setActive(tab.id)}
            className={cn(
              "px-3 py-2 text-sm",
              active === tab.id
                ? "border-b-2 border-text font-medium text-text"
                : "text-text-secondary hover:text-text",
            )}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto p-4">
        <RightPanelTab id={active} />
      </div>
    </aside>
  );
}

function RightPanelTab({ id }: { id: TabId }): ReactNode {
  const message = (() => {
    switch (id) {
      case "run":
        return "No active run. Start a tool from the sidebar to see its timeline here.";
      case "sources":
        return "Sources used by the current run will appear here.";
      case "artifacts":
        return "Hypotheses, study designs, and reports generated in this workspace will appear here.";
      case "files":
        return "Datasets and images uploaded to this workspace will appear here.";
    }
  })();
  return <p className="text-sm text-text-secondary">{message}</p>;
}
