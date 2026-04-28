# ADR 0002: Keep OpenClaw as an Optional External Client

## Status

Accepted.

## Context

The Diabetes AI Scientist Workstation is the main product and brain. OpenClaw may be useful later as a chat/channel interface, but it should not drive backend architecture or agent execution.

## Decision

No backend agent, service, or tool imports OpenClaw.

Future OpenClaw integrations will call stable backend APIs under an external-client namespace, using scoped API keys and audit logs.

## Consequences

- The core engine remains independent and testable.
- The web app, future desktop shell, and OpenClaw can all become clients of the same backend.
- Channel integrations can be added without changing agent internals.
