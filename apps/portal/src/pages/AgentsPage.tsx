import { type FormEvent, useEffect, useState } from "react";
import { type Agent, type Harness, type Model, type Skill, api } from "../api";
import { PlusIcon, TrashIcon } from "../components/icons";
import { errorText, slug, useLoaded } from "../hooks";

const NEW = "(new)";

const BLANK_AGENT: Agent = {
  name: "",
  title: "",
  role: "",
  instructions: "",
  executor: "model",
  harness: null,
  model: null,
  skills: [],
};

const BLANK_SKILL: Skill = { name: "", title: "", description: "", content: "" };

interface EditorProps<T> {
  item: T;
  isNew: boolean;
  onSaved: (name: string) => void;
  onDeleted: () => void;
}

function AgentEditor({
  item,
  isNew: fresh,
  onSaved,
  onDeleted,
  models,
  harnesses,
  skills,
}: EditorProps<Agent> & { models: Model[]; harnesses: Harness[]; skills: Skill[] }) {
  const [draft, setDraft] = useState(item);
  const isNew = fresh && !draft.name;
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<Agent>) => {
    setDraft((current) => ({ ...current, ...patch }));
    setNote(null);
  };

  async function submit(event: FormEvent) {
    event.preventDefault();
    const name = isNew ? slug(draft.title) : draft.name;
    if (!name) {
      setProblem("Give the agent a name.");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      await api.saveAgent(name, {
        title: draft.title.trim(),
        role: draft.role,
        instructions: draft.instructions,
        executor: draft.executor,
        harness: draft.executor === "harness" ? (draft.harness ?? harnesses[0]?.harness ?? null) : null,
        model: draft.model || null,
        skills: draft.skills,
      });
      setDraft((current) => ({ ...current, name }));
      setNote("Saved.");
      onSaved(name);
    } catch (cause) {
      setProblem(errorText(cause));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await api.deleteAgent(draft.name);
      onDeleted();
    } catch (cause) {
      setProblem(errorText(cause));
      setBusy(false);
    }
  }

  const toggleSkill = (name: string) =>
    set({
      skills: draft.skills.includes(name)
        ? draft.skills.filter((entry) => entry !== name)
        : [...draft.skills, name],
    });

  return (
    <form className="card" onSubmit={(event) => void submit(event)} data-testid="agent-editor">
      <h2>{isNew ? "New agent" : draft.title}</h2>
      <div className="field">
        <label htmlFor="agent-title">Name</label>
        <input
          id="agent-title"
          value={draft.title}
          placeholder="For example: Java developer"
          onChange={(event) => set({ title: event.target.value })}
          required
        />
      </div>
      <div className="field">
        <label htmlFor="agent-role">
          Role <span className="hint">one or two sentences on who this agent is</span>
        </label>
        <textarea
          id="agent-role"
          rows={2}
          value={draft.role}
          onChange={(event) => set({ role: event.target.value })}
        />
      </div>
      <div className="field">
        <label htmlFor="agent-instructions">
          Instructions <span className="hint">how it should work and what to hand over</span>
        </label>
        <textarea
          id="agent-instructions"
          rows={7}
          value={draft.instructions}
          onChange={(event) => set({ instructions: event.target.value })}
        />
      </div>

      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend style={{ fontWeight: 600, fontSize: "0.9rem", padding: 0, marginBottom: 5 }}>
          Runs on
        </legend>
        <div className="choice">
          <label>
            <input
              type="radio"
              name="agent-executor"
              checked={draft.executor === "model"}
              onChange={() => set({ executor: "model" })}
            />
            A model, called directly
          </label>
          <label>
            <input
              type="radio"
              name="agent-executor"
              checked={draft.executor === "harness"}
              onChange={() => set({ executor: "harness" })}
            />
            A coding harness in a sandbox
          </label>
        </div>
        <span className="hint">
          {draft.executor === "model"
            ? "The agent reads the ticket and earlier stages, and writes an answer."
            : "The agent works on a clone of the project's code and its changes are pushed as a branch."}
        </span>
      </fieldset>

      <div className="grid-2">
        <div className="field">
          <label htmlFor="agent-model">Model</label>
          <select
            id="agent-model"
            value={draft.model ?? ""}
            onChange={(event) => set({ model: event.target.value || null })}
          >
            <option value="">{draft.executor === "harness" ? "The harness decides" : "Choose a model"}</option>
            {models.map((model) => (
              <option key={model.name} value={model.name}>
                {model.title}
              </option>
            ))}
          </select>
        </div>
        {draft.executor === "harness" && (
          <div className="field">
            <label htmlFor="agent-harness">Harness</label>
            <select
              id="agent-harness"
              value={draft.harness ?? harnesses[0]?.harness ?? ""}
              onChange={(event) => set({ harness: event.target.value })}
            >
              {harnesses.map((harness) => (
                <option key={harness.harness} value={harness.harness}>
                  {harness.harness}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      <div className="field">
        <span className="label">
          Skills <span className="hint">{draft.skills.length} selected</span>
        </span>
        <div className="skills">
          {skills.map((skill) => (
            <label key={skill.name} className="check">
              <input
                type="checkbox"
                checked={draft.skills.includes(skill.name)}
                onChange={() => toggleSkill(skill.name)}
              />
              <span>
                {skill.title}
                <small>{skill.description}</small>
              </span>
            </label>
          ))}
          {skills.length === 0 && <span className="muted">No skills yet. Add one on the Skills tab.</span>}
        </div>
      </div>

      {problem && (
        <p className="banner tone-bad" role="alert">
          The agent was not saved: {problem}
        </p>
      )}
      <div className="actions">
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? "Saving…" : "Save agent"}
        </button>
        {note && (
          <span className="result ok" role="status">
            {note}
          </span>
        )}
        <span className="spacer" />
        {!isNew && (
          <button type="button" className="btn danger" disabled={busy} onClick={() => void remove()}>
            <TrashIcon size={15} /> Delete
          </button>
        )}
      </div>
    </form>
  );
}

function SkillEditor({ item, isNew: fresh, onSaved, onDeleted }: EditorProps<Skill>) {
  const [draft, setDraft] = useState(item);
  const isNew = fresh && !draft.name;
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<Skill>) => {
    setDraft((current) => ({ ...current, ...patch }));
    setNote(null);
  };

  async function submit(event: FormEvent) {
    event.preventDefault();
    const name = isNew ? slug(draft.title) : draft.name;
    if (!name) {
      setProblem("Give the skill a name.");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      await api.saveSkill(name, {
        title: draft.title.trim(),
        description: draft.description,
        content: draft.content,
      });
      setDraft((current) => ({ ...current, name }));
      setNote("Saved.");
      onSaved(name);
    } catch (cause) {
      setProblem(errorText(cause));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await api.deleteSkill(draft.name);
      onDeleted();
    } catch (cause) {
      setProblem(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <form className="card" onSubmit={(event) => void submit(event)} data-testid="skill-editor">
      <h2>{isNew ? "New skill" : draft.title}</h2>
      <div className="field">
        <label htmlFor="skill-title">Name</label>
        <input
          id="skill-title"
          value={draft.title}
          placeholder="For example: Writing acceptance criteria"
          onChange={(event) => set({ title: event.target.value })}
          required
        />
      </div>
      <div className="field">
        <label htmlFor="skill-description">When to use it</label>
        <input
          id="skill-description"
          value={draft.description}
          onChange={(event) => set({ description: event.target.value })}
        />
      </div>
      <div className="field">
        <label htmlFor="skill-content">
          Guidance <span className="hint">given to every agent that has this skill</span>
        </label>
        <textarea
          id="skill-content"
          className="code"
          rows={14}
          value={draft.content}
          onChange={(event) => set({ content: event.target.value })}
        />
      </div>
      {problem && (
        <p className="banner tone-bad" role="alert">
          The skill was not saved: {problem}
        </p>
      )}
      <div className="actions">
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? "Saving…" : "Save skill"}
        </button>
        {note && (
          <span className="result ok" role="status">
            {note}
          </span>
        )}
        <span className="spacer" />
        {!isNew && (
          <button type="button" className="btn danger" disabled={busy} onClick={() => void remove()}>
            <TrashIcon size={15} /> Delete
          </button>
        )}
      </div>
    </form>
  );
}

export function AgentsPage({ tab }: { tab: "agents" | "skills" }) {
  const agents = useLoaded(api.agents);
  const skills = useLoaded(api.skills);
  const models = useLoaded(api.models);
  const harnesses = useLoaded(api.harnesses);
  const [picked, setPicked] = useState<string | null>(null);
  // The editor is rebuilt when the person picks another entry, not when a save
  // gives a new entry its name, so what they see after saving stays put.
  const [session, setSession] = useState(0);
  const pick = (name: string | null) => {
    setPicked(name);
    setSession((count) => count + 1);
  };

  useEffect(() => pick(null), [tab]);

  const list: { name: string; title: string }[] | null = tab === "agents" ? agents.data : skills.data;
  const current = picked ?? list?.[0]?.name ?? NEW;
  const modelTitle = (name: string | null) =>
    models.data?.find((entry) => entry.name === name)?.title ?? name ?? "no model";
  const error = agents.error ?? skills.error;

  const afterSave = (name: string) => {
    // Pick it once the lists hold it, so the editor is never without its entry.
    void Promise.all([agents.refresh(), skills.refresh()]).then(() => setPicked(name));
  };
  const afterDelete = () => {
    void agents.refresh();
    void skills.refresh();
    pick(null);
  };

  const agent = agents.data?.find((entry) => entry.name === current);
  const skill = skills.data?.find((entry) => entry.name === current);

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Agents</h1>
          <p className="muted">
            An agent is a role you can put on any workflow stage: a business analyst, a product
            owner, a Java developer. Each has its instructions, its skills, and the model or
            harness it runs on.
          </p>
        </div>
        <button type="button" className="btn primary" onClick={() => pick(NEW)}>
          <PlusIcon /> {tab === "agents" ? "New agent" : "New skill"}
        </button>
      </header>

      <div className="tabs">
        <a href="#/agents" aria-current={tab === "agents" ? "true" : undefined}>
          Agents <span className="count">{agents.data?.length ?? 0}</span>
        </a>
        <a href="#/agents/skills" aria-current={tab === "skills" ? "true" : undefined}>
          Skills <span className="count">{skills.data?.length ?? 0}</span>
        </a>
      </div>

      {error && (
        <p className="banner tone-bad" role="alert">
          The catalogue could not be loaded: {error}
        </p>
      )}

      <div className="workbench">
        <ul className="picklist" data-testid="picklist">
          {tab === "agents" &&
            agents.data?.map((entry) => (
              <li key={entry.name}>
                <button
                  type="button"
                  aria-current={entry.name === current ? "true" : undefined}
                  onClick={() => pick(entry.name)}
                >
                  <span className="title">
                    {entry.title}
                    <span className="chip">
                      {entry.executor === "harness" ? `${entry.harness} harness` : modelTitle(entry.model)}
                    </span>
                  </span>
                  <span className="sub">{entry.role || "No role written yet."}</span>
                </button>
              </li>
            ))}
          {tab === "skills" &&
            skills.data?.map((entry) => (
              <li key={entry.name}>
                <button
                  type="button"
                  aria-current={entry.name === current ? "true" : undefined}
                  onClick={() => pick(entry.name)}
                >
                  <span className="title">{entry.title}</span>
                  <span className="sub">{entry.description || "No description yet."}</span>
                </button>
              </li>
            ))}
          {list?.length === 0 && (
            <li>
              <span className="muted" style={{ display: "block", padding: 16 }}>
                Nothing here yet.
              </span>
            </li>
          )}
        </ul>

        {tab === "agents" && agents.data && (agent || current === NEW) && (
          <AgentEditor
            key={session}
            item={agent ?? BLANK_AGENT}
            isNew={!agent}
            onSaved={afterSave}
            onDeleted={afterDelete}
            models={models.data ?? []}
            harnesses={harnesses.data ?? []}
            skills={skills.data ?? []}
          />
        )}
        {tab === "skills" && skills.data && (skill || current === NEW) && (
          <SkillEditor
            key={session}
            item={skill ?? BLANK_SKILL}
            isNew={!skill}
            onSaved={afterSave}
            onDeleted={afterDelete}
          />
        )}
      </div>
    </>
  );
}
