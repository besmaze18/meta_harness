import { type FormEvent, useState } from "react";
import { type Person, api } from "../api";
import { PlusIcon, TrashIcon } from "../components/icons";
import { errorText, useLoaded } from "../hooks";

const NEW = "(new)";

interface EditorProps {
  person: Person | undefined;
  onSaved: (name: string) => void;
  onDeleted: () => void;
}

function PersonEditor({ person, onSaved, onDeleted }: EditorProps) {
  const [savedName, setSavedName] = useState(person?.name ?? "");
  const [name, setName] = useState(person?.name ?? "");
  const [title, setTitle] = useState(person?.title ?? "");
  const [role, setRole] = useState(person?.role ?? "");
  const [groups, setGroups] = useState(person?.groups.join(", ") ?? "");
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isNew = !savedName;

  async function submit(event: FormEvent) {
    event.preventDefault();
    const target = savedName || name.trim();
    if (!target) {
      setProblem("Enter the name this person acts under.");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      await api.savePerson(target, {
        title: title.trim(),
        role: role.trim(),
        groups: groups.split(",").map((entry) => entry.trim()).filter(Boolean),
      });
      setSavedName(target);
      setNote("Saved.");
      onSaved(target);
    } catch (cause) {
      setProblem(errorText(cause));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await api.deletePerson(savedName);
      onDeleted();
    } catch (cause) {
      setProblem(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <form className="card" onSubmit={(event) => void submit(event)} data-testid="person-editor">
      <h2>{isNew ? "Add a person" : title || savedName}</h2>
      <div className="grid-2">
        <div className="field">
          <label htmlFor="person-name">Acts as</label>
          <input
            id="person-name"
            value={name}
            disabled={!isNew}
            placeholder="dana@example.org"
            onChange={(event) => setName(event.target.value)}
          />
          <span className="hint">The same text they enter under "Acting as".</span>
        </div>
        <div className="field">
          <label htmlFor="person-title">
            Full name <span className="hint">optional</span>
          </label>
          <input id="person-title" value={title} onChange={(event) => setTitle(event.target.value)} />
        </div>
      </div>
      <div className="grid-2">
        <div className="field">
          <label htmlFor="person-role">Role</label>
          <input
            id="person-role"
            value={role}
            placeholder="For example: developer"
            onChange={(event) => setRole(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="person-groups">
            Groups <span className="hint">separate with commas</span>
          </label>
          <input
            id="person-groups"
            value={groups}
            placeholder="For example: payments, platform"
            onChange={(event) => setGroups(event.target.value)}
          />
        </div>
      </div>
      {problem && (
        <p className="banner tone-bad" role="alert">
          The person was not saved: {problem}
        </p>
      )}
      <div className="actions">
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? "Saving…" : "Save person"}
        </button>
        {note && (
          <span className="result ok" role="status">
            {note}
          </span>
        )}
        <span className="spacer" />
        {!isNew && (
          <button type="button" className="btn danger" disabled={busy} onClick={() => void remove()}>
            <TrashIcon size={15} /> Remove
          </button>
        )}
      </div>
    </form>
  );
}

export function PeoplePage() {
  const people = useLoaded(api.people);
  const [picked, setPicked] = useState<string | null>(null);
  const [session, setSession] = useState(0);
  const pick = (name: string | null) => {
    setPicked(name);
    setSession((count) => count + 1);
  };
  const current = picked ?? people.data?.[0]?.name ?? NEW;
  const person = people.data?.find((entry) => entry.name === current);

  return (
    <>
      <header className="page-head">
        <div>
          <h1>People</h1>
          <p className="muted">
            Who works here, with their role and groups. A model key can be held for a person, a
            group or a role, and a run uses the key that fits whoever started it. There is no
            sign-in yet, so a person is whoever enters that name under "Acting as".
          </p>
        </div>
        <button type="button" className="btn primary" onClick={() => pick(NEW)}>
          <PlusIcon /> Add a person
        </button>
      </header>

      {people.error && (
        <p className="banner tone-bad" role="alert">
          The people could not be loaded: {people.error}
        </p>
      )}

      <div className="workbench">
        <ul className="picklist" data-testid="picklist">
          {people.data?.map((entry) => (
            <li key={entry.name}>
              <button
                type="button"
                aria-current={entry.name === current ? "true" : undefined}
                onClick={() => pick(entry.name)}
              >
                <span className="title">
                  {entry.title || entry.name}
                  {entry.role && <span className="chip">{entry.role}</span>}
                </span>
                <span className="sub">
                  {entry.name}
                  {entry.groups.length > 0 ? `. Groups: ${entry.groups.join(", ")}` : ""}
                </span>
              </button>
            </li>
          ))}
          {people.data?.length === 0 && (
            <li>
              <span className="muted" style={{ display: "block", padding: 16 }}>
                Nobody yet. Add people to give them their own model keys.
              </span>
            </li>
          )}
        </ul>
        {people.data && (person || current === NEW) && (
          <PersonEditor
            key={session}
            person={person}
            onSaved={(name) => void people.refresh().then(() => setPicked(name))}
            onDeleted={() => {
              void people.refresh();
              pick(null);
            }}
          />
        )}
      </div>
    </>
  );
}
