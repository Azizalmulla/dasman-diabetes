"use client";

import { FormEvent, ReactNode, useEffect, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";

import { WorkspaceNav } from "@/components/workspace-nav";
import { encodePrefill, truncatePrefill } from "@/lib/prefill";
import {
  AgentRun,
  EvidenceSource,
  ExperimentFinalOutput,
  Message,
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

function finalOutput(run: AgentRun | null): Partial<ExperimentFinalOutput> | null {
  const step = run?.steps.find((item) => item.agent_name === "final_response");
  return (step?.output_json as Partial<ExperimentFinalOutput> | null) ?? null;
}

export default function ExperimentDesignerPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [finalMessage, setFinalMessage] = useState<Message | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<string[]>([]);
  const [idea, setIdea] = useState(truncatePrefill(searchParams.get("prefill") ?? ""));
  const [studyPreference, setStudyPreference] = useState("let_ai_choose");
  const [creativityLevel, setCreativityLevel] = useState("balanced");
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
            mode: "experiment_designer",
            creativity_level: creativityLevel,
            prompt: idea,
            options: { study_preference: studyPreference },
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
      setError(err instanceof Error ? err.message : "Could not start Experiment Designer run");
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
          <p className="text-sm uppercase tracking-[0.25em] text-cyan-300">Experiment Designer</p>
          <h1 className="mt-3 text-4xl font-semibold">{workspace?.name ?? "Workspace"}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Convert a diabetes hypothesis or research idea into a publishable study design with
            source-linked design notes and clearly labeled AI-generated methods reasoning.
          </p>
          <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
            This is research-use planning only. No imaging, dataset analysis, internal document RAG,
            OpenClaw, or broad RAG pipeline is used here.
          </p>
        </div>

        <WorkspaceNav workspaceId={params.id} active="experiment-design" />

        <section className="mt-8 grid gap-6 lg:grid-cols-[1fr_380px]">
          <form className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6" onSubmit={startRun}>
            <label className="block text-sm">
              Hypothesis or research idea
              <textarea
                className="mt-2 min-h-40 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={idea}
                onChange={(event) => setIdea(event.target.value)}
                placeholder="Design a study for CGM variability, sleep disruption, and microvascular risk in adults with type 2 diabetes."
                required
              />
            </label>
            <label className="mt-4 block text-sm">
              Study preference
              <select
                className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={studyPreference}
                onChange={(event) => setStudyPreference(event.target.value)}
              >
                <option value="let_ai_choose">Let AI choose</option>
                <option value="observational">Observational</option>
                <option value="retrospective">Retrospective</option>
                <option value="prospective">Prospective</option>
                <option value="pilot">Pilot</option>
              </select>
            </label>
            <label className="mt-4 block text-sm">
              Design ambition
              <select
                className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={creativityLevel}
                onChange={(event) => setCreativityLevel(event.target.value)}
              >
                <option value="conservative">Practical</option>
                <option value="balanced">Balanced</option>
                <option value="wild">Ambitious</option>
              </select>
            </label>
            <button
              className="mt-5 rounded-lg bg-cyan-300 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
              disabled={running}
              type="submit"
            >
              {running ? "Designing..." : "Start study design"}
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
              <p className="mt-4 text-sm text-slate-400">No study design yet.</p>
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
            <ResultCard title={output.study_title ?? "Study Design"}>
              <p className="text-sm text-slate-300">{output.research_question}</p>
              <div className="flex flex-wrap gap-2 text-xs text-cyan-100">
                <span className="rounded-full bg-slate-950 px-3 py-1">{output.study_design_type}</span>
                <span className="rounded-full bg-slate-950 px-3 py-1">
                  Evidence: {output.evidence_status}
                </span>
              </div>
              <p className="text-sm text-slate-400">Hypothesis: {output.hypothesis}</p>
            </ResultCard>

            <ResultCard title="Rationale And Population">
              <p className="text-sm text-slate-300">{output.background_rationale}</p>
              <p className="text-sm text-slate-400">Target population: {output.target_population}</p>
              <List label="Inclusion" items={output.inclusion_criteria} />
              <List label="Exclusion" items={output.exclusion_criteria} />
            </ResultCard>

            <ResultCard title="Exposure, Comparator, Outcomes">
              <p className="text-sm text-slate-300">Exposure: {output.exposure_or_intervention}</p>
              <p className="text-sm text-slate-300">Comparator: {output.comparator_or_control}</p>
              <p className="text-sm text-slate-300">Primary outcome: {output.primary_outcome}</p>
              <List label="Secondary outcomes" items={output.secondary_outcomes} />
            </ResultCard>

            <ResultCard title="Variables And Confounders">
              {output.variables_to_collect?.map((item, index) => (
                <p className="text-sm text-slate-300" key={`${item.variable}-${index}`}>
                  {item.variable} ({item.type}): {item.reason_needed}
                </p>
              ))}
              {output.confounders_to_control?.map((item, index) => (
                <p className="text-sm text-slate-400" key={`${item.confounder}-${index}`}>
                  Control {item.confounder}: {item.how_to_control}
                </p>
              ))}
            </ResultCard>

            <ResultCard title="Methods Plan">
              <p className="text-sm text-slate-300">Data collection: {output.data_collection_plan}</p>
              <p className="text-sm text-slate-300">
                Sample size: {output.sample_size_considerations}
              </p>
              <p className="text-sm text-slate-300">
                Analysis: {output.statistical_analysis_plan}
              </p>
            </ResultCard>

            <ResultCard title="Evidence-Backed Design Notes">
              {output.evidence_backed_design_notes?.length ? (
                output.evidence_backed_design_notes.map((note, index) => (
                  <div className="rounded-xl bg-slate-950 p-4 text-sm" key={`${note.note}-${index}`}>
                    <p className="text-slate-100">{note.note}</p>
                    <p className="mt-2 text-xs text-cyan-200">{note.source_ids.join(", ")}</p>
                  </div>
                ))
              ) : (
                <EmptyText>No source-linked design notes were produced.</EmptyText>
              )}
            </ResultCard>

            <ResultCard title="AI-Generated Design Reasoning">
              {output.ai_generated_design_reasoning?.length ? (
                output.ai_generated_design_reasoning.map((item, index) => (
                  <div className="rounded-xl bg-slate-950 p-4 text-sm" key={`${item.idea}-${index}`}>
                    <p className="text-slate-100">{item.idea}</p>
                    <p className="mt-2 text-xs text-amber-100">
                      Speculation: {item.speculative_level}. Expert review: {item.validation_needed}
                    </p>
                  </div>
                ))
              ) : (
                <EmptyText>No AI-generated design reasoning was produced.</EmptyText>
              )}
            </ResultCard>

            <ResultCard title="Critic Review">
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
            </ResultCard>

            <ResultCard title="Safety Review">
              <p className="text-sm text-slate-300">
                {typeof output.safety_review?.research_use_note === "string"
                  ? output.safety_review.research_use_note
                  : "Research planning only. Not clinical diagnosis or treatment advice."}
              </p>
              <List
                label="Required uncertainty labels"
                items={
                  Array.isArray(output.safety_review?.required_uncertainty_labels)
                    ? output.safety_review.required_uncertainty_labels.map(String)
                    : []
                }
              />
            </ResultCard>

            <ResultCard title="Risks, Ethics, Next Steps">
              <List label="Feasibility risks" items={output.feasibility_risks} />
              <List label="Ethical/privacy notes" items={output.ethical_privacy_notes} />
              <List label="Limitations" items={output.limitations} />
              <List label="Next steps" items={output.next_steps} />
              <p className="text-sm text-slate-300">Contribution: {output.expected_contribution}</p>
              <p className="text-sm text-slate-300">Publication angle: {output.publication_angle}</p>
              <a
                className="inline-block text-sm text-cyan-200"
                href={`/workspaces/${params.id}/reports?report_type=study_design_report&prefill=${encodePrefill(
                  `${output.study_title}\n\n${output.research_question}\n\n${output.data_collection_plan}\n\n${output.statistical_analysis_plan}`,
                )}`}
              >
                Send to Report Builder
              </a>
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

function List({ label, items }: { label: string; items?: string[] }) {
  if (!items?.length) {
    return <p className="text-sm text-slate-500">{label}: none specified</p>;
  }
  return <p className="text-sm text-slate-400">{label}: {items.join(", ")}</p>;
}

function EmptyText({ children }: { children: ReactNode }) {
  return <p className="text-sm text-slate-400">{children}</p>;
}
