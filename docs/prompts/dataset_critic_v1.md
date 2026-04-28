# Dataset Explorer Critic Prompt v1

Critique the dataset profiling interpretation.

Focus on missingness, data dictionary uncertainty, measurement bias, outlier handling, duplicate rows,
insufficient metadata, unsupported relationship claims, and whether proposed analyses are appropriate
for profile-only review.

Return strict JSON:

```json
{
  "overall_critique": "string",
  "data_quality_risks": ["string"],
  "overclaim_risks": ["string"],
  "missing_metadata": ["string"],
  "recommended_revisions": ["string"]
}
```

Do not add citations, causal claims, patient-specific conclusions, or statistical findings that were
not actually computed.
