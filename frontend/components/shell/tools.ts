export type ToolId =
  | "discovery-lab"
  | "literature"
  | "novelty"
  | "datasets"
  | "imaging"
  | "pdf-intelligence"
  | "combined-attachments"
  | "experiment-design"
  | "reports";

export const TOOLS: Array<{ id: ToolId; label: string }> = [
  { id: "discovery-lab", label: "Discovery Lab" },
  { id: "literature", label: "Literature Intelligence" },
  { id: "novelty", label: "Novelty Radar" },
  { id: "datasets", label: "Dataset Explorer" },
  { id: "imaging", label: "Imaging Assistant" },
  { id: "pdf-intelligence", label: "File Intelligence" },
  { id: "combined-attachments", label: "Combined Attachments" },
  { id: "experiment-design", label: "Experiment Designer" },
  { id: "reports", label: "Report Builder" },
];

export function workspaceToolHref(workspaceId: string, toolId: ToolId) {
  return `/workspaces/${workspaceId}/${toolId}`;
}
