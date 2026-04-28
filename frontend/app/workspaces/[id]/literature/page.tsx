"use client";

import { FormEvent, ReactNode, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import {
  AgentRun,
  EvidenceSource,
  LiteratureFinalOutput,
  LiteratureLinkedItem,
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

function finalOutput(run: AgentRun | null): Partial<LiteratureFinalOutput> | null {
  const step = run?.steps.find((item) => item.agent_name === "final_response");
  return (step?.output_json as Partial<LiteratureFinalOutput> | null) ?? null;
}

const focusOptions = [
  ["broad_overview", "Broad overview"],
  ["recent_evidence", "Recent evidence"],
  ["contradictions", "Contradictions"],
  ["research_gaps", "Research gaps"],
  ["clinical_trials_landscape", "Clinical trials landscape"],
  ["gcc_kuwait_relevance", "GCC/Kuwait relevance"],
];

export default function LiteratureIntelligencePage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [latestRun, setLatestRun] = useState<AgentRun | null>(null);
  const [finalMessage, setFinalMessage] = useState<Message | null>(null);
  const [timelineEvents, setTimelineEvents] = useState<string[]>([]);
  const [question, setQuestion] = useState("");
  const [focusArea, setFocusArea] = useState("broad_overview");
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
            mode: "literature_intelligence",
            creativity_level: "balanced",
            prompt: question,
            options: { focus_area: focusArea },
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
      setError(err instanceof Error ? err.message : "Could not start Literature Intelligence run");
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
          <p className="text-sm uppercase tracking-[0.25em] text-cyan-300">Literature Intelligence</p>
          <h1 className="mt-3 text-4xl font-semibold">{workspace?.name ?? "Workspace"}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Search, organize, and critique diabetes literature with GPT-5.5 as a research librarian
            and evidence analyst using source-linked PubMed, Semantic Scholar, and ClinicalTrials.gov
            results.
          </p>
          <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
            Sources shown here come only from backend-normalized tool results. This module does not use
            internal document RAG, imaging, OpenClaw, LangGraph/AutoGen, or a broad RAG-first pipeline.
          </p>
        </div>

        <section className="mt-8 grid gap-6 lg:grid-cols-[1fr_380px]">
          <form className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6" onSubmit={startRun}>
            <label className="block text-sm">
              Research question
              <textarea
                className="mt-2 min-h-40 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="What does recent evidence say about CGM variability, HbA1c variability, and diabetic retinopathy risk?"
                required
              />
            </label>
            <label className="mt-4 block text-sm">
              Focus
              <select
                className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3"
                value={focusArea}
                onChange={(event) => setFocusArea(event.target.value)}
              >
                {focusOptions.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="mt-5 rounded-lg bg-cyan-300 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
              disabled={running}
              type="submit"
            >
              {running ? "Searching..." : "Start literature intelligence"}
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
              <p className="mt-4 text-sm text-slate-400">No literature run yet.</p>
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
            <ResultCard title="Question And Search Strategy">
              <p className="text-sm text-slate-300">{output.question_interpretation}</p>
              <List label="Key concepts" items={output.search_strategy?.key_concepts} />
              <List label="Query variants" items={output.search_strategy?.query_variants} />
              <List label="Sources searched" items={output.search_strategy?.sources_searched} />
            </ResultCard>

            <ResultCard title="Key Themes">
              <LinkedItems items={output.key_themes} primaryField="theme" secondaryField="summary" />
            </ResultCard>

            <ResultCard title="Important Papers Or Trials">
              <LinkedItems
                items={output.important_papers_or_trials}
                primaryField="summary"
                secondaryField="why_it_matters"
              />
            </ResultCard>

            <ResultCard title="Agreements">
              <LinkedItems items={output.agreements_in_literature} primaryField="point" />
            </ResultCard>

            <ResultCard title="Contradictions / Uncertainties">
              <LinkedItems
                items={output.contradictions_or_uncertainties}
                primaryField="issue"
                secondaryField="competing_views"
              />
            </ResultCard>

            <ResultCard title="Research Gaps">
              <LinkedItems items={output.research_gaps} primaryField="gap" secondaryField="why_it_matters" />
            </ResultCard>

            <ResultCard title="GCC / Kuwait Relevance">
              <p className="rounded-full bg-slate-950 px-3 py-1 text-sm text-amber-100">
                {output.gcc_kuwait_relevance?.status ?? "unclear"}
              </p>
              <p className="text-sm text-slate-300">{output.gcc_kuwait_relevance?.explanation}</p>
              <p className="text-xs text-cyan-200">
                Sources: {output.gcc_kuwait_relevance?.source_ids?.join(", ") || "none"}
              </p>
            </ResultCard>

            <ResultCard title="Clinical Trials Landscape">
              <p className="text-sm text-slate-300">{output.clinical_trials_landscape?.summary}</p>
              <p className="text-xs text-cyan-200">
                Trials: {output.clinical_trials_landscape?.trial_source_ids?.join(", ") || "none"}
              </p>
            </ResultCard>

            <ResultCard title="Follow-Up">
              <List label="Questions" items={output.suggested_follow_up_questions} />
              <List label="Next steps" items={output.recommended_next_steps} />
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
            <h2 className="text-2xl font-semibold">Final Literature Brief</h2>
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

function LinkedItems({
  items,
  primaryField,
  secondaryField,
}: {
  items?: LiteratureLinkedItem[];
  primaryField: keyof LiteratureLinkedItem;
  secondaryField?: keyof LiteratureLinkedItem;
}) {
  if (!items?.length) {
    return <EmptyText>No source-linked items were identified.</EmptyText>;
  }
  return (
    <div className="space-y-3">
      {items.map((item, index) => (
        <div className="rounded-xl bg-slate-950 p-4 text-sm" key={`${String(item[primaryField])}-${index}`}>
          <p className="font-medium text-slate-100">{String(item[primaryField] ?? "")}</p>
          {secondaryField && item[secondaryField] ? (
            <p className="mt-2 text-xs text-slate-400">{String(item[secondaryField])}</p>
          ) : null}
          <p className="mt-2 text-xs text-cyan-200">
            Sources: {item.source_ids.length ? item.source_ids.join(", ") : "none"}
          </p>
        </div>
      ))}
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
