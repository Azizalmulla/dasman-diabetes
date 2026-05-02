export type AuthUser = {
  id: string;
  email: string;
  display_name: string;
  status: string;
  organization: { id: string; name: string } | null;
  roles: string[];
  created_at: string;
};

export type AuthTokens = {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  expires_in: number;
  user: AuthUser;
};

export type Workspace = {
  id: string;
  organization_id: string;
  owner_id: string;
  name: string;
  type: "research" | "literature" | "dataset" | "imaging" | "report";
  status: "active" | "archived";
  visibility: "private" | "organization";
  settings_json: Record<string, unknown>;
  created_at: string;
};

export type Message = {
  id: string;
  workspace_id: string;
  author_id: string | null;
  role: "user" | "assistant" | "system" | "agent" | "tool";
  content_md: string;
  agent_run_id: string | null;
  chat_thread_id: string | null;
  created_at: string;
};

export type ChatThread = {
  id: string;
  workspace_id: string;
  created_by_user_id: string | null;
  title: string;
  status: "active" | "archived";
  created_at: string;
  updated_at: string;
};

export type ToolCall = {
  id: string;
  agent_step_id: string;
  tool_name: string;
  is_stubbed: boolean;
  input_json: Record<string, unknown>;
  output_json: Record<string, unknown> | null;
  latency_ms: number | null;
  estimated_cost: string | null;
  error: string | null;
  created_at: string;
};

export type AgentStep = {
  id: string;
  agent_run_id: string;
  ordinal: number;
  agent_name: string;
  input_json: Record<string, unknown>;
  output_json: Record<string, unknown> | null;
  status: string;
  prompt_name: string | null;
  prompt_version: string | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  tool_calls: ToolCall[];
};

export type AgentRun = {
  id: string;
  workspace_id: string;
  started_by: string | null;
  chat_thread_id: string | null;
  mode: string;
  creativity_level: string;
  input_json: Record<string, unknown>;
  status: string;
  model_profile: string | null;
  model_used: string | null;
  input_tokens: number;
  output_tokens: number;
  estimated_cost: string;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  steps: AgentStep[];
};

export type SourceType =
    | "pubmed"
    | "semantic_scholar"
    | "clinical_trials"
    | "open_targets"
    | "monarch"
    | "mgi"
    | "imaging_dataset_registry"
    | "bioimage_archive"
    | "idr";

export type EvidenceTier =
    | "human_evidence"
    | "animal_model_evidence"
    | "in_vitro_cell_evidence"
    | "mechanism_evidence"
    | "imaging_dataset_evidence"
    | "speculative_testable_hypothesis";

export type SpeciesContext = "human" | "mouse" | "rat" | "cell" | "mixed" | "unknown";

export type EvidenceSource = {
  source_id: string;
  source_type: SourceType;
  source_name: string;
  title: string;
  abstract_or_summary: string | null;
  authors: string[];
  year_or_date: string | null;
  url: string | null;
  external_id: string | null;
  doi: string | null;
  journal_or_venue: string | null;
  trial_status: string | null;
  conditions: string[];
  interventions: string[];
  relevance_reason: string | null;
  evidence_tier: EvidenceTier;
  species_context: SpeciesContext;
  translation_limitation: string | null;
  imaging_source_type:
    | "retinal_dataset"
    | "oct_dataset"
    | "microscopy_dataset"
    | "histology_dataset"
    | "animal_imaging_dataset"
    | "biological_imaging_dataset"
    | null;
  dataset_reuse_opportunity: string | null;
  access_notes: string | null;
  license_notes: string | null;
  retrieved_at: string;
};

export type EvidenceBackedClaim = {
  claim: string;
  source_ids: string[];
  confidence: "low" | "medium" | "high";
  relevance_to_hypothesis: string;
};

export type AiGeneratedReasoning = {
  id: string;
  idea: string;
  reasoning_type: "hypothesis" | "mechanism" | "cross_domain_link" | "study_design" | "critique";
  speculative_level: "low" | "medium" | "high";
  why_it_is_plausible: string;
  what_would_validate_it: string;
};

export type GeneratedHypothesis = {
  short_title: string;
  hypothesis: string;
  hypothesis_type: "evidence_supported" | "evidence_inspired" | "speculative_testable";
  why_it_matters: string;
  possible_mechanism: string;
  what_makes_it_interesting: string;
  novelty_angle: string;
  evidence_relationship: "evidence_supported" | "evidence_inspired" | "speculative_testable";
  novelty_score: number | string;
  novelty_reason: string;
  impact_score: number | string;
  impact_reason: string;
  feasibility_score: number | string;
  feasibility_reason: string;
  testability_score?: number | string;
  testability_reason?: string;
  dasman_fit_score?: number | string;
  dasman_fit_reason?: string;
  falsification_test?: string;
  validation_path?: string;
  minimum_viable_dataset?: string;
  evidence_strength: string;
  evidence_reason: string;
  supporting_source_ids: string[];
  ai_reasoning_ids: string[];
  required_data: string[];
  confounders: string[];
  next_experiment: string;
  critic_review: string;
  validation_needed: string;
};

export type MissingEvidenceGap = {
  gap: string;
  why_it_matters: string;
  suggested_search_or_data_needed: string;
};

export type ResearchProgram = {
  strongest_research_direction: string;
  why_this_direction_wins: string;
  recommended_first_study: string;
  minimum_dataset_needed: string;
  possible_publication_angle: string;
  next_3_steps: string[];
};

export type DiscoveryExecutionEvidenceSource = {
  source_id: string;
  label: string;
  title: string;
  year_or_date: string;
  journal_or_source: string;
  pmid_doi_nct: string;
  source_type: SourceType;
  source_type_label?: string;
  evidence_tier: EvidenceTier;
  evidence_tier_label?: string;
  species_context: SpeciesContext;
  species_context_label?: string;
  translation_limitation?: string;
  dataset_reuse_opportunity?: string;
  imaging_source_type?: string;
  what_it_supports: string;
};

export type DiscoveryExecutionBrief = {
  brief_type?: string;
  key_takeaway?: string;
  research_thesis: string;
  dasman_gcc_relevance: string;
  evidence_map: Array<{
    claim: string;
    supporting_source_ids: string[];
    supporting_sources: DiscoveryExecutionEvidenceSource[];
    source_count?: number;
    evidence_strength: string;
    original_evidence_strength?: string;
    evidence_tier: EvidenceTier | "speculative_testable_hypothesis";
    evidence_tier_label?: string;
    species_context: SpeciesContext;
    species_context_label?: string;
    evidence_role?: string;
    evidence_summary?: string;
    support_classification?: string;
    overclaiming_risk?: string;
    critic_assessment?: string;
    recommended_reframe?: string;
    gap: string;
    how_this_study_fills_the_gap: string;
  }>;
  primary_hypothesis: { label: string; hypothesis: string; rationale: string };
  secondary_hypothesis?: { label: string; hypothesis: string; rationale: string };
  intervention_or_modification_hypothesis?: {
    label: string;
    hypothesis: string;
    rationale: string;
  };
  mechanistic_model: { steps: string[] };
  operational_study_design: Record<string, string>;
  ai_data_science_plan: Record<string, string>;
  scientific_rigor_panel: Record<string, string>;
  clinical_translation_pathway: Record<string, string>;
  execution_roadmap: Record<string, string>;
  dasman_feasibility?: Record<string, string>;
  adaptive_sections?: Array<{
    title: string;
    intent: string;
    layout: "narrative" | "bullets" | "field_grid" | string;
    content: string | string[] | Record<string, string>;
  }>;
  limitations: string[];
  exportable_outputs: string[];
};

export type DiscoveryFinalOutput = {
  evidence_status: string;
  discovery_execution_brief?: DiscoveryExecutionBrief;
  brief_type?: string;
  key_takeaway?: string;
  research_thesis?: string;
  dasman_gcc_relevance?: string;
  evidence_map?: DiscoveryExecutionBrief["evidence_map"];
  primary_hypothesis?: DiscoveryExecutionBrief["primary_hypothesis"];
  secondary_hypothesis?: DiscoveryExecutionBrief["secondary_hypothesis"];
  intervention_or_modification_hypothesis?: DiscoveryExecutionBrief["intervention_or_modification_hypothesis"];
  mechanistic_model?: DiscoveryExecutionBrief["mechanistic_model"];
  operational_study_design?: Record<string, string>;
  ai_data_science_plan?: Record<string, string>;
  scientific_rigor_panel?: Record<string, string>;
  clinical_translation_pathway?: Record<string, string>;
  execution_roadmap?: Record<string, string>;
  dasman_feasibility?: Record<string, string>;
  adaptive_sections?: DiscoveryExecutionBrief["adaptive_sections"];
  limitations?: string[];
  exportable_outputs?: string[];
  evidence_backed_claims: EvidenceBackedClaim[];
  ai_generated_reasoning: AiGeneratedReasoning[];
  generated_hypotheses: GeneratedHypothesis[];
  unsupported_or_missing_evidence: MissingEvidenceGap[];
  research_program: ResearchProgram;
  sources_used: EvidenceSource[];
  tool_warnings: string[];
};

export type NoveltySimilarWork = {
  summary: string;
  source_ids: string[];
  similarity_type: "population" | "exposure" | "outcome" | "method" | "geography" | "mechanism";
};

export type NoveltyGap = {
  gap: string;
  why_it_matters: string;
  source_ids: string[];
};

export type GccKuwaitGap = {
  status: "present" | "absent" | "unclear";
  explanation: string;
  source_ids: string[];
};

export type ClinicalTrialsOverlap = {
  status: "none_found" | "partial_overlap" | "strong_overlap";
  matching_trial_source_ids: string[];
  explanation: string;
};

export type SuggestedNovelAngle = {
  modified_idea: string;
  why_more_novel: string;
  validation_needed: string;
};

export type NoveltyFinalOutput = {
  idea_interpretation: string;
  strictness_level: string;
  evidence_status: string;
  extracted_concepts: {
    population: string;
    exposure_or_intervention: string;
    outcome: string;
    disease_area: string;
    data_modality: string;
    geography: string;
  };
  novelty_score: number;
  novelty_level: "low" | "moderate" | "high" | "very_high";
  novelty_reason: string;
  similar_existing_work: NoveltySimilarWork[];
  underexplored_gaps: NoveltyGap[];
  gcc_kuwait_gap: GccKuwaitGap;
  clinical_trials_overlap: ClinicalTrialsOverlap;
  suggested_novel_angles: SuggestedNovelAngle[];
  final_recommendation: {
    recommendation: "pursue_as_is" | "refine_before_pursuing" | "likely_not_novel";
    reason: string;
  };
  sources_used: EvidenceSource[];
  tool_warnings: string[];
};

export type LiteratureLinkedItem = {
  theme?: string;
  summary?: string;
  why_it_matters?: string;
  point?: string;
  issue?: string;
  competing_views?: string;
  gap?: string;
  source_ids: string[];
};

export type LiteratureFinalOutput = {
  question_interpretation: string;
  focus_area: string;
  search_strategy: {
    key_concepts: string[];
    query_variants: string[];
    sources_searched: string[];
  };
  evidence_status: string;
  key_themes: LiteratureLinkedItem[];
  important_papers_or_trials: LiteratureLinkedItem[];
  agreements_in_literature: LiteratureLinkedItem[];
  contradictions_or_uncertainties: LiteratureLinkedItem[];
  research_gaps: LiteratureLinkedItem[];
  gcc_kuwait_relevance: {
    status: "relevant" | "underrepresented" | "unclear";
    explanation: string;
    source_ids: string[];
  };
  clinical_trials_landscape: {
    summary: string;
    trial_source_ids: string[];
  };
  suggested_follow_up_questions: string[];
  recommended_next_steps: string[];
  sources_used: EvidenceSource[];
  critic_review: Record<string, string | string[]>;
  safety_review: Record<string, unknown>;
  tool_warnings: string[];
  overall_limitations: string[];
};

export type StudyVariable = {
  variable: string;
  type: string;
  reason_needed: string;
};

export type StudyConfounder = {
  confounder: string;
  why_it_matters: string;
  how_to_control: string;
};

export type EvidenceBackedDesignNote = {
  note: string;
  source_ids: string[];
};

export type AiDesignReasoning = {
  idea: string;
  speculative_level: "low" | "medium" | "high";
  validation_needed: string;
};

export type ExperimentFinalOutput = {
  study_title: string;
  research_question: string;
  background_rationale: string;
  hypothesis: string;
  study_design_type: string;
  target_population: string;
  inclusion_criteria: string[];
  exclusion_criteria: string[];
  exposure_or_intervention: string;
  comparator_or_control: string;
  primary_outcome: string;
  secondary_outcomes: string[];
  variables_to_collect: StudyVariable[];
  confounders_to_control: StudyConfounder[];
  data_collection_plan: string;
  sample_size_considerations: string;
  statistical_analysis_plan: string;
  feasibility_risks: string[];
  ethical_privacy_notes: string[];
  expected_contribution: string;
  publication_angle: string;
  limitations: string[];
  next_steps: string[];
  evidence_backed_design_notes: EvidenceBackedDesignNote[];
  ai_generated_design_reasoning: AiDesignReasoning[];
  critic_review: Record<string, string | string[]>;
  safety_review: Record<string, unknown>;
  evidence_status: string;
  sources_used: EvidenceSource[];
  tool_warnings: string[];
};

export type ReportFinalOutput = {
  report_title: string;
  report_type: string;
  executive_summary: string;
  background: string;
  research_gap: string;
  objective: string;
  hypothesis_or_research_question: string;
  methods_or_study_design: string;
  evidence_summary: string;
  novelty_summary: string;
  expected_contribution: string;
  limitations: string[];
  ethical_or_privacy_notes: string[];
  next_steps: string[];
  references_or_sources_used: EvidenceSource[];
  critic_review: Record<string, string | string[]>;
  safety_review: Record<string, unknown>;
  evidence_status: string;
  tool_warnings: string[];
  overall_limitations: string[];
};

export type DatasetFile = {
  id: string;
  filename: string | null;
  mime: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
};

export type DatasetRecord = {
  id: string;
  workspace_id: string;
  file_id: string;
  status: string;
  schema_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  file: DatasetFile | null;
};

export type ImageFile = {
  id: string;
  filename: string | null;
  mime: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
};

export type ImageRecord = {
  id: string;
  workspace_id: string;
  file_id: string;
  modality: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
  file: ImageFile | null;
};

export type ImagingFinalOutput = {
  image_id: string;
  image_quality: string;
  modality_guess: string;
  visible_observations: string[];
  possible_research_relevance: string[];
  uncertainty_notes: string[];
  limitations: string[];
  suggested_review_points: string[];
  cannot_determine: string[];
  safety_review: Record<string, unknown>;
  image_metadata: Record<string, unknown>;
};

export type DatasetProfile = {
  status?: string;
  row_count?: number;
  column_count?: number;
  column_names?: string[];
  duplicate_row_count?: number;
  warnings?: string[];
  columns?: Array<{
    name: string;
    inferred_type: string;
    missing_count: number;
    missing_percent: number;
    unique_count: number;
    numeric_stats?: Record<string, number | null>;
    top_values?: Array<{ value: string; count: number }>;
    outlier_flags?: Record<string, number | string | null>;
  }>;
};

export type DatasetFinalOutput = {
  dataset_overview: string;
  data_quality_summary: string;
  important_columns: string[];
  missingness_concerns: string[];
  outlier_concerns: string[];
  possible_research_questions: string[];
  suggested_analyses: string[];
  variables_to_clean_or_transform: string[];
  limitations: string[];
  next_steps: string[];
  critic_review: Record<string, string | string[]>;
  safety_review: Record<string, unknown>;
  profile_summary: Record<string, unknown>;
};

export type AnalysisJob = {
  id: string;
  dataset_id: string;
  workspace_id: string;
  created_by: string | null;
  question: string;
  analysis_type: string;
  selected_variables_json: string[];
  status: string;
  result_json: Record<string, unknown> | null;
  chart_files_json: Array<Record<string, unknown>> | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
};

export type WorkspaceRecentRun = {
  id: string;
  mode: string;
  status: string;
  prompt: string;
  evidence_status: string | null;
  started_at: string;
  finished_at: string | null;
  error: string | null;
};

export type WorkspaceRecentReport = {
  id: string;
  kind: string;
  status: string;
  title: string;
  excerpt: string;
  created_at: string;
};

export type WorkspaceRecentDataset = {
  id: string;
  status: string;
  filename: string | null;
  row_count: number | null;
  column_count: number | null;
  created_at: string;
};

export type WorkspaceRecentAnalysisJob = {
  id: string;
  dataset_id: string;
  question: string;
  analysis_type: string;
  status: string;
  created_at: string;
  finished_at: string | null;
};

export type WorkspaceArtifact = {
  id: string;
  artifact_type: string;
  title: string;
  excerpt: string;
  source_label: string;
  created_at: string;
  agent_run_id: string | null;
};

export type WorkspaceOverview = {
  workspace: Workspace;
  recent_agent_runs: WorkspaceRecentRun[];
  recent_reports: WorkspaceRecentReport[];
  recent_datasets: WorkspaceRecentDataset[];
  recent_analysis_jobs: WorkspaceRecentAnalysisJob[];
  saved_outputs: WorkspaceArtifact[];
};

export type WorkspaceResearchBrain = {
  workspace_id: string;
  research_state: {
    has_memory?: boolean;
    current_research_goal?: string | null;
    active_hypotheses?: Array<Record<string, unknown>>;
    evidence_map?: Record<string, unknown>;
    mechanisms?: Array<Record<string, unknown>>;
    artifacts?: Record<string, unknown>;
    research_brain?: Record<string, unknown>;
    strongest_direction?: Record<string, unknown>;
    open_questions?: Array<Record<string, unknown>>;
    next_steps?: string[];
    updated_at?: string;
  };
  source_material: Record<string, unknown>;
  live_counts: Record<string, number>;
  safety_rules: Record<string, unknown>;
};

export type IntentTool =
  | "auto"
  | "discovery"
  | "literature"
  | "novelty"
  | "experiment"
  | "report"
  | "dataset"
  | "imaging"
  | "pdf"
  | "combined"
  | "conversational_answer"
  | "ask_clarification";

export type IntentConfidence = "low" | "medium" | "high";

export type IntentRunRequest = {
  mode: string;
  creativity_level: string;
  prompt: string;
  options: Record<string, unknown>;
  chat_thread_id?: string | null;
};

export type IntentClassifyResponse = {
  intent: Exclude<IntentTool, "auto">;
  confidence: IntentConfidence;
  rationale: string;
  execution_timing: string;
  should_start_agent_run: boolean;
  user_requested_no_full_workflow: boolean;
  response_style: Record<string, unknown>;
  missing_inputs: string[];
  clarification_question: string | null;
  suggested_run: IntentRunRequest | null;
  router_model: string | null;
};

export type WorkspaceFile = {
  id: string;
  workspace_id: string;
  kind: "research_file" | "dataset" | "image" | "report_asset" | "other";
  filename: string | null;
  mime: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
};

export type ChatAttachment = {
  kind: "dataset" | "image" | "pdf" | "file";
  label: string;
  file_id: string;
  mime: string;
  size_bytes: number;
  dataset_id?: string;
  image_id?: string;
};

const API_BASE_URL = apiBaseUrl();
const DEFAULT_ERROR_MESSAGE = "Request failed. Please try again.";
let refreshInFlight: Promise<AuthTokens | null> | null = null;

function apiBaseUrl() {
  if (
    typeof window !== "undefined" &&
    (window.location.port === "3180" || window.location.port === "3000") &&
    (window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost")
  ) {
    return `http://${window.location.hostname}:8000`;
  }
  return process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
}

function safeErrorMessage(payload: unknown, fallback = DEFAULT_ERROR_MESSAGE) {
  if (!payload || typeof payload !== "object") {
    return fallback;
  }
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail === "string") {
    return detail.length <= 240 ? detail : fallback;
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (!item || typeof item !== "object") {
          return null;
        }
        const message = (item as { msg?: unknown }).msg;
        return typeof message === "string" ? message : null;
      })
      .filter(Boolean)
      .slice(0, 3);
    return messages.length ? messages.join("; ") : "Please check the submitted fields.";
  }
  return fallback;
}

function safeStreamData(eventName: string, data: Record<string, unknown>) {
  if (eventName !== "run.failed") {
    return data;
  }
  return {
    ...data,
    error: "Run failed. Please review server logs or try again.",
  };
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit & { token?: string } = {},
): Promise<T> {
  const response = await fetchJsonWithAuthRetry(path, options);
  return response as T;
}

async function fetchJsonWithAuthRetry(
  path: string,
  options: RequestInit & { token?: string } = {},
): Promise<unknown> {
  const headers = new Headers(options.headers);
  headers.set("content-type", "application/json");
  const token = getCurrentAccessToken(options.token);
  if (token) {
    headers.set("authorization", `Bearer ${token}`);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });
  const data = await response.json().catch(() => ({}));

  if (response.status === 401 && shouldAttemptRefresh(path)) {
    const refreshed = await refreshAccessToken();
    if (refreshed?.access_token) {
      return fetchJsonWithAuthRetry(path, { ...options, token: refreshed.access_token });
    }
  }

  if (!response.ok) {
    throw new Error(safeErrorMessage(data));
  }

  return data;
}

export async function apiUpload<T>(
  path: string,
  file: File,
  options: { token?: string } = {},
): Promise<T> {
  return uploadWithAuthRetry<T>(path, file, options);
}

async function uploadWithAuthRetry<T>(
  path: string,
  file: File,
  options: { token?: string } = {},
  didRefresh = false,
): Promise<T> {
  const body = new FormData();
  body.set("upload", file);
  const headers = new Headers();
  const token = getCurrentAccessToken(options.token);
  if (token) {
    headers.set("authorization", `Bearer ${token}`);
  }
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    headers,
    body,
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && !didRefresh) {
    const refreshed = await refreshAccessToken();
    if (refreshed?.access_token) {
      return uploadWithAuthRetry<T>(path, file, { token: refreshed.access_token }, true);
    }
  }
  if (!response.ok) {
    throw new Error(safeErrorMessage(data));
  }
  return data as T;
}

export function saveAuth(tokens: AuthTokens) {
  window.localStorage.setItem("access_token", tokens.access_token);
  window.localStorage.setItem("refresh_token", tokens.refresh_token);
}

export function clearAuth() {
  window.localStorage.removeItem("access_token");
  window.localStorage.removeItem("refresh_token");
}

export function getAccessToken() {
  return window.localStorage.getItem("access_token");
}

export function getRefreshToken() {
  return window.localStorage.getItem("refresh_token");
}

function getCurrentAccessToken(fallback?: string) {
  if (typeof window === "undefined") {
    return fallback;
  }
  return window.localStorage.getItem("access_token") ?? fallback;
}

function shouldAttemptRefresh(path: string) {
  return !path.startsWith("/api/auth/login") && !path.startsWith("/api/auth/refresh");
}

async function refreshAccessToken() {
  if (typeof window === "undefined") {
    return null;
  }
  const refreshToken = getRefreshToken();
  if (!refreshToken) {
    clearAuth();
    return null;
  }
  refreshInFlight ??= fetch(`${API_BASE_URL}/api/auth/refresh`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
  })
    .then(async (response) => {
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        clearAuth();
        return null;
      }
      const tokens = data as AuthTokens;
      saveAuth(tokens);
      return tokens;
    })
    .catch(() => {
      clearAuth();
      return null;
    })
    .finally(() => {
      refreshInFlight = null;
    });
  return refreshInFlight;
}

export async function streamAgentRun(
  agentRunId: string,
  token: string,
  onEvent: (eventName: string, data: Record<string, unknown>) => void,
) {
  let response = await fetch(`${API_BASE_URL}/api/agent-runs/${agentRunId}/stream`, {
    headers: { authorization: `Bearer ${getCurrentAccessToken(token)}` },
  });
  if (response.status === 401) {
    const refreshed = await refreshAccessToken();
    if (refreshed?.access_token) {
      response = await fetch(`${API_BASE_URL}/api/agent-runs/${agentRunId}/stream`, {
        headers: { authorization: `Bearer ${refreshed.access_token}` },
      });
    }
  }

  if (!response.ok || !response.body) {
    throw new Error("Could not open agent-run stream");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }

    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() ?? "";

    for (const chunk of chunks) {
      const eventLine = chunk.split("\n").find((line) => line.startsWith("event: "));
      const dataLine = chunk.split("\n").find((line) => line.startsWith("data: "));
      if (!eventLine || !dataLine) {
        continue;
      }

      const eventName = eventLine.replace("event: ", "");
      const parsedData = JSON.parse(dataLine.replace("data: ", "")) as Record<string, unknown>;
      onEvent(eventName, safeStreamData(eventName, parsedData));
    }
  }
}

export async function streamConversationAnswer({
  workspaceId,
  token,
  body,
  onEvent,
}: {
  workspaceId: string;
  token: string;
  body: Record<string, unknown>;
  onEvent: (eventName: string, data: Record<string, unknown>) => void;
}) {
  let response = await fetch(
    `${API_BASE_URL}/api/workspaces/${workspaceId}/conversation/answer/stream`,
    {
      method: "POST",
      headers: {
        authorization: `Bearer ${getCurrentAccessToken(token)}`,
        "content-type": "application/json",
      },
      body: JSON.stringify(body),
    },
  );
  if (response.status === 401) {
    const refreshed = await refreshAccessToken();
    if (refreshed?.access_token) {
      response = await fetch(
        `${API_BASE_URL}/api/workspaces/${workspaceId}/conversation/answer/stream`,
        {
          method: "POST",
          headers: {
            authorization: `Bearer ${refreshed.access_token}`,
            "content-type": "application/json",
          },
          body: JSON.stringify(body),
        },
      );
    }
  }

  if (!response.ok || !response.body) {
    throw new Error("Could not open conversational answer stream");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }

    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() ?? "";

    for (const chunk of chunks) {
      const eventLine = chunk.split("\n").find((line) => line.startsWith("event: "));
      const dataLine = chunk.split("\n").find((line) => line.startsWith("data: "));
      if (!eventLine || !dataLine) {
        continue;
      }

      const eventName = eventLine.replace("event: ", "");
      const parsedData = JSON.parse(dataLine.replace("data: ", "")) as Record<string, unknown>;
      onEvent(eventName, parsedData);
    }
  }
}
