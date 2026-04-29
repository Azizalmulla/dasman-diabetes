"use client";

import { FormEvent, ReactNode, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import { AgentRunTimeline } from "@/components/agent-run-timeline";
import { WorkspaceNav } from "@/components/workspace-nav";
import {
  AgentRun,
  ImageRecord,
  ImagingFinalOutput,
  Message,
  Workspace,
  apiRequest,
  clearAuth,
  getAccessToken,
  streamAgentRun,
} from "@/lib/api";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

function finalOutput(run: AgentRun | null): Partial<ImagingFinalOutput> | null {
  const step = run?.steps.find((item) => item.agent_name === "final_response");
  return (step?.output_json as Partial<ImagingFinalOutput> | null) ?? null;
}

export default function ImagingAssistantPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [images, setImages] = useState<ImageRecord[]>([]);
  const [selectedImageId, setSelectedImageId] = useState("");
  const [preview, setPreview] = useState<{ imageId: string; url: string } | null>(null);
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [finalMessage, setFinalMessage] = useState<Message | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<string[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    Promise.all([
      apiRequest<{ workspace: Workspace }>(`/api/workspaces/${params.id}`, { token }),
      apiRequest<{ images: ImageRecord[] }>(`/api/workspaces/${params.id}/images`, { token }),
    ])
      .then(([workspaceResponse, imagesResponse]) => {
        setWorkspace(workspaceResponse.workspace);
        setImages(imagesResponse.images);
        setSelectedImageId(imagesResponse.images[0]?.id ?? "");
      })
      .catch((err) => {
        if (err instanceof Error && err.message === "Invalid authentication credentials") {
          clearAuth();
          router.replace("/login");
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load images");
      })
      .finally(() => setLoading(false));
  }, [params.id, router]);

  useEffect(() => {
    const token = getAccessToken();
    if (!token || !selectedImageId) {
      return;
    }
    let objectUrl: string | null = null;
    fetch(`${API_BASE_URL}/api/images/${selectedImageId}/content`, {
      headers: { authorization: `Bearer ${token}` },
    })
      .then((response) => {
        if (!response.ok) {
          throw new Error("Could not load preview");
        }
        return response.blob();
      })
      .then((blob) => {
        objectUrl = URL.createObjectURL(blob);
        setPreview({ imageId: selectedImageId, url: objectUrl });
      })
      .catch(() => undefined);
    return () => {
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [selectedImageId]);

  async function refreshImages(token: string) {
    const response = await apiRequest<{ images: ImageRecord[] }>(
      `/api/workspaces/${params.id}/images`,
      { token },
    );
    setImages(response.images);
    if (!selectedImageId && response.images.length) {
      setSelectedImageId(response.images[0].id);
    }
  }

  async function uploadImage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const token = getAccessToken();
    if (!token || !file) {
      return;
    }
    setUploading(true);
    setError(null);
    try {
      const formData = new FormData();
      formData.append("upload", file);
      const response = await fetch(`${API_BASE_URL}/api/workspaces/${params.id}/images/upload`, {
        method: "POST",
        headers: { authorization: `Bearer ${token}` },
        body: formData,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail ?? "Upload failed");
      }
      setSelectedImageId(data.image.id);
      await refreshImages(token);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function refreshFinalMessage(token: string, agentRunId: string) {
    const response = await apiRequest<{ messages: Message[] }>(
      `/api/workspaces/${params.id}/messages`,
      { token },
    );
    const linkedAssistantMessage = response.messages
      .filter((message) => message.agent_run_id === agentRunId && message.role === "assistant")
      .at(-1);
    setFinalMessage(linkedAssistantMessage ?? null);
  }

  async function startAnalysis() {
    const token = getAccessToken();
    if (!token || !selectedImageId) {
      return;
    }
    setRunning(true);
    setError(null);
    setFinalMessage(null);
    setTimelineEvents([]);
    try {
      const response = await apiRequest<{ agent_run: AgentRun }>(
        `/api/workspaces/${params.id}/agent-runs`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            mode: "imaging_assistant",
            creativity_level: "balanced",
            prompt: "Analyze this uploaded image for cautious research-support visual observations only.",
            options: { image_id: selectedImageId },
          }),
        },
      );
      setLatestRun(response.agent_run);
      await refreshFinalMessage(token, response.agent_run.id);
      await streamAgentRun(response.agent_run.id, token, (eventName, data) => {
        const label = data.agent_name ? `${eventName}: ${data.agent_name}` : eventName;
        setTimelineEvents((current) => [...current, label]);
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Imaging analysis failed");
    } finally {
      setRunning(false);
    }
  }

  const selectedImage = images.find((image) => image.id === selectedImageId) ?? null;
  const previewUrl = preview?.imageId === selectedImageId ? preview.url : null;
  const output = finalOutput(latestRun);

  if (loading) {
    return <main className="min-h-screen bg-slate-950 p-8 text-slate-50">Loading...</main>;
  }

  return (
    <main className="min-h-screen bg-slate-950 px-6 py-10 text-slate-50">
      <section className="mx-auto max-w-6xl">
        <a className="text-cyan-200" href={`/workspaces/${params.id}`}>
          Back to workspace
        </a>
        <div className="mt-8 rounded-3xl border border-slate-800 bg-slate-900/70 p-8">
          <p className="text-sm uppercase tracking-[0.25em] text-cyan-300">Imaging Assistant</p>
          <h1 className="mt-3 text-4xl font-semibold">{workspace?.name ?? "Workspace"}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Upload PNG/JPEG research or clinical-support images and generate structured visual
            observations with uncertainty and review points.
          </p>
          <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
            AI image analysis is for research/clinical support only. It is not a diagnosis and
            does not replace clinician review. DICOM and retinal-specific models are not enabled yet.
          </p>
        </div>

        <WorkspaceNav workspaceId={params.id} active="imaging" />

        <section className="mt-8 grid gap-6 lg:grid-cols-[1fr_380px]">
          <div className="space-y-6">
            <form className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6" onSubmit={uploadImage}>
              <h2 className="text-2xl font-semibold">Upload Image</h2>
              <input
                accept=".png,.jpg,.jpeg,image/png,image/jpeg"
                className="mt-4 block w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-sm"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                type="file"
              />
              <button
                className="mt-4 rounded-lg bg-cyan-300 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
                disabled={!file || uploading}
                type="submit"
              >
                {uploading ? "Uploading..." : "Upload PNG/JPEG"}
              </button>
            </form>

            <ResultCard title="Images">
              {images.length ? (
                <div className="space-y-3">
                  {images.map((image) => (
                    <button
                      className={`w-full rounded-xl border p-4 text-left text-sm ${
                        selectedImageId === image.id
                          ? "border-cyan-300 bg-cyan-300/10"
                          : "border-slate-800 bg-slate-950"
                      }`}
                      key={image.id}
                      onClick={() => setSelectedImageId(image.id)}
                      type="button"
                    >
                      <span className="block font-medium text-slate-100">
                        {image.file?.filename ?? image.id}
                      </span>
                      <span className="mt-1 block text-xs text-slate-400">
                        {image.file?.mime ?? "image"} · {image.file?.size_bytes ?? 0} bytes
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <EmptyText>No images uploaded yet.</EmptyText>
              )}
              <button
                className="mt-4 rounded-lg bg-emerald-300 px-4 py-2 text-sm font-medium text-slate-950 disabled:opacity-60"
                disabled={!selectedImageId || running}
                onClick={startAnalysis}
                type="button"
              >
                {running ? "Analyzing..." : "Start AI image analysis"}
              </button>
            </ResultCard>
          </div>

          <aside className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Timeline</h2>
            <AgentRunTimeline run={latestRun} events={timelineEvents} emptyLabel="No image analysis yet." />
          </aside>
        </section>

        {selectedImage ? (
          <section className="mt-8 grid gap-6 lg:grid-cols-2">
            <ResultCard title="Image Preview">
              {previewUrl ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img alt="Uploaded preview" className="max-h-[520px] rounded-xl object-contain" src={previewUrl} />
              ) : (
                <EmptyText>Preview unavailable.</EmptyText>
              )}
            </ResultCard>
            <ResultCard title="Image Metadata">
              <p className="text-sm text-slate-300">Image ID: {selectedImage.id}</p>
              <p className="text-sm text-slate-300">File: {selectedImage.file?.filename ?? "unknown"}</p>
              <p className="text-sm text-slate-300">MIME: {selectedImage.file?.mime ?? "unknown"}</p>
              <p className="text-sm text-slate-300">
                Size: {selectedImage.file?.size_bytes ?? 0} bytes
              </p>
              <p className="text-sm text-slate-400">
                DICOM support is not enabled in Phase 4A. Upload PNG/JPEG only.
              </p>
            </ResultCard>
          </section>
        ) : null}

        {output ? (
          <section className="mt-8 grid gap-6 lg:grid-cols-2">
            <ResultCard title="Structured Visual Analysis">
              <p className="text-sm text-slate-300">Image quality: {output.image_quality}</p>
              <p className="text-sm text-slate-300">Modality guess: {output.modality_guess}</p>
              <List label="Visible observations" items={output.visible_observations} />
              <List label="Possible research relevance" items={output.possible_research_relevance} />
            </ResultCard>
            <ResultCard title="Uncertainty And Limits">
              <List label="Uncertainty notes" items={output.uncertainty_notes} />
              <List label="Limitations" items={output.limitations} />
              <List label="Cannot determine" items={output.cannot_determine} />
            </ResultCard>
            <ResultCard title="Review Points">
              <List label="Suggested review points" items={output.suggested_review_points} />
            </ResultCard>
            <ResultCard title="Safety Review">
              <p className="text-sm text-slate-300">
                {typeof output.safety_review?.research_use_note === "string"
                  ? output.safety_review.research_use_note
                  : "Research-support only. Not diagnosis or treatment advice."}
              </p>
            </ResultCard>
          </section>
        ) : null}

        {finalMessage ? (
          <section className="mt-8 rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Final Imaging Analysis</h2>
            <article className="prose prose-invert mt-5 max-w-none whitespace-pre-wrap text-sm text-slate-200">
              {finalMessage.content_md}
            </article>
          </section>
        ) : null}

        {error ? <p className="mt-6 text-sm text-red-300">{error}</p> : null}
      </section>
    </main>
  );
}

function ResultCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
      <h2 className="text-2xl font-semibold">{title}</h2>
      {children}
    </div>
  );
}

function List({ label, items }: { label: string; items?: string[] }) {
  if (!items?.length) {
    return <p className="text-sm text-slate-500">{label}: none specified</p>;
  }
  return <p className="text-sm text-slate-400">{label}: {items.join(", ")}</p>;
}

function EmptyText({ children }: { children: ReactNode }) {
  return <p className="text-sm text-slate-400">{children}</p>;
}
