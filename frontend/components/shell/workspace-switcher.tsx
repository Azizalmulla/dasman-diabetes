"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { cn } from "@/lib/cn";
import { Workspace, apiRequest, getAccessToken } from "@/lib/api";

export function WorkspaceSwitcher({ currentWorkspaceId }: { currentWorkspaceId?: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [loaded, setLoaded] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open || loaded) return;
    const token = getAccessToken();
    if (!token) return;
    apiRequest<{ workspaces: Workspace[] }>("/api/workspaces", { token })
      .then((response) => setWorkspaces(response.workspaces))
      .catch(() => undefined)
      .finally(() => setLoaded(true));
  }, [open, loaded]);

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

  const current = workspaces.find((workspace) => workspace.id === currentWorkspaceId);
  const label = current?.name ?? (currentWorkspaceId ? "Workspace" : "Workspaces");

  return (
    <div ref={containerRef} className="relative px-4 pt-4">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className={cn(
          "flex w-full items-center justify-between gap-3 rounded-2xl border border-line bg-card px-3.5 py-3 text-left text-sm font-semibold text-text shadow-sm transition-colors hover:bg-[#fffdf8]",
        )}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        <span className="min-w-0">
          <span className="block truncate">{label}</span>
          <span className="block text-[11px] font-medium uppercase tracking-[0.16em] text-text-muted">
            Research workspace
          </span>
        </span>
        <span aria-hidden="true" className="text-text-muted">⌄</span>
      </button>

      {open ? (
        <div
          role="listbox"
          className="absolute left-4 right-4 z-20 mt-2 max-h-72 overflow-auto rounded-2xl border border-line bg-card py-2 shadow-xl"
        >
          {!loaded ? (
            <p className="px-3 py-2 text-sm text-text-muted">Loading…</p>
          ) : workspaces.length === 0 ? (
            <p className="px-3 py-2 text-sm text-text-muted">No workspaces yet.</p>
          ) : (
            workspaces.map((workspace) => (
              <button
                key={workspace.id}
                type="button"
                onClick={() => {
                  setOpen(false);
                  router.push(`/workspaces/${workspace.id}`);
                }}
                className={cn(
                  "flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-sm hover:bg-surface",
                  workspace.id === currentWorkspaceId
                    ? "font-medium text-text"
                    : "text-text-secondary",
                )}
                role="option"
                aria-selected={workspace.id === currentWorkspaceId}
              >
                <span className="truncate">{workspace.name}</span>
                <span className="text-xs text-text-muted">{workspace.type}</span>
              </button>
            ))
          )}
          <div className="my-1 h-px bg-divider" />
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              router.push("/dashboard");
            }}
            className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm text-text hover:bg-surface"
          >
            New workspace
          </button>
        </div>
      ) : null}
    </div>
  );
}
