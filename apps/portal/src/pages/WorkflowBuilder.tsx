import { useEffect, useState } from "react";
import { type Agent, type Approval, type Harness, type Stage, api } from "../api";
import { PlanLane, stageName } from "../components/Lane";
import { BackIcon, LeftIcon, PersonIcon, RightIcon, TrashIcon } from "../components/icons";
import { errorText, navigate, slug } from "../hooks";

interface Draft {
  title: string;
  description: string;
  stages: Stage[];
}

const STARTER: Draft = {
  title: "",
  description: "",
  stages: [
    { id: "intake", name: "Intake", kind: "rule" },
    { id: "work", name: "Work", kind: "agent", gate: "G1", approval: "always" },
  ],
};

const KINDS: { id: Stage["kind"]; text: string; help: string }[] = [
  { id: "agent", text: "Agent", help: "An agent from your catalogue does the work." },
  { id: "judge", text: "Judge", help: "An agent that reviews what an earlier stage produced." },
  { id: "tool", text: "Tool", help: "A fixed step with no model. It passes straight through for now." },
  { id: "rule", text: "Rule", help: "A check written as code. It passes straight through for now." },
];

const stageId = (text: string) => slug(text).replaceAll("-", "_");

interface Props {
  name: string;
  copyOf: string | null;
  justSaved: boolean;
}

export function WorkflowBuilder({ name, copyOf, justSaved }: Props) {
  const isNew = name === "new";
  const [draft, setDraft] = useState<Draft | null>(isNew && !copyOf ? STARTER : null);
  const [selected, setSelected] = useState(isNew && !copyOf ? 1 : 0);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [harnesses, setHarnesses] = useState<Harness[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(justSaved);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.agents().then(setAgents).catch(() => undefined);
    api.harnesses().then(setHarnesses).catch(() => undefined);
    const source = isNew ? copyOf : name;
    if (!source) return;
    api
      .workflows()
      .then((list) => {
        const found = list.find((entry) => entry.name === source);
        if (!found) {
          setProblem(`There is no workflow named ${source}.`);
          return;
        }
        setDraft({
          title: isNew ? `${found.title ?? found.name} copy` : (found.title ?? found.name),
          description: found.description ?? "",
          stages: found.stages,
        });
      })
      .catch((cause: unknown) => setProblem(errorText(cause)));
  }, [name, copyOf, isNew]);

  if (!draft) {
    return (
      <>
        <a className="back" href="#/workflows">
          <BackIcon /> All workflows
        </a>
        {problem ? (
          <p className="banner tone-bad" role="alert">
            {problem}
          </p>
        ) : (
          <p className="card muted">Loading workflow…</p>
        )}
      </>
    );
  }

  const stage = draft.stages[selected];
  const agentTitle = (agentName: string) =>
    agents.find((entry) => entry.name === agentName)?.title ?? agentName;

  function change(next: Partial<Draft>) {
    setDraft((current) => (current ? { ...current, ...next } : current));
    setSaved(false);
  }

  function changeStage(patch: Partial<Stage>) {
    change({
      stages: draft!.stages.map((entry, index) => {
        if (index !== selected) return entry;
        const next = { ...entry, ...patch };
        // Drop cleared settings, so the saved definition holds only what is set.
        for (const key of Object.keys(next) as (keyof Stage)[]) {
          if (next[key] === undefined || next[key] === "") delete next[key];
        }
        return next;
      }),
    });
  }

  function insertAfter(index: number) {
    const taken = new Set(draft!.stages.map((entry) => entry.id));
    let number = draft!.stages.length + 1;
    while (taken.has(`stage_${number}`)) number += 1;
    const fresh: Stage = { id: `stage_${number}`, name: `Stage ${number}`, kind: "agent", gate: `G${number}` };
    const stages = [...draft!.stages];
    stages.splice(index + 1, 0, fresh);
    change({ stages });
    setSelected(index + 1);
  }

  function move(by: number) {
    const target = selected + by;
    if (target < 0 || target >= draft!.stages.length) return;
    const stages = [...draft!.stages];
    [stages[selected], stages[target]] = [stages[target]!, stages[selected]!];
    change({ stages });
    setSelected(target);
  }

  function removeStage() {
    if (draft!.stages.length === 1) return;
    change({ stages: draft!.stages.filter((_, index) => index !== selected) });
    setSelected(Math.max(0, selected - 1));
  }

  async function save() {
    const target = isNew ? slug(draft!.title) : name;
    if (!draft!.title.trim() || !target) {
      setProblem("Give the workflow a name before saving.");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      await api.saveWorkflow(target, {
        title: draft!.title.trim(),
        description: draft!.description.trim(),
        stages: draft!.stages,
      });
      setSaved(true);
      if (isNew) navigate(`/workflows/${target}?saved=1`);
    } catch (cause) {
      setProblem(errorText(cause));
    } finally {
      setBusy(false);
    }
  }

  async function removeWorkflow() {
    setBusy(true);
    try {
      await api.deleteWorkflow(name);
      navigate("/workflows");
    } catch (cause) {
      setProblem(errorText(cause));
      setBusy(false);
    }
  }

  const approvalMode = !stage?.approval ? "none" : stage.approval === "always" ? "always" : "risk";
  const setApproval = (mode: string) => {
    const value: Approval | undefined =
      mode === "always" ? "always" : mode === "risk" ? { risk_classes: ["R2"] } : undefined;
    changeStage({ approval: value });
  };
  const harnessValue = stage?.executor?.kind === "harness" ? (stage.executor.harness ?? "") : "";

  return (
    <>
      <a className="back" href="#/workflows">
        <BackIcon /> All workflows
      </a>
      <header className="page-head">
        <div style={{ flex: 1, minWidth: 280, maxWidth: 620, display: "grid", gap: 8 }}>
          <div className="field">
            <label htmlFor="wf-title">Workflow name</label>
            <input
              id="wf-title"
              value={draft.title}
              placeholder="For example: Data pipeline change"
              onChange={(event) => change({ title: event.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="wf-description">
              What it is for <span className="hint">optional</span>
            </label>
            <input
              id="wf-description"
              value={draft.description}
              onChange={(event) => change({ description: event.target.value })}
            />
          </div>
        </div>
        <div className="head-actions">
          {saved && (
            <span className="result ok" role="status">
              Saved. New runs use this version.
            </span>
          )}
          {!isNew && (
            <button
              type="button"
              className="btn danger"
              disabled={busy}
              onClick={() => void removeWorkflow()}
            >
              <TrashIcon size={15} /> Delete
            </button>
          )}
          <button type="button" className="btn primary" disabled={busy} onClick={() => void save()}>
            {busy ? "Saving…" : "Save workflow"}
          </button>
        </div>
      </header>

      {problem && (
        <p className="banner tone-bad" role="alert">
          The workflow was not saved: {problem}
        </p>
      )}

      <div className="builder">
        <section className="canvas" aria-label="Workflow stages">
          <PlanLane
            stages={draft.stages}
            selected={selected}
            onSelect={setSelected}
            onInsertAfter={insertAfter}
            agentTitle={agentTitle}
          />
          <p className="legend">
            <span>
              <i className="mark-gate" /> Gate: checks the result, and runs the stage again when it
              fails
            </span>
            <span>
              <i className="mark-person">
                <PersonIcon size={12} />
              </i>
              Approval: a person approves, asks for changes, sends it back a stage, or rejects
            </span>
          </p>
        </section>

        {stage && (
          <aside className="card inspector" aria-label="Stage settings" data-testid="inspector">
            <div className="row-head">
              <h2>
                Stage {selected + 1} of {draft.stages.length}
              </h2>
              <div className="actions">
                <button
                  type="button"
                  className="btn icon small"
                  aria-label="Move stage earlier"
                  disabled={selected === 0}
                  onClick={() => move(-1)}
                >
                  <LeftIcon size={15} />
                </button>
                <button
                  type="button"
                  className="btn icon small"
                  aria-label="Move stage later"
                  disabled={selected === draft.stages.length - 1}
                  onClick={() => move(1)}
                >
                  <RightIcon size={15} />
                </button>
                <button
                  type="button"
                  className="btn icon small danger"
                  aria-label="Remove stage"
                  disabled={draft.stages.length === 1}
                  onClick={removeStage}
                >
                  <TrashIcon size={15} />
                </button>
              </div>
            </div>

            <div className="field">
              <label htmlFor="stage-name">Stage name</label>
              <input
                id="stage-name"
                value={stage.name ?? ""}
                placeholder={stageName(stage)}
                onChange={(event) => {
                  const text = event.target.value;
                  const id = stageId(text);
                  const clash = draft.stages.some((entry, index) => index !== selected && entry.id === id);
                  changeStage({ name: text, ...(id && !clash ? { id } : {}) });
                }}
              />
            </div>

            <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
              <legend className="label" style={{ fontWeight: 600, fontSize: "0.9rem", padding: 0 }}>
                Who does the work
              </legend>
              <div className="choice">
                {KINDS.map((kind) => (
                  <label key={kind.id}>
                    <input
                      type="radio"
                      name="stage-kind"
                      checked={stage.kind === kind.id}
                      onChange={() =>
                        changeStage({
                          kind: kind.id,
                          ...(kind.id === "rule" || kind.id === "tool"
                            ? { agent: undefined, executor: undefined }
                            : {}),
                        })
                      }
                    />
                    {kind.text}
                  </label>
                ))}
              </div>
              <span className="hint">{KINDS.find((kind) => kind.id === stage.kind)?.help}</span>
            </fieldset>

            {(stage.kind === "agent" || stage.kind === "judge") && (
              <>
                <div className="field">
                  <label htmlFor="stage-agent">Agent</label>
                  <select
                    id="stage-agent"
                    value={stage.agent ?? ""}
                    onChange={(event) => changeStage({ agent: event.target.value || undefined })}
                  >
                    <option value="">No agent</option>
                    {agents.map((agent) => (
                      <option key={agent.name} value={agent.name}>
                        {agent.title}
                      </option>
                    ))}
                  </select>
                  <span className="hint">
                    The agent brings its own model, harness and skills.{" "}
                    <a href="#/agents">Manage agents</a>
                  </span>
                </div>
                <div className="field">
                  <label htmlFor="stage-harness">Run in a sandbox on the code</label>
                  <select
                    id="stage-harness"
                    value={harnessValue}
                    onChange={(event) =>
                      changeStage({
                        executor: event.target.value
                          ? { kind: "harness", harness: event.target.value }
                          : undefined,
                      })
                    }
                  >
                    <option value="">No, the agent only writes an answer</option>
                    {harnesses.map((harness) => (
                      <option key={harness.harness} value={harness.harness}>
                        Yes, with the {harness.harness} harness
                      </option>
                    ))}
                  </select>
                  <span className="hint">
                    A sandbox stage clones the project, lets the harness change code, runs the
                    project's checks and pushes a branch.
                  </span>
                </div>
              </>
            )}

            <div className="field">
              <label htmlFor="stage-gate">
                Gate <span className="hint">leave empty for no gate</span>
              </label>
              <input
                id="stage-gate"
                value={stage.gate ?? ""}
                placeholder="For example: G1"
                onChange={(event) => changeStage({ gate: event.target.value.trim() || undefined })}
              />
            </div>

            <div className="field">
              <label htmlFor="stage-approval">Approval by a person</label>
              <select
                id="stage-approval"
                value={approvalMode}
                onChange={(event) => setApproval(event.target.value)}
              >
                <option value="none">Not needed</option>
                <option value="always">Always</option>
                <option value="risk">Only for some risk classes</option>
              </select>
              {approvalMode === "risk" && typeof stage.approval === "object" && (
                <input
                  key={selected}
                  aria-label="Risk classes that need approval"
                  defaultValue={stage.approval.risk_classes.join(", ")}
                  onBlur={(event) => {
                    const classes = event.target.value
                      .split(",")
                      .map((entry) => entry.trim())
                      .filter(Boolean);
                    changeStage({ approval: { risk_classes: classes.length ? classes : ["R2"] } });
                  }}
                />
              )}
            </div>
          </aside>
        )}
      </div>
    </>
  );
}
