import { useState } from "react";
import { type Run, type Workflow, api } from "../api";
import { StartRunDialog } from "../components/StartRunDialog";
import { StatusPill } from "../components/StatusPill";
import { stageName } from "../components/Lane";
import { PlayIcon } from "../components/icons";
import { TERMINAL, formatTime } from "../format";
import { navigate, useLoaded, usePolling } from "../hooks";

type Filter = "all" | "waiting" | "running" | "finished";

const FILTERS: { id: Filter; text: string; match: (run: Run) => boolean }[] = [
  { id: "all", text: "All", match: () => true },
  { id: "waiting", text: "Waiting on a person", match: (run) => run.status === "awaiting_approval" },
  { id: "running", text: "Running", match: (run) => run.status === "running" },
  { id: "finished", text: "Finished", match: (run) => TERMINAL.includes(run.status) },
];

/** Where a run is on its workflow, as dots along a line. */
function Progress({ run, workflow }: { run: Run; workflow: Workflow | undefined }) {
  if (!workflow) return <span className="muted">{run.current_stage ?? ""}</span>;
  const here = workflow.stages.findIndex((stage) => stage.id === run.current_stage);
  const current = workflow.stages[here];
  const tone =
    run.status === "awaiting_approval" ? "wait" : run.status === "running" ? "" : "stop";
  return (
    <span className="actions">
      <span className="progress" aria-hidden="true">
        {workflow.stages.map((stage, index) => (
          <i
            key={stage.id}
            className={
              run.status === "completed" || (here >= 0 && index < here)
                ? "done"
                : index === here
                  ? `here ${tone}`
                  : ""
            }
          />
        ))}
      </span>
      <span>{run.status === "completed" ? "All stages" : current ? stageName(current) : ""}</span>
    </span>
  );
}

export function RunsPage() {
  const { data: runs, error } = usePolling(api.runs, 3000);
  const workflows = useLoaded(api.workflows);
  const [starting, setStarting] = useState(false);
  const [filter, setFilter] = useState<Filter>("all");

  const active = FILTERS.find((entry) => entry.id === filter) ?? FILTERS[0]!;
  const shown = runs?.filter(active.match) ?? [];
  const workflowOf = (run: Run) => workflows.data?.find((entry) => entry.name === run.workflow);

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Runs</h1>
          <p className="muted">
            A run takes one ticket through a workflow, stage by stage, and stops wherever a person
            must decide.
          </p>
        </div>
        <button type="button" className="btn primary" onClick={() => setStarting(true)}>
          <PlayIcon /> Start a run
        </button>
      </header>

      {error && (
        <p className="banner tone-bad" role="alert">
          The run list could not be loaded: {error}
        </p>
      )}
      {runs === null && !error && <p className="card muted">Loading runs…</p>}

      {runs !== null && runs.length === 0 && (
        <div className="card empty">
          <h2>No runs yet</h2>
          <p className="muted">
            Start one to watch a ticket move through its workflow. The agents on each stage do the
            work and you approve the handovers.
          </p>
          <button type="button" className="btn primary" onClick={() => setStarting(true)}>
            <PlayIcon /> Start your first run
          </button>
        </div>
      )}

      {runs !== null && runs.length > 0 && (
        <div className="card flush">
          <div className="tabs" role="tablist" aria-label="Filter runs" style={{ padding: "0 8px" }}>
            {FILTERS.map((entry) => (
              <button
                key={entry.id}
                type="button"
                role="tab"
                aria-selected={filter === entry.id}
                onClick={() => setFilter(entry.id)}
              >
                {entry.text} <span className="count">{runs.filter(entry.match).length}</span>
              </button>
            ))}
          </div>
          <div className="table-wrap">
            <table data-testid="runs-table">
              <thead>
                <tr>
                  <th scope="col">Ticket</th>
                  <th scope="col">Workflow</th>
                  <th scope="col">Progress</th>
                  <th scope="col">Status</th>
                  <th scope="col">Started</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((run) => (
                  <tr
                    key={run.id}
                    data-run-id={run.id}
                    className="row-link"
                    onClick={() => navigate(`/runs/${run.id}`)}
                  >
                    <td>
                      <a
                        className="key"
                        href={`#/runs/${run.id}`}
                        onClick={(event) => event.stopPropagation()}
                      >
                        {run.tracker_key}
                      </a>
                      <div className="muted">{run.title ?? "Untitled"}</div>
                    </td>
                    <td>
                      {workflowOf(run)?.title ?? run.workflow ?? ""}
                      <div className="muted">
                        {run.project}
                        {run.risk_class ? `, risk ${run.risk_class}` : ""}
                      </div>
                    </td>
                    <td>
                      <Progress run={run} workflow={workflowOf(run)} />
                    </td>
                    <td>
                      <StatusPill status={run.status} />
                    </td>
                    <td className="muted fit">{formatTime(run.created_at)}</td>
                  </tr>
                ))}
                {shown.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted">
                      No runs match this filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <StartRunDialog open={starting} onClose={() => setStarting(false)} />
    </>
  );
}
