import { useEffect, useId, useState } from "react";
import { type Branding, type Workflow, api } from "./api";
import { InboxIcon, RunsIcon } from "./components/icons";
import { useActor, usePolling, useRoute } from "./hooks";
import { ApprovalsPage } from "./pages/ApprovalsPage";
import { RunPage } from "./pages/RunPage";
import { RunsPage } from "./pages/RunsPage";

function applyBranding(branding: Branding): void {
  document.title = branding.name;
  const style = document.documentElement.style;
  style.setProperty("--brand-primary", branding.colours.primary);
  style.setProperty("--color-accent", branding.colours.accent);
  style.setProperty("--color-background", branding.colours.background);
  style.setProperty("--color-foreground", branding.colours.text);
}

export function App() {
  const route = useRoute();
  const [branding, setBranding] = useState<Branding | null>(null);
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [actor, setActor] = useActor();
  const inbox = usePolling(api.inbox, 3000);
  const actorId = useId();

  useEffect(() => {
    api
      .branding()
      .then((loaded) => {
        applyBranding(loaded);
        setBranding(loaded);
      })
      .catch(() => undefined);
    api
      .workflow()
      .then(setWorkflow)
      .catch(() => undefined);
  }, []);

  const runMatch = /^\/runs\/([0-9a-f-]{36})$/.exec(route);
  const section = route.startsWith("/approvals") ? "approvals" : "runs";
  const waiting = inbox.data?.length ?? 0;

  return (
    <div className="shell">
      <a className="skip" href="#main">
        Skip to content
      </a>
      <aside className="sidebar">
        <div className="brand">
          <span className="logo" aria-hidden="true">
            {branding?.logo_text ?? ""}
          </span>
          <span className="product" data-testid="product-name">
            {branding?.name ?? ""}
          </span>
        </div>
        <nav aria-label="Main">
          <a href="#/runs" aria-current={section === "runs" ? "page" : undefined}>
            <RunsIcon /> Runs
          </a>
          <a href="#/approvals" aria-current={section === "approvals" ? "page" : undefined}>
            <InboxIcon /> Approvals
            {waiting > 0 && (
              <span className="badge" data-testid="inbox-count">
                <span className="sr-only">waiting: </span>
                {waiting}
              </span>
            )}
          </a>
        </nav>
        <div className="actor">
          <label htmlFor={actorId}>Acting as</label>
          <input
            id={actorId}
            value={actor}
            onChange={(event) => setActor(event.target.value)}
            placeholder="Your name"
            autoComplete="name"
          />
          <p className="hint">Recorded on every decision you make.</p>
        </div>
      </aside>

      <main id="main" tabIndex={-1}>
        {runMatch?.[1] ? (
          <RunPage
            key={runMatch[1]}
            runId={runMatch[1]}
            workflow={workflow}
            actor={actor}
            onActor={setActor}
          />
        ) : section === "approvals" ? (
          <ApprovalsPage
            inbox={inbox.data}
            error={inbox.error}
            actor={actor}
            onActor={setActor}
            onDecided={() => void inbox.refresh()}
          />
        ) : (
          <RunsPage />
        )}
      </main>
    </div>
  );
}
