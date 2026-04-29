"use client";

import { useRouter } from "next/navigation";

import { AccountMenu } from "./account-menu";
import { RecentChats } from "./recent-chats";
import { SidebarItem, SidebarSection } from "./sidebar-section";
import { ToolList } from "./tool-list";
import { WorkspaceSwitcher } from "./workspace-switcher";

export function Sidebar({ workspaceId }: { workspaceId?: string }) {
  const router = useRouter();
  return (
    <aside className="flex h-screen w-[260px] shrink-0 flex-col border-r border-line bg-surface">
      <WorkspaceSwitcher currentWorkspaceId={workspaceId} />

      <SidebarSection>
        <SidebarItem
          onClick={() => {
            if (workspaceId) {
              router.push(`/workspaces/${workspaceId}`);
            } else {
              router.push("/dashboard");
            }
          }}
        >
          New research chat
        </SidebarItem>
      </SidebarSection>

      {workspaceId ? <ToolList workspaceId={workspaceId} /> : null}

      <div className="flex-1 overflow-y-auto">
        <RecentChats />
      </div>

      <AccountMenu />
    </aside>
  );
}
