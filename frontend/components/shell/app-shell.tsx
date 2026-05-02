"use client";

import { useState, type ReactNode } from "react";

import { RightPanel } from "./right-panel";
import { ShellProvider } from "./shell-context";
import { Sidebar } from "./sidebar";

export function AppShell({
  workspaceId,
  children,
  showRightPanel = true,
}: {
  workspaceId?: string;
  children: ReactNode;
  showRightPanel?: boolean;
}) {
  const [rightCollapsed, setRightCollapsed] = useState(false);

  return (
    <ShellProvider>
      <div className="flex h-screen w-full bg-canvas text-text">
        <Sidebar workspaceId={workspaceId} />
        <main className="flex h-screen flex-1 flex-col overflow-hidden bg-canvas">
          {children}
        </main>
        {showRightPanel ? (
          <RightPanel
            workspaceId={workspaceId}
            collapsed={rightCollapsed}
            onToggle={() => setRightCollapsed((value) => !value)}
          />
        ) : null}
      </div>
    </ShellProvider>
  );
}
