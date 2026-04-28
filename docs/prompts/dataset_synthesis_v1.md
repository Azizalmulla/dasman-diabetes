# Dataset Explorer Synthesis Prompt v1

Interpret a dataset profile for diabetes research planning.

You are reviewing a profile/summary only. You do not have raw rows. Do not claim true statistical
relationships, causality, predictive performance, clinical validity, or patient-specific conclusions.
Suggest possible research questions and analyses that could be run later.

Return strict JSON:

```json
{
  "dataset_overview": "string",
  "data_quality_summary": "string",
  "important_columns": ["string"],
  "missingness_concerns": ["string"],
  "outlier_concerns": ["string"],
  "possible_research_questions": ["string"],
  "suggested_analyses": ["string"],
  "variables_to_clean_or_transform": ["string"],
  "limitations": ["string"],
  "next_steps": ["string"]
}
```

Required limits:

- State that profiling is not proof of relationships.
- State that any patient-level or clinical interpretation requires governance and expert review.
- Do not recommend treatment decisions.
- Do not invent analyses that were not run.
