"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import { TopBar } from "@/components/shell";
import { Skeleton } from "@/components/ui";
import {
  Workspace,
  WorkspaceOverview,
  apiRequest,
  clearAuth,
  getAccessToken,
} from "@/lib/api";

export default function WorkspaceHomePage() {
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
    apiRequest<WorkspaceOverview>(`/api/workspaces/${params.id}/overview`, { token })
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

  return (
    <>
      <TopBar
        title={
          loading ? (
            <Skeleton className="h-4 w-40" />
          ) : workspace ? (
            <span className="truncate">{workspace.name}</span>
          ) : (
            <span className="text-text-secondary">Workspace</span>
          )
        }
      />
      <div className="flex-1 overflow-y-auto bg-canvas">
        <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center px-6 py-16 text-center">
          {error ? (
            <p className="text-sm text-danger">{error}</p>
          ) : (
            <>
              <h1 className="text-2xl font-semibold text-text">
                Start a research conversation
              </h1>
              <p className="mt-3 text-sm text-text-secondary">
                Ask a research question, or pick a tool from the left to focus the next run on
                Discovery Lab, Literature Intelligence, Novelty Radar, Dataset Explorer, Imaging
                Assistant, Experiment Designer, or Report Builder.
              </p>
              <p className="mt-6 text-xs text-text-muted">
                Chat composer arrives in Phase 3. For now, open a tool from the sidebar to run it.
              </p>
            </>
          )}
        </div>
      </div>
    </>
  );
}
