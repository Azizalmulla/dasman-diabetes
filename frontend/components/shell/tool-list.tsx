"use client";

import { usePathname } from "next/navigation";

import { SidebarItem, SidebarSection } from "./sidebar-section";
import { TOOLS, workspaceToolHref, type ToolId } from "./tools";

export function ToolList({ workspaceId }: { workspaceId: string }) {
  const pathname = usePathname() ?? "";
  return (
    <SidebarSection title="Tools">
      {TOOLS.map((tool) => {
        const href = workspaceToolHref(workspaceId, tool.id);
        const active = isToolActive(pathname, tool.id);
        return (
          <SidebarItem href={href} active={active} key={tool.id}>
            {tool.label}
          </SidebarItem>
        );
      })}
    </SidebarSection>
  );
}

function isToolActive(pathname: string, tool: ToolId) {
  return pathname.includes(`/${tool}`);
}
