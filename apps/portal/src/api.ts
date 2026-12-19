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
  created_at: string;
}

export interface Stage {
  id: string;
  kind: string;
  gate: string | null;
  executor: string | null;
  approval: "always" | { risk_classes: string[] } | null;
}

export interface Workflow {
  name: string;
  stages: Stage[];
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
  return (await response.json()) as T;
}

export const api = {
  branding: () => request<Branding>("/branding"),
  workflow: () => request<Workflow>("/workflow"),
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
