"use client";

import { useEffect } from "react";

import { Empty } from "@/components/ui";
import type { ChatThread } from "@/lib/api";
import { apiRequest, getAccessToken } from "@/lib/api";

import { SidebarItem, SidebarSection } from "./sidebar-section";
import { useShell } from "./shell-context";

export function RecentChats({ workspaceId }: { workspaceId?: string }) {
  const { chatThreads, currentChatThreadId, setChatThreads, setCurrentChatThreadId } = useShell();

  useEffect(() => {
    if (!workspaceId) {
      setChatThreads([]);
      setCurrentChatThreadId(null);
      return;
    }
    const token = getAccessToken();
    if (!token) return;
    let cancelled = false;
    apiRequest<{ threads: ChatThread[] }>(`/api/workspaces/${workspaceId}/chat-threads`, {
      token,
    })
      .then((response) => {
        if (cancelled) return;
        setChatThreads(response.threads);
        setCurrentChatThreadId((current) => current ?? response.threads[0]?.id ?? null);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [setChatThreads, setCurrentChatThreadId, workspaceId]);

  return (
    <SidebarSection title="Recent chats">
      {!workspaceId || !chatThreads.length ? (
        <p className="px-2 py-2 text-xs leading-5 text-text-muted">No recent chats yet.</p>
      ) : (
        chatThreads.map((thread) => (
          <SidebarItem
            key={thread.id}
            active={thread.id === currentChatThreadId}
            onClick={() => {
              setCurrentChatThreadId(thread.id);
              window.dispatchEvent(
                new CustomEvent("dasman:select-research-chat", {
                  detail: { chatThreadId: thread.id },
                }),
              );
            }}
          >
            {thread.title || "Untitled research chat"}
          </SidebarItem>
        ))
      )}
    </SidebarSection>
  );
}

/** Used on the workspaces landing screen where there is no current workspace. */
export function RecentChatsEmpty() {
  return (
    <Empty
      title="No recent research chats"
      description="Open a workspace to start a new research conversation."
    />
  );
}
