"use client";

import { Pill } from "@/components/ui";
import type { AgentRun, AgentStep } from "@/lib/api";

function stepLabel(step: AgentStep) {
  return step.agent_name
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function statusTone(status: string): "neutral" | "muted" | "success" | "danger" {
  if (status === "succeeded" || status === "completed") return "success";
  if (status === "failed") return "danger";
  if (status === "running") return "neutral";
  return "muted";
}

function evidenceStatus(run: AgentRun) {
  const step = run.steps.find(
    (item) => item.agent_name === "external_evidence" || item.agent_name === "stub_evidence",
  );
  const status = step?.output_json?.evidence_status;
  return typeof status === "string" ? status : null;
}

export function RunTimeline({
  run,
  events,
}: {
  run: AgentRun | null;
  events: string[];
}) {
  if (!run) {
    return (
      <p className="text-sm text-text-secondary">
        No active run. Start a tool from the sidebar or send a prompt to see its timeline here.
      </p>
    );
  }

  const evidence = evidenceStatus(run);
  const failed = run.status === "failed";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5">
        <Pill tone={failed ? "danger" : run.status === "completed" ? "success" : "neutral"}>
          {run.status}
        </Pill>
        {evidence ? <Pill tone="muted">Evidence: {evidence}</Pill> : null}
        {run.model_used ? <Pill tone="muted">{run.model_used}</Pill> : null}
      </div>

      {run.error ? (
        <p className="rounded-md border border-line bg-card px-3 py-2 text-sm text-danger">
          {run.error}
        </p>
      ) : null}

      <ol className="space-y-1">
        {run.steps.map((step) => (
          <li
            key={step.id}
            className="flex items-start justify-between gap-3 rounded-md border border-line bg-card px-3 py-2"
          >
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-text">
                {step.ordinal}. {stepLabel(step)}
              </p>
              {step.tool_calls.length ? (
                <p className="mt-0.5 text-xs text-text-muted">
                  {step.tool_calls.length} tool call
                  {step.tool_calls.length === 1 ? "" : "s"}
                  {step.tool_calls.some((toolCall) => toolCall.error) ? " · errors" : ""}
                </p>
              ) : null}
            </div>
            <Pill tone={statusTone(step.status)}>{step.status}</Pill>
          </li>
        ))}
      </ol>

      {events.length ? (
        <div>
          <p className="mb-1 text-xs font-medium uppercase tracking-wider text-text-muted">
            Stream events
          </p>
          <ol className="space-y-0.5">
            {events.map((event, index) => (
              <li key={`${event}-${index}`} className="text-xs text-text-muted">
                {event}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </div>
  );
}
