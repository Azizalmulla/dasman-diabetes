"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { Alert, Skeleton } from "@/components/ui";
import { useShell } from "@/components/shell";
import {
  AgentRun,
  ChatAttachment,
  ChatThread,
  DatasetRecord,
  ImageRecord,
  IntentClassifyResponse,
  Message,
  WorkspaceFile,
  apiRequest,
  apiUpload,
  clearAuth,
  getAccessToken,
  streamAgentRun,
  streamConversationAnswer,
} from "@/lib/api";

import { ChatComposer } from "./chat-composer";
import { ChatMessage, PendingAssistantMessage } from "./chat-message";

type LocalTurn = {
  id: string;
  role: "user" | "assistant";
  content_md: string;
};

const TOOL_TO_MODE = {
  "discovery-lab": "discovery",
  literature: "literature",
  novelty: "novelty",
  "experiment-design": "experiment",
  reports: "report",
  datasets: "dataset",
  imaging: "imaging",
  "pdf-intelligence": "pdf",
  "combined-attachments": "combined",
} as const;

const MODE_LABEL: Record<string, string> = {
  discovery: "Discovery Lab",
  literature: "Literature Intelligence",
  novelty: "Novelty Radar",
  experiment: "Experiment Designer",
  report: "Report Builder",
  dataset: "Dataset Explorer",
  imaging: "Imaging Assistant",
  pdf: "PDF Intelligence",
  combined: "Combined Attachment Intelligence",
};

const MAX_ATTACHMENTS = 5;
const MAX_TOTAL_ATTACHMENT_BYTES = 50 * 1024 * 1024;
const LOCAL_TURNS_STORAGE_PREFIX = "dasman.chat.localTurns.";

function streamEventLabel(eventName: string, data: Record<string, unknown>) {
  if (typeof data.label === "string") return data.label;
  if (eventName === "run.queued") return "Queued workflow";
  if (eventName === "run.started") return "Starting workflow";
  if (eventName === "run.completed") return "Final brief ready";
  if (eventName === "run.failed") return "Workflow failed";
  if (typeof data.agent_name === "string") {
    return data.agent_name.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
  }
  return eventName;
}

export function ResearchChat({ workspaceId }: { workspaceId: string }) {
  const router = useRouter();
  const {
    activeTool,
    setActiveTool,
    setLatestRun,
    currentChatThreadId,
    setCurrentChatThreadId,
    setChatThreads,
    nextAttachments,
    setNextAttachments,
    setStreamEvents,
    setRightPanelTab,
  } = useShell();
  const [messages, setMessages] = useState<Message[] | null>(null);
  const [agentRunsById, setAgentRunsById] = useState<Record<string, AgentRun>>({});
  const [loadError, setLoadError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);
  const [pendingAttachments, setPendingAttachments] = useState<ChatAttachment[]>([]);
  const [pendingAssistantLabel, setPendingAssistantLabel] = useState<string | null>(null);
  const [streamingAssistantContent, setStreamingAssistantContent] = useState("");
  const [localTurns, setLocalTurns] = useState<LocalTurn[]>([]);
  const [runError, setRunError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  const ensureCurrentThread = useCallback(
    async (token: string) => {
      if (currentChatThreadId) return currentChatThreadId;
      const response = await apiRequest<{ threads: ChatThread[] }>(
        `/api/workspaces/${workspaceId}/chat-threads`,
        { token },
      );
      setChatThreads(response.threads);
      const latestThreadId = response.threads[0]?.id ?? null;
      setCurrentChatThreadId(latestThreadId);
      return latestThreadId;
    },
    [currentChatThreadId, setChatThreads, setCurrentChatThreadId, workspaceId],
  );

  const loadAgentRunsForMessages = useCallback(async (loadedMessages: Message[], token: string) => {
    const runIds = Array.from(
      new Set(
        loadedMessages
          .map((message) => message.agent_run_id)
          .filter((id): id is string => Boolean(id)),
      ),
    );
    if (!runIds.length) return;
    const runs = await Promise.all(
      runIds.map((id) =>
        apiRequest<{ agent_run: AgentRun }>(`/api/agent-runs/${id}`, { token })
          .then((response) => response.agent_run)
          .catch(() => null),
      ),
    );
    setAgentRunsById((current) => {
      const next = { ...current };
      for (const run of runs) {
        if (run) next[run.id] = run;
      }
      return next;
    });
  }, []);

  const loadMessages = useCallback(async () => {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }
    try {
      const threadId = await ensureCurrentThread(token);
      if (!threadId) {
        setMessages([]);
        return;
      }
      const response = await apiRequest<{ messages: Message[] }>(
        `/api/workspaces/${workspaceId}/messages?chat_thread_id=${threadId}`,
        { token },
      );
      setMessages(response.messages);
      void loadAgentRunsForMessages(response.messages, token);
    } catch (err) {
      if (err instanceof Error && err.message === "Invalid authentication credentials") {
        clearAuth();
        router.replace("/login");
        return;
      }
      setLoadError(err instanceof Error ? err.message : "Could not load messages");
    }
  }, [ensureCurrentThread, loadAgentRunsForMessages, router, workspaceId]);

  const refreshThreads = useCallback(
    async (token: string) => {
      const response = await apiRequest<{ threads: ChatThread[] }>(
        `/api/workspaces/${workspaceId}/chat-threads`,
        { token },
      );
      setChatThreads(response.threads);
    },
    [setChatThreads, workspaceId],
  );

  useEffect(() => {
    if (!currentChatThreadId) return;
    const stored = loadLocalTurns(workspaceId, currentChatThreadId);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLocalTurns(stored);
  }, [currentChatThreadId, workspaceId]);

  useEffect(() => {
    if (!currentChatThreadId) return;
    saveLocalTurns(workspaceId, currentChatThreadId, localTurns);
  }, [currentChatThreadId, localTurns, workspaceId]);

  useEffect(() => {
    const handleNewChat = (event: Event) => {
      const threadId = (event as CustomEvent<{ chatThreadId?: string }>).detail?.chatThreadId;
      if (!threadId) return;
      setCurrentChatThreadId(threadId);
      setMessages([]);
      setAgentRunsById({});
      setLocalTurns([]);
      setLoadError(null);
      window.localStorage.removeItem(localTurnsStorageKey(workspaceId, threadId));
    };
    const handleSelectChat = (event: Event) => {
      const threadId = (event as CustomEvent<{ chatThreadId?: string }>).detail?.chatThreadId;
      if (!threadId) return;
      setCurrentChatThreadId(threadId);
      setMessages(null);
      setAgentRunsById({});
      setLocalTurns([]);
    };
    window.addEventListener("dasman:new-research-chat", handleNewChat);
    window.addEventListener("dasman:select-research-chat", handleSelectChat);
    return () => {
      window.removeEventListener("dasman:new-research-chat", handleNewChat);
      window.removeEventListener("dasman:select-research-chat", handleSelectChat);
    };
  }, [setCurrentChatThreadId, workspaceId]);

  useEffect(() => {
    if (!currentChatThreadId) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    loadMessages();
  }, [currentChatThreadId, loadMessages]);

  useEffect(() => {
    // Initial fetch on mount — calling setState from the resolved promise is the intended pattern.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    loadMessages();
  }, [loadMessages]);

  useEffect(() => {
    const node = scrollRef.current;
    if (!node) return;
    node.scrollTop = node.scrollHeight;
  }, [messages, pendingPrompt, streamingAssistantContent, localTurns, running]);

  useEffect(() => {
    const hash = window.location.hash.slice(1);
    if (!hash) return;
    document.getElementById(hash)?.scrollIntoView({ block: "start" });
  }, [messages, agentRunsById]);

  async function handleSubmit(prompt: string) {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }

    const submittedAttachments = nextAttachments;
    setRunError(null);
    setRunning(true);
    setPendingPrompt(prompt);
    setPendingAttachments(submittedAttachments);
    setPendingAssistantLabel(activeTool === "auto" ? "Routing your question…" : "Preparing tool run…");
    setStreamingAssistantContent("");
    setStreamEvents([]);
    setRightPanelTab("activity");
    setNextAttachments([]);

    try {
      const threadId = await ensureCurrentThread(token);
      if (!threadId) {
        throw new Error("Could not start a chat thread.");
      }
      const routing = await routeIntent({ prompt, token, threadId, attachments: submittedAttachments });
      if (!routing.should_start_agent_run || !routing.suggested_run) {
        if (routing.intent === "conversational_answer" || routing.execution_timing === "answer_now") {
          setPendingAssistantLabel("Answering…");
          await runConversationalAnswer({ prompt, token, threadId, attachments: submittedAttachments });
          return;
        }
        setLocalTurns((current) => [
          ...current,
          { id: crypto.randomUUID(), role: "user", content_md: prompt },
          {
            id: crypto.randomUUID(),
            role: "assistant",
            content_md:
              routing.clarification_question ??
              "I’m not sure which workflow to use. Please clarify the research task.",
          },
        ]);
        return;
      }

      const label = MODE_LABEL[routing.suggested_run.mode] ?? "workflow";
      setPendingAssistantLabel(`Running ${label}…`);
      await runAgentWorkflow({ token, suggestedRun: routing.suggested_run, threadId });
    } catch (err) {
      if (submittedAttachments.length) {
        setNextAttachments((current) => dedupeAttachments([...submittedAttachments, ...current]));
      }
      setRunError(
        err instanceof Error ? err.message : "Could not route or start the workflow",
      );
    } finally {
      setRunning(false);
      setPendingPrompt(null);
      setPendingAttachments([]);
      setPendingAssistantLabel(null);
      setStreamingAssistantContent("");
      setActiveTool("auto");
    }
  }

  async function routeIntent({
    prompt,
    token,
    threadId,
    attachments,
  }: {
    prompt: string;
    token: string;
    threadId: string;
    attachments: ChatAttachment[];
  }) {
    const attached = attachmentPayload(attachments);
    if (activeTool !== "auto") {
      const mode = TOOL_TO_MODE[activeTool];
      return await apiRequest<IntentClassifyResponse>("/api/intent/classify", {
        method: "POST",
        token,
        body: JSON.stringify({
          workspace_id: workspaceId,
          chat_thread_id: threadId,
          prompt,
          forced_tool: mode,
          attached,
        }),
      });
    }
    return await apiRequest<IntentClassifyResponse>("/api/intent/classify", {
      method: "POST",
      token,
      body: JSON.stringify({ workspace_id: workspaceId, chat_thread_id: threadId, prompt, attached }),
    });
  }

  async function handleAttach(files: File[]) {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }
    setUploading(true);
    setRunError(null);
    try {
      if (nextAttachments.length + files.length > MAX_ATTACHMENTS) {
        throw new Error(`Attach up to ${MAX_ATTACHMENTS} files per message.`);
      }
      const currentSize = nextAttachments.reduce(
        (total, attachment) => total + attachment.size_bytes,
        0,
      );
      const addedSize = files.reduce((total, file) => total + file.size, 0);
      if (currentSize + addedSize > MAX_TOTAL_ATTACHMENT_BYTES) {
        throw new Error("Attached files exceed the 50 MB total limit.");
      }
      const uploaded: ChatAttachment[] = [];
      for (const file of files) {
        uploaded.push(await uploadAttachment({ file, token, workspaceId }));
      }
      setNextAttachments((current) => dedupeAttachments([...current, ...uploaded]));
      setRightPanelTab("files");
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Could not attach file");
    } finally {
      setUploading(false);
    }
  }

  async function runConversationalAnswer({
    prompt,
    token,
    threadId,
    attachments,
  }: {
    prompt: string;
    token: string;
    threadId: string;
    attachments: ChatAttachment[];
  }) {
    await streamConversationAnswer({
      workspaceId,
      token,
      body: {
        prompt,
        attached: attachmentPayload(attachments),
        chat_thread_id: threadId,
      },
      onEvent: (eventName, data) => {
        if (eventName === "answer.delta" && typeof data.delta === "string") {
          setPendingAssistantLabel("Answering…");
          setStreamingAssistantContent((current) => current + data.delta);
        }
        if (eventName === "answer.error" && typeof data.error === "string") {
          setRunError(data.error);
        }
      },
    });
    await refreshThreads(token);
    await loadMessages();
  }

  async function runAgentWorkflow({
    token,
    suggestedRun,
    threadId,
  }: {
    token: string;
    suggestedRun: IntentClassifyResponse["suggested_run"];
    threadId: string;
  }) {
    if (!suggestedRun) return;
    const runAsync = !isDesktopRuntime();
    const asyncSuggestedRun = {
      ...suggestedRun,
      chat_thread_id: threadId,
      options: {
        ...(suggestedRun.options ?? {}),
        async_execution: runAsync,
      },
    };
    const response = await apiRequest<{ agent_run: AgentRun }>(
      `/api/workspaces/${workspaceId}/agent-runs`,
      {
        method: "POST",
        token,
        body: JSON.stringify(asyncSuggestedRun),
      },
    );
    setLatestRun(response.agent_run);
    await refreshThreads(token);
    await loadMessages();

    if (runAsync) {
      await streamAgentRun(response.agent_run.id, token, (eventName, data) => {
        const label = streamEventLabel(eventName, data);
        setPendingAssistantLabel(label);
        setStreamEvents((current) => [...current, label]);
      });
    }

    const finalResponse = await apiRequest<{ agent_run: AgentRun }>(
      `/api/agent-runs/${response.agent_run.id}`,
      { token },
    );
    setLatestRun(finalResponse.agent_run);
    await refreshThreads(token);
    await loadMessages();

    if (finalResponse.agent_run.status === "failed") {
      setRunError(finalResponse.agent_run.error ?? "Run failed.");
    }
  }

  const pendingPromptIsPersisted = Boolean(
    pendingPrompt &&
      messages?.some(
        (message) => message.role === "user" && message.content_md.trim() === pendingPrompt.trim(),
      ),
  );

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      <div ref={scrollRef} className="flex-1 overflow-y-auto bg-canvas">
        <div className="mx-auto max-w-4xl px-8 py-10">
          {messages === null ? (
            <ChatLoading />
          ) : loadError ? (
            <Alert tone="danger" title="Could not load messages">
              {loadError}
            </Alert>
          ) : messages.length === 0 && localTurns.length === 0 && !pendingPrompt ? (
            <ChatEmpty />
          ) : (
            <div className="space-y-8">
              {messages.map((message) => (
                <ChatMessage
                  key={message.id}
                  message={message}
                  agentRun={message.agent_run_id ? agentRunsById[message.agent_run_id] : null}
                />
              ))}
              {localTurns.map((turn) => (
                <ChatMessage key={turn.id} message={turn} />
              ))}
              {pendingPrompt ? (
                <>
                  {!pendingPromptIsPersisted ? (
                    <ChatMessage
                      message={{
                        role: "user",
                        content_md: pendingPrompt,
                        attachments: pendingAttachments,
                      }}
                    />
                  ) : null}
                  <PendingAssistantMessage
                    label={pendingAssistantLabel ?? "Working…"}
                    content={streamingAssistantContent}
                  />
                </>
              ) : null}
              {runError ? (
                <Alert tone="danger" title="Run error">
                  {runError}
                </Alert>
              ) : null}
            </div>
          )}
        </div>
      </div>
      <ChatComposer
        disabled={running}
        attachments={nextAttachments}
        uploading={uploading}
        onAttach={handleAttach}
        onRemoveAttachment={(fileId) =>
          setNextAttachments((current) =>
            current.filter((attachment) => attachment.file_id !== fileId),
          )
        }
        onSubmit={handleSubmit}
      />
    </div>
  );
}

async function uploadAttachment({
  file,
  token,
  workspaceId,
}: {
  file: File;
  token: string;
  workspaceId: string;
}): Promise<ChatAttachment> {
  const name = file.name || "attachment";
  const lower = name.toLowerCase();
  if (
    ["image/png", "image/jpeg", "image/webp"].includes(file.type) ||
    /\.(png|jpe?g|webp)$/.test(lower)
  ) {
    const response = await apiUpload<{ image: ImageRecord }>(
      `/api/workspaces/${workspaceId}/images/upload`,
      file,
      { token },
    );
    return {
      kind: "image",
      label: response.image.file?.filename ?? name,
      file_id: response.image.file_id,
      mime: response.image.file?.mime ?? file.type,
      size_bytes: response.image.file?.size_bytes ?? file.size,
      image_id: response.image.id,
    };
  }
  if (
    file.type === "text/csv" ||
    /\.(csv|xlsx?|xls)$/.test(lower) ||
    file.type.includes("spreadsheet")
  ) {
    const response = await apiUpload<{ dataset: DatasetRecord }>(
      `/api/workspaces/${workspaceId}/datasets/upload`,
      file,
      { token },
    );
    await apiRequest(`/api/datasets/${response.dataset.id}/profile`, {
      method: "POST",
      token,
      body: JSON.stringify({}),
    }).catch(() => undefined);
    return {
      kind: "dataset",
      label: response.dataset.file?.filename ?? name,
      file_id: response.dataset.file_id,
      mime: response.dataset.file?.mime ?? file.type,
      size_bytes: response.dataset.file?.size_bytes ?? file.size,
      dataset_id: response.dataset.id,
    };
  }
  if (file.type === "application/pdf" || lower.endsWith(".pdf")) {
    const response = await apiUpload<{ file: WorkspaceFile }>(
      `/api/workspaces/${workspaceId}/files/upload`,
      file,
      { token },
    );
    return {
      kind: "pdf",
      label: response.file.filename ?? name,
      file_id: response.file.id,
      mime: response.file.mime,
      size_bytes: response.file.size_bytes,
    };
  }
  if (isSupportedModelFile(file)) {
    const response = await apiUpload<{ file: WorkspaceFile }>(
      `/api/workspaces/${workspaceId}/files/upload`,
      file,
      { token },
    );
    return {
      kind: "file",
      label: response.file.filename ?? name,
      file_id: response.file.id,
      mime: response.file.mime,
      size_bytes: response.file.size_bytes,
    };
  }
  throw new Error(
    "Unsupported attachment type. Use images, PDFs, documents, text/code files, or datasets.",
  );
}

function attachmentPayload(attachments: ChatAttachment[]) {
  if (!attachments.length) {
    return {};
  }
  return {
    attachments: attachments.map((attachment) => ({
      id: attachment.dataset_id ?? attachment.image_id ?? attachment.file_id,
      type: attachment.kind === "file" ? "other" : attachment.kind,
      filename: attachment.label,
      mime: attachment.mime,
      size_bytes: attachment.size_bytes,
      file_id: attachment.file_id,
    })),
  };
}

function isSupportedModelFile(file: File) {
  const lower = (file.name || "").toLowerCase();
  return /\.(txt|md|json|html?|xml|docx?|rtf|odt|pptx?|py|js|ts|css|java|c|cpp|cs|rb|php|sh|tex|ya?ml|toml|srt)$/.test(
    lower,
  );
}

function localTurnsStorageKey(workspaceId: string, chatThreadId: string) {
  return `${LOCAL_TURNS_STORAGE_PREFIX}${workspaceId}.${chatThreadId}`;
}

function loadLocalTurns(workspaceId: string, chatThreadId: string): LocalTurn[] {
  if (typeof window === "undefined") {
    return [];
  }
  try {
    const parsed = JSON.parse(
      window.localStorage.getItem(localTurnsStorageKey(workspaceId, chatThreadId)) ?? "[]",
    );
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter(isLocalTurn).slice(-50);
  } catch {
    return [];
  }
}

function saveLocalTurns(workspaceId: string, chatThreadId: string, turns: LocalTurn[]) {
  if (typeof window === "undefined") {
    return;
  }
  const key = localTurnsStorageKey(workspaceId, chatThreadId);
  if (!turns.length) {
    window.localStorage.removeItem(key);
    return;
  }
  window.localStorage.setItem(key, JSON.stringify(turns.slice(-50)));
}

function isLocalTurn(value: unknown): value is LocalTurn {
  if (!value || typeof value !== "object") {
    return false;
  }
  const turn = value as Partial<LocalTurn>;
  return (
    typeof turn.id === "string" &&
    (turn.role === "user" || turn.role === "assistant") &&
    typeof turn.content_md === "string"
  );
}

function dedupeAttachments(attachments: ChatAttachment[]) {
  const seen = new Set<string>();
  return attachments.filter((attachment) => {
    if (seen.has(attachment.file_id)) {
      return false;
    }
    seen.add(attachment.file_id);
    return true;
  });
}

function isDesktopRuntime() {
  if (typeof window === "undefined") {
    return false;
  }
  return Boolean((window as Window & { dasmanDesktop?: unknown }).dasmanDesktop);
}

function ChatLoading() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-3 w-16" />
      <Skeleton className="h-4 w-full" />
      <Skeleton className="h-4 w-4/5" />
    </div>
  );
}

function ChatEmpty() {
  const starters = [
    {
      label: "Explore",
      prompt: "Find an underexplored diabetes research direction for Kuwait.",
    },
    {
      label: "Critique",
      prompt: "Stress-test this hypothesis before I turn it into a study.",
    },
    {
      label: "Design",
      prompt: "Turn a research idea into an execution-ready protocol.",
    },
  ];
  return (
    <div className="py-20">
      <div className="mx-auto max-w-2xl">
        <p className="text-xs font-semibold uppercase tracking-[0.22em] text-text-muted">
          Diabetes AI Scientist
        </p>
        <h1 className="mt-4 text-4xl font-semibold tracking-[-0.03em] text-text">
          What should we investigate?
        </h1>
        <p className="mt-4 max-w-xl text-[15px] leading-7 text-text-secondary">
          Ask naturally. The workspace can answer directly, critique the idea first, or route
          the request into a structured research workflow when the question deserves it.
        </p>
        <div className="mt-8 grid gap-3 md:grid-cols-3">
          {starters.map((starter) => (
            <div
              key={starter.label}
              className="rounded-3xl border border-line bg-card p-4 text-left shadow-sm"
            >
              <p className="text-sm font-semibold text-text">{starter.label}</p>
              <p className="mt-2 text-sm leading-6 text-text-secondary">{starter.prompt}</p>
            </div>
          ))}
        </div>
        <div className="mt-8 rounded-3xl border border-line bg-surface/70 p-4">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-text-muted">
            Good first prompt
          </p>
          <p className="mt-2 text-sm leading-6 text-text-secondary">
            “Find a Kuwait-relevant Ramadan diabetes hypothesis that connects CGM variability,
            retinal imaging, and realistic Dasman data availability.”
          </p>
        </div>
      </div>
    </div>
  );
}
