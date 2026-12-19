import { type FormEvent, useState } from "react";
import { type Connector, type ConnectorKind, type TestResult, api } from "../api";
import { BoltIcon, PlusIcon, TrashIcon } from "../components/icons";
import { errorText, slug, useLoaded } from "../hooks";

const NEW = "(new)";

interface FieldSpec {
  key: string;
  label: string;
  placeholder?: string;
  hint?: string;
}

interface KindSpec {
  id: ConnectorKind;
  text: string;
  does: string;
  secret: string;
  secretHint: string;
  fields: FieldSpec[];
}

const KINDS: KindSpec[] = [
  {
    id: "github",
    text: "GitHub",
    does: "Import issues as tickets.",
    secret: "Access token",
    secretHint: "A fine-grained token that can read issues on the repository.",
    fields: [
      { key: "repository", label: "Repository", placeholder: "owner/name" },
      {
        key: "api_url",
        label: "API address",
        placeholder: "https://api.github.com",
        hint: "Change only for GitHub Enterprise Server.",
      },
    ],
  },
  {
    id: "jira",
    text: "Jira",
    does: "Import issues as tickets.",
    secret: "API token",
    secretHint: "Created in the account that owns the email below.",
    fields: [
      { key: "base_url", label: "Site address", placeholder: "https://your-site.atlassian.net" },
      { key: "email", label: "Account email", placeholder: "name@example.org" },
    ],
  },
  {
    id: "azure_devops",
    text: "Azure DevOps",
    does: "Import work items as tickets.",
    secret: "Personal access token",
    secretHint: "Needs read access to work items.",
    fields: [
      {
        key: "organization_url",
        label: "Organisation address",
        placeholder: "https://dev.azure.com/your-organisation",
      },
      { key: "project", label: "Project", placeholder: "Project name" },
    ],
  },
  {
    id: "slack",
    text: "Slack",
    does: "Tell a channel when a run needs a decision.",
    secret: "Bot token or incoming webhook address",
    secretHint: "A bot token starts with xoxb-. A webhook address starts with https://.",
    fields: [
      {
        key: "channel",
        label: "Channel",
        placeholder: "#delivery",
        hint: "Needed with a bot token. A webhook already knows its channel.",
      },
    ],
  },
];

const kindOf = (id: ConnectorKind) => KINDS.find((entry) => entry.id === id) ?? KINDS[0]!;

interface EditorProps {
  connector: Connector | undefined;
  onSaved: (name: string) => void;
  onDeleted: () => void;
}

function ConnectorEditor({ connector, onSaved, onDeleted }: EditorProps) {
  const [savedName, setSavedName] = useState(connector?.name ?? "");
  const isNew = !savedName;
  const [kind, setKind] = useState<ConnectorKind>(connector?.kind ?? "github");
  const [title, setTitle] = useState(connector?.title ?? "");
  const [config, setConfig] = useState<Record<string, string | boolean>>(connector?.config ?? {});
  const [secret, setSecret] = useState("");
  const [hasSecret, setHasSecret] = useState(connector?.has_secret ?? false);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState<TestResult | "running" | null>(null);
  const spec = kindOf(kind);

  async function save(): Promise<string | null> {
    const name = savedName || slug(title);
    if (!name) {
      setProblem("Give the connector a name.");
      return null;
    }
    setBusy(true);
    setProblem(null);
    try {
      const kept: Record<string, string | boolean> = {};
      for (const field of spec.fields) {
        const value = config[field.key];
        if (typeof value === "string" && value.trim()) kept[field.key] = value.trim();
      }
      if (kind === "slack") kept.notify_approvals = config.notify_approvals !== false;
      await api.saveConnector(name, { title: title.trim(), kind, config: kept, ...(secret ? { secret } : {}) });
      if (secret) setHasSecret(true);
      setSecret("");
      setSavedName(name);
      onSaved(name);
      return name;
    } catch (cause) {
      setProblem(errorText(cause));
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function saveAndTest() {
    const name = await save();
    if (!name) return;
    setTest("running");
    try {
      setTest(await api.testConnector(name));
    } catch (cause) {
      setTest({ ok: false, detail: errorText(cause) });
    }
    onSaved(name);
  }

  async function remove() {
    setBusy(true);
    try {
      await api.deleteConnector(savedName);
      onDeleted();
    } catch (cause) {
      setProblem(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <form
      className="card"
      data-testid="connector-editor"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        void save();
      }}
    >
      <h2>{isNew ? "Add a connector" : title}</h2>
      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }} disabled={!isNew}>
        <legend style={{ fontWeight: 600, fontSize: "0.9rem", padding: 0, marginBottom: 5 }}>
          System
        </legend>
        <div className="kinds">
          {KINDS.map((entry) => (
            <label key={entry.id}>
              <input
                type="radio"
                name="connector-kind"
                checked={kind === entry.id}
                onChange={() => setKind(entry.id)}
              />
              <strong>{entry.text}</strong>
              <small>{entry.does}</small>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="field">
        <label htmlFor="connector-title">Name</label>
        <input
          id="connector-title"
          value={title}
          placeholder={`For example: ${spec.text} for the payments team`}
          onChange={(event) => setTitle(event.target.value)}
          required
        />
      </div>

      <div className="grid-2">
        {spec.fields.map((field) => (
          <div className="field" key={field.key}>
            <label htmlFor={`connector-${field.key}`}>{field.label}</label>
            <input
              id={`connector-${field.key}`}
              value={String(config[field.key] ?? "")}
              placeholder={field.placeholder}
              onChange={(event) => setConfig({ ...config, [field.key]: event.target.value })}
            />
            {field.hint && <span className="hint">{field.hint}</span>}
          </div>
        ))}
      </div>

      <div className="field">
        <label htmlFor="connector-secret">{spec.secret}</label>
        <input
          id="connector-secret"
          type="password"
          autoComplete="off"
          value={secret}
          placeholder={hasSecret ? "One is stored. Leave empty to keep it." : ""}
          onChange={(event) => setSecret(event.target.value)}
        />
        <span className="hint">{spec.secretHint} Stored encrypted and never shown again.</span>
      </div>

      {kind === "slack" && (
        <label className="check">
          <input
            type="checkbox"
            checked={config.notify_approvals !== false}
            onChange={(event) => setConfig({ ...config, notify_approvals: event.target.checked })}
          />
          <span>
            Post when a run is waiting for approval
            <small>The message names the ticket, the stage and the gate result.</small>
          </span>
        </label>
      )}

      {problem && (
        <p className="banner tone-bad" role="alert">
          The connector was not saved: {problem}
        </p>
      )}
      {test === "running" && (
        <p className="banner" role="status">
          Checking the connection…
        </p>
      )}
      {test && test !== "running" && (
        <p className={`banner ${test.ok ? "tone-good" : "tone-bad"}`} role="status" data-testid="connector-test">
          {test.ok ? `Connected: ${test.detail}.` : `The check failed: ${test.detail}.`}
        </p>
      )}

      <div className="actions">
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? "Saving…" : "Save connector"}
        </button>
        <button type="button" className="btn" disabled={busy} onClick={() => void saveAndTest()}>
          <BoltIcon size={15} /> Save and test
        </button>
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

function state(connector: Connector): { tone: string; text: string } {
  if (!connector.has_secret) return { tone: "tone-warn", text: "needs a credential" };
  if (!connector.last_test) return { tone: "", text: "not tested" };
  return connector.last_test.ok
    ? { tone: "tone-good", text: "connected" }
    : { tone: "tone-bad", text: "check failed" };
}

export function ConnectorsPage() {
  const connectors = useLoaded(api.connectors);
  const [picked, setPicked] = useState<string | null>(null);
  // Rebuilt when the person picks another entry, not when a save names a new one.
  const [session, setSession] = useState(0);
  const pick = (name: string | null) => {
    setPicked(name);
    setSession((count) => count + 1);
  };
  const current = picked ?? connectors.data?.[0]?.name ?? NEW;
  const connector = connectors.data?.find((entry) => entry.name === current);

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Connectors</h1>
          <p className="muted">
            Links to the systems your work lives in. Trackers supply tickets when you start a run,
            and a chat channel hears when a run needs a decision.
          </p>
        </div>
        <button type="button" className="btn primary" onClick={() => pick(NEW)}>
          <PlusIcon /> Add a connector
        </button>
      </header>

      {connectors.error && (
        <p className="banner tone-bad" role="alert">
          The connectors could not be loaded: {connectors.error}
        </p>
      )}

      <div className="workbench">
        <ul className="picklist" data-testid="picklist">
          {connectors.data?.map((entry) => (
            <li key={entry.name}>
              <button
                type="button"
                aria-current={entry.name === current ? "true" : undefined}
                onClick={() => pick(entry.name)}
              >
                <span className="title">
                  {entry.title}
                  <span className={`chip ${state(entry).tone}`}>{state(entry).text}</span>
                </span>
                <span className="sub">
                  {kindOf(entry.kind).text}
                  {entry.last_test ? `. ${entry.last_test.detail}` : ""}
                </span>
              </button>
            </li>
          ))}
          {connectors.data?.length === 0 && (
            <li>
              <span className="muted" style={{ display: "block", padding: 16 }}>
                No connectors yet. Add GitHub, Jira, Azure DevOps or Slack.
              </span>
            </li>
          )}
        </ul>
        {connectors.data && (connector || current === NEW) && (
          <ConnectorEditor
            key={session}
            connector={connector}
            onSaved={(name) => {
              // Pick it once the list holds it, so the editor is never without its entry.
              void connectors.refresh().then(() => setPicked(name));
            }}
            onDeleted={() => {
              void connectors.refresh();
              pick(null);
            }}
          />
        )}
      </div>
    </>
  );
}
