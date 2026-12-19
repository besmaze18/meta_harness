import { type FormEvent, useState } from "react";
import { type Model, type Provider, type TestResult, api } from "../api";
import { BoltIcon, PlusIcon, TrashIcon } from "../components/icons";
import { errorText, slug, useLoaded } from "../hooks";

const NEW = "(new)";

const PROVIDERS: { id: Provider; text: string; help: string; modelHint: string }[] = [
  {
    id: "anthropic",
    text: "Anthropic",
    help: "Claude models through the Anthropic API.",
    modelHint: "claude-opus-5-5",
  },
  {
    id: "openai_compatible",
    text: "OpenAI-compatible",
    help: "Any endpoint that speaks the chat completions API: a vendor, a gateway, or a model you host.",
    modelHint: "the model name the endpoint expects",
  },
  {
    id: "bedrock",
    text: "Amazon Bedrock",
    help: "Models in your AWS account, called with the Converse API.",
    modelHint: "the Bedrock model or inference profile id",
  },
  {
    id: "stub",
    text: "Stub",
    help: "Answers instantly with a canned reply. For trials and tests, with no key.",
    modelHint: "stub-model",
  },
];

const providerText = (id: Provider) => PROVIDERS.find((entry) => entry.id === id)?.text ?? id;

function readiness(model: Model): { ok: boolean; text: string } {
  if (model.provider === "stub") return { ok: true, text: "ready" };
  if (model.has_secret) return { ok: true, text: "key stored" };
  if (model.provider === "bedrock") return { ok: true, text: "server role" };
  return { ok: false, text: "needs a key" };
}

interface Draft {
  name: string;
  title: string;
  provider: Provider;
  model_id: string;
  base_url: string;
  api_key: string;
  region: string;
  access_key_id: string;
  has_secret: boolean;
  settings: Record<string, unknown>;
}

const draftOf = (model: Model | undefined): Draft => ({
  name: model?.name ?? "",
  title: model?.title ?? "",
  provider: model?.provider ?? "anthropic",
  model_id: model?.model_id ?? "",
  base_url: model?.base_url ?? "",
  api_key: "",
  region: String(model?.settings.region ?? ""),
  access_key_id: String(model?.settings.access_key_id ?? ""),
  has_secret: model?.has_secret ?? false,
  settings: model?.settings ?? {},
});

interface EditorProps {
  model: Model | undefined;
  onSaved: (name: string) => void;
  onDeleted: () => void;
}

function ModelEditor({ model, onSaved, onDeleted }: EditorProps) {
  const [draft, setDraft] = useState(() => draftOf(model));
  const isNew = !draft.name;
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState<TestResult | "running" | null>(null);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));
  const provider = PROVIDERS.find((entry) => entry.id === draft.provider) ?? PROVIDERS[0]!;

  async function save(): Promise<string | null> {
    const name = isNew ? slug(draft.title) : draft.name;
    if (!name || !draft.model_id.trim()) {
      setProblem("Give the model a name and a model id.");
      return null;
    }
    setBusy(true);
    setProblem(null);
    try {
      const settings = { ...draft.settings };
      delete settings.region;
      delete settings.access_key_id;
      if (draft.provider === "bedrock") {
        if (draft.region.trim()) settings.region = draft.region.trim();
        if (draft.access_key_id.trim()) settings.access_key_id = draft.access_key_id.trim();
      }
      await api.saveModel(name, {
        title: draft.title.trim(),
        provider: draft.provider,
        model_id: draft.model_id.trim(),
        base_url: draft.base_url.trim() || null,
        settings,
        ...(draft.api_key ? { api_key: draft.api_key } : {}),
      });
      set({ name, api_key: "", has_secret: draft.has_secret || Boolean(draft.api_key) });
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
      setTest(await api.testModel(name));
    } catch (cause) {
      setTest({ ok: false, error: errorText(cause) });
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await api.deleteModel(draft.name);
      onDeleted();
    } catch (cause) {
      setProblem(errorText(cause));
      setBusy(false);
    }
  }

  const keyLabel =
    draft.provider === "bedrock" ? "AWS secret access key" : draft.provider === "anthropic" ? "API key" : "API key or token";

  return (
    <form
      className="card"
      data-testid="model-editor"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        void save();
      }}
    >
      <h2>{isNew ? "Connect a model" : draft.title}</h2>
      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend style={{ fontWeight: 600, fontSize: "0.9rem", padding: 0, marginBottom: 5 }}>
          Provider
        </legend>
        <div className="kinds">
          {PROVIDERS.map((entry) => (
            <label key={entry.id}>
              <input
                type="radio"
                name="model-provider"
                checked={draft.provider === entry.id}
                onChange={() => set({ provider: entry.id })}
              />
              <strong>{entry.text}</strong>
              <small>{entry.help}</small>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="grid-2">
        <div className="field">
          <label htmlFor="model-title">Name</label>
          <input
            id="model-title"
            value={draft.title}
            placeholder="How people will pick it, for example: Fast drafts"
            onChange={(event) => set({ title: event.target.value })}
            required
          />
        </div>
        <div className="field">
          <label htmlFor="model-id">Model id</label>
          <input
            id="model-id"
            className="code"
            value={draft.model_id}
            placeholder={provider.modelHint}
            onChange={(event) => set({ model_id: event.target.value })}
            required
          />
        </div>
      </div>

      {draft.provider === "openai_compatible" && (
        <div className="field">
          <label htmlFor="model-url">Endpoint address</label>
          <input
            id="model-url"
            className="code"
            value={draft.base_url}
            placeholder="https://your-endpoint.example/v1"
            onChange={(event) => set({ base_url: event.target.value })}
          />
          <span className="hint">The address that ends before /chat/completions.</span>
        </div>
      )}

      {draft.provider === "bedrock" && (
        <div className="grid-2">
          <div className="field">
            <label htmlFor="model-region">AWS region</label>
            <input
              id="model-region"
              value={draft.region}
              placeholder="us-east-1"
              onChange={(event) => set({ region: event.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="model-access-key">
              AWS access key id <span className="hint">empty uses the server's own role</span>
            </label>
            <input
              id="model-access-key"
              className="code"
              value={draft.access_key_id}
              onChange={(event) => set({ access_key_id: event.target.value })}
            />
          </div>
        </div>
      )}

      {draft.provider !== "stub" && (
        <div className="field">
          <label htmlFor="model-key">{keyLabel}</label>
          <input
            id="model-key"
            type="password"
            autoComplete="off"
            value={draft.api_key}
            placeholder={draft.has_secret ? "A key is stored. Leave empty to keep it." : ""}
            onChange={(event) => set({ api_key: event.target.value })}
          />
          <span className="hint">
            Stored encrypted and never shown again. Agents and sandboxes do not receive it.
          </span>
        </div>
      )}

      {problem && (
        <p className="banner tone-bad" role="alert">
          The model was not saved: {problem}
        </p>
      )}
      {test === "running" && (
        <p className="banner" role="status">
          Calling the model…
        </p>
      )}
      {test && test !== "running" && (
        <p className={`banner ${test.ok ? "tone-good" : "tone-bad"}`} role="status" data-testid="model-test">
          {test.ok
            ? `It answered in ${((test.latency_ms ?? 0) / 1000).toFixed(1)}s as ${test.answered_model}: "${test.text}"`
            : `The call failed: ${test.error}`}
        </p>
      )}

      <div className="actions">
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? "Saving…" : "Save model"}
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

export function ModelsPage() {
  const models = useLoaded(api.models);
  const [picked, setPicked] = useState<string | null>(null);
  // Rebuilt when the person picks another entry, not when a save names a new one.
  const [session, setSession] = useState(0);
  const pick = (name: string | null) => {
    setPicked(name);
    setSession((count) => count + 1);
  };
  const current = picked ?? models.data?.[0]?.name ?? NEW;
  const model = models.data?.find((entry) => entry.name === current);

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Models</h1>
          <p className="muted">
            Every model your agents may use. Connect a vendor, your own gateway or a model you
            host, then pick it on any agent.
          </p>
        </div>
        <button type="button" className="btn primary" onClick={() => pick(NEW)}>
          <PlusIcon /> Connect a model
        </button>
      </header>

      {models.error && (
        <p className="banner tone-bad" role="alert">
          The models could not be loaded: {models.error}
        </p>
      )}

      <div className="workbench">
        <ul className="picklist" data-testid="picklist">
          {models.data?.map((entry) => (
            <li key={entry.name}>
              <button
                type="button"
                aria-current={entry.name === current ? "true" : undefined}
                onClick={() => pick(entry.name)}
              >
                <span className="title">
                  {entry.title}
                  <span className={`chip ${readiness(entry).ok ? "tone-good" : "tone-warn"}`}>
                    {readiness(entry).text}
                  </span>
                </span>
                <span className="sub">
                  {providerText(entry.provider)}, {entry.model_id}
                </span>
              </button>
            </li>
          ))}
        </ul>
        {models.data && (model || current === NEW) && (
          <ModelEditor
            key={session}
            model={model}
            onSaved={(name) => {
              // Pick it once the list holds it, so the editor is never without its entry.
              void models.refresh().then(() => setPicked(name));
            }}
            onDeleted={() => {
              void models.refresh();
              pick(null);
            }}
          />
        )}
      </div>
    </>
  );
}
