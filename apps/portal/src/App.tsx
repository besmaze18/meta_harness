import { useCallback, useEffect, useState } from "react";
import { type Branding, type Run, fetchBranding, fetchRuns } from "./api";

const REFRESH_MS = 5000;

function applyBranding(branding: Branding): void {
  document.title = branding.name;
  const style = document.documentElement.style;
  style.setProperty("--primary", branding.colours.primary);
  style.setProperty("--accent", branding.colours.accent);
  style.setProperty("--background", branding.colours.background);
  style.setProperty("--text", branding.colours.text);
}

function label(value: string): string {
  const words = value.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function App() {
  const [branding, setBranding] = useState<Branding | null>(null);
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setRuns(await fetchRuns());
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }, []);

  useEffect(() => {
    fetchBranding()
      .then((loaded) => {
        applyBranding(loaded);
        setBranding(loaded);
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);

  return (
    <div className="shell">
      <header className="topbar">
        <span className="logo" aria-hidden="true">
          {branding?.logo_text ?? ""}
        </span>
        <span className="product" data-testid="product-name">
          {branding?.name ?? ""}
        </span>
        <nav aria-label="Main">
          <a className="active" href="/">
            Runs
          </a>
        </nav>
      </header>

      <main>
        <div className="heading">
          <h1>Runs</h1>
          <button type="button" onClick={() => void refresh()}>
            Refresh
          </button>
        </div>

        {error && (
          <p className="notice error" role="alert">
            The run list could not be loaded: {error}
          </p>
        )}

        {runs === null && !error && <p className="notice">Loading runs…</p>}

        {runs !== null && runs.length === 0 && (
          <p className="notice">No runs yet. A run appears here as soon as one is started.</p>
        )}

        {runs !== null && runs.length > 0 && (
          <table data-testid="runs-table">
            <thead>
              <tr>
                <th scope="col">Ticket</th>
                <th scope="col">Title</th>
                <th scope="col">Project</th>
                <th scope="col">Risk class</th>
                <th scope="col">Stage</th>
                <th scope="col">Status</th>
                <th scope="col">Started</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id} data-run-id={run.id}>
                  <td className="key">{run.tracker_key}</td>
                  <td>{run.title ?? "—"}</td>
                  <td>{run.project}</td>
                  <td>{run.risk_class ?? "Not classified"}</td>
                  <td>{run.current_stage ? label(run.current_stage) : "—"}</td>
                  <td>
                    <span className={`status status-${run.status}`}>{label(run.status)}</span>
                  </td>
                  <td>{formatTime(run.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </main>
    </div>
  );
}
