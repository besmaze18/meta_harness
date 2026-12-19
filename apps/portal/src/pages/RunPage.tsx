import { type AuditExport, type Packet, type Stage, type Workflow, api } from "../api";
import { DecisionForm } from "../components/DecisionForm";
import { StatusPill } from "../components/StatusPill";
import {
  BackIcon,
  CheckIcon,
  CrossIcon,
  DotIcon,
  DownloadIcon,
  PersonIcon,
  ShieldIcon,
} from "../components/icons";
import { TERMINAL, describe, formatClock, formatTime, label } from "../format";
import { usePolling } from "../hooks";

type StageState = "done" | "running" | "waiting" | "stopped" | "pending";

interface StageView {
  stage: Stage;
  state: StageState;
  attempts: number;
  gatePassed: boolean | null;
}

/** What each stage of the lane looks like for this run, read from its ledger. */
interface BuildResult {
  status: string;
  reason: string | null;
  branch: string | null;
  commit_sha: string | null;
  attempt: number;
  diff_stats: { files: number; insertions: number; deletions: number } | null;
}

function stageViews(workflow: Workflow, audit: AuditExport): StageView[] {
  const { run, events } = audit;
  const currentIndex = workflow.stages.findIndex((stage) => stage.id === run.current_stage);
  return workflow.stages.map((stage, index) => {
    const mine = events.filter((event) => event.payload.stage === stage.id);
    const gates = mine.filter((event) => event.kind === "gate.result");
    const lastGate = gates[gates.length - 1];
    let state: StageState = "pending";
    if (run.status === "completed" || (currentIndex >= 0 && index < currentIndex)) state = "done";
    else if (index === currentIndex) {
      if (run.status === "awaiting_approval") state = "waiting";
      else if (run.status === "running") state = "running";
      else state = "stopped";
    }
    return {
      stage,
      state,
      attempts: mine.filter((event) => event.kind === "stage.started").length,
      gatePassed: lastGate ? Boolean(lastGate.payload.passed) : null,
    };
  });
}

const STATE_TEXT: Record<StageState, string> = {
  done: "Done",
  running: "Running",
  waiting: "Waiting for a decision",
  stopped: "Stopped here",
  pending: "Not started",
};

function StageLane({ views }: { views: StageView[] }) {
  return (
    <ol className="lane" aria-label="Stages">
      {views.map(({ stage, state, attempts, gatePassed }, index) => (
        <li key={stage.id} className={`stage state-${state}`} data-stage={stage.id} data-state={state}>
          <span className="stage-marker" aria-hidden="true">
            {state === "done" ? (
              <CheckIcon size={16} />
            ) : state === "stopped" ? (
              <CrossIcon size={16} />
            ) : state === "waiting" ? (
              <PersonIcon size={16} />
            ) : state === "running" ? (
              <DotIcon size={16} />
            ) : (
              index + 1
            )}
          </span>
          <span className="stage-name">{label(stage.id)}</span>
          <span className="stage-state">{STATE_TEXT[state]}</span>
          <span className="stage-meta">
            <span className="chip">{stage.kind}</span>
            {stage.executor && (
              <span className="chip" title="The harness this stage runs on">
                {stage.executor} harness
              </span>
            )}
            {stage.gate && (
              <span className={`chip ${gatePassed === true ? "tone-good" : gatePassed === false ? "tone-bad" : ""}`}>
                {stage.gate}
                {gatePassed === true ? " passed" : gatePassed === false ? " failed" : ""}
              </span>
            )}
            {stage.approval && (
              <span className="chip" title="A person approves this stage">
                <PersonIcon size={12} /> approval
              </span>
            )}
            {attempts > 1 && <span className="chip tone-warn">attempt {attempts}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}

interface Detail {
  audit: AuditExport;
  packet: Packet | null;
}

interface Props {
  runId: string;
  workflow: Workflow | null;
  actor: string;
  onActor: (name: string) => void;
}

export function RunPage({ runId, workflow, actor, onActor }: Props) {
  const load = async (): Promise<Detail> => {
    const audit = await api.audit(runId);
    const pending =
      audit.run.status === "awaiting_approval" ? await api.pendingApproval(runId) : null;
    // The two reads are moments apart. If the run moved on in between, show no
    // packet now; the next poll brings a matching pair.
    const packet = pending && pending.stage === audit.run.current_stage ? pending : null;
    return { audit, packet };
  };
  const { data, error, refresh } = usePolling(load, 1500);

  if (error && !data) {
    return (
      <>
        <a className="back" href="#/runs">
          <BackIcon /> All runs
        </a>
        <p className="banner tone-bad" role="alert">
          This run could not be loaded: {error}
        </p>
      </>
    );
  }
  if (!data || !workflow) return <p className="card muted">Loading run…</p>;

  const { audit, packet } = data;
  const { run, chain, anchor, events } = audit;
  const views = stageViews(workflow, audit);
  const finished = TERMINAL.includes(run.status);
  // The newest sandbox job result, as the ledger recorded it.
  const build = [...events].reverse().find((event) => event.kind === "job.completed")?.payload as
    | BuildResult
    | undefined;

  return (
    <>
      <a className="back" href="#/runs">
        <BackIcon /> All runs
      </a>
      <header className="page-head">
        <div>
          <p className="eyebrow mono">
            {run.tracker_key} · {run.project}
          </p>
          <h1>{run.title ?? run.tracker_key}</h1>
          <p className="muted">
            Started {formatTime(run.created_at)} · Risk class {run.risk_class ?? "not set yet"}
          </p>
        </div>
        <StatusPill status={run.status} />
      </header>

      <section className="card" aria-labelledby="lane-title">
        <h2 id="lane-title">Lane</h2>
        <StageLane views={views} />
      </section>

      {packet && (
        <section className="card approval" aria-labelledby="approval-title" data-testid="approval">
          <h2 id="approval-title">
            <PersonIcon /> {label(packet.stage)} needs your decision
          </h2>
          <p>{packet.summary}</p>
          <dl className="facts">
            <div>
              <dt>Gate</dt>
              <dd>
                {packet.gate?.gate ?? "none"}:{" "}
                {packet.gate?.passed ? "passed" : "not passed"}
              </dd>
            </div>
            <div>
              <dt>Attempt</dt>
              <dd>{packet.attempt}</dd>
            </div>
            <div>
              <dt>Risk class</dt>
              <dd>{packet.risk_class ?? "—"}</dd>
            </div>
          </dl>
          <DecisionForm
            key={packet.approval_id}
            packet={packet}
            actor={actor}
            onActor={onActor}
            onDecided={() => void refresh()}
          />
        </section>
      )}

      {build && (
        <section className="card" aria-labelledby="build-title" data-testid="build-result">
          <h2 id="build-title">Build result</h2>
          <dl className="facts">
            <div>
              <dt>Outcome</dt>
              <dd>{label(String(build.status))}</dd>
            </div>
            {build.branch && (
              <div>
                <dt>Branch</dt>
                <dd className="mono">{String(build.branch)}</dd>
              </div>
            )}
            {build.commit_sha && (
              <div>
                <dt>Commit</dt>
                <dd className="mono">{String(build.commit_sha).slice(0, 10)}</dd>
              </div>
            )}
            {build.diff_stats && (
              <div>
                <dt>Change</dt>
                <dd>
                  {build.diff_stats.files} files, +{build.diff_stats.insertions} −
                  {build.diff_stats.deletions}
                </dd>
              </div>
            )}
            <div>
              <dt>Attempt</dt>
              <dd>{String(build.attempt)}</dd>
            </div>
          </dl>
          {build.reason && <p className="muted">{String(build.reason)}</p>}
          <p className="muted">
            The runner cloned the repository, ran the harness and the checks in a sandbox, and kept
            their output as evidence.
          </p>
        </section>
      )}

      {run.status === "error" && (
        <p className="banner tone-bad" role="alert">
          The orchestrator hit an error on this run. It retries when the service restarts.
        </p>
      )}

      <div className="split">
        <section className="card" aria-labelledby="activity-title">
          <h2 id="activity-title">Activity</h2>
          <ol className="activity" data-testid="activity">
            {[...events].reverse().map((event) => {
              const { text, tone } = describe(event);
              return (
                <li key={event.seq} className={`tone-${tone}`}>
                  <span className="activity-dot" aria-hidden="true" />
                  <span className="activity-text">{text}</span>
                  <time className="muted mono" dateTime={event.created_at}>
                    {formatClock(event.created_at)}
                  </time>
                </li>
              );
            })}
          </ol>
        </section>

        <section className="card" aria-labelledby="ledger-title" data-testid="ledger">
          <h2 id="ledger-title">
            <ShieldIcon /> Ledger
          </h2>
          <p className={`banner ${chain.valid ? "tone-good" : "tone-bad"}`} role="status">
            {chain.valid
              ? `Chain intact: ${chain.length} events verified.`
              : `Chain broken at event ${chain.broken_at ?? "?"}: ${chain.reason ?? ""}`}
          </p>
          <dl className="facts stacked">
            <div>
              <dt>Last hash</dt>
              <dd className="mono" title={chain.head_hash}>
                {chain.head_hash.slice(0, 16)}…
              </dd>
            </div>
            <div>
              <dt>Anchored</dt>
              <dd>
                {anchor
                  ? `Yes, sealed at ${formatClock(anchor.created_at)}`
                  : finished
                    ? "No"
                    : "When the run ends"}
              </dd>
            </div>
          </dl>
          <a className="btn" href={`/api/runs/${run.id}/audit-export`} download={`audit-${run.tracker_key}.json`}>
            <DownloadIcon /> Download audit export
          </a>
        </section>
      </div>
    </>
  );
}
