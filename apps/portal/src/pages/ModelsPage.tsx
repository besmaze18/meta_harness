import { type FormEvent, useEffect, useState } from "react";
import {
  type KeyScope,
  type Model,
  type ModelKey,
  type Person,
  type Provider,
  type TestResult,
  api,
} from "../api";
import { BoltIcon, PlusIcon, SearchIcon, TrashIcon } from "../components/icons";
import { formatTime } from "../format";
import { errorText, slug, useLoaded } from "../hooks";

const NEW = "(new)";

type Home = "vendor" | "gateway" | "self" | "trial";

const HOMES: { id: Home; text: string; help: string }[] = [
  { id: "vendor", text: "Hosted by a vendor", help: "You hold an account and a key." },
  { id: "gateway", text: "Through your gateway", help: "One address in front of many models." },
  { id: "self", text: "Self-hosted", help: "A server you run. Usually no key." },
  { id: "trial", text: "For trials", help: "No model behind it." },
];

interface Preset {
  id: string;
  home: Home;
  text: string;
  help: string;
  provider: Provider;
  baseUrl?: string;
  modelHint: string;
  key: "needed" | "optional" | "none";
  keyLabel?: string;
  keyHint?: string;
}

const PRESETS: Preset[] = [
  {
    id: "anthropic",
    home: "vendor",
    text: "Anthropic",
    help: "Claude models through the Anthropic API.",
    provider: "anthropic",
    modelHint: "claude-opus-5-5",
    key: "needed",
  },
  {
    id: "openai",
    home: "vendor",
    text: "OpenAI",
    help: "Models through the OpenAI API.",
    provider: "openai_compatible",
    baseUrl: "https://api.openai.com/v1",
    modelHint: "the model name",
    key: "needed",
  },
  {
    id: "bedrock",
    home: "vendor",
    text: "Amazon Bedrock",
    help: "Models in your AWS account.",
    provider: "bedrock",
    modelHint: "the model or inference profile id",
    key: "optional",
    keyLabel: "AWS secret access key",
    keyHint: "Leave empty to use the server's own AWS role.",
  },
  {
    id: "compatible",
    home: "vendor",
    text: "Another vendor",
    help: "Any service with an OpenAI-compatible API.",
    provider: "openai_compatible",
    modelHint: "the model name the service expects",
    key: "needed",
  },
  {
    id: "litellm",
    home: "gateway",
    text: "LiteLLM proxy",
    help: "Use a virtual key from your proxy. Its budgets and limits apply.",
    provider: "openai_compatible",
    baseUrl: "http://litellm:4000",
    modelHint: "a model name from the proxy's list",
    key: "needed",
    keyLabel: "Virtual key",
    keyHint: "A key the proxy issued, starting with sk-. Give people or teams their own under API keys.",
  },
  {
    id: "gateway",
    home: "gateway",
    text: "Another gateway",
    help: "Any gateway with an OpenAI-compatible API.",
    provider: "openai_compatible",
    modelHint: "a model name the gateway routes",
    key: "optional",
  },
  {
    id: "ollama",
    home: "self",
    text: "Ollama",
    help: "Models pulled onto your own machine or server.",
    provider: "openai_compatible",
    baseUrl: "http://host.docker.internal:11434/v1",
    modelHint: "the name shown by ollama list",
    key: "none",
  },
  {
    id: "vllm",
    home: "self",
    text: "vLLM",
    help: "A GPU inference server for open models.",
    provider: "openai_compatible",
    baseUrl: "http://vllm:8000/v1",
    modelHint: "the served model name",
    key: "optional",
    keyHint: "Only if the server was started with an API key.",
  },
  {
    id: "lmstudio",
    home: "self",
    text: "LM Studio",
    help: "The local server of the desktop app.",
    provider: "openai_compatible",
    baseUrl: "http://host.docker.internal:1234/v1",
    modelHint: "the loaded model's identifier",
    key: "none",
  },
  {
    id: "llamacpp",
    home: "self",
    text: "llama.cpp server",
    help: "One model file served directly.",
    provider: "openai_compatible",
    baseUrl: "http://llama:8080/v1",
    modelHint: "any name; the server has one model",
    key: "optional",
    keyHint: "Only if the server was started with an API key.",
  },
  {
    id: "selfhosted",
    home: "self",
    text: "Another server",
    help: "Any self-hosted server with an OpenAI-compatible API.",
    provider: "openai_compatible",
    modelHint: "the served model name",
    key: "optional",
  },
  {
    id: "stub",
    home: "trial",
    text: "Stub",
    help: "Answers at once with a canned reply. No key.",
    provider: "stub",
    modelHint: "stub-model",
    key: "none",
  },
];

/** The preset a saved model was made from, or the closest one for older rows. */
function presetOf(model: Pick<Model, "provider" | "settings">): Preset {
  const named = PRESETS.find((entry) => entry.id === model.settings.preset);
  if (named && named.provider === model.provider) return named;
  const fallback = { anthropic: "anthropic", bedrock: "bedrock", stub: "stub", openai_compatible: "compatible" };
  return PRESETS.find((entry) => entry.id === fallback[model.provider])!;
}

function readiness(model: Model): { ok: boolean; text: string } {
  const preset = presetOf(model);
  const scoped = model.scoped_keys ?? 0;
  if (model.provider === "stub") return { ok: true, text: "ready" };
  if (model.has_secret) return { ok: true, text: scoped ? `shared key + ${scoped}` : "key stored" };
  if (scoped) return { ok: true, text: `${scoped} scoped ${scoped === 1 ? "key" : "keys"}` };
  if (preset.key !== "needed") return { ok: true, text: "no key needed" };
  return { ok: false, text: "needs a key" };
}

function host(model: Model): string {
  if (!model.base_url) return "";
  try {
    return new URL(model.base_url).host;
  } catch {
    return model.base_url;
  }
}

// ── API keys for people, groups and roles ─────────────────────────────────

const SCOPES: { id: KeyScope; text: string }[] = [
  { id: "person", text: "Person" },
  { id: "group", text: "Group" },
  { id: "role", text: "Role" },
];

function subjects(scope: KeyScope, people: Person[]): string[] {
  if (scope === "person") return people.map((entry) => entry.name);
  if (scope === "role") return [...new Set(people.map((entry) => entry.role).filter(Boolean))];
  return [...new Set(people.flatMap((entry) => entry.groups))];
}

function scopeText(scope: string | undefined): string {
  if (!scope || scope === "shared") return "the shared key";
  const [kind, ...rest] = scope.split(":");
  return `the key for ${kind} ${rest.join(":")}`;
}

function KeysPanel({ model, onChanged }: { model: string; onChanged: () => void }) {
  const keys = useLoaded(() => api.modelKeys(model));
  const people = useLoaded(api.people);
  const [scope, setScope] = useState<KeyScope>("group");
  const [subject, setSubject] = useState("");
  const [label, setLabel] = useState("");
  const [value, setValue] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [tryAs, setTryAs] = useState("");
  const [tried, setTried] = useState<TestResult | "running" | null>(null);

  async function add(event: FormEvent) {
    event.preventDefault();
    if (!subject.trim() || !value) {
      setProblem("Say who the key is for, and paste the key.");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      await api.saveModelKey(model, { scope, subject: subject.trim(), label: label.trim(), api_key: value });
      setSubject("");
      setLabel("");
      setValue("");
      await keys.refresh();
      onChanged();
    } catch (cause) {
      setProblem(errorText(cause));
    } finally {
      setBusy(false);
    }
  }

  async function removeKey(key: ModelKey) {
    try {
      await api.deleteModelKey(model, key.id);
      await keys.refresh();
      onChanged();
    } catch (cause) {
      setProblem(errorText(cause));
    }
  }

  async function tryKey() {
    setTried("running");
    try {
      setTried(await api.testModel(model, tryAs.trim() || undefined));
    } catch (cause) {
      setTried({ ok: false, error: errorText(cause) });
    }
  }

  return (
    <section className="keys" aria-labelledby="keys-title" data-testid="model-keys">
      <div>
        <h3 id="keys-title">API keys for people, groups and roles</h3>
        <p className="hint">
          A run uses the key held for the person who started it, then one for their group, then
          one for their role, and the shared key when none fits. Each model call records which
          key it used, never the key.
        </p>
      </div>

      {keys.data && keys.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Held for</th>
                <th scope="col">Note</th>
                <th scope="col">Stored</th>
                <th scope="col" className="fit">
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {keys.data.map((key) => (
                <tr key={key.id}>
                  <td>
                    <span className="chip">{key.scope}</span> {key.subject}
                  </td>
                  <td className="muted">{key.label}</td>
                  <td className="muted">{formatTime(key.created_at)}</td>
                  <td className="fit">
                    <button
                      type="button"
                      className="btn icon small danger"
                      aria-label={`Remove the key for ${key.scope} ${key.subject}`}
                      onClick={() => void removeKey(key)}
                    >
                      <TrashIcon size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <form className="key-add" onSubmit={(event) => void add(event)}>
        <div className="field">
          <label htmlFor="key-scope">Held for a</label>
          <select
            id="key-scope"
            value={scope}
            onChange={(event) => {
              setScope(event.target.value as KeyScope);
              setSubject("");
            }}
          >
            {SCOPES.map((entry) => (
              <option key={entry.id} value={entry.id}>
                {entry.text}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="key-subject">Named</label>
          <input
            id="key-subject"
            list="key-subjects"
            value={subject}
            placeholder={scope === "person" ? "dana@example.org" : scope === "group" ? "payments" : "developer"}
            onChange={(event) => setSubject(event.target.value)}
          />
          <datalist id="key-subjects">
            {subjects(scope, people.data ?? []).map((entry) => (
              <option key={entry} value={entry} />
            ))}
          </datalist>
        </div>
        <div className="field">
          <label htmlFor="key-value">Key</label>
          <input
            id="key-value"
            type="password"
            autoComplete="off"
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="key-label">
            Note <span className="hint">optional</span>
          </label>
          <input
            id="key-label"
            value={label}
            placeholder="For example: Q1 budget"
            onChange={(event) => setLabel(event.target.value)}
          />
        </div>
        <button type="submit" className="btn" disabled={busy}>
          <PlusIcon size={15} /> Add key
        </button>
      </form>
      {problem && (
        <p className="result bad" role="alert">
          {problem}
        </p>
      )}
      <p className="hint">
        Roles and groups come from <a href="#/people">People</a>.
      </p>

      <div className="key-try">
        <div className="field">
          <label htmlFor="key-try-as">Check which key a person's runs use</label>
          <input
            id="key-try-as"
            list="key-people"
            value={tryAs}
            placeholder="dana@example.org"
            onChange={(event) => setTryAs(event.target.value)}
          />
          <datalist id="key-people">
            {people.data?.map((entry) => <option key={entry.name} value={entry.name} />)}
          </datalist>
        </div>
        <button type="button" className="btn" onClick={() => void tryKey()}>
          <BoltIcon size={15} /> Call the model as them
        </button>
      </div>
      {tried === "running" && (
        <p className="banner" role="status">
          Calling the model…
        </p>
      )}
      {tried && tried !== "running" && (
        <p className={`banner ${tried.ok ? "tone-good" : "tone-bad"}`} role="status" data-testid="key-try-result">
          {tried.ok
            ? `It answered using ${scopeText(tried.key_scope)}.`
            : `The call failed using ${scopeText(tried.key_scope)}: ${tried.error}`}
        </p>
      )}
    </section>
  );
}

// ── One model ─────────────────────────────────────────────────────────────

interface Draft {
  name: string;
  preset: string;
  title: string;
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
  preset: model ? presetOf(model).id : "",
  title: model?.title ?? "",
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
  const [found, setFound] = useState<{ ok: boolean; models: string[]; error?: string } | "running" | null>(null);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));
  const preset = PRESETS.find((entry) => entry.id === draft.preset);

  if (!preset) {
    return (
      <div className="card" data-testid="model-editor">
        <div>
          <h2>Connect a model</h2>
          <p className="muted">Where does the model run?</p>
        </div>
        {HOMES.map((home) => (
          <section key={home.id} className="gallery" aria-label={home.text}>
            <div className="gallery-head">
              <h3>{home.text}</h3>
              <span className="hint">{home.help}</span>
            </div>
            <div className="tiles">
              {PRESETS.filter((entry) => entry.home === home.id).map((entry) => (
                <button
                  key={entry.id}
                  type="button"
                  className="tile"
                  onClick={() => set({ preset: entry.id, base_url: entry.baseUrl ?? "" })}
                >
                  <strong>{entry.text}</strong>
                  <small>{entry.help}</small>
                </button>
              ))}
            </div>
          </section>
        ))}
      </div>
    );
  }

  const compatible = preset.provider === "openai_compatible";

  async function save(): Promise<string | null> {
    const name = draft.name || slug(draft.title);
    if (!name || !draft.model_id.trim()) {
      setProblem("Give the model a name and a model id.");
      return null;
    }
    if (compatible && !draft.base_url.trim()) {
      setProblem("Enter the address of the endpoint.");
      return null;
    }
    setBusy(true);
    setProblem(null);
    try {
      const settings: Record<string, unknown> = { ...draft.settings, preset: preset!.id };
      delete settings.region;
      delete settings.access_key_id;
      if (preset!.provider === "bedrock") {
        if (draft.region.trim()) settings.region = draft.region.trim();
        if (draft.access_key_id.trim()) settings.access_key_id = draft.access_key_id.trim();
      }
      await api.saveModel(name, {
        title: draft.title.trim(),
        provider: preset!.provider,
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

  async function discover() {
    setFound("running");
    try {
      setFound(await api.discoverModels(draft.base_url.trim(), draft.api_key, draft.name));
    } catch (cause) {
      setFound({ ok: false, models: [], error: errorText(cause) });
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

  return (
    <div className="card" data-testid="model-editor">
      <form
        className="stack"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          void save();
        }}
      >
        <div className="row-head">
          <div>
            <h2>{isNew ? `Connect ${preset.text}` : draft.title}</h2>
            <p className="muted">
              {HOMES.find((home) => home.id === preset.home)?.text}, {preset.text}. {preset.help}
            </p>
          </div>
          {isNew && (
            <button type="button" className="btn small quiet" onClick={() => set({ preset: "" })}>
              Choose another
            </button>
          )}
        </div>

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

        {compatible && (
          <div className="field">
            <label htmlFor="model-url">Endpoint address</label>
            <input
              id="model-url"
              className="code"
              value={draft.base_url}
              placeholder="https://your-endpoint.example/v1"
              onChange={(event) => set({ base_url: event.target.value })}
            />
            <span className="hint">
              The address this server can reach, ending before /chat/completions.
              {preset.home === "self"
                ? " From a container, a server on the same machine is host.docker.internal, not localhost."
                : ""}
            </span>
          </div>
        )}

        {preset.provider === "bedrock" && (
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
              <label htmlFor="model-access-key">AWS access key id</label>
              <input
                id="model-access-key"
                className="code"
                value={draft.access_key_id}
                onChange={(event) => set({ access_key_id: event.target.value })}
              />
            </div>
          </div>
        )}

        {preset.key !== "none" && (
          <div className="field">
            <label htmlFor="model-key">
              Shared {(preset.keyLabel ?? "API key").replace(/^./, (first) => first.toLowerCase())}{" "}
              {preset.key === "optional" && <span className="hint">optional</span>}
            </label>
            <input
              id="model-key"
              type="password"
              autoComplete="off"
              value={draft.api_key}
              placeholder={draft.has_secret ? "A key is stored. Leave empty to keep it." : ""}
              onChange={(event) => set({ api_key: event.target.value })}
            />
            <span className="hint">
              {preset.keyHint ?? "Used when no person, group or role key fits."} Stored encrypted
              and never shown again. Agents and sandboxes do not receive it.
            </span>
          </div>
        )}

        <div className="field">
          <label htmlFor="model-id">Model id</label>
          <div className="with-button">
            <input
              id="model-id"
              className="code"
              list="model-ids"
              value={draft.model_id}
              placeholder={preset.modelHint}
              onChange={(event) => set({ model_id: event.target.value })}
              required
            />
            {compatible && (
              <button
                type="button"
                className="btn"
                disabled={found === "running" || !draft.base_url.trim()}
                onClick={() => void discover()}
              >
                <SearchIcon size={15} /> {found === "running" ? "Asking…" : "List models"}
              </button>
            )}
          </div>
          <datalist id="model-ids">
            {found && found !== "running" && found.models.map((id) => <option key={id} value={id} />)}
          </datalist>
          {found && found !== "running" && !found.ok && (
            <span className="result bad" role="alert">
              The endpoint did not list its models: {found.error}
            </span>
          )}
          {found && found !== "running" && found.ok && (
            <div className="found" data-testid="found-models">
              {found.models.length === 0 && <span className="hint">The endpoint lists no models.</span>}
              {found.models.slice(0, 40).map((id) => (
                <button
                  key={id}
                  type="button"
                  className={`chip pick ${id === draft.model_id ? "on" : ""}`}
                  onClick={() => set({ model_id: id })}
                >
                  {id}
                </button>
              ))}
            </div>
          )}
        </div>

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

      {!isNew && preset.key !== "none" && (
        <KeysPanel model={draft.name} onChanged={() => onSaved(draft.name)} />
      )}
    </div>
  );
}

// ── The catalogue ─────────────────────────────────────────────────────────

export function ModelsPage() {
  const models = useLoaded(api.models);
  const [picked, setPicked] = useState<string | null>(null);
  // Rebuilt when the person picks another entry, not when a save names a new one.
  const [session, setSession] = useState(0);
  const [filter, setFilter] = useState("");
  const pick = (name: string | null) => {
    setPicked(name);
    setSession((count) => count + 1);
  };
  const current = picked ?? models.data?.[0]?.name ?? NEW;
  const model = models.data?.find((entry) => entry.name === current);

  useEffect(() => setFilter(""), [session]);

  const wanted = filter.trim().toLowerCase();
  const shown = (models.data ?? []).filter(
    (entry) =>
      !wanted ||
      `${entry.title} ${entry.model_id} ${presetOf(entry).text} ${host(entry)}`.toLowerCase().includes(wanted),
  );

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Models</h1>
          <p className="muted">
            Every model your agents may use: a vendor's, one behind your gateway, or one you host
            yourself. Connect it once, decide whose key pays for it, and pick it on any agent.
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

      <div className="workbench wide-list">
        <div className="stack">
          <div className="search">
            <SearchIcon size={16} />
            <input
              type="search"
              aria-label="Find a model"
              placeholder="Find a model"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
            />
          </div>
          <div data-testid="picklist" className="stack">
            {HOMES.map((home) => {
              const entries = shown.filter((entry) => presetOf(entry).home === home.id);
              if (entries.length === 0) return null;
              return (
                <section key={home.id} aria-label={home.text}>
                  <h3 className="group-title">
                    {home.text} <span className="count">{entries.length}</span>
                  </h3>
                  <ul className="picklist">
                    {entries.map((entry) => (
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
                            {presetOf(entry).text}
                            {host(entry) ? ` at ${host(entry)}` : ""}
                          </span>
                          <span className="sub code">{entry.model_id}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
            {models.data && shown.length === 0 && <p className="muted">No model matches.</p>}
          </div>
        </div>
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
