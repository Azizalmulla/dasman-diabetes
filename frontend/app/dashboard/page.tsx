"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import {
  AuthUser,
  Workspace,
  apiRequest,
  clearAuth,
  getAccessToken,
  getRefreshToken,
} from "@/lib/api";

const workspaceTypes = [
  { value: "research", label: "Research" },
  { value: "literature", label: "Literature" },
  { value: "dataset", label: "Dataset" },
  { value: "imaging", label: "Imaging" },
  { value: "report", label: "Report" },
] as const;

function canCreateWorkspace(user: AuthUser | null) {
  return Boolean(user?.roles.some((role) => ["Admin", "Researcher", "Clinician"].includes(role)));
}

function visibilityLabel(visibility: Workspace["visibility"]) {
  return visibility === "organization" ? "Organization label (access later)" : "Private";
}

export default function DashboardPage() {
  const router = useRouter();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceName, setWorkspaceName] = useState("");
  const [workspaceType, setWorkspaceType] = useState<Workspace["type"]>("research");
  const [workspaceVisibility, setWorkspaceVisibility] =
    useState<Workspace["visibility"]>("private");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    Promise.all([
      apiRequest<{ user: AuthUser }>("/api/auth/me", { token }),
      apiRequest<{ workspaces: Workspace[] }>("/api/workspaces", { token }),
    ])
      .then(([meResponse, workspaceResponse]) => {
        setUser(meResponse.user);
        setWorkspaces(workspaceResponse.workspaces);
      })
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

  async function createWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    setCreating(true);
    setError(null);
    try {
      const response = await apiRequest<{ workspace: Workspace }>("/api/workspaces", {
        method: "POST",
        token,
        body: JSON.stringify({
          name: workspaceName,
          type: workspaceType,
          visibility: workspaceVisibility,
          settings_json: {},
        }),
      });
      setWorkspaces((current) => [response.workspace, ...current]);
      setWorkspaceName("");
      setWorkspaceType("research");
      setWorkspaceVisibility("private");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create workspace");
    } finally {
      setCreating(false);
    }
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
            <p className="mt-3 text-slate-400">Create and open research workspaces.</p>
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

        {canCreateWorkspace(user) ? (
          <form
            className="mt-8 grid gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-6 md:grid-cols-[1fr_180px_180px_auto]"
            onSubmit={createWorkspace}
          >
            <input
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
              value={workspaceName}
              onChange={(event) => setWorkspaceName(event.target.value)}
              placeholder="New workspace name"
              required
            />
            <select
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
              value={workspaceType}
              onChange={(event) => setWorkspaceType(event.target.value as Workspace["type"])}
            >
              {workspaceTypes.map((type) => (
                <option key={type.value} value={type.value}>
                  {type.label}
                </option>
              ))}
            </select>
            <select
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
              value={workspaceVisibility}
              onChange={(event) =>
                setWorkspaceVisibility(event.target.value as Workspace["visibility"])
              }
            >
              <option value="private">Private</option>
              <option value="organization">Organization label (access later)</option>
            </select>
            <button
              className="rounded-lg bg-cyan-300 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
              disabled={creating}
              type="submit"
            >
              {creating ? "Creating..." : "Create"}
            </button>
            {error ? <p className="text-sm text-red-300 md:col-span-4">{error}</p> : null}
          </form>
        ) : (
          <p className="mt-8 rounded-2xl border border-slate-800 bg-slate-900/70 p-6 text-slate-400">
            Viewer accounts are read-only and cannot create workspaces.
          </p>
        )}

        <section className="mt-8 grid gap-4 md:grid-cols-2">
          {workspaces.map((workspace) => (
            <article
              className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6"
              key={workspace.id}
            >
              <div className="flex flex-wrap gap-2 text-xs uppercase tracking-[0.18em]">
                <span className="rounded-full bg-cyan-300/10 px-3 py-1 text-cyan-200">
                  {workspace.type}
                </span>
                <span className="rounded-full bg-slate-800 px-3 py-1 text-slate-300">
                  {workspace.status}
                </span>
                <span className="rounded-full bg-slate-800 px-3 py-1 text-slate-300">
                  {visibilityLabel(workspace.visibility)}
                </span>
              </div>
              <h2 className="mt-4 text-2xl font-semibold">{workspace.name}</h2>
              <a className="mt-6 inline-block text-cyan-200" href={`/workspaces/${workspace.id}`}>
                Open workspace
              </a>
            </article>
          ))}
        </section>

        {!workspaces.length ? (
          <p className="mt-8 rounded-2xl border border-dashed border-slate-700 p-8 text-slate-400">
            No active workspaces yet.
          </p>
        ) : null}
      </section>
    </main>
  );
}
