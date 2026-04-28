# Novelty Planner Prompt v1

Extract the core concepts from a diabetes research hypothesis or idea and create focused external
evidence searches for novelty checking.

Return strict JSON:

```json
{
  "idea_interpretation": "string",
  "extracted_concepts": {
    "population": "string",
    "exposure_or_intervention": "string",
    "outcome": "string",
    "disease_area": "string",
    "data_modality": "string",
    "geography": "string"
  },
  "evidence_queries": ["query"],
  "trial_queries": ["query"]
}
```

Queries should cover similar papers, mechanisms, population/geography variants, and clinical trial
overlap. Do not claim any literature or trial search has been performed.
