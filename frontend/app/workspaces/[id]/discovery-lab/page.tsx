"use client";

import { FormEvent, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import {
  AgentRun,
  Message,
  Workspace,
  apiRequest,
  clearAuth,
  getAccessToken,
  streamAgentRun,
} from "@/lib/api";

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
          <p className="mt-3 max-w-3xl text-slate-400">
            Phase 1D Discovery Lab skeleton. Hypothesis synthesis, critic, and safety steps may call
            the configured GPT model, but evidence tools remain stubbed/example only.
          </p>
          <p className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
            Evidence is stubbed/example evidence. No real literature search was performed. No
            PubMed, Semantic Scholar, ClinicalTrials.gov, Open Targets, Monarch, guideline, RAG, or
            internal document search is performed.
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
                      <span className="block text-xs text-amber-200">Stubbed tool call recorded</span>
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
