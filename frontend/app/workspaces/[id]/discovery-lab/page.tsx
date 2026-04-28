"use client";

import { FormEvent, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import {
  AgentRun,
  AiGeneratedReasoning,
  DiscoveryFinalOutput,
  EvidenceBackedClaim,
  EvidenceSource,
  GeneratedHypothesis,
  MissingEvidenceGap,
  Message,
  ResearchProgram,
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
  const output = evidenceOutput(run);
  const sources = output?.sources;
  return Array.isArray(sources) ? (sources as EvidenceSource[]) : [];
}

function toolWarnings(run: AgentRun | null): string[] {
  const output = evidenceOutput(run);
  const warnings = output?.tool_warnings;
  return Array.isArray(warnings) ? warnings.map(String) : [];
}

function evidenceStatus(run: AgentRun | null) {
  const output = evidenceOutput(run);
  return typeof output?.evidence_status === "string" ? output.evidence_status : "not run";
}

function finalOutput(run: AgentRun | null): Partial<DiscoveryFinalOutput> | null {
  const step = run?.steps.find((item) => item.agent_name === "final_response");
  return (step?.output_json as Partial<DiscoveryFinalOutput> | null) ?? null;
}

function evidenceBackedClaims(run: AgentRun | null): EvidenceBackedClaim[] {
  const claims = finalOutput(run)?.evidence_backed_claims;
  return Array.isArray(claims) ? claims : [];
}

function aiGeneratedReasoning(run: AgentRun | null): AiGeneratedReasoning[] {
  const reasoning = finalOutput(run)?.ai_generated_reasoning;
  return Array.isArray(reasoning) ? reasoning : [];
}

function generatedHypotheses(run: AgentRun | null): GeneratedHypothesis[] {
  const hypotheses = finalOutput(run)?.generated_hypotheses;
  return Array.isArray(hypotheses) ? hypotheses : [];
}

function missingEvidence(run: AgentRun | null): MissingEvidenceGap[] {
  const gaps = finalOutput(run)?.unsupported_or_missing_evidence;
  return Array.isArray(gaps) ? gaps : [];
}

function researchProgram(run: AgentRun | null): ResearchProgram | null {
  const program = finalOutput(run)?.research_program;
  return program && typeof program === "object" ? program : null;
}

function scoreWidth(score: number | string) {
  const value = Number(score);
  if (!Number.isFinite(value)) {
    return "0%";
  }
  return `${Math.max(0, Math.min(5, value)) * 20}%`;
}

export default function DiscoveryLabPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [finalMessage, setFinalMessage] = useState<Message | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<string[]>([]);
  const [prompt, setPrompt] = useState("");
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
            mode: "discovery_lab",
            creativity_level: creativityLevel,
            prompt,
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
      setError(err instanceof Error ? err.message : "Could not start Discovery Lab run");
    } finally {
      setRunning(false);
    }
  }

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
          <p className="text-sm uppercase tracking-[0.25em] text-cyan-300">Discovery Lab</p>
          <h1 className="mt-3 text-4xl font-semibold">{workspace?.name ?? "Workspace"}</h1>
          <div className="mt-4 flex flex-wrap gap-3 text-xs font-medium">
            <span className="rounded-full bg-cyan-300 px-3 py-1 text-slate-950">
              Creativity: {creativityLevel}
            </span>
            <span className="rounded-full border border-slate-700 px-3 py-1 text-slate-300">
              Evidence: {evidenceStatus(latestRun)}
            </span>
          </div>
          <p className="mt-3 max-w-3xl text-slate-400">
            Phase 2C Discovery Lab foundation. Real external evidence tools can query PubMed,
            Semantic Scholar, and ClinicalTrials.gov, while GPT-5.5 remains the creative scientist.
          </p>
          <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
            No internal Dasman document RAG, imaging, OpenClaw, or broad RAG pipeline is used here.
            The final source list is rendered from backend-normalized tool outputs only. If real
            evidence tools are disabled, the run will be clearly labeled as stubbed/example evidence.
          </p>
        </div>

        <section className="mt-8 grid gap-6 lg:grid-cols-[1fr_380px]">
          <form className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6" onSubmit={startRun}>
            <label className="block text-sm">
              Research goal
              <textarea
                className="mt-2 min-h-40 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                placeholder="Find creative diabetes research ideas related to HbA1c variability, retinal changes, Ramadan fasting, and GCC populations."
                required
              />
            </label>
            <label className="mt-4 block text-sm">
              Creativity level
              <select
                className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={creativityLevel}
                onChange={(event) => setCreativityLevel(event.target.value)}
              >
                <option value="conservative">Conservative</option>
                <option value="balanced">Balanced</option>
                <option value="wild">Wild but plausible</option>
              </select>
            </label>
            <button
              className="mt-5 rounded-lg bg-cyan-300 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
              disabled={running}
              type="submit"
            >
              {running ? "Running..." : "Start Discovery Lab run"}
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
                    {step.tool_calls.length ? (
                      <span className="block text-xs text-amber-200">
                        {step.tool_calls.length} evidence tool call
                        {step.tool_calls.length === 1 ? "" : "s"} recorded
                      </span>
                    ) : null}
                    {step.tool_calls.some((toolCall) => toolCall.error) ? (
                      <span className="block text-xs text-red-300">One or more tool errors captured</span>
                    ) : null}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="mt-4 text-sm text-slate-400">No run yet.</p>
            )}

            {timelineEvents.length ? (
              <div className="mt-6">
                <p className="text-sm font-medium">SSE replay</p>
                <ol className="mt-3 space-y-1 text-xs text-slate-400">
                  {timelineEvents.map((eventName, index) => (
                    <li key={`${eventName}-${index}`}>{eventName}</li>
                  ))}
                </ol>
              </div>
            ) : null}
          </aside>
        </section>

        {latestRun ? (
          <section className="mt-8 grid gap-6 lg:grid-cols-2">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
              <h2 className="text-2xl font-semibold">Evidence-Backed Findings</h2>
              {evidenceBackedClaims(latestRun).length ? (
                <ol className="mt-4 space-y-3">
                  {evidenceBackedClaims(latestRun).map((claim, index) => (
                    <li
                      className="rounded-xl bg-slate-950 p-4 text-sm"
                      key={`${claim.claim}-${index}`}
                    >
                      <p className="text-slate-100">{claim.claim}</p>
                      <p className="mt-2 text-xs text-cyan-200">
                        Sources: {claim.source_ids.join(", ")} · Confidence: {claim.confidence}
                      </p>
                      <p className="mt-2 text-xs text-slate-400">
                        {claim.relevance_to_hypothesis}
                      </p>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="mt-4 text-sm text-slate-400">No source-linked claims were produced.</p>
              )}
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
              <h2 className="text-2xl font-semibold">AI-Generated Research Ideas</h2>
              {aiGeneratedReasoning(latestRun).length ? (
                <ol className="mt-4 space-y-3">
                  {aiGeneratedReasoning(latestRun).map((item) => (
                    <li className="rounded-xl bg-slate-950 p-4 text-sm" key={item.id}>
                      <p className="font-medium text-slate-100">{item.idea}</p>
                      <p className="mt-1 text-xs text-amber-200">
                        {item.id} · {item.reasoning_type} · speculative: {item.speculative_level}
                      </p>
                      <p className="mt-2 text-xs text-slate-400">
                        Plausible because: {item.why_it_is_plausible}
                      </p>
                      <p className="mt-1 text-xs text-slate-400">
                        Validate with: {item.what_would_validate_it}
                      </p>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="mt-4 text-sm text-slate-400">No AI-generated reasoning items were produced.</p>
              )}
            </div>

            {researchProgram(latestRun) ? (
              <div className="rounded-2xl border border-cyan-300/30 bg-cyan-300/10 p-6 lg:col-span-2">
                <p className="text-sm uppercase tracking-[0.2em] text-cyan-200">
                  AI-Generated Research Program
                </p>
                <h2 className="mt-3 text-2xl font-semibold">
                  {researchProgram(latestRun)?.strongest_research_direction}
                </h2>
                <p className="mt-2 rounded-lg border border-amber-300/30 bg-amber-300/10 p-3 text-xs text-amber-100">
                  This direction is generated for research planning and requires validation before it
                  is treated as evidence.
                </p>
                <p className="mt-3 text-sm text-slate-300">
                  {researchProgram(latestRun)?.why_this_direction_wins}
                </p>
                <div className="mt-5 grid gap-4 md:grid-cols-3">
                  <div className="rounded-xl bg-slate-950 p-4 text-sm">
                    <p className="text-slate-400">First study</p>
                    <p className="mt-2 text-slate-100">
                      {researchProgram(latestRun)?.recommended_first_study}
                    </p>
                  </div>
                  <div className="rounded-xl bg-slate-950 p-4 text-sm">
                    <p className="text-slate-400">Minimum dataset</p>
                    <p className="mt-2 text-slate-100">
                      {researchProgram(latestRun)?.minimum_dataset_needed}
                    </p>
                  </div>
                  <div className="rounded-xl bg-slate-950 p-4 text-sm">
                    <p className="text-slate-400">Publication angle</p>
                    <p className="mt-2 text-slate-100">
                      {researchProgram(latestRun)?.possible_publication_angle}
                    </p>
                  </div>
                </div>
                <ol className="mt-5 space-y-2 text-sm text-cyan-100">
                  {researchProgram(latestRun)?.next_3_steps.map((step, index) => (
                    <li key={`${step}-${index}`}>
                      {index + 1}. {step}
                    </li>
                  ))}
                </ol>
              </div>
            ) : null}

            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 lg:col-span-2">
              <h2 className="text-2xl font-semibold">Hypotheses</h2>
              {generatedHypotheses(latestRun).length ? (
                <ol className="mt-4 space-y-3">
                  {generatedHypotheses(latestRun).map((hypothesis, index) => (
                    <li
                      className="rounded-xl bg-slate-950 p-4 text-sm"
                      key={`${hypothesis.hypothesis}-${index}`}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <p className="text-xs uppercase tracking-[0.2em] text-cyan-200">
                            {hypothesis.short_title}
                          </p>
                          <p className="mt-2 font-medium text-slate-100">{hypothesis.hypothesis}</p>
                        </div>
                        <span className="rounded-full bg-amber-300/15 px-3 py-1 text-xs text-amber-100">
                          {hypothesis.evidence_relationship}
                        </span>
                      </div>
                      <p className="mt-3 text-xs text-slate-400">
                        {hypothesis.what_makes_it_interesting}
                      </p>
                      <p className="mt-2 text-xs text-slate-400">
                        Novelty angle: {hypothesis.novelty_angle}
                      </p>
                      <div className="mt-4 grid gap-3 md:grid-cols-3">
                        {[
                          ["Novelty", hypothesis.novelty_score, hypothesis.novelty_reason],
                          ["Impact", hypothesis.impact_score, hypothesis.impact_reason],
                          ["Feasibility", hypothesis.feasibility_score, hypothesis.feasibility_reason],
                        ].map(([label, score, reason]) => (
                          <div className="rounded-lg border border-slate-800 bg-slate-900 p-3" key={label}>
                            <div className="flex items-center justify-between text-xs">
                              <span className="text-slate-300">{label}</span>
                              <span className="text-cyan-200">{score}/5</span>
                            </div>
                            <div className="mt-2 h-1.5 rounded-full bg-slate-800">
                              <div
                                className="h-1.5 rounded-full bg-cyan-300"
                                style={{ width: scoreWidth(score) }}
                              />
                            </div>
                            <p className="mt-2 text-xs text-slate-500">{reason}</p>
                          </div>
                        ))}
                      </div>
                      <div className="mt-3 flex flex-wrap gap-2">
                        {hypothesis.supporting_source_ids.length ? (
                          hypothesis.supporting_source_ids.map((sourceId) => (
                            <span
                              className="rounded-full border border-cyan-300/30 px-2.5 py-1 text-xs text-cyan-100"
                              key={sourceId}
                            >
                              source {sourceId}
                            </span>
                          ))
                        ) : (
                          <span className="rounded-full border border-slate-700 px-2.5 py-1 text-xs text-slate-400">
                            no source IDs
                          </span>
                        )}
                        {hypothesis.ai_reasoning_ids.map((reasoningId) => (
                          <span
                            className="rounded-full border border-amber-300/30 px-2.5 py-1 text-xs text-amber-100"
                            key={reasoningId}
                          >
                            reasoning {reasoningId}
                          </span>
                        ))}
                      </div>
                      <p className="mt-2 text-xs text-slate-400">
                        Evidence strength: {hypothesis.evidence_strength}. {hypothesis.evidence_reason}
                      </p>
                      <p className="mt-2 text-xs text-slate-400">
                        Required data: {hypothesis.required_data.join(", ") || "not specified"}
                      </p>
                      <p className="mt-1 text-xs text-slate-400">
                        Confounders: {hypothesis.confounders.join(", ") || "not specified"}
                      </p>
                      <p className="mt-1 text-xs text-slate-400">
                        Next experiment: {hypothesis.next_experiment}
                      </p>
                      <div className="mt-3 rounded-lg border border-rose-300/20 bg-rose-300/10 p-3 text-xs text-rose-100">
                        Critic review: {hypothesis.critic_review}
                      </div>
                      <p className="mt-2 text-xs text-slate-400">
                        Validation needed: {hypothesis.validation_needed}
                      </p>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="mt-4 text-sm text-slate-400">No hypotheses were returned.</p>
              )}
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 lg:col-span-2">
              <h2 className="text-2xl font-semibold">Missing Evidence / Gaps</h2>
              {missingEvidence(latestRun).length ? (
                <ul className="mt-4 space-y-3">
                  {missingEvidence(latestRun).map((gap, index) => (
                    <li
                      className="rounded-xl bg-slate-950 p-4 text-sm"
                      key={`${gap.gap}-${index}`}
                    >
                      <p className="font-medium text-slate-100">{gap.gap}</p>
                      <p className="mt-2 text-xs text-slate-400">{gap.why_it_matters}</p>
                      <p className="mt-1 text-xs text-cyan-200">
                        {gap.suggested_search_or_data_needed}
                      </p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-4 text-sm text-slate-400">No explicit gaps were returned.</p>
              )}
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
              <h2 className="text-2xl font-semibold">Sources Used</h2>
              {evidenceSources(latestRun).length ? (
                <ol className="mt-4 space-y-3">
                  {evidenceSources(latestRun).map((source, index) => (
                    <li
                      className="rounded-xl bg-slate-950 p-4 text-sm"
                      key={`${source.source_type}-${source.external_id}-${index}`}
                    >
                      <p className="font-medium text-slate-100">{source.title}</p>
                      <p className="mt-1 text-xs text-slate-400">
                        {source.source_id} · {source.source_type} ·{" "}
                        {source.external_id ?? "no external id"} ·{" "}
                        {source.year_or_date ?? "date unavailable"}
                      </p>
                      {source.url ? (
                        <a className="mt-2 block text-xs text-cyan-200" href={source.url}>
                          {source.url}
                        </a>
                      ) : null}
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="mt-4 text-sm text-slate-400">No real external sources were returned.</p>
              )}
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
              <h2 className="text-2xl font-semibold">Tool Warnings</h2>
              {toolWarnings(latestRun).length ? (
                <ul className="mt-4 space-y-2 text-sm text-amber-100">
                  {toolWarnings(latestRun).map((warning, index) => (
                    <li className="rounded-lg bg-amber-400/10 p-3" key={`${warning}-${index}`}>
                      {warning}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-4 text-sm text-slate-400">No evidence tool warnings for this run.</p>
              )}
            </div>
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
