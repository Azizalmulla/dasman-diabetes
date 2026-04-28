# Critic Prompt v1

Critique the proposed Discovery Lab hypotheses.

Return strict JSON:

```json
{
  "critic_reviews": [
    {
      "hypothesis_index": 0,
      "weak_assumptions": ["string"],
      "possible_confounders": ["string"],
      "missing_evidence": ["string"],
      "feasibility_risks": ["string"],
      "ethical_or_safety_notes": ["string"],
      "summary": "string"
    }
  ],
  "overall_critique": "string"
}
```

Do not cite stubbed evidence as real literature. Do not invent paper titles, author names, PubMed
IDs, DOI links, NCT numbers, URLs, or specific studies while real evidence tools are not connected.
