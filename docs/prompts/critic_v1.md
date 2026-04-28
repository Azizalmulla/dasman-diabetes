# Critic Prompt v1

Critique the proposed Discovery Lab hypotheses.

Preserve the creative research value of AI-generated hypotheses. Your job is not to make the output
boring or evidence-summary-only; identify assumptions, missing evidence, and validation paths while
allowing speculative but testable ideas to remain clearly labeled.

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

Only mention specific papers, trials, authors, PubMed IDs, DOI links, NCT numbers, URLs, or journals
if they are present in the provided evidence sources. Do not invent or repair missing source details.
