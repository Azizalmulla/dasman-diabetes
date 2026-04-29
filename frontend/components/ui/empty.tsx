import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export function Empty({
  title,
  description,
  action,
  className,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-start gap-2 rounded-md border border-line bg-card px-5 py-6",
        className,
      )}
    >
      <p className="text-sm font-medium text-text">{title}</p>
      {description ? (
        <p className="text-sm text-text-secondary">{description}</p>
      ) : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}
