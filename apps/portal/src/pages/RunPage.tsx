import { useState } from "react";
import { type AgentOutput, type AuditExport, type Packet, type Workflow, api } from "../api";
import { DecisionForm } from "../components/DecisionForm";
import { RunLane, type StageState, type StageView, stageName } from "../components/Lane";
import { StatusPill } from "../components/StatusPill";
import { BackIcon, DownloadIcon, LogsIcon, PersonIcon, ShieldIcon } from "../components/icons";
import { TERMINAL, describe, formatClock, formatTime, label } from "../format";
import { errorText, useLoaded, usePolling } from "../hooks";

interface BuildResult {
  stage?: string;
  status: string;
  reason: string | null;
  branch: string | null;
  commit_sha: string | null;
  attempt: number;
  diff_stats: { files: number; insertions: number; deletions: number } | null;
}

/** What each stage of the workflow looks like for this run, read from its ledger. */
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

/** Evidence the runner captured for one sandbox job, fetched when asked for. */
function Evidence({ runId, stage, attempt }: { runId: string; stage: string; attempt: number }) {
  const [shown, setShown] = useState<{ name: string; content: string } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  async function show(name: string) {
    setProblem(null);
    try {
      const file = await api.artefact(runId, stage, attempt, name);
      let content = file.content;
      try {
        content = JSON.stringify(JSON.parse(file.content), null, 2);
      } catch {
        // Not one JSON document (a transcript is one per line): show it as it is.
      }
      setShown({ name, content });
    } catch (cause) {
      setProblem(errorText(cause));
    }
  }

  return (
    <>
      <div className="actions">
        <button type="button" className="btn small" onClick={() => void show("evidence.json")}>
          Show evidence
        </button>
        <button type="button" className="btn small" onClick={() => void show("transcript.jsonl")}>
          Show transcript
        </button>
        {shown && (
          <button type="button" className="btn small quiet" onClick={() => setShown(null)}>
            Hide
          </button>
        )}
      </div>
      {problem && (
        <p className="result bad" role="alert">
          That file could not be read: {problem}
        </p>
      )}
      {shown && (
        <pre className="json" data-testid="evidence" tabIndex={0} aria-label={shown.name}>
          {shown.content}
        </pre>
      )}
    </>
  );
}

/** "group:payments" as words. The key itself is never sent to the browser. */
function keyText(scope: string | undefined): string {
  if (!scope || scope === "shared") return "Shared key";
  const [kind, ...rest] = scope.split(":");
  return `Key for ${kind} ${rest.join(":")}`;
}

interface OutputProps {
  output: AgentOutput;
  workflow: Workflow;
  agentTitle: (name: string) => string;
}

function Output({ output, workflow, agentTitle }: OutputProps) {
  const stage = workflow.stages.find((entry) => entry.id === output.stage);
  const mismatch = !output.error && output.answered_model !== output.assigned_model;
  return (
    <details className="work" data-testid="agent-output">
      <summary>
        <span className="grow">
          {stage ? stageName(stage) : label(output.stage)}, attempt {output.attempt}
        </span>
        <span className="chip">{agentTitle(output.agent)}</span>
        <span className={`chip ${output.error ? "tone-bad" : ""}`}>
          {output.error ? "no answer" : output.answered_model}
        </span>
        <span className="when">{(output.latency_ms / 1000).toFixed(1)}s</span>
      </summary>
      <div className="body">
        {output.error ? (
          <p className="banner tone-bad">{output.error}</p>
        ) : (
          <pre className="prose">{output.output}</pre>
        )}
        {mismatch && (
          <p className="banner tone-bad">
            Assigned {output.assigned_model} but {output.answered_model} answered, so the gate
            failed this attempt.
          </p>
        )}
        <dl className="facts">
          <div>
            <dt>Assigned model</dt>
            <dd>{output.assigned_model}</dd>
          </div>
          <div>
            <dt>Provider</dt>
            <dd>{label(output.provider)}</dd>
          </div>
          <div>
            <dt>Key used</dt>
            <dd>{keyText(output.key_scope)}</dd>
          </div>
          <div>
            <dt>Tokens in, out</dt>
            <dd>
              {output.usage.input_tokens ?? "not reported"}, {output.usage.output_tokens ?? "not reported"}
            </dd>
          </div>
        </dl>
        <details>
          <summary className="muted">What the agent was sent</summary>
          <pre className="json">{`${output.system_prompt}\n\n${output.prompt}`}</pre>
        </details>
      </div>
    </details>
  );
}

interface Detail {
  audit: AuditExport;
  packet: Packet | null;
  workflow: Workflow;
  outputs: AgentOutput[];
}

interface Props {
  runId: string;
  actor: string;
  onActor: (name: string) => void;
}

export function RunPage({ runId, actor, onActor }: Props) {
  const load = async (): Promise<Detail> => {
    const [audit, workflow, outputs] = await Promise.all([
      api.audit(runId),
      api.runWorkflow(runId),
      api.outputs(runId),
    ]);
    const pending =
      audit.run.status === "awaiting_approval" ? await api.pendingApproval(runId) : null;
    // The two reads are moments apart. If the run moved on in between, show no
    // packet now; the next poll brings a matching pair.
    const packet = pending && pending.stage === audit.run.current_stage ? pending : null;
    return { audit, packet, workflow, outputs };
  };
  const { data, error, refresh } = usePolling(load, 1500);
  const agents = useLoaded(api.agents);
  const agentTitle = (name: string) =>
    agents.data?.find((entry) => entry.name === name)?.title ?? name;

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
  if (!data) return <p className="card muted">Loading run…</p>;

  const { audit, packet, workflow, outputs } = data;
  const { run, chain, anchor, events } = audit;
  const views = stageViews(workflow, audit);
  const finished = TERMINAL.includes(run.status);
  const jobs = events
    .filter((event) => event.kind === "job.completed")
    .map((event) => event.payload as unknown as BuildResult);
  // The newest sandbox job result, as the ledger recorded it.
  const build = jobs[jobs.length - 1];

  return (
    <>
      <a className="back" href="#/runs">
        <BackIcon /> All runs
      </a>
      <header className="page-head">
        <div>
          <p className="context">
            {run.tracker_key}, {run.project}
          </p>
          <h1>{run.title ?? run.tracker_key}</h1>
          <p className="muted">
            {workflow.title ?? workflow.name} workflow. Started {formatTime(run.created_at)}. Risk
            class {run.risk_class ?? "not set yet"}.
            {run.started_by ? ` Started by ${run.started_by}.` : ""}
          </p>
        </div>
        <div className="head-actions">
          <a className="btn" href={`#/logs?run=${run.id}`}>
            <LogsIcon /> Open in logs
          </a>
          <StatusPill status={run.status} />
        </div>
      </header>

      <section className="card" aria-labelledby="lane-title">
        <h2 id="lane-title" className="sr-only">
          Stages
        </h2>
        <RunLane views={views} agentTitle={agentTitle} />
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
              <dd>{packet.risk_class ?? "Not set"}</dd>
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
                <dd className="code">{String(build.branch)}</dd>
              </div>
            )}
            {build.commit_sha && (
              <div>
                <dt>Commit</dt>
                <dd className="code">{String(build.commit_sha).slice(0, 10)}</dd>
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
          <Evidence runId={run.id} stage={build.stage ?? "build"} attempt={build.attempt} />
        </section>
      )}

      {outputs.length > 0 && (
        <section className="card" aria-labelledby="work-title" data-testid="agent-work">
          <h2 id="work-title">What the agents produced</h2>
          {outputs.map((output) => (
            <Output
              key={`${output.stage}-${output.attempt}`}
              output={output}
              workflow={workflow}
              agentTitle={agentTitle}
            />
          ))}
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
                  <time dateTime={event.created_at}>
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
              <dd className="code" title={chain.head_hash}>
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
