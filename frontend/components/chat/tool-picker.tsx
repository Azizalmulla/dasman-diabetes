"use client";

import { useEffect, useRef, useState } from "react";

import { cn } from "@/lib/cn";
import { TOOLS, useShell } from "@/components/shell";

export function ToolPicker() {
  const { activeTool, setActiveTool } = useShell();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function handle(event: MouseEvent) {
      if (!containerRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, [open]);

  const activeLabel =
    activeTool === "auto"
      ? "Auto"
      : TOOLS.find((tool) => tool.id === activeTool)?.label ?? "Tool";

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex items-center gap-1 rounded-md border border-line bg-card px-2 py-1 text-xs text-text hover:bg-surface-2"
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        <span className="text-text-muted">Tool:</span>
        <span className="font-medium">{activeLabel}</span>
        <span aria-hidden="true" className="text-text-muted">⌄</span>
      </button>

      {open ? (
        <div
          role="listbox"
          className="absolute bottom-full left-0 z-20 mb-1 w-72 rounded-md border border-line bg-card py-1 shadow-sm"
        >
          <button
            type="button"
            role="option"
            aria-selected={activeTool === "auto"}
            onClick={() => {
              setOpen(false);
              setActiveTool("auto");
            }}
            className={cn(
              "flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm hover:bg-surface-2",
              activeTool === "auto" ? "font-medium text-text" : "text-text-secondary",
            )}
          >
            <span>Auto</span>
            <span className="text-xs text-text-muted">Route intent</span>
          </button>
          <div className="my-1 h-px bg-divider" />
          {TOOLS.map((tool) => {
            const isActive = tool.id === activeTool;
            return (
              <button
                key={tool.id}
                type="button"
                role="option"
                aria-selected={isActive}
                onClick={() => {
                  setOpen(false);
                  setActiveTool(tool.id);
                }}
                className={cn(
                  "flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm hover:bg-surface-2",
                  isActive ? "font-medium text-text" : "text-text-secondary",
                )}
              >
                <span className="truncate">{tool.label}</span>
                <span className="text-xs text-text-muted">
                  {isActive ? "Forced" : "Force tool"}
                </span>
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
