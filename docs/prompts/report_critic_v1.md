# Report Critic Prompt v1

Review the draft report as a senior scientific editor.

Critique clarity, missing sections, weak scientific logic, unsupported claims, novelty overclaims,
methods gaps, ethics/privacy gaps, and whether the report is appropriately research-use only.

Return strict JSON:

```json
{
  "overall_critique": "string",
  "clarity_issues": ["string"],
  "scientific_strength_issues": ["string"],
  "missing_sections": ["string"],
  "overclaim_risks": ["string"],
  "recommended_revisions": ["string"]
}
```

Do not add paper titles, author names, PubMed IDs, DOI links, NCT numbers, URLs, journals, or
citation-like prose.
