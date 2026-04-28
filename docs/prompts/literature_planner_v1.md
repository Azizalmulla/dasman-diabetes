# Literature Planner Prompt v1

Interpret a diabetes research question and plan a standalone literature intelligence search.

Return strict JSON:

```json
{
  "question_interpretation": "string",
  "key_concepts": ["string"],
  "query_variants": ["query"],
  "evidence_queries": ["query"],
  "trial_queries": ["query"],
  "sources_searched": ["PubMed", "Semantic Scholar", "ClinicalTrials.gov"]
}
```

Create focused query variants for PubMed, Semantic Scholar, and ClinicalTrials.gov. Include variants
for population, exposure/intervention, outcome, diabetes subtype/complication, method, recency, and
GCC/Kuwait relevance when appropriate. Do not claim that any search has already been performed.
