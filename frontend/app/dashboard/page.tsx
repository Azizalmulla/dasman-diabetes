"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import {
  Alert,
  Button,
  Empty,
  Input,
  Label,
  Skeleton,
} from "@/components/ui";
import {
  AuthUser,
  Workspace,
  apiRequest,
  clearAuth,
  getAccessToken,
  getRefreshToken,
} from "@/lib/api";

const workspaceTypes: Array<{ value: Workspace["type"]; label: string }> = [
  { value: "research", label: "Research" },
  { value: "literature", label: "Literature" },
  { value: "dataset", label: "Dataset" },
  { value: "imaging", label: "Imaging" },
  { value: "report", label: "Report" },
];

function canCreateWorkspace(user: AuthUser | null) {
  return Boolean(user?.roles.some((role) => ["Admin", "Researcher", "Clinician"].includes(role)));
}

export default function DashboardPage() {
  const router = useRouter();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [name, setName] = useState("");
  const [type, setType] = useState<Workspace["type"]>("research");
  const [visibility, setVisibility] = useState<Workspace["visibility"]>("private");
  const [showCreate, setShowCreate] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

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
      .then(([me, list]) => {
        setUser(me.user);
        setWorkspaces(list.workspaces);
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
        body: JSON.stringify({ name, type, visibility, settings_json: {} }),
      });
      router.push(`/workspaces/${response.workspace.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create workspace");
    } finally {
      setCreating(false);
    }
  }

  return (
    <main className="min-h-screen bg-canvas px-6 py-12">
      <section className="mx-auto w-full max-w-3xl">
        <header className="flex items-start justify-between gap-6">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-text-muted">
              Diabetes AI Scientist Workstation
            </p>
            <h1 className="mt-2 text-2xl font-semibold text-text">Workspaces</h1>
            <p className="mt-1 text-sm text-text-secondary">
              Open an existing workspace, or create a new one to start a research conversation.
            </p>
          </div>
          <Button variant="secondary" onClick={logout}>
            Sign out
          </Button>
        </header>

        <div className="mt-8 flex items-center justify-between">
          <p className="text-sm text-text-secondary">
            {loading
              ? "Loading…"
              : `${workspaces.length} workspace${workspaces.length === 1 ? "" : "s"}`}
          </p>
          {canCreateWorkspace(user) ? (
            <Button variant="secondary" onClick={() => setShowCreate((value) => !value)}>
              {showCreate ? "Cancel" : "New workspace"}
            </Button>
          ) : null}
        </div>

        {showCreate && canCreateWorkspace(user) ? (
          <form
            onSubmit={createWorkspace}
            className="mt-4 rounded-md border border-line bg-card p-4"
          >
            <div className="grid gap-3 md:grid-cols-[1fr_160px_180px]">
              <div className="space-y-1.5">
                <Label htmlFor="workspace-name">Name</Label>
                <Input
                  id="workspace-name"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="e.g. Type 2 diabetes — Kuwait cohort"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="workspace-type">Type</Label>
                <select
                  id="workspace-type"
                  value={type}
                  onChange={(event) => setType(event.target.value as Workspace["type"])}
                  className="h-9 w-full rounded-md border border-line bg-card px-3 text-sm text-text"
                >
                  {workspaceTypes.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="workspace-visibility">Visibility</Label>
                <select
                  id="workspace-visibility"
                  value={visibility}
                  onChange={(event) =>
                    setVisibility(event.target.value as Workspace["visibility"])
                  }
                  className="h-9 w-full rounded-md border border-line bg-card px-3 text-sm text-text"
                >
                  <option value="private">Private</option>
                  <option value="organization">Organization</option>
                </select>
              </div>
            </div>
            {error ? (
              <Alert tone="danger" role="alert" title="Could not create workspace" className="mt-3">
                {error}
              </Alert>
            ) : null}
            <div className="mt-4 flex justify-end gap-2">
              <Button
                variant="secondary"
                type="button"
                onClick={() => setShowCreate(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={creating}>
                {creating ? "Creating…" : "Create workspace"}
              </Button>
            </div>
          </form>
        ) : null}

        <div className="mt-6">
          {loading ? (
            <ul className="divide-y divide-divider rounded-md border border-line bg-card">
              {[0, 1, 2].map((i) => (
                <li key={i} className="px-4 py-3">
                  <Skeleton className="h-4 w-48" />
                  <Skeleton className="mt-2 h-3 w-32" />
                </li>
              ))}
            </ul>
          ) : workspaces.length === 0 ? (
            <Empty
              title="No workspaces yet"
              description={
                canCreateWorkspace(user)
                  ? "Create your first workspace to start."
                  : "Ask an admin or researcher in your organization to create one."
              }
            />
          ) : (
            <ul className="divide-y divide-divider rounded-md border border-line bg-card">
              {workspaces.map((workspace) => (
                <li key={workspace.id}>
                  <Link
                    href={`/workspaces/${workspace.id}`}
                    className="flex items-center justify-between gap-4 px-4 py-3 hover:bg-surface-2"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-text">{workspace.name}</p>
                      <p className="mt-0.5 truncate text-xs text-text-muted">
                        {workspace.type} · {workspace.visibility} · {workspace.status}
                      </p>
                    </div>
                    <span aria-hidden="true" className="text-text-muted">›</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </main>
  );
}
