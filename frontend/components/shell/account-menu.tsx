"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { cn } from "@/lib/cn";
import {
  AuthUser,
  apiRequest,
  clearAuth,
  getAccessToken,
  getRefreshToken,
} from "@/lib/api";

export function AccountMenu() {
  const router = useRouter();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) return;
    apiRequest<{ user: AuthUser }>("/api/auth/me", { token })
      .then((response) => setUser(response.user))
      .catch(() => undefined);
  }, []);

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

  async function logout() {
    const token = getAccessToken();
    const refreshToken = getRefreshToken();
    if (token) {
      await apiRequest("/api/auth/logout", {
        method: "POST",
        token,
        body: JSON.stringify({ refresh_token: refreshToken }),
      }).catch(() => undefined);
    }
    clearAuth();
    router.replace("/login");
  }

  const label = user?.display_name ?? user?.email ?? "Account";

  return (
    <div ref={containerRef} className="relative border-t border-line p-3">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className={cn(
          "flex w-full items-center justify-between gap-2 rounded-2xl px-2.5 py-2.5 text-sm text-text transition-colors hover:bg-card/80",
        )}
      >
        <div className="flex min-w-0 items-center gap-2 text-left">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-accent text-xs font-semibold text-accent-foreground">
            {label.slice(0, 1).toUpperCase()}
          </span>
          <div className="min-w-0">
          <p className="truncate font-medium text-text">{label}</p>
          {user?.email && user.email !== label ? (
            <p className="truncate text-xs text-text-muted">{user.email}</p>
          ) : null}
          </div>
        </div>
        <span aria-hidden="true" className="text-text-muted">⌄</span>
      </button>
      {open ? (
        <div
          role="menu"
          className="absolute bottom-full left-3 right-3 z-20 mb-2 rounded-2xl border border-line bg-card py-2 shadow-xl"
        >
          <button
            type="button"
            onClick={logout}
            className="flex w-full items-center px-3 py-2 text-left text-sm text-text hover:bg-surface"
            role="menuitem"
          >
            Sign out
          </button>
        </div>
      ) : null}
    </div>
  );
}
