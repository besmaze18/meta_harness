import { useState } from "react";
import { api } from "../api";
import { StartRunDialog } from "../components/StartRunDialog";
import { StatusPill } from "../components/StatusPill";
import { PlayIcon } from "../components/icons";
import { formatTime, label } from "../format";
import { navigate, usePolling } from "../hooks";

export function RunsPage() {
  const { data: runs, error } = usePolling(api.runs, 3000);
  const [starting, setStarting] = useState(false);

  const counts = {
    waiting: runs?.filter((run) => run.status === "awaiting_approval").length ?? 0,
    running: runs?.filter((run) => run.status === "running").length ?? 0,
    completed: runs?.filter((run) => run.status === "completed").length ?? 0,
  };

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Runs</h1>
          <p className="muted">Each run takes one ticket through the lane, gate by gate.</p>
        </div>
        <button type="button" className="btn primary" onClick={() => setStarting(true)}>
          <PlayIcon /> Start a run
        </button>
      </header>

      <section className="stats" aria-label="Summary">
        <div className="stat">
          <span className="stat-value">{counts.waiting}</span>
          <span className="stat-label">Waiting on a person</span>
        </div>
        <div className="stat">
          <span className="stat-value">{counts.running}</span>
          <span className="stat-label">Running</span>
        </div>
        <div className="stat">
          <span className="stat-value">{counts.completed}</span>
          <span className="stat-label">Completed</span>
        </div>
        <div className="stat">
          <span className="stat-value">{runs?.length ?? 0}</span>
          <span className="stat-label">All runs</span>
        </div>
      </section>

      {error && (
        <p className="banner tone-bad" role="alert">
          The run list could not be loaded: {error}
        </p>
      )}
      {runs === null && !error && <p className="card muted">Loading runs…</p>}

      {runs !== null && runs.length === 0 && (
        <div className="card empty">
          <h2>No runs yet</h2>
          <p className="muted">Start one to see it move through intake, intent, spec and build.</p>
          <button type="button" className="btn primary" onClick={() => setStarting(true)}>
            <PlayIcon /> Start your first run
          </button>
        </div>
      )}

      {runs !== null && runs.length > 0 && (
        <div className="card table-wrap">
          <table data-testid="runs-table">
            <thead>
              <tr>
                <th scope="col">Ticket</th>
                <th scope="col">Title</th>
                <th scope="col">Project</th>
                <th scope="col">Risk</th>
                <th scope="col">Stage</th>
                <th scope="col">Status</th>
                <th scope="col">Started</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr
                  key={run.id}
                  data-run-id={run.id}
                  className="row-link"
                  onClick={() => navigate(`/runs/${run.id}`)}
                >
                  <td className="mono">
                    <a href={`#/runs/${run.id}`} onClick={(event) => event.stopPropagation()}>
                      {run.tracker_key}
                    </a>
                  </td>
                  <td>{run.title ?? "—"}</td>
                  <td>{run.project}</td>
                  <td>{run.risk_class ?? "—"}</td>
                  <td>{run.current_stage ? label(run.current_stage) : "—"}</td>
                  <td>
                    <StatusPill status={run.status} />
                  </td>
                  <td className="muted">{formatTime(run.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <StartRunDialog open={starting} onClose={() => setStarting(false)} />
    </>
  );
}
