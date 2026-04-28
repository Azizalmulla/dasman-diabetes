"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import { Workspace, apiRequest, clearAuth, getAccessToken } from "@/lib/api";

const moduleCards = [
  "Discovery Lab",
  "Literature Intelligence",
  "Novelty Radar",
  "Dataset Explorer",
  "Imaging Assistant",
  "Experiment Designer",
  "Report Builder",
];

function visibilityLabel(visibility: Workspace["visibility"]) {
  return visibility === "organization" ? "Organization label (access later)" : "Private";
}

export default function WorkspaceDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    apiRequest<{ workspace: Workspace }>(`/api/workspaces/${params.id}`, { token })
      .then((response) => setWorkspace(response.workspace))
      .catch((err) => {
        if (err instanceof Error && err.message === "Invalid authentication credentials") {
          clearAuth();
          router.replace("/login");
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load workspace");
      })
      .finally(() => setLoading(false));
  }, [params.id, router]);

  if (loading) {
    return <main className="min-h-screen bg-slate-950 p-8 text-slate-50">Loading...</main>;
  }

  if (error || !workspace) {
    return (
      <main className="min-h-screen bg-slate-950 p-8 text-slate-50">
        <a className="text-cyan-200" href="/dashboard">
          Back to dashboard
        </a>
        <p className="mt-8 text-red-300">{error ?? "Workspace not found"}</p>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-slate-950 px-6 py-10 text-slate-50">
      <section className="mx-auto max-w-6xl">
        <a className="text-cyan-200" href="/dashboard">
          Back to dashboard
        </a>
        <div className="mt-8 rounded-3xl border border-slate-800 bg-slate-900/70 p-8">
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
          <h1 className="mt-5 text-4xl font-semibold">{workspace.name}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Workspace shell only. Module cards are placeholders until agent workflows are approved.
          </p>
        </div>

        <section className="mt-8 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {moduleCards.map((moduleName) => (
            <article
              className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6"
              key={moduleName}
            >
              <p className="text-sm uppercase tracking-[0.2em] text-cyan-300">Module</p>
              <h2 className="mt-3 text-2xl font-semibold">{moduleName}</h2>
              <p className="mt-3 text-sm text-slate-400">
                UI placeholder. No agent, GPT, retrieval, or external tool behavior is implemented.
              </p>
            </article>
          ))}
        </section>
      </section>
    </main>
  );
}
