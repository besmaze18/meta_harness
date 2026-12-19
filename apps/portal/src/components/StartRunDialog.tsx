import { type FormEvent, useEffect, useRef, useState } from "react";
import { type Connector, type Workflow, api } from "../api";
import { currentActor, navigate } from "../hooks";
import { PlayIcon } from "./icons";

/** Start a run from a ticket typed in here. The tracker backlog replaces this later. */
interface Props {
  open: boolean;
  onClose: () => void;
  workflow?: string;
}

const TRACKERS = ["github", "jira", "azure_devops"];

export function StartRunDialog({ open, onClose, workflow: preset }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [trackerKey, setTrackerKey] = useState("");
  const [title, setTitle] = useState("");
  const [project, setProject] = useState("demo");
  const [description, setDescription] = useState("");
  const [riskClass, setRiskClass] = useState("R1");
  const [errors, setErrors] = useState<{ trackerKey?: string; title?: string }>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [projects, setProjects] = useState<string[]>(["demo"]);
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [workflow, setWorkflow] = useState(preset ?? "feature");
  const [trackers, setTrackers] = useState<Connector[]>([]);
  const [tracker, setTracker] = useState("");
  const [importing, setImporting] = useState(false);
  const [importNote, setImportNote] = useState<{ ok: boolean; text: string } | null>(null);

  async function importTicket() {
    if (!tracker || !trackerKey.trim()) {
      setImportNote({ ok: false, text: "Enter the ticket key first, then import." });
      return;
    }
    setImporting(true);
    setImportNote(null);
    try {
      const ticket = await api.ticket(tracker, trackerKey.trim());
      setTitle(ticket.title);
      setDescription(ticket.description);
      setTrackerKey(ticket.key);
      setImportNote({ ok: true, text: `Imported ${ticket.key}.` });
    } catch (cause) {
      setImportNote({ ok: false, text: cause instanceof Error ? cause.message : String(cause) });
    } finally {
      setImporting(false);
    }
  }

  useEffect(() => {
    if (!open) return;
    api
      .projects()
      .then((names) => {
        setProjects(names);
        setProject((current) => (names.includes(current) ? current : (names[0] ?? current)));
      })
      .catch(() => undefined); // the list stays as it was; starting the run reports any problem
    api
      .workflows()
      .then((list) => {
        setWorkflows(list);
        setWorkflow((current) =>
          list.some((entry) => entry.name === current) ? current : (list[0]?.name ?? current),
        );
      })
      .catch(() => undefined);
    api
      .connectors()
      .then((list) => {
        const usable = list.filter((entry) => TRACKERS.includes(entry.kind) && entry.has_secret);
        setTrackers(usable);
        setTracker((current) => current || (usable[0]?.name ?? ""));
      })
      .catch(() => undefined);
  }, [open]);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems: { trackerKey?: string; title?: string } = {};
    if (!trackerKey.trim()) problems.trackerKey = "Enter the ticket key, for example DEMO-12.";
    if (!title.trim()) problems.title = "Enter a short title for the work.";
    setErrors(problems);
    if (problems.trackerKey || problems.title) return;

    setBusy(true);
    setFailure(null);
    try {
      const run = await api.startRun({
        tracker_key: trackerKey.trim(),
        project: project.trim() || "demo",
        workflow,
        ...(currentActor() ? { started_by: currentActor() } : {}),
        title: title.trim(),
        ticket: { summary: title.trim(), description: description.trim(), risk_class: riskClass },
      });
      setTrackerKey("");
      setTitle("");
      setDescription("");
      onClose();
      navigate(`/runs/${run.id}`);
    } catch (cause) {
      setFailure(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="start-run-title">
      <form onSubmit={(event) => void submit(event)} noValidate>
        <h2 id="start-run-title">Start a run</h2>
        <p className="muted">
          The run takes this ticket through the workflow and pauses wherever a person must decide.
        </p>
        <div className="field">
          <label htmlFor="run-workflow">Workflow</label>
          <select
            id="run-workflow"
            value={workflow}
            onChange={(event) => setWorkflow(event.target.value)}
          >
            {workflows.length === 0 && <option value={workflow}>{workflow}</option>}
            {workflows.map((entry) => (
              <option key={entry.name} value={entry.name}>
                {entry.title ?? entry.name} ({entry.stages.length} stages)
              </option>
            ))}
          </select>
        </div>
        <div className="grid-2">
          <div className="field">
            <label htmlFor="run-key">Ticket key</label>
            <input
              id="run-key"
              value={trackerKey}
              onChange={(event) => setTrackerKey(event.target.value)}
              placeholder="DEMO-12"
              aria-invalid={errors.trackerKey ? true : undefined}
              aria-describedby={errors.trackerKey ? "run-key-error" : undefined}
              autoFocus
            />
            {errors.trackerKey && (
              <p className="field-error" id="run-key-error" role="alert">
                {errors.trackerKey}
              </p>
            )}
          </div>
          <div className="field">
            <label htmlFor="run-project">Project</label>
            <select
              id="run-project"
              value={project}
              onChange={(event) => setProject(event.target.value)}
            >
              {projects.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </div>
        </div>
        {trackers.length > 0 && (
          <div className="import">
            <div className="field">
              <label htmlFor="run-tracker">Import from</label>
              <select
                id="run-tracker"
                value={tracker}
                onChange={(event) => setTracker(event.target.value)}
              >
                {trackers.map((entry) => (
                  <option key={entry.name} value={entry.name}>
                    {entry.title}
                  </option>
                ))}
              </select>
            </div>
            <p className={`result ${importNote ? (importNote.ok ? "ok" : "bad") : "muted"}`} role="status">
              {importNote?.text ?? "Fills the title and description from the ticket key above."}
            </p>
            <button
              type="button"
              className="btn"
              disabled={importing}
              onClick={() => void importTicket()}
            >
              {importing ? "Importing…" : "Import ticket"}
            </button>
          </div>
        )}
        <div className="field">
          <label htmlFor="run-title">Title</label>
          <input
            id="run-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="Send a reminder before a permit expires"
            aria-invalid={errors.title ? true : undefined}
            aria-describedby={errors.title ? "run-title-error" : undefined}
          />
          {errors.title && (
            <p className="field-error" id="run-title-error" role="alert">
              {errors.title}
            </p>
          )}
        </div>
        <div className="field">
          <label htmlFor="run-description">
            Description <span className="hint">optional</span>
          </label>
          <textarea
            id="run-description"
            rows={4}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="run-risk">Risk class</label>
          <select
            id="run-risk"
            value={riskClass}
            onChange={(event) => setRiskClass(event.target.value)}
          >
            <option value="R1">R1: routine change</option>
            <option value="R2">R2: needs spec approval too</option>
          </select>
        </div>
        {failure && (
          <p className="banner tone-bad" role="alert">
            The run was not started: {failure}
          </p>
        )}
        <div className="actions end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn primary" disabled={busy}>
            <PlayIcon /> {busy ? "Starting…" : "Start run"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
