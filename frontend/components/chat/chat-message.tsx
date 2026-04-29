import type { Message } from "@/lib/api";

type ChatMessageLike = Pick<Message, "role" | "content_md">;

export function ChatMessage({ message }: { message: ChatMessageLike }) {
  const isUser = message.role === "user";
  const label = isUser ? "You" : message.role === "assistant" ? "Assistant" : message.role;
  return (
    <article className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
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
              : "whitespace-pre-wrap break-words text-[15px] leading-relaxed text-text"
          }
        >
          <div className="whitespace-pre-wrap break-words">{message.content_md}</div>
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
