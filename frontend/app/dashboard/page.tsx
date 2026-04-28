"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AuthUser, apiRequest, clearAuth, getAccessToken, getRefreshToken } from "@/lib/api";

export default function DashboardPage() {
  const router = useRouter();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    apiRequest<{ user: AuthUser }>("/api/auth/me", { token })
      .then((response) => setUser(response.user))
      .catch(() => {
        clearAuth();
        router.replace("/login");
      })
      .finally(() => setLoading(false));
  }, [router]);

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

  if (loading) {
    return <main className="min-h-screen bg-slate-950 p-8 text-slate-50">Loading...</main>;
  }

  return (
    <main className="min-h-screen bg-slate-950 px-6 py-10 text-slate-50">
      <section className="mx-auto max-w-5xl">
        <div className="flex items-start justify-between gap-6">
          <div>
            <p className="text-sm uppercase tracking-[0.25em] text-cyan-300">Protected</p>
            <h1 className="mt-3 text-4xl font-semibold">Research Dashboard</h1>
            <p className="mt-3 text-slate-400">
              Authenticated shell only. Discovery Lab and agent workflows are intentionally not
              implemented in Phase 1A.
            </p>
          </div>
          <button className="rounded-lg border border-slate-700 px-4 py-2" onClick={logout}>
            Logout
          </button>
        </div>

        {user ? (
          <div className="mt-10 rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-xl font-medium">{user.display_name}</h2>
            <p className="mt-2 text-slate-400">{user.email}</p>
            <p className="mt-2 text-slate-400">
              Organization: {user.organization?.name ?? "None assigned"}
            </p>
            <p className="mt-2 text-slate-400">Roles: {user.roles.join(", ")}</p>
          </div>
        ) : null}
      </section>
    </main>
  );
}
