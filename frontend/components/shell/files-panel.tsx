"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import type { ChatAttachment, DatasetRecord, ImageRecord, WorkspaceFile } from "@/lib/api";
import { apiRequest, clearAuth, getAccessToken } from "@/lib/api";

import { useShell } from "./shell-context";

type FilePanelItem = ChatAttachment & {
  created_at: string;
  size_bytes: number;
};

const MAX_ATTACHMENTS = 5;
const MAX_TOTAL_ATTACHMENT_BYTES = 50 * 1024 * 1024;

export function FilesPanel({ workspaceId }: { workspaceId?: string }) {
  const router = useRouter();
  const { nextAttachments, setNextAttachments } = useShell();
  const [items, setItems] = useState<FilePanelItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!workspaceId) {
      return;
    }
    let cancelled = false;
    async function loadFiles() {
      const token = getAccessToken();
      if (!token) {
        clearAuth();
        router.replace("/login");
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const [datasets, images, files] = await Promise.all([
          apiRequest<{ datasets: DatasetRecord[] }>(`/api/workspaces/${workspaceId}/datasets`, {
            token,
          }),
          apiRequest<{ images: ImageRecord[] }>(`/api/workspaces/${workspaceId}/images`, {
            token,
          }),
          apiRequest<{ files: WorkspaceFile[] }>(`/api/workspaces/${workspaceId}/files`, {
            token,
          }),
        ]);
        if (cancelled) {
          return;
        }
        setItems([
          ...datasets.datasets.map(datasetToItem),
          ...images.images.map(imageToItem),
          ...files.files.filter((file) => file.kind === "research_file").map(fileToItem),
        ]);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load files");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    loadFiles();
    return () => {
      cancelled = true;
    };
  }, [nextAttachments.length, router, workspaceId]);

  const sortedItems = useMemo(
    () =>
      [...items].sort(
        (left, right) =>
          new Date(right.created_at).getTime() - new Date(left.created_at).getTime(),
      ),
    [items],
  );

  if (!workspaceId) {
    return <p className="text-sm text-text-secondary">Open a workspace to see files.</p>;
  }

  if (loading) {
    return <p className="text-sm text-text-secondary">Loading files…</p>;
  }

  if (error) {
    return <p className="text-sm text-danger">{error}</p>;
  }

  if (sortedItems.length === 0) {
    return (
      <p className="text-sm text-text-secondary">
        Uploaded datasets, images, PDFs, and documents will appear here. Select a file to attach it to your next message.
      </p>
    );
  }

  return (
    <div className="space-y-2">
      {sortedItems.map((item) => {
        const selected = nextAttachments.some(
          (attachment) => attachment.file_id === item.file_id,
        );
        return (
          <button
            key={`${item.kind}-${item.file_id}`}
            type="button"
            onClick={() => {
              setNextAttachments((current) => toggleAttachment(current, item));
            }}
            className="w-full rounded-lg border border-line bg-card p-3 text-left hover:bg-surface-2"
          >
            <div className="flex items-center justify-between gap-3">
              <p className="truncate text-sm font-medium text-text">{item.label}</p>
              <span className="shrink-0 rounded-sm bg-surface px-1.5 py-0.5 text-[11px] text-text-muted">
                {selected ? "Attached" : item.kind}
              </span>
            </div>
            <p className="mt-1 text-xs text-text-muted">
              {formatBytes(item.size_bytes)} · {selected ? "ready for next message" : "select for next message"}
            </p>
          </button>
        );
      })}
    </div>
  );
}

function datasetToItem(dataset: DatasetRecord): FilePanelItem {
  return {
    kind: "dataset",
    label: dataset.file?.filename ?? "dataset",
    file_id: dataset.file_id,
    mime: dataset.file?.mime ?? "application/octet-stream",
    dataset_id: dataset.id,
    created_at: dataset.created_at,
    size_bytes: dataset.file?.size_bytes ?? 0,
  };
}

function imageToItem(image: ImageRecord): FilePanelItem {
  return {
    kind: "image",
    label: image.file?.filename ?? "image",
    file_id: image.file_id,
    mime: image.file?.mime ?? "application/octet-stream",
    image_id: image.id,
    created_at: image.created_at,
    size_bytes: image.file?.size_bytes ?? 0,
  };
}

function fileToItem(file: WorkspaceFile): FilePanelItem {
  const isPdf = file.mime === "application/pdf" || file.filename?.toLowerCase().endsWith(".pdf");
  return {
    kind: isPdf ? "pdf" : "file",
    label: file.filename ?? "research-file",
    file_id: file.id,
    mime: file.mime,
    created_at: file.created_at,
    size_bytes: file.size_bytes,
  };
}

function toggleAttachment(current: ChatAttachment[], item: FilePanelItem) {
  if (current.some((attachment) => attachment.file_id === item.file_id)) {
    return current.filter((attachment) => attachment.file_id !== item.file_id);
  }
  if (current.length >= MAX_ATTACHMENTS) {
    return current;
  }
  const totalSize = current.reduce((total, attachment) => total + attachment.size_bytes, 0);
  if (totalSize + item.size_bytes > MAX_TOTAL_ATTACHMENT_BYTES) {
    return current;
  }
  return [...current, item];
}

function formatBytes(bytes: number) {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${Math.round(bytes / 1024)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
