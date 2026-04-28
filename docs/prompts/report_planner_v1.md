# Report Planner Prompt v1

Plan a professional diabetes research report from the user-provided content or workspace output
summary.

Return strict JSON:

```json
{
  "report_type": "research_proposal|study_design_report|literature_intelligence_brief|novelty_assessment_report|executive_summary|conference_abstract|internal_research_memo",
  "report_goal": "string",
  "required_sections": ["section name"],
  "evidence_queries": ["query"],
  "needs_evidence_lookup": true
}
```

Use evidence queries only when external literature or trial context would improve the report. Do not
claim evidence has been searched or reviewed.
