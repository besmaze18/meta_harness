import { type FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { navigate } from "../hooks";
import { PlayIcon } from "./icons";

/** Start a run from a ticket typed in here. The tracker backlog replaces this later. */
export function StartRunDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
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

  useEffect(() => {
    if (!open) return;
    api
      .projects()
      .then((names) => {
        setProjects(names);
        setProject((current) => (names.includes(current) ? current : (names[0] ?? current)));
      })
      .catch(() => undefined); // the list stays as it was; starting the run reports any problem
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
          The run takes this ticket through the lane and pauses wherever a person must decide.
        </p>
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
