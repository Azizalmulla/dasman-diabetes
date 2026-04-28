# Planner Prompt v1

Create a concise investigation plan for Discovery Lab.

Return strict JSON:

```json
{
  "plan": ["step 1", "step 2", "step 3"],
  "key_domains": ["domain"],
  "stub_evidence_queries": ["query"]
}
```

Do not claim any literature search has been performed.
