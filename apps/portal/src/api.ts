export interface Branding {
  name: string;
  logo_text: string;
  colours: { primary: string; accent: string; background: string; text: string };
}

export type RunStatus =
  | "created"
  | "running"
  | "awaiting_approval"
  | "completed"
  | "rejected"
  | "failed"
  | "error";

export interface Run {
  id: string;
  tracker_key: string;
  project: string;
  title: string | null;
  risk_class: string | null;
  status: RunStatus;
  current_stage: string | null;
  workflow: string | null;
  started_by?: string | null;
  created_at: string;
}

export type Approval = "always" | { risk_classes: string[] };

export interface Stage {
  id: string;
  name?: string;
  kind: "rule" | "tool" | "agent" | "judge";
  agent?: string;
  gate?: string;
  executor?: { kind: string; harness?: string };
  approval?: Approval;
}

export interface Workflow {
  name: string;
  title?: string;
  description?: string;
  stages: Stage[];
  digest?: string;
  updated_at?: string;
}

export type Provider = "stub" | "anthropic" | "openai_compatible" | "bedrock";

export interface Model {
  name: string;
  title: string;
  provider: Provider;
  model_id: string;
  base_url: string | null;
  has_secret: boolean;
  scoped_keys?: number;
  settings: Record<string, unknown>;
}

export type KeyScope = "person" | "group" | "role";

export interface ModelKey {
  id: string;
  scope: KeyScope;
  subject: string;
  label: string;
  created_at: string;
}

export interface Person {
  name: string;
  title: string;
  role: string;
  groups: string[];
}

export interface ModelInput extends Omit<Model, "name" | "has_secret"> {
  api_key?: string;
}

export interface Skill {
  name: string;
  title: string;
  description: string;
  content: string;
}

export interface Agent {
  name: string;
  title: string;
  role: string;
  instructions: string;
  executor: "model" | "harness";
  harness: string | null;
  model: string | null;
  skills: string[];
}

export interface Harness {
  harness: string;
  model_access: string;
  drive_modes: string[];
  kit_format: string;
}

export type ConnectorKind = "github" | "jira" | "slack" | "azure_devops";

export interface Connector {
  name: string;
  title: string;
  kind: ConnectorKind;
  config: Record<string, string | boolean>;
  has_secret: boolean;
  last_test: { ok: boolean; detail: string; at: number } | null;
}

export interface ConnectorInput {
  title: string;
  kind: ConnectorKind;
  config: Record<string, string | boolean>;
  secret?: string;
}

export interface TestResult {
  ok: boolean;
  detail?: string;
  error?: string;
  text?: string;
  answered_model?: string;
  key_scope?: string;
  latency_ms?: number;
}

export interface Ticket {
  key: string;
  title: string;
  description: string;
  url: string | null;
}

export interface LogEvent {
  seq: number;
  chain_id: string;
  run_id: string | null;
  kind: string;
  payload: Record<string, unknown>;
  created_at: string;
  hash: string;
  tracker_key: string | null;
  title: string | null;
}

export interface LogQuery {
  run_id?: string;
  kind?: string;
  stage?: string;
  q?: string;
  before?: number;
}

export interface AgentOutput {
  stage: string;
  attempt: number;
  agent: string;
  provider: string;
  assigned_model: string;
  answered_model: string;
  system_prompt: string;
  prompt: string;
  output: string;
  error: string | null;
  usage: { input_tokens?: number | null; output_tokens?: number | null };
  latency_ms: number;
  key_scope?: string;
  created_at: string;
}

export interface GateResult {
  gate: string | null;
  passed: boolean;
  evidence_uri: string | null;
}

export interface Packet {
  approval_id: string;
  run_id: string;
  stage: string;
  attempt: number;
  risk_class: string | null;
  gate: GateResult | null;
  summary: string;
}

export interface InboxItem {
  run: Run;
  packet: Packet;
}

export interface LedgerEvent {
  seq: number;
  chain_seq: number;
  kind: string;
  payload: Record<string, unknown>;
  created_at: string;
  hash: string;
}

export interface AuditExport {
  run: Run;
  chain: {
    valid: boolean;
    length: number;
    head_hash: string;
    broken_at: number | null;
    reason: string | null;
  };
  anchor: LedgerEvent | null;
  events: LedgerEvent[];
}

export type DecisionKind = "approve" | "request_changes" | "send_upstream" | "reject";

export interface NewRun {
  tracker_key: string;
  project: string;
  title: string;
  workflow: string;
  started_by?: string;
  ticket: Record<string, unknown>;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { Accept: "application/json", "Content-Type": "application/json" },
  });
  if (!response.ok) {
    let detail = `The server answered ${response.status}.`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // keep the generic message
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const put = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "PUT", body: JSON.stringify(body) });
const remove = (path: string) => request<void>(path, { method: "DELETE" });
const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", ...(body === undefined ? {} : { body: JSON.stringify(body) }) });

function query(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  branding: () => request<Branding>("/branding"),
  runWorkflow: (runId: string) => request<Workflow>(`/runs/${runId}/workflow`),
  outputs: (runId: string) => request<AgentOutput[]>(`/runs/${runId}/outputs`),
  artefact: (runId: string, stage: string, attempt: number, name: string) =>
    request<{ name: string; content: string }>(`/runs/${runId}/artefacts/${stage}/${attempt}/${name}`),
  logs: (params: LogQuery) =>
    request<{ events: LogEvent[]; next_before: number | null }>(`/logs${query(params)}`),
  logKinds: () => request<string[]>("/logs/kinds"),

  workflows: () => request<Workflow[]>("/workflows"),
  saveWorkflow: (name: string, body: Omit<Workflow, "name" | "digest" | "updated_at">) =>
    put<Workflow>(`/workflows/${name}`, body),
  deleteWorkflow: (name: string) => remove(`/workflows/${name}`),

  models: () => request<Model[]>("/models"),
  saveModel: (name: string, body: ModelInput) => put<Model>(`/models/${name}`, body),
  deleteModel: (name: string) => remove(`/models/${name}`),
  testModel: (name: string, asPerson?: string) =>
    post<TestResult>(`/models/${name}/test`, asPerson ? { as_person: asPerson } : undefined),
  discoverModels: (baseUrl: string, apiKey: string, model: string) =>
    post<{ ok: boolean; models: string[]; error?: string }>("/models/discover", {
      base_url: baseUrl,
      ...(apiKey ? { api_key: apiKey } : {}),
      ...(model ? { model } : {}),
    }),
  modelKeys: (name: string) => request<ModelKey[]>(`/models/${name}/keys`),
  saveModelKey: (name: string, body: { scope: KeyScope; subject: string; label: string; api_key: string }) =>
    put<ModelKey>(`/models/${name}/keys`, body),
  deleteModelKey: (name: string, id: string) => remove(`/models/${name}/keys/${id}`),

  people: () => request<Person[]>("/people"),
  savePerson: (name: string, body: Omit<Person, "name">) =>
    put<Person>(`/people/${encodeURIComponent(name)}`, body),
  deletePerson: (name: string) => remove(`/people/${encodeURIComponent(name)}`),

  skills: () => request<Skill[]>("/skills"),
  saveSkill: (name: string, body: Omit<Skill, "name">) => put<Skill>(`/skills/${name}`, body),
  deleteSkill: (name: string) => remove(`/skills/${name}`),

  agents: () => request<Agent[]>("/agents"),
  saveAgent: (name: string, body: Omit<Agent, "name">) => put<Agent>(`/agents/${name}`, body),
  deleteAgent: (name: string) => remove(`/agents/${name}`),
  harnesses: () => request<Harness[]>("/harnesses"),

  connectors: () => request<Connector[]>("/connectors"),
  saveConnector: (name: string, body: ConnectorInput) => put<Connector>(`/connectors/${name}`, body),
  deleteConnector: (name: string) => remove(`/connectors/${name}`),
  testConnector: (name: string) => post<TestResult>(`/connectors/${name}/test`),
  ticket: (connector: string, key: string) =>
    request<Ticket>(`/connectors/${connector}/ticket${query({ key })}`),
  projects: () => request<string[]>("/projects"),
  runs: () => request<Run[]>("/runs"),
  audit: (runId: string) => request<AuditExport>(`/runs/${runId}/audit-export`),
  inbox: () => request<InboxItem[]>("/approvals"),
  startRun: (run: NewRun) => request<Run>("/runs", { method: "POST", body: JSON.stringify(run) }),
  pendingApproval: async (runId: string): Promise<Packet | null> => {
    try {
      return await request<Packet>(`/runs/${runId}/approval`);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 404) return null;
      throw cause;
    }
  },
  decide: (runId: string, approvalId: string, decision: DecisionKind, actor: string, comment: string) =>
    request<Run>(`/runs/${runId}/approval`, {
      method: "POST",
      body: JSON.stringify({ approval_id: approvalId, decision, actor, comment }),
    }),
};
