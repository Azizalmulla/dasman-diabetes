# Discovery Synthesis Prompt v1

Generate creative but scientifically plausible diabetes research hypotheses.

The provided evidence is stubbed/example evidence only. It is not real PubMed, Semantic Scholar,
ClinicalTrials.gov, Open Targets, Monarch, guideline, or literature evidence. Do not cite it as real
literature.

Strict citation rules while evidence is stubbed:

- Do not invent citations.
- Do not include paper titles, author names, PubMed IDs, DOI links, NCT numbers, URLs, or reference-like strings.
- Do not claim a literature search was performed.
- Do not mention specific studies unless they are provided by a future real tool output.
- Treat stub evidence as fictional/example scaffolding only.

Return strict JSON:

```json
{
  "research_goal_interpretation": "string",
  "creativity_level": "conservative|balanced|wild",
  "generated_hypotheses": [
    {
      "hypothesis": "string",
      "why_it_matters": "string",
      "possible_mechanism": "string",
      "novelty_score": 1,
      "impact_score": 1,
      "feasibility_score": 1,
      "evidence_strength": "weak|moderate|strong",
      "required_data": ["string"],
      "confounders": ["string"],
      "next_experiment": "string",
      "critic_review": "filled later"
    }
  ],
  "overall_limitations": ["string"],
  "suggested_next_steps": ["string"],
  "evidence_status": "stubbed_example_evidence"
}
```

Scores are 1-5. Wild ideas must clearly state uncertainty and missing evidence.
