import type { LedgerEvent, RunStatus } from "./api";

export function label(value: string): string {
  const words = value.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function formatClock(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export const TERMINAL: RunStatus[] = ["completed", "rejected", "failed"];

export const DECISION_LABEL: Record<string, string> = {
  approve: "Approved",
  request_changes: "Changes requested",
  send_upstream: "Sent upstream",
  reject: "Rejected",
};

export type Tone = "neutral" | "good" | "warn" | "bad" | "wait";

export function statusTone(status: RunStatus): Tone {
  switch (status) {
    case "completed":
      return "good";
    case "awaiting_approval":
      return "wait";
    case "rejected":
    case "failed":
    case "error":
      return "bad";
    default:
      return "neutral";
  }
}

/** One ledger event as a sentence a person can read. */
export function describe(event: LedgerEvent): { text: string; tone: Tone } {
  const p = event.payload as Record<string, string | number | boolean | null | undefined>;
  const stage = typeof p.stage === "string" ? label(p.stage) : "";
  switch (event.kind) {
    case "run.created":
      return { text: `Run created for ${String(p.tracker_key)}`, tone: "neutral" };
    case "workflow.started":
      return { text: `Workflow "${String(p.workflow)}" started`, tone: "neutral" };
    case "run.risk_classified":
      return { text: `Risk class set to ${String(p.risk_class)}`, tone: "neutral" };
    case "stage.started":
      return {
        text:
          `${stage} started` +
          (Number(p.attempt) > 1 ? ` (attempt ${String(p.attempt)})` : "") +
          (p.feedback ? `, with feedback: "${String(p.feedback)}"` : ""),
        tone: "neutral",
      };
    case "stage.completed":
      return { text: `${stage} finished its work`, tone: "neutral" };
    case "gate.result":
      return {
        text: `${stage} gate${p.gate ? ` ${String(p.gate)}` : ""} ${p.passed ? "passed" : "failed"}`,
        tone: p.passed ? "good" : "bad",
      };
    case "approval.requested":
      return { text: `${stage} is waiting for a decision`, tone: "wait" };
    case "approval.decided":
      return {
        text:
          `${stage}: ${DECISION_LABEL[String(p.decision)] ?? String(p.decision)} by ${String(p.actor)}` +
          (p.comment ? `. "${String(p.comment)}"` : ""),
        tone: p.decision === "approve" ? "good" : p.decision === "reject" ? "bad" : "warn",
      };
    case "job.submitted":
      return { text: `${stage} handed to a sandbox on branch ${String(p.branch)}`, tone: "neutral" };
    case "job.completed":
      if (p.status === "passed") {
        return {
          text: `${stage} sandbox finished: commit ${String(p.commit_sha).slice(0, 7)} on ${String(p.branch)}`,
          tone: "good",
        };
      }
      return {
        text: `${stage} sandbox ended ${label(String(p.status)).toLowerCase()}: ${String(p.reason)}`,
        tone: p.status === "error" ? "warn" : "bad",
      };
    case "side_effect.sent":
      return { text: `Branch ${String(p.target)} pushed`, tone: "neutral" };
    case "model.call":
      if (p.error) {
        return { text: `${stage}: ${String(p.agent)} got no answer. ${String(p.error)}`, tone: "bad" };
      }
      return {
        text: `${stage}: ${String(p.agent)} answered on ${String(p.answered_model)} in ${(Number(p.latency_ms) / 1000).toFixed(1)}s${
          p.key_scope && p.key_scope !== "shared" ? `, on the key for ${String(p.key_scope).replace(":", " ")}` : ""
        }`,
        tone: p.model_matches === false ? "bad" : "good",
      };
    case "catalog.changed":
      return { text: `${label(String(p.type))} "${String(p.name)}" ${String(p.action)}`, tone: "neutral" };
    case "run.anchored":
      return { text: "Ledger sealed", tone: "neutral" };
    case "run.status_changed":
      return {
        text: `Status changed to ${label(String(p.to)).toLowerCase()}`,
        tone: p.to === "completed" ? "good" : p.to === "error" || p.to === "rejected" ? "bad" : "neutral",
      };
    default:
      return { text: event.kind, tone: "neutral" };
  }
}
