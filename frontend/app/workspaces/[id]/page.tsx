"use client";

import { FormEvent, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import { Message, Workspace, apiRequest, clearAuth, getAccessToken } from "@/lib/api";

const moduleCards = [
  {
    name: "Discovery Lab",
    href: "discovery-lab",
    enabled: true,
    description: "Creative hypothesis generation with source-linked external evidence.",
    cta: "Open Discovery Lab",
  },
  {
    name: "Literature Intelligence",
    href: "literature",
    enabled: true,
    description: "Search, organize, and critique diabetes literature with source-linked evidence.",
    cta: "Open Literature Intelligence",
  },
  {
    name: "Novelty Radar",
    href: "novelty",
    enabled: true,
    description: "Assess whether an idea is common, partially studied, or underexplored.",
    cta: "Open Novelty Radar",
  },
  {
    name: "Dataset Explorer",
    href: "datasets",
    enabled: true,
    description: "Upload CSV/Excel data for profiling and research-angle suggestions.",
    cta: "Open Dataset Explorer",
  },
  { name: "Imaging Assistant", href: "#", enabled: false, description: "", cta: "" },
  {
    name: "Experiment Designer",
    href: "experiment-design",
    enabled: true,
    description: "Turn a diabetes research idea into a structured study design.",
    cta: "Open Experiment Designer",
  },
  {
    name: "Report Builder",
    href: "reports",
    enabled: true,
    description: "Draft polished research documents from workspace ideas and outputs.",
    cta: "Open Report Builder",
  },
];

function visibilityLabel(visibility: Workspace["visibility"]) {
  return visibility === "organization" ? "Organization label (access later)" : "Private";
}

export default function WorkspaceDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [messageText, setMessageText] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    Promise.all([
      apiRequest<{ workspace: Workspace }>(`/api/workspaces/${params.id}`, { token }),
      apiRequest<{ messages: Message[] }>(`/api/workspaces/${params.id}/messages`, { token }),
    ])
      .then(([workspaceResponse, messageResponse]) => {
        setWorkspace(workspaceResponse.workspace);
        setMessages(messageResponse.messages);
      })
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

  async function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const response = await apiRequest<{ message: Message }>(
        `/api/workspaces/${params.id}/messages`,
        {
          method: "POST",
          token,
          body: JSON.stringify({ content_md: messageText }),
        },
      );
      setMessages((current) => [...current, response.message]);
      setMessageText("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send message");
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return <main className="min-h-screen bg-slate-950 p-8 text-slate-50">Loading...</main>;
  }

  if (error || !workspace) {
    return (
      <main className="min-h-screen bg-slate-950 p-8 text-slate-50">
        <a className="text-cyan-200" href="/dashboard">
          Back to dashboard
        </a>
        <p className="mt-8 text-red-300">{error ?? "Workspace not found"}</p>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-slate-950 px-6 py-10 text-slate-50">
      <section className="mx-auto max-w-6xl">
        <a className="text-cyan-200" href="/dashboard">
          Back to dashboard
        </a>
        <div className="mt-8 rounded-3xl border border-slate-800 bg-slate-900/70 p-8">
          <div className="flex flex-wrap gap-2 text-xs uppercase tracking-[0.18em]">
            <span className="rounded-full bg-cyan-300/10 px-3 py-1 text-cyan-200">
              {workspace.type}
            </span>
            <span className="rounded-full bg-slate-800 px-3 py-1 text-slate-300">
              {workspace.status}
            </span>
            <span className="rounded-full bg-slate-800 px-3 py-1 text-slate-300">
              {visibilityLabel(workspace.visibility)}
            </span>
          </div>
          <h1 className="mt-5 text-4xl font-semibold">{workspace.name}</h1>
          <p className="mt-3 max-w-3xl text-slate-400">
            Workspace shell only. Module cards are placeholders until agent workflows are approved.
          </p>
        </div>

        <section className="mt-8 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {moduleCards.map((module) => (
            <article
              className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6"
              key={module.name}
            >
              <p className="text-sm uppercase tracking-[0.2em] text-cyan-300">Module</p>
              <h2 className="mt-3 text-2xl font-semibold">{module.name}</h2>
              <p className="mt-3 text-sm text-slate-400">
                {module.enabled
                  ? module.description
                  : "UI placeholder. No agent, GPT, retrieval, or external tool behavior is implemented."}
              </p>
              {module.enabled ? (
                <a className="mt-5 inline-block text-cyan-200" href={`/workspaces/${params.id}/${module.href}`}>
                  {module.cta}
                </a>
              ) : null}
            </article>
          ))}
        </section>

        <section className="mt-8">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <h2 className="text-2xl font-semibold">Workspace Messages</h2>
            <div className="mt-5 space-y-4">
              {messages.map((message) => (
                <article className="rounded-xl border border-slate-800 bg-slate-950 p-4" key={message.id}>
                  <div className="text-xs uppercase tracking-[0.18em] text-cyan-300">
                    {message.role}
                    {message.agent_run_id ? " / linked agent run" : ""}
                  </div>
                  <p className="mt-3 whitespace-pre-wrap text-sm text-slate-200">{message.content_md}</p>
                </article>
              ))}
              {!messages.length ? <p className="text-sm text-slate-400">No messages yet.</p> : null}
            </div>

            <form className="mt-6 space-y-3" onSubmit={sendMessage}>
              <textarea
                className="min-h-28 w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-sm"
                value={messageText}
                onChange={(event) => setMessageText(event.target.value)}
                placeholder="Add a workspace message"
                required
              />
              <button
                className="rounded-lg bg-slate-100 px-4 py-2 font-medium text-slate-950 disabled:opacity-60"
                disabled={submitting}
                type="submit"
              >
                Send message
              </button>
            </form>
          </div>
        </section>
      </section>
    </main>
  );
}
