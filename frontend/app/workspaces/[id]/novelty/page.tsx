"use client";

import { FormEvent, ReactNode, useEffect, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";

import { WorkspaceNav } from "@/components/workspace-nav";
import { encodePrefill, truncatePrefill } from "@/lib/prefill";
import {
  AgentRun,
  EvidenceSource,
  Message,
  NoveltyFinalOutput,
  Workspace,
  apiRequest,
  clearAuth,
  getAccessToken,
  streamAgentRun,
} from "@/lib/api";

function evidenceOutput(run: AgentRun | null) {
  const step = run?.steps.find(
    (item) => item.agent_name === "external_evidence" || item.agent_name === "stub_evidence",
  );
  return step?.output_json ?? null;
}

function evidenceSources(run: AgentRun | null): EvidenceSource[] {
  const sources = evidenceOutput(run)?.sources;
  return Array.isArray(sources) ? (sources as EvidenceSource[]) : [];
}

function evidenceStatus(run: AgentRun | null) {
  const status = evidenceOutput(run)?.evidence_status;
  return typeof status === "string" ? status : "not run";
}

function toolWarnings(run: AgentRun | null): string[] {
  const warnings = evidenceOutput(run)?.tool_warnings;
  return Array.isArray(warnings) ? warnings.map(String) : [];
}

function finalOutput(run: AgentRun | null): Partial<NoveltyFinalOutput> | null {
  const step = run?.steps.find((item) => item.agent_name === "final_response");
  return (step?.output_json as Partial<NoveltyFinalOutput> | null) ?? null;
}

function scoreWidth(score: number | undefined) {
  if (!Number.isFinite(score)) {
    return "0%";
  }
  return `${Math.max(0, Math.min(5, Number(score))) * 20}%`;
}

export default function NoveltyRadarPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [finalMessage, setFinalMessage] = useState<Message | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<string[]>([]);
  const [idea, setIdea] = useState(truncatePrefill(searchParams.get("prefill") ?? ""));
  const [strictnessLevel, setStrictnessLevel] = useState("balanced");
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
            mode: "novelty_radar",
            creativity_level: strictnessLevel,
            prompt: idea,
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
      setError(err instanceof Error ? err.message : "Could not start Novelty Radar run");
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
          <p className="text-sm uppercase tracking-[0.25em] text-cyan-300">Novelty Radar</p>
          <h1 className="mt-3 text-4xl font-semibold">{workspace?.name ?? "Workspace"}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Assess whether a diabetes research idea is common, partially studied, or underexplored
            using GPT-5.5 reasoning plus source-linked PubMed, Semantic Scholar, and
            ClinicalTrials.gov evidence.
          </p>
          <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
            Sources are rendered from backend-normalized tool output only. No internal document RAG,
            imaging, OpenClaw, or broad RAG pipeline is used here.
          </p>
        </div>

        <WorkspaceNav workspaceId={params.id} active="novelty" />

        <section className="mt-8 grid gap-6 lg:grid-cols-[1fr_380px]">
          <form className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6" onSubmit={startRun}>
            <label className="block text-sm">
              Hypothesis or research idea
              <textarea
                className="mt-2 min-h-40 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={idea}
                onChange={(event) => setIdea(event.target.value)}
                placeholder="Assess novelty of linking Ramadan fasting, CGM variability, sleep disruption, and GCC diabetes outcomes."
                required
              />
            </label>
            <label className="mt-4 block text-sm">
              Novelty mode
              <select
                className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={strictnessLevel}
                onChange={(event) => setStrictnessLevel(event.target.value)}
              >
                <option value="conservative">Strict novelty check</option>
                <option value="balanced">Balanced</option>
                <option value="wild">Creative refinement</option>
              </select>
            </label>
            <button
              className="mt-5 rounded-lg bg-cyan-300 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
              disabled={running}
              type="submit"
            >
              {running ? "Checking..." : "Start novelty check"}
            </button>
            {error ? <p className="mt-4 text-sm text-red-300">{error}</p> : null}
          </form>

          <aside className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Timeline</h2>
            {latestRun ? <p className="mt-3 text-sm text-slate-400">Status: {latestRun.status}</p> : null}
            {latestRun ? (
              <p className="mt-2 rounded-lg bg-slate-950 p-3 text-sm text-cyan-100">
                Evidence status: {evidenceStatus(latestRun)}
              </p>
            ) : null}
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
              <p className="mt-4 text-sm text-slate-400">No novelty check yet.</p>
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
            <div className="rounded-2xl border border-cyan-300/30 bg-cyan-300/10 p-6 lg:col-span-2">
              <p className="text-sm uppercase tracking-[0.2em] text-cyan-200">Novelty Score</p>
              <div className="mt-3 flex flex-wrap items-end gap-4">
                <h2 className="text-5xl font-semibold">{output.novelty_score ?? "?"}/5</h2>
                <span className="rounded-full bg-slate-950 px-3 py-1 text-sm text-cyan-100">
                  {output.novelty_level ?? "unknown"}
                </span>
                <span className="rounded-full bg-slate-950 px-3 py-1 text-sm text-slate-300">
                  {output.final_recommendation?.recommendation ?? "pending"}
                </span>
              </div>
              <div className="mt-4 h-2 rounded-full bg-slate-800">
                <div className="h-2 rounded-full bg-cyan-300" style={{ width: scoreWidth(output.novelty_score) }} />
              </div>
              <p className="mt-4 text-sm text-slate-300">{output.novelty_reason}</p>
            </div>

            <ResultCard title="Similar Existing Work">
              {output.similar_existing_work?.length ? (
                output.similar_existing_work.map((item, index) => (
                  <div className="rounded-xl bg-slate-950 p-4 text-sm" key={`${item.summary}-${index}`}>
                    <p className="text-slate-100">{item.summary}</p>
                    <p className="mt-2 text-xs text-cyan-200">
                      {item.similarity_type} · {item.source_ids.join(", ")}
                    </p>
                  </div>
                ))
              ) : (
                <EmptyText>No source-linked similar work was identified.</EmptyText>
              )}
            </ResultCard>

            <ResultCard title="Underexplored Gaps">
              {output.underexplored_gaps?.length ? (
                output.underexplored_gaps.map((gap, index) => (
                  <div className="rounded-xl bg-slate-950 p-4 text-sm" key={`${gap.gap}-${index}`}>
                    <p className="font-medium text-slate-100">{gap.gap}</p>
                    <p className="mt-2 text-xs text-slate-400">{gap.why_it_matters}</p>
                    <p className="mt-2 text-xs text-cyan-200">
                      Sources: {gap.source_ids.length ? gap.source_ids.join(", ") : "none"}
                    </p>
                  </div>
                ))
              ) : (
                <EmptyText>No explicit underexplored gaps were returned.</EmptyText>
              )}
            </ResultCard>

            <ResultCard title="GCC / Kuwait Gap">
              <p className="rounded-full bg-slate-950 px-3 py-1 text-sm text-amber-100">
                {output.gcc_kuwait_gap?.status ?? "unclear"}
              </p>
              <p className="text-sm text-slate-300">{output.gcc_kuwait_gap?.explanation}</p>
              <p className="text-xs text-cyan-200">
                Sources: {output.gcc_kuwait_gap?.source_ids?.join(", ") || "none"}
              </p>
            </ResultCard>

            <ResultCard title="Clinical Trials Overlap">
              <p className="rounded-full bg-slate-950 px-3 py-1 text-sm text-amber-100">
                {output.clinical_trials_overlap?.status ?? "none_found"}
              </p>
              <p className="text-sm text-slate-300">{output.clinical_trials_overlap?.explanation}</p>
              <p className="text-xs text-cyan-200">
                Trials: {output.clinical_trials_overlap?.matching_trial_source_ids?.join(", ") || "none"}
              </p>
            </ResultCard>

            <ResultCard title="Suggested Novel Angles">
              {output.suggested_novel_angles?.length ? (
                output.suggested_novel_angles.map((angle, index) => (
                  <div className="rounded-xl bg-slate-950 p-4 text-sm" key={`${angle.modified_idea}-${index}`}>
                    <p className="font-medium text-slate-100">{angle.modified_idea}</p>
                    <p className="mt-2 text-xs text-slate-400">{angle.why_more_novel}</p>
                    <p className="mt-2 text-xs text-amber-100">
                      Validation needed: {angle.validation_needed}
                    </p>
                    <a
                      className="mt-3 inline-block text-xs text-cyan-200"
                      href={`/workspaces/${params.id}/experiment-design?prefill=${encodePrefill(angle.modified_idea)}`}
                    >
                      Send to Experiment Designer
                    </a>
                  </div>
                ))
              ) : (
                <EmptyText>No modified angles were returned.</EmptyText>
              )}
            </ResultCard>

            <ResultCard title="Sources Used">
              {evidenceSources(latestRun).length ? (
                evidenceSources(latestRun).map((source, index) => (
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
              {toolWarnings(latestRun).length ? (
                <div className="rounded-xl bg-amber-400/10 p-4 text-xs text-amber-100">
                  {toolWarnings(latestRun).join(" ")}
                </div>
              ) : null}
            </ResultCard>
          </section>
        ) : null}

        {finalMessage ? (
          <section className="mt-8 rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Final Response</h2>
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

function EmptyText({ children }: { children: ReactNode }) {
  return <p className="text-sm text-slate-400">{children}</p>;
}
