"use client";

import { FormEvent, ReactNode, useEffect, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";

import { WorkspaceNav } from "@/components/workspace-nav";
import { truncatePrefill } from "@/lib/prefill";
import {
  AgentRun,
  EvidenceSource,
  Message,
  ReportFinalOutput,
  Workspace,
  apiRequest,
  clearAuth,
  getAccessToken,
  streamAgentRun,
} from "@/lib/api";

function finalOutput(run: AgentRun | null): Partial<ReportFinalOutput> | null {
  const step = run?.steps.find((item) => item.agent_name === "final_response");
  return (step?.output_json as Partial<ReportFinalOutput> | null) ?? null;
}

export default function ReportsPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [finalMessage, setFinalMessage] = useState<Message | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<string[]>([]);
  const [reportType, setReportType] = useState(searchParams.get("report_type") ?? "research_proposal");
  const [useWorkspaceOutputs, setUseWorkspaceOutputs] = useState(false);
  const [content, setContent] = useState(truncatePrefill(searchParams.get("prefill") ?? ""));
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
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

  async function startRun(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    const prompt = content.trim() || "Draft a report from the current workspace outputs.";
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
            mode: "report_builder",
            creativity_level: "balanced",
            prompt,
            options: {
              report_type: reportType,
              use_workspace_outputs: useWorkspaceOutputs,
            },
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
      setError(err instanceof Error ? err.message : "Could not start Report Builder run");
    } finally {
      setRunning(false);
    }
  }

  const output = finalOutput(latestRun);
  const sources = output?.references_or_sources_used ?? [];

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
          <p className="text-sm uppercase tracking-[0.25em] text-cyan-300">Report Builder</p>
          <h1 className="mt-3 text-4xl font-semibold">{workspace?.name ?? "Workspace"}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Draft professional research proposals, briefs, abstracts, summaries, and internal memos
            from selected content or recent workspace outputs.
          </p>
          <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
            Reports are research drafts. Sources are backend-owned only. No PDF export, dataset
            analysis, imaging, internal document RAG, OpenClaw, or broad RAG pipeline is used here.
          </p>
        </div>

        <WorkspaceNav workspaceId={params.id} active="reports" />

        <section className="mt-8 grid gap-6 lg:grid-cols-[1fr_380px]">
          <form className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6" onSubmit={startRun}>
            <label className="block text-sm">
              Report type
              <select
                className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={reportType}
                onChange={(event) => setReportType(event.target.value)}
              >
                <option value="research_proposal">Research proposal</option>
                <option value="study_design_report">Study design report</option>
                <option value="literature_intelligence_brief">Literature intelligence brief</option>
                <option value="novelty_assessment_report">Novelty assessment report</option>
                <option value="executive_summary">Executive summary</option>
                <option value="conference_abstract">Conference abstract</option>
                <option value="internal_research_memo">Internal research memo</option>
              </select>
            </label>
            <label className="mt-4 flex items-center gap-3 text-sm">
              <input
                checked={useWorkspaceOutputs}
                onChange={(event) => setUseWorkspaceOutputs(event.target.checked)}
                type="checkbox"
              />
              Use recent workspace outputs
            </label>
            <label className="mt-4 block text-sm">
              Content or instructions
              <textarea
                className="mt-2 min-h-44 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={content}
                onChange={(event) => setContent(event.target.value)}
                placeholder="Paste a Discovery Lab idea, Novelty Radar result, Experiment Designer output, or instructions for the report."
              />
            </label>
            <button
              className="mt-5 rounded-lg bg-cyan-300 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
              disabled={running}
              type="submit"
            >
              {running ? "Drafting..." : "Start report"}
            </button>
            {error ? <p className="mt-4 text-sm text-red-300">{error}</p> : null}
          </form>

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
              <p className="mt-4 text-sm text-slate-400">No report yet.</p>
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

        {output ? (
          <section className="mt-8 grid gap-6 lg:grid-cols-2">
            <ResultCard title={output.report_title ?? "Report Draft"}>
              <div className="flex flex-wrap gap-2 text-xs text-cyan-100">
                <span className="rounded-full bg-slate-950 px-3 py-1">{output.report_type}</span>
                <span className="rounded-full bg-slate-950 px-3 py-1">
                  Evidence: {output.evidence_status}
                </span>
              </div>
              <p className="text-sm text-slate-300">{output.executive_summary}</p>
            </ResultCard>
            <ResultCard title="Background And Gap">
              <p className="text-sm text-slate-300">{output.background}</p>
              <p className="text-sm text-slate-400">Gap: {output.research_gap}</p>
            </ResultCard>
            <ResultCard title="Objective And Methods">
              <p className="text-sm text-slate-300">Objective: {output.objective}</p>
              <p className="text-sm text-slate-300">
                Question: {output.hypothesis_or_research_question}
              </p>
              <p className="text-sm text-slate-400">{output.methods_or_study_design}</p>
            </ResultCard>
            <ResultCard title="Evidence And Novelty">
              <p className="text-sm text-slate-300">{output.evidence_summary}</p>
              <p className="text-sm text-slate-400">{output.novelty_summary}</p>
              <p className="text-sm text-slate-300">Contribution: {output.expected_contribution}</p>
            </ResultCard>
            <ResultCard title="Review Notes">
              <p className="text-sm text-slate-300">
                {typeof output.critic_review?.overall_critique === "string"
                  ? output.critic_review.overall_critique
                  : "No critic review was returned."}
              </p>
              <List
                label="Recommended revisions"
                items={
                  Array.isArray(output.critic_review?.recommended_revisions)
                    ? output.critic_review.recommended_revisions
                    : []
                }
              />
              <p className="text-sm text-slate-400">
                {typeof output.safety_review?.research_use_note === "string"
                  ? output.safety_review.research_use_note
                  : "Research-use draft only."}
              </p>
            </ResultCard>
            <ResultCard title="Limitations, Ethics, Next Steps">
              <List label="Limitations" items={output.limitations} />
              <List label="Ethical/privacy notes" items={output.ethical_or_privacy_notes} />
              <List label="Next steps" items={output.next_steps} />
              <List label="Overall limitations" items={output.overall_limitations} />
            </ResultCard>
            <ResultCard title="Sources Used">
              {sources.length ? (
                sources.map((source: EvidenceSource, index: number) => (
                  <div className="rounded-xl bg-slate-950 p-4 text-sm" key={`${source.source_id}-${index}`}>
                    <p className="font-medium text-slate-100">{source.title}</p>
                    <p className="mt-1 text-xs text-slate-400">
                      {source.source_id} · {source.source_type} · {source.external_id ?? "no external id"}
                    </p>
                  </div>
                ))
              ) : (
                <EmptyText>No real external sources were returned.</EmptyText>
              )}
              {output.tool_warnings?.length ? (
                <div className="rounded-xl bg-amber-400/10 p-4 text-xs text-amber-100">
                  {output.tool_warnings.join(" ")}
                </div>
              ) : null}
            </ResultCard>
          </section>
        ) : null}

        {finalMessage ? (
          <section className="mt-8 rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Final Report Preview</h2>
            <article className="prose prose-invert mt-5 max-w-none whitespace-pre-wrap text-sm text-slate-200">
              {finalMessage.content_md}
            </article>
          </section>
        ) : null}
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
