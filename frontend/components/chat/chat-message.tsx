import type { AgentRun, ChatAttachment, Message } from "@/lib/api";

import { ResearchBrief } from "./research-brief";
import { StructuredResponseRenderer } from "./structured-response";

type ChatMessageLike = Pick<Message, "role" | "content_md"> & {
  id?: string;
  agent_run_id?: string | null;
  attachments?: Pick<ChatAttachment, "kind" | "label" | "file_id">[];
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
          className={`text-[11px] font-semibold uppercase tracking-[0.18em] text-text-muted ${
            isUser ? "text-right" : ""
          }`}
        >
          {label}
        </p>
        <div
          className={
            isUser
              ? "rounded-3xl bg-accent px-4 py-2.5 text-[15px] leading-relaxed text-accent-foreground shadow-sm"
              : isWorkflowBrief || isLoadingWorkflow
                ? ""
                : "rounded-3xl border border-line bg-card px-5 py-4 text-[15px] leading-relaxed text-text shadow-sm"
          }
        >
          {isWorkflowBrief ? (
            <ResearchBrief run={agentRun} />
          ) : isLoadingWorkflow ? (
            <div className="rounded-3xl border border-line bg-card p-6 text-[15px] text-text-secondary shadow-sm">
              Loading research brief…
            </div>
          ) : (
            <div className="space-y-2">
              <StructuredResponseRenderer content={message.content_md} />
              {isUser && message.attachments?.length ? (
                <div className="flex flex-wrap justify-end gap-1.5">
                  {message.attachments.map((attachment) => (
                    <span
                      key={`${attachment.kind}-${attachment.file_id}`}
                      className="rounded-full bg-white/15 px-2 py-0.5 text-[11px] text-accent-foreground/85"
                    >
                      {attachment.kind}: {attachment.label}
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
          )}
        </div>
      </div>
    </article>
  );
}

export function PendingAssistantMessage({ label, content }: { label: string; content?: string }) {
  return (
    <article className="space-y-1">
      <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-text-muted">Assistant</p>
      {content ? (
        <div className="rounded-3xl border border-line bg-card px-5 py-4 text-[15px] leading-relaxed text-text shadow-sm">
          <StructuredResponseRenderer content={content} />
        </div>
      ) : (
        <p className="rounded-3xl border border-line bg-card px-5 py-4 text-[15px] text-text-secondary shadow-sm">{label}</p>
      )}
    </article>
  );
}
