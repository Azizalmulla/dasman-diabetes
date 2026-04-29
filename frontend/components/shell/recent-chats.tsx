import { Empty } from "@/components/ui";

import { SidebarSection } from "./sidebar-section";

/**
 * Placeholder for the recent-chats list. Phase 2 ships an empty state only;
 * Phase 3 will hydrate this from the existing workspace messages API.
 */
export function RecentChats() {
  return (
    <SidebarSection title="Recent">
      <p className="px-2 py-1 text-xs text-text-muted">No recent chats yet.</p>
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
