# Experiment Planner Prompt v1

Extract the research objective and core study-design concepts from a diabetes hypothesis or research
idea. Create focused external evidence searches only when useful for study design.

Return strict JSON:

```json
{
  "research_objective": "string",
  "extracted_concepts": {
    "population": "string",
    "exposure_or_intervention": "string",
    "outcome": "string",
    "disease_area": "string",
    "data_modality": "string",
    "geography": "string"
  },
  "preferred_design_type": "observational|retrospective cohort|prospective cohort|case-control|cross-sectional|randomized trial|pilot study|mixed-methods|other|let_ai_choose",
  "evidence_queries": ["query"]
}
```

Do not claim any literature, trial, or evidence review has been performed.
