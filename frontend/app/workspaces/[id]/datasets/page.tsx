"use client";

import { FormEvent, ReactNode, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import {
  AgentRun,
  DatasetFinalOutput,
  DatasetProfile,
  DatasetRecord,
  Message,
  Workspace,
  apiRequest,
  clearAuth,
  getAccessToken,
  streamAgentRun,
} from "@/lib/api";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

function finalOutput(run: AgentRun | null): Partial<DatasetFinalOutput> | null {
  const step = run?.steps.find((item) => item.agent_name === "final_response");
  return (step?.output_json as Partial<DatasetFinalOutput> | null) ?? null;
}

export default function DatasetExplorerPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [datasets, setDatasets] = useState<DatasetRecord[]>([]);
  const [selectedDatasetId, setSelectedDatasetId] = useState("");
  const [profile, setProfile] = useState<DatasetProfile | null>(null);
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [finalMessage, setFinalMessage] = useState<Message | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<string[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [profiling, setProfiling] = useState(false);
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
      apiRequest<{ datasets: DatasetRecord[] }>(`/api/workspaces/${params.id}/datasets`, {
        token,
      }),
    ])
      .then(([workspaceResponse, datasetResponse]) => {
        setWorkspace(workspaceResponse.workspace);
        setDatasets(datasetResponse.datasets);
        setSelectedDatasetId(datasetResponse.datasets[0]?.id ?? "");
      })
      .catch((err) => {
        if (err instanceof Error && err.message === "Invalid authentication credentials") {
          clearAuth();
          router.replace("/login");
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load datasets");
      })
      .finally(() => setLoading(false));
  }, [params.id, router]);

  async function refreshDatasets(token: string) {
    const response = await apiRequest<{ datasets: DatasetRecord[] }>(
      `/api/workspaces/${params.id}/datasets`,
      { token },
    );
    setDatasets(response.datasets);
    if (!selectedDatasetId && response.datasets.length) {
      setSelectedDatasetId(response.datasets[0].id);
    }
  }

  async function uploadDataset(event: FormEvent<HTMLFormElement>) {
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
      const response = await fetch(`${API_BASE_URL}/api/workspaces/${params.id}/datasets/upload`, {
        method: "POST",
        headers: { authorization: `Bearer ${token}` },
        body: formData,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail ?? "Upload failed");
      }
      setSelectedDatasetId(data.dataset.id);
      setProfile(null);
      await refreshDatasets(token);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function profileDataset() {
    const token = getAccessToken();
    if (!token || !selectedDatasetId) {
      return;
    }
    setProfiling(true);
    setError(null);
    try {
      const response = await apiRequest<{ dataset_id: string; status: string; profile: DatasetProfile }>(
        `/api/datasets/${selectedDatasetId}/profile`,
        { method: "POST", token },
      );
      setProfile(response.profile);
      await refreshDatasets(token);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Profiling failed");
    } finally {
      setProfiling(false);
    }
  }

  async function loadProfile(datasetId: string) {
    const token = getAccessToken();
    if (!token) {
      return;
    }
    const response = await apiRequest<{ dataset_id: string; status: string; profile: DatasetProfile | null }>(
      `/api/datasets/${datasetId}/profile`,
      { token },
    );
    setProfile(response.profile);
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

  async function startDatasetExplorer() {
    const token = getAccessToken();
    if (!token || !selectedDatasetId) {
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
            mode: "dataset_explorer",
            creativity_level: "balanced",
            prompt: "Interpret this dataset profile and suggest safe diabetes research analyses.",
            options: { dataset_id: selectedDatasetId },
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
      setError(err instanceof Error ? err.message : "Dataset Explorer run failed");
    } finally {
      setRunning(false);
    }
  }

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
          <p className="text-sm uppercase tracking-[0.25em] text-cyan-300">Dataset Explorer</p>
          <h1 className="mt-3 text-4xl font-semibold">{workspace?.name ?? "Workspace"}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Upload CSV or Excel files, profile structure and data quality, then ask GPT-5.5 for
            profile-only diabetes research angles.
          </p>
          <p className="mt-3 rounded-xl border border-red-400/30 bg-red-400/10 p-3 text-sm text-red-100">
            Upload anonymized CSV/Excel research datasets only. Do not upload identifiable patient data.
          </p>
          <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
            Phase 3A is profiling and suggested analysis only. No raw rows are sent to GPT. No
            advanced ML, causal inference, clinical proof, patient-specific conclusions, imaging,
            OpenClaw, internal document RAG, or broad RAG pipeline is used here.
            Excel formulas/macros are not executed; parsed cell values are profiled.
          </p>
        </div>

        <section className="mt-8 grid gap-6 lg:grid-cols-[1fr_380px]">
          <div className="space-y-6">
            <form className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6" onSubmit={uploadDataset}>
              <h2 className="text-2xl font-semibold">Upload Dataset</h2>
              <input
                accept=".csv,.xlsx,.xls"
                className="mt-4 block w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-sm"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                type="file"
              />
              <button
                className="mt-4 rounded-lg bg-cyan-300 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
                disabled={!file || uploading}
                type="submit"
              >
                {uploading ? "Uploading..." : "Upload CSV/Excel"}
              </button>
            </form>

            <ResultCard title="Datasets">
              {datasets.length ? (
                <div className="space-y-3">
                  {datasets.map((dataset) => (
                    <button
                      className={`w-full rounded-xl border p-4 text-left text-sm ${
                        selectedDatasetId === dataset.id
                          ? "border-cyan-300 bg-cyan-300/10"
                          : "border-slate-800 bg-slate-950"
                      }`}
                      key={dataset.id}
                      onClick={() => {
                        setSelectedDatasetId(dataset.id);
                        void loadProfile(dataset.id);
                      }}
                      type="button"
                    >
                      <span className="block font-medium text-slate-100">
                        {dataset.file?.filename ?? dataset.id}
                      </span>
                      <span className="mt-1 block text-xs text-slate-400">
                        {dataset.status} · {dataset.file?.size_bytes ?? 0} bytes
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <EmptyText>No datasets uploaded yet.</EmptyText>
              )}
              <div className="mt-4 flex flex-wrap gap-3">
                <button
                  className="rounded-lg bg-slate-100 px-4 py-2 text-sm font-medium text-slate-950 disabled:opacity-60"
                  disabled={!selectedDatasetId || profiling}
                  onClick={profileDataset}
                  type="button"
                >
                  {profiling ? "Profiling..." : "Profile selected dataset"}
                </button>
                <button
                  className="rounded-lg bg-cyan-300 px-4 py-2 text-sm font-medium text-slate-950 disabled:opacity-60"
                  disabled={!selectedDatasetId || !profile || running}
                  onClick={startDatasetExplorer}
                  type="button"
                >
                  {running ? "Interpreting..." : "Start AI summary"}
                </button>
              </div>
              {!profile && selectedDatasetId ? (
                <p className="mt-3 text-sm text-amber-100">
                  Profile the selected dataset before starting the AI summary.
                </p>
              ) : null}
            </ResultCard>
          </div>

          <aside className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Timeline</h2>
            {latestRun ? <p className="mt-3 text-sm text-slate-400">Status: {latestRun.status}</p> : null}
            {latestRun ? (
              <ol className="mt-4 space-y-2">
                {latestRun.steps.map((step) => (
                  <li className="rounded-lg bg-slate-950 p-3 text-sm" key={step.id}>
                    {step.ordinal}. {step.agent_name} - {step.status}
                    {step.prompt_name ? (
                      <span className="block text-xs text-slate-400">
                        Prompt: {step.prompt_name} {step.prompt_version}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="mt-4 text-sm text-slate-400">No AI summary yet.</p>
            )}
            {timelineEvents.length ? (
              <ol className="mt-5 space-y-1 text-xs text-slate-400">
                {timelineEvents.map((eventName, index) => (
                  <li key={`${eventName}-${index}`}>{eventName}</li>
                ))}
              </ol>
            ) : null}
          </aside>
        </section>

        {profile ? (
          <section className="mt-8 rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Profile Summary</h2>
            <div className="mt-4 grid gap-3 text-sm md:grid-cols-4">
              <Metric label="Rows" value={profile.row_count ?? "unknown"} />
              <Metric label="Columns" value={profile.column_count ?? "unknown"} />
              <Metric label="Duplicate rows" value={profile.duplicate_row_count ?? 0} />
              <Metric label="Warnings" value={profile.warnings?.length ?? 0} />
            </div>
            <div className="mt-5 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase text-slate-400">
                  <tr>
                    <th className="p-2">Column</th>
                    <th className="p-2">Type</th>
                    <th className="p-2">Missing</th>
                    <th className="p-2">Unique</th>
                    <th className="p-2">Outliers</th>
                  </tr>
                </thead>
                <tbody>
                  {profile.columns?.slice(0, 30).map((column) => (
                    <tr className="border-t border-slate-800" key={column.name}>
                      <td className="p-2">{column.name}</td>
                      <td className="p-2">{column.inferred_type}</td>
                      <td className="p-2">
                        {column.missing_count} ({column.missing_percent}%)
                      </td>
                      <td className="p-2">{column.unique_count}</td>
                      <td className="p-2">{String(column.outlier_flags?.count ?? "-")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {profile.warnings?.length ? (
              <div className="mt-5 rounded-xl border border-amber-400/30 bg-amber-400/10 p-4 text-sm text-amber-100">
                <p className="font-medium">Profiling warnings/errors</p>
                <ul className="mt-2 list-disc space-y-1 pl-5">
                  {profile.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </section>
        ) : null}

        {output ? (
          <section className="mt-8 grid gap-6 lg:grid-cols-2">
            <ResultCard title="AI Dataset Interpretation">
              <p className="text-sm text-slate-300">{output.dataset_overview}</p>
              <p className="text-sm text-slate-400">{output.data_quality_summary}</p>
            </ResultCard>
            <ResultCard title="Research Angles">
              <List label="Possible questions" items={output.possible_research_questions} />
              <List label="Suggested analyses" items={output.suggested_analyses} />
              <List label="Important columns" items={output.important_columns} />
            </ResultCard>
            <ResultCard title="Quality Concerns">
              <List label="Missingness" items={output.missingness_concerns} />
              <List label="Outliers" items={output.outlier_concerns} />
              <List label="Clean/transform" items={output.variables_to_clean_or_transform} />
            </ResultCard>
            <ResultCard title="Limits And Next Steps">
              <List label="Limitations" items={output.limitations} />
              <List label="Next steps" items={output.next_steps} />
            </ResultCard>
          </section>
        ) : null}

        {finalMessage ? (
          <section className="mt-8 rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Final AI Interpretation</h2>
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

function Metric({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-xl bg-slate-950 p-4">
      <p className="text-xs uppercase tracking-[0.18em] text-slate-500">{label}</p>
      <p className="mt-2 text-2xl font-semibold">{value}</p>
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
