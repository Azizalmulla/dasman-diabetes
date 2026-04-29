import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export function SidebarSection({
  title,
  action,
  children,
  className,
}: {
  title?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("px-3 py-2", className)}>
      {title ? (
        <div className="mb-1.5 flex items-center justify-between px-2">
          <p className="text-[11px] font-medium uppercase tracking-wider text-text-muted">
            {title}
          </p>
          {action}
        </div>
      ) : null}
      <div className="flex flex-col">{children}</div>
    </section>
  );
}

export function SidebarItem({
  active,
  onClick,
  href,
  children,
  trailing,
}: {
  active?: boolean;
  onClick?: () => void;
  href?: string;
  children: ReactNode;
  trailing?: ReactNode;
}) {
  const className = cn(
    "flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-sm text-text hover:bg-surface-2",
    active ? "bg-surface-2 font-medium" : "text-text-secondary hover:text-text",
  );
  if (href) {
    return (
      <a href={href} className={className}>
        <span className="truncate">{children}</span>
        {trailing}
      </a>
    );
  }
  return (
    <button type="button" onClick={onClick} className={cn(className, "text-left")}>
      <span className="truncate">{children}</span>
      {trailing}
    </button>
  );
}
