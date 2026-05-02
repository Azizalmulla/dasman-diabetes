"use client";

import { useRouter } from "next/navigation";

import type { ChatThread } from "@/lib/api";
import { apiRequest, getAccessToken } from "@/lib/api";

import { AccountMenu } from "./account-menu";
import { RecentChats } from "./recent-chats";
import { SidebarItem, SidebarSection } from "./sidebar-section";
import { useShell } from "./shell-context";
import { WorkspaceSwitcher } from "./workspace-switcher";

export function Sidebar({ workspaceId }: { workspaceId?: string }) {
  const router = useRouter();
  const {
    setActiveTool,
    setChatThreads,
    setCurrentChatThreadId,
    setNextAttachments,
    setRightPanelTab,
    setStreamEvents,
  } = useShell();
  return (
    <aside className="flex h-screen w-[272px] shrink-0 flex-col border-r border-line bg-surface/90">
      <WorkspaceSwitcher currentWorkspaceId={workspaceId} />

      <SidebarSection className="pt-4">
        <SidebarItem
          onClick={async () => {
            setActiveTool("auto");
            setNextAttachments([]);
            setStreamEvents([]);
            setRightPanelTab("brain");
            if (workspaceId) {
              const token = getAccessToken();
              if (!token) {
                router.push("/login");
                return;
              }
              const response = await apiRequest<{ thread: ChatThread }>(
                `/api/workspaces/${workspaceId}/chat-threads`,
                {
                  method: "POST",
                  token,
                  body: JSON.stringify({}),
                },
              );
              setCurrentChatThreadId(response.thread.id);
              setChatThreads((current) => [
                response.thread,
                ...current.filter((thread) => thread.id !== response.thread.id),
              ]);
              router.push(`/workspaces/${workspaceId}`);
              window.dispatchEvent(
                new CustomEvent("dasman:new-research-chat", {
                  detail: { chatThreadId: response.thread.id },
                }),
              );
            } else {
              router.push("/dashboard");
            }
          }}
        >
          <span className="flex items-center gap-2">
            <span className="flex size-6 items-center justify-center rounded-full bg-accent text-xs text-accent-foreground">
              +
            </span>
            New research chat
          </span>
        </SidebarItem>
      </SidebarSection>

      <div className="flex-1 overflow-y-auto">
        <RecentChats workspaceId={workspaceId} />
      </div>

      <AccountMenu />
    </aside>
  );
}
