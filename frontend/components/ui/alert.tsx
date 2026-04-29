import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

type AlertTone = "info" | "danger" | "warning" | "success";

const toneClass: Record<AlertTone, string> = {
  info: "text-text",
  danger: "text-danger",
  warning: "text-warning",
  success: "text-success",
};

export function Alert({
  tone = "info",
  title,
  children,
  className,
  role = "status",
}: {
  tone?: AlertTone;
  title?: string;
  children?: ReactNode;
  className?: string;
  role?: "status" | "alert";
}) {
  return (
    <div
      role={role}
      className={cn(
        "rounded-md border border-line bg-card px-3 py-2 text-sm",
        className,
      )}
    >
      {title ? (
        <p className={cn("font-medium", toneClass[tone])}>{title}</p>
      ) : null}
      {children ? (
        <div className={cn("text-text-secondary", title ? "mt-1" : "")}>
          {children}
        </div>
      ) : null}
    </div>
  );
}
