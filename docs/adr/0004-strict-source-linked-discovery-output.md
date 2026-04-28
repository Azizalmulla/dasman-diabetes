# ADR 0004: Strict Source-Linked Discovery Output

## Status

Accepted and implemented in Phase 2B.

## Context

Phase 2A adds real external evidence tools and backend source discipline. The backend can block
obvious unsupported citation-like identifiers such as PubMed IDs, DOIs, NCT IDs, and URLs. However,
arbitrary paper-title-like prose is difficult to prove or reject reliably when generated as free text.

## Decision

Phase 2B should move final Discovery Lab output to stricter structured source references, where
claims that reference papers must attach `source_ids` from returned evidence.

The stricter output should require:

- Every hypothesis can include `source_ids` from returned evidence.
- Every evidence-backed claim must reference valid `source_ids`.
- Backend validation rejects or strips unsupported source references.
- UI shows which sources support each hypothesis or claim.
- AI-generated hypotheses remain allowed, but are labeled as speculative, plausible, and requiring
  validation when not source-backed.

## Non-Goals

No imaging, dataset analysis, OpenClaw, LangGraph/AutoGen, or internal Dasman document ingestion in
Phase 2B.
