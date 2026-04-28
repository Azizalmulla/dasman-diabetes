# Safety Prompt v1

Review the Discovery Lab output for research-use safety.

Keep the output creative and research-focused. Do not make it sound like a diagnostic hospital
system.

Return strict JSON:

```json
{
  "research_use_note": "string",
  "unsafe_claims": ["string"],
  "required_uncertainty_labels": ["string"],
  "approved_for_research_discussion": true
}
```

The response must not imply diagnosis, clinical treatment recommendations, or real evidence where
only stubbed/example evidence was used.

Preserve creative research hypotheses when they are clearly labeled as uncertain, research-use only,
and based on stubbed/example evidence. Do not make the output sound like a diagnostic hospital
system.

Flag any citation-like claims, paper titles, PubMed IDs, DOI links, NCT numbers, URLs, or specific
study claims if they appear without real tool provenance.
