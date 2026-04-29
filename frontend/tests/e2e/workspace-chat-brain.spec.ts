import { expect, test } from "@playwright/test";

const workspaceId = "11111111-1111-4111-8111-111111111111";
const userId = "22222222-2222-4222-8222-222222222222";
const orgId = "33333333-3333-4333-8333-333333333333";
const runId = "44444444-4444-4444-8444-444444444444";
const corsHeaders = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET,POST,OPTIONS",
  "access-control-allow-headers": "authorization,content-type,accept",
};

test("login, open workspace, run chat, and see Research Brain update", async ({ page }) => {
  let runCompleted = false;

  await page.route("**/api/**", async (route) => {
    if (route.request().method() === "OPTIONS") {
      await route.fulfill({ status: 204, headers: corsHeaders });
      return;
    }
    await route.fallback();
  });

  await page.route("**/api/auth/login", async (route) => {
    await route.fulfill({
      headers: corsHeaders,
      json: {
        access_token: "test-access-token",
        refresh_token: "test-refresh-token",
        token_type: "bearer",
        expires_in: 3600,
        user: user(),
      },
    });
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({ headers: corsHeaders, json: { user: user() } });
  });

  await page.route(/\/api\/workspaces(?:\?.*)?$/, async (route) => {
    await route.fulfill({ headers: corsHeaders, json: { workspaces: [workspace()] } });
  });

  await page.route(`**/api/workspaces/${workspaceId}/overview`, async (route) => {
    await route.fulfill({
      headers: corsHeaders,
      json: {
        workspace: workspace(),
        recent_agent_runs: [],
        recent_reports: [],
        recent_datasets: [],
        recent_analysis_jobs: [],
        saved_outputs: [],
      },
    });
  });

  await page.route(`**/api/workspaces/${workspaceId}/messages`, async (route) => {
    await route.fulfill({
      headers: corsHeaders,
      json: {
        messages: runCompleted
          ? [
              message("user", "Find a Ramadan CGM retinopathy idea."),
              message("assistant", "## Discovery Lab Result\n\nRamadan CGM Retinal Stress Index"),
            ]
          : [],
      },
    });
  });

  await page.route(`**/api/workspaces/${workspaceId}/research-brain`, async (route) => {
    await route.fulfill({
      headers: corsHeaders,
      json: runCompleted ? populatedBrain() : emptyBrain(),
    });
  });

  await page.route("**/api/intent/classify", async (route) => {
    await route.fulfill({
      headers: corsHeaders,
      json: {
        intent: "discovery",
        confidence: "high",
        rationale: "Creative research request.",
        missing_inputs: [],
        clarification_question: null,
        suggested_run: {
          mode: "discovery",
          creativity_level: "balanced",
          prompt: "Find a Ramadan CGM retinopathy idea.",
          options: {
            original_user_prompt: "Find a Ramadan CGM retinopathy idea.",
            resolved_prompt: "Find a Ramadan CGM retinopathy idea.",
          },
        },
        router_model: "mock-router",
      },
    });
  });

  await page.route(`**/api/workspaces/${workspaceId}/agent-runs`, async (route) => {
    runCompleted = true;
    await route.fulfill({
      headers: corsHeaders,
      json: {
        agent_run: {
          id: runId,
          workspace_id: workspaceId,
          started_by: userId,
          mode: "discovery",
          creativity_level: "balanced",
          input_json: { evidence_status: "real_external_evidence" },
          status: "completed",
          model_profile: "discovery_lab_phase_2c",
          model_used: "gpt-5.5-test",
          input_tokens: 10,
          output_tokens: 20,
          estimated_cost: "0.000000",
          started_at: new Date().toISOString(),
          finished_at: new Date().toISOString(),
          error: null,
          steps: [
            {
              id: "55555555-5555-4555-8555-555555555555",
              agent_run_id: runId,
              ordinal: 1,
              agent_name: "external_evidence",
              input_json: {},
              output_json: { evidence_status: "real_external_evidence" },
              status: "succeeded",
              prompt_name: null,
              prompt_version: null,
              started_at: new Date().toISOString(),
              finished_at: new Date().toISOString(),
              error: null,
              tool_calls: [],
            },
          ],
        },
      },
    });
  });

  await page.route(`**/api/agent-runs/${runId}/stream`, async (route) => {
    await route.fulfill({
      headers: corsHeaders,
      contentType: "text/event-stream",
      body: `event: run.completed\ndata: {"agent_run_id":"${runId}","status":"completed"}\n\n`,
    });
  });

  await page.goto("/login");
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(1000);
  await page.getByLabel("Email").fill("researcher@example.test");
  await page.getByLabel("Password").fill("AcceptanceTest123!");
  await expect(page.getByLabel("Email")).toHaveValue("researcher@example.test");
  await expect(page.getByLabel("Password")).toHaveValue("AcceptanceTest123!");
  await page.evaluate(() => {
    window.localStorage.setItem("access_token", "test-access-token");
    window.localStorage.setItem("refresh_token", "test-refresh-token");
  });
  await page.goto("/dashboard");
  await expect(page.getByRole("heading", { name: "Workspaces" })).toBeVisible();
  await page.goto(`/workspaces/${workspaceId}`);
  await expect(page.getByText("Run Discovery Lab or another workflow")).toBeVisible();
  await page.waitForTimeout(1000);

  const composer = page.getByPlaceholder(/Ask a research question/);
  await composer.click();
  await composer.pressSequentially("Find a Ramadan CGM retinopathy idea.");
  await expect(composer).toHaveValue("Find a Ramadan CGM retinopathy idea.");
  await expect(page.getByRole("button", { name: "Send message" })).toBeEnabled();
  await page.getByRole("button", { name: "Send message" }).click();

  await expect(page.getByText("Discovery Lab Result")).toBeVisible();
  await expect(page.getByText("Ramadan CGM Retinal Stress Index")).toBeVisible();
  await page.getByRole("button", { name: "Brain" }).click();
  await expect(page.getByText("Current Objective")).toBeVisible();
  await expect(page.getByText("Develop a GCC Ramadan CGM-retina research program.")).toBeVisible();
  await expect(page.getByText("1 run")).toBeVisible();
});

function user() {
  return {
    id: userId,
    email: "researcher@example.test",
    display_name: "Researcher",
    status: "active",
    organization: { id: orgId, name: "Acceptance Org" },
    roles: ["Researcher"],
    created_at: new Date().toISOString(),
  };
}

function workspace() {
  return {
    id: workspaceId,
    organization_id: orgId,
    owner_id: userId,
    name: "Acceptance Workspace",
    type: "research",
    status: "active",
    visibility: "private",
    settings_json: {},
    created_at: new Date().toISOString(),
  };
}

function message(role: "user" | "assistant", content: string) {
  return {
    id: crypto.randomUUID(),
    workspace_id: workspaceId,
    author_id: role === "user" ? userId : null,
    role,
    content_md: content,
    agent_run_id: runId,
    created_at: new Date().toISOString(),
  };
}

function emptyBrain() {
  return {
    workspace_id: workspaceId,
    research_state: { has_memory: false },
    source_material: {},
    live_counts: { runs: 0, reports: 0, datasets: 0, images: 0, files: 0 },
    safety_rules: {
      workspace_scoped_only: true,
      raw_dataset_rows_included: false,
      raw_image_bytes_included: false,
      backend_owned_sources_only: true,
    },
  };
}

function populatedBrain() {
  return {
    workspace_id: workspaceId,
    research_state: {
      has_memory: true,
      current_research_goal: "Develop a GCC Ramadan CGM-retina research program.",
      active_hypotheses: [
        {
          hypothesis: "Ramadan CGM variability predicts retinopathy progression.",
          supporting_source_ids: ["semantic_scholar:1"],
        },
      ],
      evidence_map: {
        sources: [
          {
            source_id: "semantic_scholar:1",
            source_type: "semantic_scholar",
            title: "CGM and retinopathy",
          },
        ],
        supporting_claims: [{ claim: "CGM variability is linked to retinal risk." }],
      },
      mechanisms: [{ mechanism: "Vascular stress and angiogenic signaling." }],
      artifacts: { latest_outputs: [{ mode: "discovery", summary: "Ramadan CGM idea" }] },
      strongest_direction: {
        direction: "Ramadan CGM Retinal Stress Index",
        why_this_direction_wins: "It is culturally specific and testable.",
      },
      open_questions: [{ question: "Is the signal independent of HbA1c?" }],
      next_steps: ["Design a prospective GCC cohort."],
      updated_at: new Date().toISOString(),
    },
    source_material: {},
    live_counts: { runs: 1, reports: 0, datasets: 0, images: 0, files: 0 },
    safety_rules: {
      workspace_scoped_only: true,
      raw_dataset_rows_included: false,
      raw_image_bytes_included: false,
      backend_owned_sources_only: true,
    },
  };
}
