# Prompt Registry

Prompts are versioned artifacts. Runtime prompt loading will mirror these files into the `prompt_versions` table so each `agent_step` can record the exact prompt name and version used.

Phase 1 prompt categories:

- `router`
- `planner`
- `discovery_lab_research`
- `hypothesis_generation`
- `synthesis`
- `critic`
- `research_use_safety`
- `report`

Stubbed external evidence must always be labeled `stubbed/example evidence` in prompts, tool outputs, and UI copy until real adapters are connected.
