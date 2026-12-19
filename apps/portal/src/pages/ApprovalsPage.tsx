import { type InboxItem } from "../api";
import { DecisionForm } from "../components/DecisionForm";
import { formatTime, label } from "../format";

interface Props {
  inbox: InboxItem[] | null;
  error: string | null;
  actor: string;
  onActor: (name: string) => void;
  onDecided: () => void;
}

export function ApprovalsPage({ inbox, error, actor, onActor, onDecided }: Props) {
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Approvals</h1>
          <p className="muted">Runs that are paused until a person decides.</p>
        </div>
      </header>

      {error && (
        <p className="banner tone-bad" role="alert">
          The inbox could not be loaded: {error}
        </p>
      )}
      {inbox === null && !error && <p className="card muted">Loading approvals…</p>}
      {inbox !== null && inbox.length === 0 && (
        <div className="card empty">
          <h2>Nothing is waiting on you</h2>
          <p className="muted">When a run reaches an approval, it appears here.</p>
        </div>
      )}

      <ul className="inbox">
        {inbox?.map(({ run, packet }) => (
          <li key={packet.approval_id + run.id} className="card approval" data-run-id={run.id}>
            <div className="inbox-head">
              <div>
                <p className="context">
                  {run.tracker_key}, {run.project}
                </p>
                <h2>
                  <a href={`#/runs/${run.id}`}>{run.title ?? run.tracker_key}</a>
                </h2>
                <p className="muted">
                  {label(packet.stage)}, attempt {packet.attempt}. Gate {packet.gate?.gate ?? "none"}{" "}
                  {packet.gate?.passed ? "passed" : "not passed"}. Risk class{" "}
                  {packet.risk_class ?? "not set"}. Started {formatTime(run.created_at)}.
                </p>
              </div>
              <a className="btn" href={`#/runs/${run.id}`}>
                Open run
              </a>
            </div>
            <DecisionForm
              packet={packet}
              actor={actor}
              onActor={onActor}
              onDecided={onDecided}
              compact
            />
          </li>
        ))}
      </ul>
    </>
  );
}
