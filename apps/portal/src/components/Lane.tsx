import type { Stage } from "../api";
import { label } from "../format";
import { CheckIcon, CrossIcon, DotIcon, PersonIcon, PlusIcon } from "./icons";

export type StageState = "done" | "running" | "waiting" | "stopped" | "pending";

export interface StageView {
  stage: Stage;
  state: StageState;
  attempts: number;
  gatePassed: boolean | null;
}

export const stageName = (stage: Stage) => stage.name || label(stage.id);

const STATE_TEXT: Record<StageState, string> = {
  done: "Done",
  running: "Running",
  waiting: "Waiting for a decision",
  stopped: "Stopped here",
  pending: "Not started",
};

const KIND_TEXT: Record<Stage["kind"], string> = {
  agent: "Agent",
  judge: "Judge",
  tool: "Tool",
  rule: "Rule",
};

/** Who or what does a stage's work, in a few words. */
export function worker(stage: Stage, agentTitle?: (name: string) => string): string {
  if (stage.agent) return agentTitle ? agentTitle(stage.agent) : stage.agent;
  if (stage.executor?.kind === "harness") return `${stage.executor.harness} harness`;
  return KIND_TEXT[stage.kind];
}

function Marks({ stage, gatePassed }: { stage: Stage; gatePassed?: boolean | null }) {
  if (!stage.gate && !stage.approval) return null;
  return (
    <span className="track-marks" aria-hidden="true">
      {stage.gate && (
        <span className={`mark-gate ${gatePassed === true ? "passed" : gatePassed === false ? "failed" : ""}`} />
      )}
      {stage.approval && (
        <span className="mark-person">
          <PersonIcon size={12} />
        </span>
      )}
    </span>
  );
}

/** A run's progress along its workflow. */
interface RunLaneProps {
  views: StageView[];
  agentTitle?: (name: string) => string;
}

export function RunLane({ views, agentTitle }: RunLaneProps) {
  return (
    <ol className="lane" aria-label="Stages">
      {views.map(({ stage, state, attempts, gatePassed }, index) => (
        <li key={stage.id} className={`stage state-${state}`} data-stage={stage.id} data-state={state}>
          <span className="stage-marker" aria-hidden="true">
            {state === "done" ? (
              <CheckIcon size={15} />
            ) : state === "stopped" ? (
              <CrossIcon size={15} />
            ) : state === "waiting" ? (
              <PersonIcon size={15} />
            ) : state === "running" ? (
              <DotIcon size={15} />
            ) : (
              index + 1
            )}
          </span>
          <Marks stage={stage} gatePassed={gatePassed} />
          <span className="stage-name">{stageName(stage)}</span>
          <span className="stage-state">{STATE_TEXT[state]}</span>
          <span className="stage-meta">
            <span className="chip">{worker(stage, agentTitle)}</span>
            {stage.gate && (
              <span
                className={`chip ${gatePassed === true ? "tone-good" : gatePassed === false ? "tone-bad" : ""}`}
              >
                {stage.gate}
                {gatePassed === true ? " passed" : gatePassed === false ? " failed" : ""}
              </span>
            )}
            {attempts > 1 && <span className="chip tone-warn">attempt {attempts}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}

/** A workflow drawn small, for lists. */
export function MiniLane({ stages }: { stages: Stage[] }) {
  return (
    <ol className="lane plan mini" aria-label="Stages">
      {stages.map((stage) => (
        <li key={stage.id} className="stage">
          <span className="stage-marker" aria-hidden="true" />
          <span className="stage-name">{stageName(stage)}</span>
        </li>
      ))}
    </ol>
  );
}

interface PlanProps {
  stages: Stage[];
  selected: number;
  onSelect: (index: number) => void;
  onInsertAfter: (index: number) => void;
  agentTitle: (name: string) => string;
}

/** The workflow as an editable line of stops. */
export function PlanLane({ stages, selected, onSelect, onInsertAfter, agentTitle }: PlanProps) {
  return (
    <ol className="lane plan" aria-label="Stages">
      {stages.map((stage, index) => (
        <li
          key={index}
          className={`stage ${index === selected ? "selected" : ""}`}
          data-stage={stage.id}
        >
          <span className="stage-marker" aria-hidden="true">
            {index + 1}
          </span>
          <Marks stage={stage} />
          <button
            type="button"
            className="stage-pick"
            aria-pressed={index === selected}
            onClick={() => onSelect(index)}
          >
            <span className="stage-name">{stageName(stage) || "Untitled"}</span>
            <span className="stage-state">{worker(stage, agentTitle)}</span>
            <span className="stage-meta">
              {stage.gate && <span className="chip">gate {stage.gate}</span>}
              {stage.approval && (
                <span className="chip">
                  {stage.approval === "always"
                    ? "approval"
                    : `approval for ${stage.approval.risk_classes.join(", ")}`}
                </span>
              )}
            </span>
            {(stage.gate || stage.approval) && <span className="returns">can run again</span>}
          </button>
          <button
            type="button"
            className="stage-insert"
            aria-label={`Add a stage after ${stageName(stage)}`}
            title="Add a stage here"
            onClick={() => onInsertAfter(index)}
          >
            <PlusIcon size={13} />
          </button>
        </li>
      ))}
    </ol>
  );
}
