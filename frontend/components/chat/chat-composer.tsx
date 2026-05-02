"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import type { ChatAttachment } from "@/lib/api";

import { ToolPicker } from "./tool-picker";

export function ChatComposer({
  disabled,
  attachments,
  uploading,
  onAttach,
  onRemoveAttachment,
  onSubmit,
}: {
  disabled?: boolean;
  attachments?: ChatAttachment[];
  uploading?: boolean;
  onAttach: (files: File[]) => void;
  onRemoveAttachment: (fileId: string) => void;
  onSubmit: (prompt: string) => void;
}) {
  const [value, setValue] = useState("");
  const inputId = useId();
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    function focusComposer() {
      textareaRef.current?.focus();
    }
    window.addEventListener("dasman:new-research-chat", focusComposer);
    return () => window.removeEventListener("dasman:new-research-chat", focusComposer);
  }, []);

  function submit() {
    const trimmed = value.trim();
    if (!trimmed || disabled) return;
    onSubmit(trimmed);
    setValue("");
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    submit();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form onSubmit={handleSubmit} className="border-t border-line bg-canvas/95 px-6 py-4">
      <div className="mx-auto max-w-4xl">
        <div className="rounded-3xl border border-line bg-card shadow-sm transition-shadow focus-within:shadow-md">
          {attachments?.length ? (
            <div className="flex flex-wrap gap-2 border-b border-divider px-3 py-2">
              {attachments.map((attachment) => (
                <span
                  key={`${attachment.kind}-${attachment.file_id}`}
                  className="flex max-w-full items-center gap-2 rounded-full border border-line bg-surface px-2.5 py-1 text-xs text-text-secondary"
                >
                  <span className="truncate">
                    {attachment.kind}: {attachment.label}
                  </span>
                  <button
                    type="button"
                    onClick={() => onRemoveAttachment(attachment.file_id)}
                    className="shrink-0 text-text-muted hover:text-text"
                    aria-label={`Remove ${attachment.label}`}
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          ) : null}
          <textarea
            ref={textareaRef}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            onInput={(event) => setValue(event.currentTarget.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask a research question…"
            rows={3}
            className="block w-full resize-none bg-transparent px-5 py-4 text-[15px] leading-relaxed text-text placeholder:text-text-placeholder focus:outline-none"
            disabled={disabled}
          />
          <div className="flex items-center justify-between gap-2 border-t border-divider px-3 py-2.5">
            <div className="flex items-center gap-2">
              <ToolPicker />
              <input
                id={inputId}
                type="file"
                multiple
                accept={SUPPORTED_ATTACHMENT_ACCEPT}
                className="sr-only"
                disabled={disabled || uploading}
                onChange={(event) => {
                  const files = Array.from(event.target.files ?? []);
                  event.target.value = "";
                  if (files.length) {
                    onAttach(files);
                  }
                }}
              />
              <label
                htmlFor={inputId}
                className="flex cursor-pointer items-center gap-1.5 rounded-full border border-line bg-card px-3 py-1.5 text-xs text-text transition-colors hover:bg-surface aria-disabled:cursor-not-allowed aria-disabled:text-text-muted"
                aria-disabled={disabled || uploading}
                title="Attach files"
              >
                <PaperclipIcon />
                <span>{uploading ? "Uploading…" : "Attach"}</span>
              </label>
            </div>
            <div className="flex items-center gap-2">
              <span className="hidden text-xs text-text-muted sm:inline">
                Enter to send · Shift + Enter for newline
              </span>
              <button
                type="submit"
                disabled={disabled || !value.trim()}
                className="flex size-9 items-center justify-center rounded-full bg-accent text-lg leading-none text-accent-foreground shadow-sm transition-colors hover:bg-[#607a8b] disabled:cursor-not-allowed disabled:bg-surface-2 disabled:text-text-muted disabled:opacity-70"
                aria-label={disabled ? "Running" : "Send message"}
              >
                {disabled ? "·" : "↑"}
              </button>
            </div>
          </div>
        </div>
      </div>
    </form>
  );
}

const SUPPORTED_ATTACHMENT_ACCEPT = [
  ".csv",
  ".xls",
  ".xlsx",
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
  ".pdf",
  ".txt",
  ".md",
  ".json",
  ".html",
  ".xml",
  ".doc",
  ".docx",
  ".rtf",
  ".odt",
  ".ppt",
  ".pptx",
  ".py",
  ".js",
  ".ts",
  ".css",
  ".java",
  ".c",
  ".cpp",
  ".cs",
  ".rb",
  ".php",
  ".sh",
  ".tex",
  ".yaml",
  ".yml",
  ".toml",
  "text/*",
  "application/pdf",
  "application/json",
  "application/xml",
  "image/png",
  "image/jpeg",
  "image/webp",
  "application/msword",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/vnd.ms-powerpoint",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  "application/vnd.ms-excel",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
].join(",");

function PaperclipIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="size-3.5"
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="2"
    >
      <path d="m21.4 11.6-8.5 8.5a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5" />
    </svg>
  );
}
