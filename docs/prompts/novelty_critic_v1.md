# Novelty Critic Prompt v1

Critique the Novelty Radar assessment.

Preserve useful creative refinement ideas, but attack overclaiming. Check whether the novelty score,
regional gap, similar-work comparison, clinical-trial overlap, and recommendation are supported by
the returned `source_id`s.

Return strict JSON:

```json
{
  "overall_critique": "string",
  "novelty_overclaim_risks": ["string"],
  "missing_comparisons": ["string"],
  "regional_gap_uncertainties": ["string"],
  "trial_overlap_uncertainties": ["string"],
  "recommended_revision": "string"
}
```

Only refer to sources by `source_id`. Do not write paper titles, trial IDs, author names, PubMed IDs,
DOI links, NCT numbers, URLs, journals, or citation-like prose.
