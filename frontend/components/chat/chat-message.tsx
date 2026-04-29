import type { Message } from "@/lib/api";

type ChatMessageLike = Pick<Message, "role" | "content_md">;

export function ChatMessage({ message }: { message: ChatMessageLike }) {
  const isUser = message.role === "user";
  return (
    <article className="space-y-1">
      <p className="text-xs font-medium uppercase tracking-wider text-text-muted">
        {isUser ? "You" : message.role === "assistant" ? "Assistant" : message.role}
      </p>
      <div className="whitespace-pre-wrap break-words text-[15px] leading-relaxed text-text">
        {message.content_md}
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
