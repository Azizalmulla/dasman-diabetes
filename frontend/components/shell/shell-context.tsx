"use client";

import {
  createContext,
  useContext,
  useMemo,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";

import type { AgentRun } from "@/lib/api";
import type { ChatAttachment } from "@/lib/api";

import type { ToolId } from "./tools";

export type ActiveTool = "auto" | ToolId;
export type RightPanelTabId = "run" | "sources" | "artifacts" | "files";

export type ShellContextValue = {
  activeTool: ActiveTool;
  setActiveTool: Dispatch<SetStateAction<ActiveTool>>;
  latestRun: AgentRun | null;
  setLatestRun: Dispatch<SetStateAction<AgentRun | null>>;
  streamEvents: string[];
  setStreamEvents: Dispatch<SetStateAction<string[]>>;
  nextAttachment: ChatAttachment | null;
  setNextAttachment: Dispatch<SetStateAction<ChatAttachment | null>>;
  rightPanelTab: RightPanelTabId;
  setRightPanelTab: Dispatch<SetStateAction<RightPanelTabId>>;
};

const ShellContext = createContext<ShellContextValue | null>(null);

export function ShellProvider({ children }: { children: ReactNode }) {
  const [activeTool, setActiveTool] = useState<ActiveTool>("auto");
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [streamEvents, setStreamEvents] = useState<string[]>([]);
  const [nextAttachment, setNextAttachment] = useState<ChatAttachment | null>(null);
  const [rightPanelTab, setRightPanelTab] = useState<RightPanelTabId>("run");

  const value = useMemo<ShellContextValue>(
    () => ({
      activeTool,
      setActiveTool,
      latestRun,
      setLatestRun,
      streamEvents,
      setStreamEvents,
      nextAttachment,
      setNextAttachment,
      rightPanelTab,
      setRightPanelTab,
    }),
    [activeTool, latestRun, streamEvents, nextAttachment, rightPanelTab],
  );

  return <ShellContext.Provider value={value}>{children}</ShellContext.Provider>;
}

export function useShell() {
  const value = useContext(ShellContext);
  if (!value) {
    throw new Error("useShell must be used inside <ShellProvider>");
  }
  return value;
}
