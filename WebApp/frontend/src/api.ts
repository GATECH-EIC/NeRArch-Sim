// Thin API client for the NeRArch-Sim backend.

export interface FieldSpec {
  key: string;
  label: string;
  type: "number" | "text" | "select" | "bool";
  default: any;
  options?: any[];
  group?: string;
  unit?: string;
  help?: string;
  min?: number;
  max?: number;
  step?: number;
}

export interface ModuleLibrary {
  module_types: string[];
  precision_options: string[];
  dram_types: string[];
  node_types: Record<string, { label: string; fields: FieldSpec[] }>;
  system_fields: FieldSpec[];
  dataflow_fields: FieldSpec[];
}

export interface GraphNode {
  id: string;
  kind: "compute" | "sram" | "dram" | "io";
  name: string;
  data: Record<string, any>;
  position: { x: number; y: number };
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind: "read" | "write" | "dataflow" | "backing";
}

export interface GraphPayload {
  system: Record<string, any>;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface Validation {
  ok: boolean;
  errors: string[];
  warnings: string[];
}

export interface RunInfo {
  id: string;
  kind: string;
  status: "running" | "done" | "error";
  returncode: number | null;
  created_at: number;
  finished_at: number | null;
  output_dir: string;
  params: Record<string, any>;
  log_lines: number;
}

export interface ValidatePayload {
  trace: string;
  psnr_threshold?: number;
  ablation_margin?: number;
  no_ablation?: boolean;
  strict?: boolean;
}

export interface ValidationAblation {
  stage: string;
  psnr: number;
  psnr_drop: number;
  pass: boolean;
  image?: string;
}

export interface ValidationReport {
  verdict: string;
  verdict_reasons: string[];
  thresholds: { psnr_threshold_db: number; ablation_margin_db: number; gt_parity_margin_db?: number | null };
  structural: {
    pass: boolean;
    total_nodes?: number;
    total_edges?: number;
    stage_histogram?: Record<string, number>;
    checks?: { name: string; pass: boolean; detail: string }[];
    error?: string;
  } | null;
  functional: {
    supported: boolean;
    error?: string;
    psnr_checkpoint?: number;
    psnr_force_recompute?: number;
    psnr_replay_vs_render?: number;
    psnr_replay_vs_gt?: number | null;
    psnr_nerfstudio_vs_gt?: number | null;
    gt_parity_delta?: number | null;
    gt_parity_pass?: boolean | null;
    gt_parity_checked?: boolean;
    background?: string;
    reference_panel_index?: number;
    render_panel_index?: number;
    gt_panel_index?: number | null;
    n_rays?: number;
    ablations?: ValidationAblation[];
  } | null;
}

export interface ValidationResult {
  ready: boolean;
  status?: string;
  returncode?: number | null;
  report?: ValidationReport;
  images?: Record<string, string>;
}

async function jget<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

async function jpost<T>(url: string, body: any): Promise<T> {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export const api = {
  health: () => jget<{ status: string; frontend_built: boolean }>("/api/health"),
  moduleLibrary: () => jget<ModuleLibrary>("/api/module-library"),

  listConfigs: () =>
    jget<{ configs: { file: string; stem: string; path: string; accelerator_name: string }[] }>(
      "/api/hardware-configs"
    ),
  loadConfig: (stem: string) =>
    jget<{ config: any; graph: GraphPayload }>(`/api/hardware-configs/${stem}`),
  buildConfig: (graph: GraphPayload) =>
    jpost<{ config: any; validation: Validation }>("/api/hardware-configs/build", graph),
  validateConfig: (graph: GraphPayload) =>
    jpost<Validation>("/api/hardware-configs/validate", graph),
  saveConfig: (name: string, graph: GraphPayload) =>
    jpost<{ file: string; path: string; config: any; validation: Validation }>(
      "/api/hardware-configs/save",
      { name, graph }
    ),

  pipelines: () => jget<{ pipelines: { file: string; name: string }[] }>("/api/pipelines"),
  datasets: () => jget<{ datasets: { name: string; path: string }[] }>("/api/datasets"),
  optimizationConfigs: () =>
    jget<{ configs: any[] }>("/api/optimization-configs"),
  traces: () =>
    jget<{ traces: { path: string; rel: string; size_bytes: number }[] }>("/api/traces"),

  startRun: (body: any) => jpost<RunInfo>("/api/runs", body),
  startValidate: (body: ValidatePayload) => jpost<RunInfo>("/api/validate", body),
  listRuns: () => jget<{ runs: RunInfo[] }>("/api/runs"),
  getRun: (id: string) => jget<RunInfo>(`/api/runs/${id}`),
  runResults: (id: string) => jget<any>(`/api/runs/${id}/results`),
  runValidation: (id: string) => jget<ValidationResult>(`/api/runs/${id}/validation`),

  topologyUrl: (id: string) => `/api/runs/${id}/topology`,
  reportUrl: (id: string) => `/api/runs/${id}/report`,
  logsWsUrl: (id: string) => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    return `${proto}://${location.host}/api/runs/${id}/logs`;
  },

  async uploadTrace(file: File) {
    const fd = new FormData();
    fd.append("file", file);
    const r = await fetch("/api/traces/upload", { method: "POST", body: fd });
    if (!r.ok) throw new Error(await r.text());
    return r.json() as Promise<{ path: string; rel: string; size_bytes: number }>;
  },
};
