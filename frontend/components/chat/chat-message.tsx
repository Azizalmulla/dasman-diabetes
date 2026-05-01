import type { AgentRun, Message } from "@/lib/api";

import { ResearchBrief } from "./research-brief";

type ChatMessageLike = Pick<Message, "role" | "content_md"> & {
  id?: string;
  agent_run_id?: string | null;
};

export function ChatMessage({
  message,
  agentRun,
}: {
  message: ChatMessageLike;
  agentRun?: AgentRun | null;
}) {
  const isUser = message.role === "user";
  const label = isUser ? "You" : message.role === "assistant" ? "Assistant" : message.role;
  const isWorkflowBrief = !isUser && agentRun && ["discovery", "novelty", "experiment", "report"].includes(agentRun.mode);
  const isLoadingWorkflow = !isUser && message.agent_run_id && !agentRun;
  return (
    <article
      id={message.agent_run_id ? `run-${message.agent_run_id}` : message.id ? `message-${message.id}` : undefined}
      className={`scroll-mt-8 ${isUser ? "flex justify-end" : "flex justify-start"}`}
    >
      <div className={isUser ? "max-w-[82%] space-y-1" : "w-full space-y-1"}>
        <p
          className={`text-xs font-medium uppercase tracking-wider text-text-muted ${
            isUser ? "text-right" : ""
          }`}
        >
          {label}
        </p>
        <div
          className={
            isUser
              ? "rounded-3xl bg-text px-4 py-2.5 text-[15px] leading-relaxed text-canvas shadow-sm"
              : isWorkflowBrief || isLoadingWorkflow
                ? ""
                : "whitespace-pre-wrap break-words text-[15px] leading-relaxed text-text"
          }
        >
          {isWorkflowBrief ? (
            <ResearchBrief run={agentRun} />
          ) : isLoadingWorkflow ? (
            <div className="rounded-3xl border border-border bg-white p-6 text-[15px] text-text-secondary shadow-sm">
              Loading research brief…
            </div>
          ) : (
            <div className="whitespace-pre-wrap break-words">{message.content_md}</div>
          )}
        </div>
      </div>
    </article>
  );
}

export function PendingAssistantMessage({ label }: { label: string }) {
  return (
    <article className="space-y-1">
      <p className="text-xs font-medium uppercase tracking-wider text-text-muted">Assistant</p>
      <p className="text-[15px] text-text-secondary">{label}</p>
    </article>
  );
}
