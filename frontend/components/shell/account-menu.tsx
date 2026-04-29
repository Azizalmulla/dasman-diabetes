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
    <div ref={containerRef} className="relative border-t border-line p-2">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className={cn(
          "flex w-full items-center justify-between gap-2 rounded-md px-2 py-2 text-sm text-text hover:bg-surface-2",
        )}
      >
        <div className="min-w-0 text-left">
          <p className="truncate font-medium text-text">{label}</p>
          {user?.email && user.email !== label ? (
            <p className="truncate text-xs text-text-muted">{user.email}</p>
          ) : null}
        </div>
        <span aria-hidden="true" className="text-text-muted">⌄</span>
      </button>
      {open ? (
        <div
          role="menu"
          className="absolute bottom-full left-2 right-2 z-20 mb-1 rounded-md border border-line bg-card py-1 shadow-sm"
        >
          <button
            type="button"
            onClick={logout}
            className="flex w-full items-center px-3 py-1.5 text-left text-sm text-text hover:bg-surface-2"
            role="menuitem"
          >
            Sign out
          </button>
        </div>
      ) : null}
    </div>
  );
}
