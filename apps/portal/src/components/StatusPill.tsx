import type { RunStatus } from "../api";
import { label, statusTone } from "../format";

export function StatusPill({ status }: { status: RunStatus }) {
  return (
    <span className={`pill tone-${statusTone(status)}`} data-status={status}>
      {status === "running" && <span className="pulse" aria-hidden="true" />}
      {label(status)}
    </span>
  );
}
