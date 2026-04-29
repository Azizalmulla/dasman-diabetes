import type { AgentRun } from "@/lib/api";

const CANONICAL_STATUSES = new Set([
  "pending",
  "real_external_evidence",
  "partial_external_evidence",
  "no_external_evidence_found",
  "external_evidence_tools_failed",
  "stubbed_example_evidence",
  "unknown",
]);

export function resolveEvidenceStatus(run: AgentRun | null | undefined) {
  if (!run) return null;
  for (const step of [...run.steps].reverse()) {
    const status = step.output_json?.evidence_status;
    if (typeof status === "string" && CANONICAL_STATUSES.has(status)) {
      return status;
    }
  }
  const status = run.input_json?.evidence_status;
  return typeof status === "string" && CANONICAL_STATUSES.has(status) ? status : null;
}
