import type { HTMLAttributes } from "react";

import { cn } from "@/lib/cn";

export function Divider({
  orientation = "horizontal",
  className,
  ...rest
}: HTMLAttributes<HTMLDivElement> & { orientation?: "horizontal" | "vertical" }) {
  return (
    <div
      role="separator"
      aria-orientation={orientation}
      className={cn(
        "bg-divider",
        orientation === "horizontal" ? "h-px w-full" : "h-full w-px",
        className,
      )}
      {...rest}
    />
  );
}
