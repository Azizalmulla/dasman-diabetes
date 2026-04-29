"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import { ResearchChat } from "@/components/chat/research-chat";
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
      {error ? (
        <div className="flex flex-1 items-center justify-center px-6 py-16">
          <p className="text-sm text-danger">{error}</p>
        </div>
      ) : (
        <ResearchChat workspaceId={params.id} />
      )}
    </>
  );
}
