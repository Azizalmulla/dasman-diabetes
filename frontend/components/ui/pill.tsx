import type { HTMLAttributes, ReactNode } from "react";

import { cn } from "@/lib/cn";

type PillTone = "neutral" | "muted" | "success" | "warning" | "danger";

const toneClass: Record<PillTone, string> = {
  neutral: "border-line bg-surface-2 text-text",
  muted: "border-line bg-surface text-text-muted",
  success: "border-line bg-surface-2 text-success",
  warning: "border-line bg-surface-2 text-warning",
  danger: "border-line bg-surface-2 text-danger",
};

export function Pill({
  tone = "neutral",
  className,
  children,
  ...rest
}: HTMLAttributes<HTMLSpanElement> & { tone?: PillTone; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-sm border px-2 py-0.5 text-xs font-medium",
        toneClass[tone],
        className,
      )}
      {...rest}
    >
      {children}
    </span>
  );
}
