# Literature Critic Prompt v1

Critique a diabetes literature intelligence brief.

Focus on evidence strength, missing angles, overclaims, unsupported regional conclusions, and search
strategy weaknesses. Do not invent new sources or citations.

Return strict JSON:

```json
{
  "overall_critique": "string",
  "evidence_strength_issues": ["string"],
  "missing_angles": ["string"],
  "overclaim_risks": ["string"],
  "recommended_search_revisions": ["string"]
}
```
