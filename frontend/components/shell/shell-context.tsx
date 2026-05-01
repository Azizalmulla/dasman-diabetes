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

import type { AgentRun, ChatThread } from "@/lib/api";
import type { ChatAttachment } from "@/lib/api";

import type { ToolId } from "./tools";

export type ActiveTool = "auto" | ToolId;
export type RightPanelTabId = "brain" | "evidence" | "outputs" | "files" | "activity";

export type ShellContextValue = {
  activeTool: ActiveTool;
  setActiveTool: Dispatch<SetStateAction<ActiveTool>>;
  latestRun: AgentRun | null;
  setLatestRun: Dispatch<SetStateAction<AgentRun | null>>;
  streamEvents: string[];
  setStreamEvents: Dispatch<SetStateAction<string[]>>;
  nextAttachments: ChatAttachment[];
  setNextAttachments: Dispatch<SetStateAction<ChatAttachment[]>>;
  currentChatThreadId: string | null;
  setCurrentChatThreadId: Dispatch<SetStateAction<string | null>>;
  chatThreads: ChatThread[];
  setChatThreads: Dispatch<SetStateAction<ChatThread[]>>;
  rightPanelTab: RightPanelTabId;
  setRightPanelTab: Dispatch<SetStateAction<RightPanelTabId>>;
};

const ShellContext = createContext<ShellContextValue | null>(null);

export function ShellProvider({ children }: { children: ReactNode }) {
  const [activeTool, setActiveTool] = useState<ActiveTool>("auto");
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [streamEvents, setStreamEvents] = useState<string[]>([]);
  const [nextAttachments, setNextAttachments] = useState<ChatAttachment[]>([]);
  const [currentChatThreadId, setCurrentChatThreadId] = useState<string | null>(null);
  const [chatThreads, setChatThreads] = useState<ChatThread[]>([]);
  const [rightPanelTab, setRightPanelTab] = useState<RightPanelTabId>("brain");

  const value = useMemo<ShellContextValue>(
    () => ({
      activeTool,
      setActiveTool,
      latestRun,
      setLatestRun,
      streamEvents,
      setStreamEvents,
      nextAttachments,
      setNextAttachments,
      currentChatThreadId,
      setCurrentChatThreadId,
      chatThreads,
      setChatThreads,
      rightPanelTab,
      setRightPanelTab,
    }),
    [
      activeTool,
      latestRun,
      streamEvents,
      nextAttachments,
      currentChatThreadId,
      chatThreads,
      rightPanelTab,
    ],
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
