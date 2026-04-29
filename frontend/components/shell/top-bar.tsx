import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export function TopBar({
  title,
  trailing,
  className,
}: {
  title: ReactNode;
  trailing?: ReactNode;
  className?: string;
}) {
  return (
    <header
      className={cn(
        "flex h-12 shrink-0 items-center justify-between border-b border-line bg-canvas px-4",
        className,
      )}
    >
      <div className="min-w-0 truncate text-sm font-medium text-text">{title}</div>
      {trailing ? <div className="flex items-center gap-2">{trailing}</div> : null}
    </header>
  );
}
