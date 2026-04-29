"use client";

import type { AgentRun, EvidenceSource } from "@/lib/api";

function evidenceSources(run: AgentRun | null): EvidenceSource[] {
  if (!run) return [];
  const step = run.steps.find(
    (item) => item.agent_name === "external_evidence" || item.agent_name === "stub_evidence",
  );
  const sources = step?.output_json?.sources;
  return Array.isArray(sources) ? (sources as EvidenceSource[]) : [];
}

export function SourcesList({ run }: { run: AgentRun | null }) {
  const sources = evidenceSources(run);
  if (!run) {
    return (
      <p className="text-sm text-text-secondary">
        Sources used by the current run will appear here.
      </p>
    );
  }
  if (sources.length === 0) {
    return (
      <p className="text-sm text-text-secondary">
        This run did not produce any source records.
      </p>
    );
  }
  return (
    <ul className="space-y-3">
      {sources.map((source) => (
        <li key={source.source_id} className="rounded-md border border-line bg-card px-3 py-2">
          <p className="text-sm font-medium text-text">
            {source.url ? (
              <a
                href={source.url}
                target="_blank"
                rel="noreferrer"
                className="underline underline-offset-4"
              >
                {source.title}
              </a>
            ) : (
              source.title
            )}
          </p>
          <p className="mt-0.5 text-xs text-text-muted">
            {source.source_name}
            {source.year_or_date ? ` · ${source.year_or_date}` : ""}
            {source.journal_or_venue ? ` · ${source.journal_or_venue}` : ""}
          </p>
          {source.relevance_reason ? (
            <p className="mt-1 text-xs text-text-secondary">{source.relevance_reason}</p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
