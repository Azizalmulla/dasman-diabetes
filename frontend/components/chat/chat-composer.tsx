"use client";

import {
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { ToolPicker } from "./tool-picker";

export function ChatComposer({
  disabled,
  onSubmit,
}: {
  disabled?: boolean;
  onSubmit: (prompt: string) => void;
}) {
  const [value, setValue] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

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
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form onSubmit={handleSubmit} className="border-t border-line bg-canvas px-4 py-3">
      <div className="mx-auto max-w-3xl">
        <div className="rounded-lg border border-line bg-card focus-within:border-text">
          <textarea
            ref={textareaRef}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask a research question…"
            rows={3}
            className="block w-full resize-none bg-transparent px-3 py-2 text-[15px] leading-relaxed text-text placeholder:text-text-placeholder focus:outline-none"
            disabled={disabled}
          />
          <div className="flex items-center justify-between gap-2 border-t border-divider px-2 py-1.5">
            <ToolPicker />
            <div className="flex items-center gap-2">
              <span className="hidden text-xs text-text-muted sm:inline">
                ⌘ + Enter to send
              </span>
              <button
                type="submit"
                disabled={disabled || !value.trim()}
                className="flex size-8 items-center justify-center rounded-full border border-line bg-card text-lg leading-none text-text transition-colors hover:border-text hover:bg-surface-2 disabled:cursor-not-allowed disabled:border-divider disabled:text-text-muted disabled:opacity-50"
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
