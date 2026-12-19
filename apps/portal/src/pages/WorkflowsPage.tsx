import { useState } from "react";
import { api } from "../api";
import { MiniLane } from "../components/Lane";
import { StartRunDialog } from "../components/StartRunDialog";
import { EditIcon, PlayIcon, PlusIcon } from "../components/icons";
import { useLoaded } from "../hooks";

export function WorkflowsPage() {
  const { data: workflows, error } = useLoaded(api.workflows);
  const [starting, setStarting] = useState<string | null>(null);

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Workflows</h1>
          <p className="muted">
            A workflow is the line a ticket travels: stages in order, each done by an agent, with
            gates that check the result and approvals where a person decides.
          </p>
        </div>
        <a className="btn primary" href="#/workflows/new">
          <PlusIcon /> New workflow
        </a>
      </header>

      {error && (
        <p className="banner tone-bad" role="alert">
          The workflows could not be loaded: {error}
        </p>
      )}
      {workflows === null && !error && <p className="card muted">Loading workflows…</p>}

      {workflows !== null && (
        <div className="card flush">
          <ul className="rows" data-testid="workflow-list">
            {workflows.map((workflow) => (
              <li key={workflow.name} data-workflow={workflow.name}>
                <div className="row-head">
                  <div>
                    <h2>
                      <a href={`#/workflows/${workflow.name}`}>{workflow.title ?? workflow.name}</a>
                    </h2>
                    <p className="muted">{workflow.description}</p>
                  </div>
                  <div className="actions">
                    <a className="btn small quiet" href={`#/workflows/new?copy=${workflow.name}`}>
                      Duplicate
                    </a>
                    <a className="btn small" href={`#/workflows/${workflow.name}`}>
                      <EditIcon size={15} /> Edit
                    </a>
                    <button
                      type="button"
                      className="btn small"
                      onClick={() => setStarting(workflow.name)}
                    >
                      <PlayIcon size={15} /> Start a run
                    </button>
                  </div>
                </div>
                <MiniLane stages={workflow.stages} />
              </li>
            ))}
            {workflows.length === 0 && (
              <li>
                <p className="muted">No workflows yet. Create the first one.</p>
              </li>
            )}
          </ul>
        </div>
      )}

      {starting && (
        <StartRunDialog key={starting} open workflow={starting} onClose={() => setStarting(null)} />
      )}
    </>
  );
}
