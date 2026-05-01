"use client";

import { useRouter } from "next/navigation";

import { AccountMenu } from "./account-menu";
import { RecentChats } from "./recent-chats";
import { SidebarItem, SidebarSection } from "./sidebar-section";
import { useShell } from "./shell-context";
import { WorkspaceSwitcher } from "./workspace-switcher";

export function Sidebar({ workspaceId }: { workspaceId?: string }) {
  const router = useRouter();
  const { setActiveTool, setNextAttachments, setRightPanelTab, setStreamEvents } = useShell();
  return (
    <aside className="flex h-screen w-[260px] shrink-0 flex-col border-r border-line bg-surface">
      <WorkspaceSwitcher currentWorkspaceId={workspaceId} />

      <SidebarSection>
        <SidebarItem
          onClick={() => {
            setActiveTool("auto");
            setNextAttachments([]);
            setStreamEvents([]);
            setRightPanelTab("brain");
            if (workspaceId) {
              router.push(`/workspaces/${workspaceId}`);
              window.dispatchEvent(new CustomEvent("dasman:new-research-chat"));
            } else {
              router.push("/dashboard");
            }
          }}
        >
          New research chat
        </SidebarItem>
      </SidebarSection>

      <div className="flex-1 overflow-y-auto">
        <RecentChats />
      </div>

      <AccountMenu />
    </aside>
  );
}
