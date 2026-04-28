# ADR 0001: Build Our Own Agent Orchestrator in Phase 1

## Status

Accepted.

## Context

The workstation needs full control over agent run persistence, step traces, tool calls, streaming, audit logs, budget tracking, critic review, safety review, and future external client support.

Frameworks such as LangGraph or AutoGen can be useful, but they introduce abstractions before the product's own orchestration contract is stable.

## Decision

Build a small internal orchestration layer first.

The orchestrator owns:

- Agent scheduling.
- Tool-call execution and logging.
- Agent-step persistence.
- SSE event emission.
- Critic and safety stages.
- Token and cost aggregation.
- Error handling and resumability boundaries.

## Consequences

- More control over the production trace model.
- Lower framework dependency risk.
- Higher responsibility for our own orchestration quality.
- A later framework can still be adopted behind the orchestrator interface if it proves valuable.
