"use client";

import { useState } from "react";

import { AgentRun, AgentStep } from "@/lib/api";

function stepLabel(step: AgentStep) {
  return step.agent_name
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function statusClass(status: string) {
  if (status === "succeeded" || status === "completed") {
    return "bg-emerald-300/15 text-emerald-100";
  }
  if (status === "failed") {
    return "bg-red-400/15 text-red-100";
  }
  if (status === "running") {
    return "bg-cyan-300/15 text-cyan-100";
  }
  return "bg-slate-800 text-slate-300";
}

function evidenceStatus(run: AgentRun | null) {
  const step = run?.steps.find(
    (item) => item.agent_name === "external_evidence" || item.agent_name === "stub_evidence",
  );
  const status = step?.output_json?.evidence_status;
  return typeof status === "string" ? status : null;
}

function safeRunError(error: string | null) {
  return error ? "Run failed. Review server logs for technical details." : null;
}

function safeStepDetails(step: AgentStep) {
  const output = step.output_json;
  const outputKeys = output && typeof output === "object" ? Object.keys(output).slice(0, 12) : [];
  return {
    agent_name: step.agent_name,
    status: step.status,
    prompt_name: step.prompt_name,
    prompt_version: step.prompt_version,
    output_keys: outputKeys,
    tool_calls: step.tool_calls.map((toolCall) => ({
      tool_name: toolCall.tool_name,
      is_stubbed: toolCall.is_stubbed,
      had_error: Boolean(toolCall.error),
    })),
    error: step.error ? "Step failed. Review server logs for technical details." : null,
  };
}

export function AgentRunTimeline({
  run,
  events = [],
  emptyLabel = "No run yet.",
}: {
  run: AgentRun | null;
  events?: string[];
  emptyLabel?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const evidence = evidenceStatus(run);
  const errorSummary = safeRunError(run?.error ?? null);

  if (!run) {
    return <p className="mt-4 text-sm text-slate-400">{emptyLabel}</p>;
  }

  return (
    <div className="mt-4 space-y-4">
      <div className="flex flex-wrap gap-2 text-xs">
        <span className={`rounded-full px-3 py-1 ${statusClass(run.status)}`}>{run.status}</span>
        {evidence ? <span className="rounded-full bg-slate-950 px-3 py-1 text-cyan-100">{evidence}</span> : null}
        {errorSummary ? <span className="rounded-full bg-red-400/15 px-3 py-1 text-red-100">Failed</span> : null}
      </div>

      {errorSummary ? (
        <div className="rounded-xl border border-red-400/30 bg-red-400/10 p-3 text-sm text-red-100">
          {errorSummary}
        </div>
      ) : null}

      <ol className="space-y-2">
        {run.steps.map((step) => (
          <li className="rounded-lg bg-slate-950 p-3 text-sm" key={step.id}>
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="font-medium text-slate-100">
                  {step.ordinal}. {stepLabel(step)}
                </p>
                {step.prompt_name ? (
                  <p className="mt-1 text-xs text-slate-400">
                    Prompt: {step.prompt_name} {step.prompt_version}
                  </p>
                ) : null}
              </div>
              <span className={`rounded-full px-2 py-1 text-xs ${statusClass(step.status)}`}>
                {step.status}
              </span>
            </div>
            {step.tool_calls.length ? (
              <p className="mt-2 text-xs text-amber-200">
                {step.tool_calls.length} tool call{step.tool_calls.length === 1 ? "" : "s"}
                {step.tool_calls.some((toolCall) => toolCall.error) ? " with errors" : ""}
              </p>
            ) : null}
            {expanded ? (
              <pre className="mt-3 max-h-48 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-400">
                {JSON.stringify(safeStepDetails(step), null, 2)}
              </pre>
            ) : null}
          </li>
        ))}
      </ol>

      <button className="text-xs text-cyan-200" onClick={() => setExpanded((current) => !current)} type="button">
        {expanded ? "Collapse details" : "Expand step details"}
      </button>

      {events.length ? (
        <ol className="space-y-1 text-xs text-slate-400">
          {events.map((eventName, index) => (
            <li key={`${eventName}-${index}`}>{eventName}</li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}
