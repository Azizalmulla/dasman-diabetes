"use client";

import { ReactNode, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import { WorkspaceNav } from "@/components/workspace-nav";
import {
  Workspace,
  WorkspaceArtifact,
  WorkspaceOverview,
  WorkspaceRecentAnalysisJob,
  WorkspaceRecentDataset,
  WorkspaceRecentReport,
  WorkspaceRecentRun,
  apiRequest,
  clearAuth,
  getAccessToken,
} from "@/lib/api";

const moduleCards = [
  {
    name: "Discovery Lab",
    href: "discovery-lab",
    status: "Ready",
    description: "Creative hypothesis generation with source-linked external evidence.",
    cta: "Generate hypotheses",
  },
  {
    name: "Literature Intelligence",
    href: "literature",
    status: "Ready",
    description: "Search, organize, and critique diabetes literature with source-linked evidence.",
    cta: "Review literature",
  },
  {
    name: "Novelty Radar",
    href: "novelty",
    status: "Ready",
    description: "Assess whether an idea is common, partially studied, or underexplored.",
    cta: "Check novelty",
  },
  {
    name: "Dataset Explorer",
    href: "datasets",
    status: "Ready",
    description: "Upload CSV/Excel data for profiling and safe exploratory analysis jobs.",
    cta: "Explore data",
  },
  {
    name: "Experiment Designer",
    href: "experiment-design",
    status: "Ready",
    description: "Turn a diabetes research idea into a structured study design.",
    cta: "Design a study",
  },
  {
    name: "Report Builder",
    href: "reports",
    status: "Ready",
    description: "Draft polished research documents from workspace ideas and outputs.",
    cta: "Build report",
  },
  {
    name: "Imaging Assistant",
    href: "imaging",
    status: "Ready",
    description: "Upload PNG/JPEG images for cautious AI-assisted visual observations.",
    cta: "Review images",
  },
];

function visibilityLabel(visibility: Workspace["visibility"]) {
  return visibility === "organization" ? "Organization" : "Private";
}

function formatDate(value: string | null) {
  return value ? new Date(value).toLocaleString() : "not finished";
}

function safeErrorText(error: string | null) {
  return error ? "Run failed. Review server logs for technical details." : null;
}

function statusClass(status: string) {
  if (status === "completed" || status === "succeeded" || status === "ready" || status === "profiled") {
    return "bg-emerald-300/15 text-emerald-100";
  }
  if (status === "failed") {
    return "bg-red-400/15 text-red-100";
  }
  if (status === "running" || status === "profiling") {
    return "bg-cyan-300/15 text-cyan-100";
  }
  return "bg-slate-800 text-slate-300";
}

export default function WorkspaceDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [overview, setOverview] = useState<WorkspaceOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    apiRequest<WorkspaceOverview>(`/api/workspaces/${params.id}/overview`, { token })
      .then((response) => setOverview(response))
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

  if (error || !overview) {
    return (
      <main className="min-h-screen bg-slate-950 p-8 text-slate-50">
        <a className="text-cyan-200" href="/dashboard">
          Back to dashboard
        </a>
        <p className="mt-8 text-red-300">{error ?? "Workspace not found"}</p>
      </main>
    );
  }

  const workspace = overview.workspace;

  return (
    <main className="min-h-screen bg-slate-950 px-6 py-10 text-slate-50">
      <section className="mx-auto max-w-7xl">
        <a className="text-cyan-200" href="/dashboard">
          Back to dashboard
        </a>
        <div className="mt-8 rounded-3xl border border-slate-800 bg-slate-900/70 p-8">
          <div className="flex flex-wrap gap-2 text-xs uppercase tracking-[0.18em]">
            <Badge>{workspace.type}</Badge>
            <Badge>{workspace.status}</Badge>
            <Badge>{visibilityLabel(workspace.visibility)}</Badge>
          </div>
          <h1 className="mt-5 text-4xl font-semibold">{workspace.name}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Connected research workstation for hypothesis generation, literature review, novelty
            checking, dataset exploration, study design, and report drafting. Outputs are research
            support only and require expert validation.
          </p>
        </div>

        <WorkspaceNav workspaceId={params.id} active="overview" />

        <section className="mt-8 grid gap-4 md:grid-cols-2 lg:grid-cols-4">
          <Metric label="Recent runs" value={overview.recent_agent_runs.length} />
          <Metric label="Saved outputs" value={overview.saved_outputs.length} />
          <Metric label="Reports" value={overview.recent_reports.length} />
          <Metric label="Datasets" value={overview.recent_datasets.length} />
        </section>

        <section className="mt-8 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {moduleCards.map((module) => (
            <article className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6" key={module.name}>
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm uppercase tracking-[0.2em] text-cyan-300">Module</p>
                <span className={`rounded-full px-3 py-1 text-xs ${statusClass(module.status.toLowerCase())}`}>
                  {module.status}
                </span>
              </div>
              <h2 className="mt-3 text-2xl font-semibold">{module.name}</h2>
              <p className="mt-3 text-sm text-slate-400">{module.description}</p>
              {module.href !== "#" ? (
                <a className="mt-5 inline-block text-cyan-200" href={`/workspaces/${params.id}/${module.href}`}>
                  {module.cta}
                </a>
              ) : null}
            </article>
          ))}
        </section>

        <section className="mt-8 grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
          <Panel title="Saved Research Outputs">
            {overview.saved_outputs.length ? (
              <div className="space-y-3">
                {overview.saved_outputs.map((artifact) => (
                  <ArtifactCard artifact={artifact} key={`${artifact.artifact_type}-${artifact.id}`} />
                ))}
              </div>
            ) : (
              <EmptyText>No saved outputs yet. Start a module run to create research artifacts.</EmptyText>
            )}
          </Panel>

          <Panel title="Recent Agent Runs">
            {overview.recent_agent_runs.length ? (
              <div className="space-y-3">
                {overview.recent_agent_runs.map((run) => (
                  <RunCard run={run} key={run.id} />
                ))}
              </div>
            ) : (
              <EmptyText>No recent agent runs.</EmptyText>
            )}
          </Panel>
        </section>

        <section className="mt-8 grid gap-6 lg:grid-cols-3">
          <Panel title="Recent Reports">
            {overview.recent_reports.length ? (
              <div className="space-y-3">
                {overview.recent_reports.map((report) => (
                  <ReportCard report={report} key={report.id} />
                ))}
              </div>
            ) : (
              <EmptyText>No reports generated yet.</EmptyText>
            )}
          </Panel>

          <Panel title="Recent Datasets">
            {overview.recent_datasets.length ? (
              <div className="space-y-3">
                {overview.recent_datasets.map((dataset) => (
                  <DatasetCard dataset={dataset} key={dataset.id} />
                ))}
              </div>
            ) : (
              <EmptyText>No datasets uploaded yet.</EmptyText>
            )}
          </Panel>

          <Panel title="Dataset Analysis Jobs">
            {overview.recent_analysis_jobs.length ? (
              <div className="space-y-3">
                {overview.recent_analysis_jobs.map((job) => (
                  <AnalysisJobCard job={job} key={job.id} />
                ))}
              </div>
            ) : (
              <EmptyText>No dataset analysis jobs yet.</EmptyText>
            )}
          </Panel>
        </section>
      </section>
    </main>
  );
}

function Badge({ children }: { children: ReactNode }) {
  return <span className="rounded-full bg-slate-800 px-3 py-1 text-slate-300">{children}</span>;
}

function Metric({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
      <p className="text-xs uppercase tracking-[0.18em] text-slate-500">{label}</p>
      <p className="mt-2 text-3xl font-semibold">{value}</p>
    </div>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
      <h2 className="text-2xl font-semibold">{title}</h2>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function ArtifactCard({ artifact }: { artifact: WorkspaceArtifact }) {
  return (
    <article className="rounded-xl bg-slate-950 p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-slate-100">{artifact.title}</p>
        <span className="rounded-full bg-cyan-300/10 px-2 py-1 text-xs text-cyan-100">
          {artifact.artifact_type.replaceAll("_", " ")}
        </span>
      </div>
      <p className="mt-2 text-xs text-slate-400">{artifact.source_label} · {formatDate(artifact.created_at)}</p>
      <p className="mt-2 text-slate-300">{artifact.excerpt}</p>
    </article>
  );
}

function RunCard({ run }: { run: WorkspaceRecentRun }) {
  return (
    <article className="rounded-xl bg-slate-950 p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-slate-100">{run.mode.replaceAll("_", " ")}</p>
        <span className={`rounded-full px-2 py-1 text-xs ${statusClass(run.status)}`}>{run.status}</span>
      </div>
      <p className="mt-2 text-xs text-slate-400">{formatDate(run.started_at)}</p>
      <p className="mt-2 text-slate-300">{run.prompt || "No prompt stored."}</p>
      {safeErrorText(run.error) ? <p className="mt-2 text-xs text-red-300">{safeErrorText(run.error)}</p> : null}
    </article>
  );
}

function ReportCard({ report }: { report: WorkspaceRecentReport }) {
  return (
    <article className="rounded-xl bg-slate-950 p-4 text-sm">
      <p className="font-medium text-slate-100">{report.title}</p>
      <p className="mt-1 text-xs text-slate-400">
        {report.kind.replaceAll("_", " ")} · {report.status} · {formatDate(report.created_at)}
      </p>
      <p className="mt-2 text-slate-300">{report.excerpt}</p>
    </article>
  );
}

function DatasetCard({ dataset }: { dataset: WorkspaceRecentDataset }) {
  return (
    <article className="rounded-xl bg-slate-950 p-4 text-sm">
      <p className="font-medium text-slate-100">{dataset.filename ?? dataset.id}</p>
      <p className="mt-1 text-xs text-slate-400">
        {dataset.status} · {dataset.row_count ?? "?"} rows · {dataset.column_count ?? "?"} columns
      </p>
    </article>
  );
}

function AnalysisJobCard({ job }: { job: WorkspaceRecentAnalysisJob }) {
  return (
    <article className="rounded-xl bg-slate-950 p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-slate-100">{job.analysis_type.replaceAll("_", " ")}</p>
        <span className={`rounded-full px-2 py-1 text-xs ${statusClass(job.status)}`}>{job.status}</span>
      </div>
      <p className="mt-2 text-slate-300">{job.question}</p>
      <p className="mt-1 text-xs text-slate-400">{formatDate(job.created_at)}</p>
    </article>
  );
}

function EmptyText({ children }: { children: ReactNode }) {
  return <p className="text-sm text-slate-400">{children}</p>;
}
