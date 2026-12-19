import { useEffect, useId, useState } from "react";
import { type Branding, api } from "./api";
import {
  AgentIcon,
  FlowIcon,
  InboxIcon,
  LogsIcon,
  ModelIcon,
  PersonIcon,
  PlugIcon,
  RunsIcon,
} from "./components/icons";
import { useActor, usePolling, useRoute } from "./hooks";
import { AgentsPage } from "./pages/AgentsPage";
import { ApprovalsPage } from "./pages/ApprovalsPage";
import { ConnectorsPage } from "./pages/ConnectorsPage";
import { LogsPage } from "./pages/LogsPage";
import { ModelsPage } from "./pages/ModelsPage";
import { PeoplePage } from "./pages/PeoplePage";
import { RunPage } from "./pages/RunPage";
import { RunsPage } from "./pages/RunsPage";
import { WorkflowBuilder } from "./pages/WorkflowBuilder";
import { WorkflowsPage } from "./pages/WorkflowsPage";

function applyBranding(branding: Branding): void {
  document.title = branding.name;
  const style = document.documentElement.style;
  style.setProperty("--rail", branding.colours.primary);
  style.setProperty("--line", branding.colours.accent);
  style.setProperty("--paper", branding.colours.background);
  style.setProperty("--ink", branding.colours.text);
}

const OPERATE = [
  { section: "runs", text: "Runs", icon: <RunsIcon /> },
  { section: "approvals", text: "Approvals", icon: <InboxIcon /> },
  { section: "logs", text: "Logs", icon: <LogsIcon /> },
];
const BUILD = [
  { section: "workflows", text: "Workflows", icon: <FlowIcon /> },
  { section: "agents", text: "Agents", icon: <AgentIcon /> },
  { section: "models", text: "Models", icon: <ModelIcon /> },
  { section: "people", text: "People", icon: <PersonIcon /> },
  { section: "connectors", text: "Connectors", icon: <PlugIcon /> },
];

export function App() {
  const route = useRoute();
  const [branding, setBranding] = useState<Branding | null>(null);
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
  }, []);

  const [path = "", search = ""] = route.split("?");
  const params = new URLSearchParams(search);
  const parts = path.split("/").filter(Boolean);
  const section = parts[0] ?? "runs";
  const item = parts[1];
  const waiting = inbox.data?.length ?? 0;

  const link = ({ section: target, text, icon }: (typeof OPERATE)[number]) => (
    <a key={target} href={`#/${target}`} aria-current={section === target ? "page" : undefined}>
      {icon} {text}
      {target === "approvals" && waiting > 0 && (
        <span className="badge" data-testid="inbox-count">
          <span className="sr-only">waiting: </span>
          {waiting}
        </span>
      )}
    </a>
  );

  let page;
  if (section === "runs" && item) {
    page = <RunPage key={item} runId={item} actor={actor} onActor={setActor} />;
  } else if (section === "approvals") {
    page = (
      <ApprovalsPage
        inbox={inbox.data}
        error={inbox.error}
        actor={actor}
        onActor={setActor}
        onDecided={() => void inbox.refresh()}
      />
    );
  } else if (section === "logs") {
    page = <LogsPage key={params.get("run") ?? ""} runId={params.get("run") ?? ""} />;
  } else if (section === "workflows" && item) {
    page = (
      <WorkflowBuilder
        key={item + search}
        name={item}
        copyOf={params.get("copy")}
        justSaved={params.get("saved") === "1"}
      />
    );
  } else if (section === "workflows") {
    page = <WorkflowsPage />;
  } else if (section === "agents") {
    page = <AgentsPage tab={item === "skills" ? "skills" : "agents"} />;
  } else if (section === "models") {
    page = <ModelsPage />;
  } else if (section === "people") {
    page = <PeoplePage />;
  } else if (section === "connectors") {
    page = <ConnectorsPage />;
  } else {
    page = <RunsPage />;
  }

  return (
    <div className="shell">
      <a className="skip" href="#main">
        Skip to content
      </a>
      <aside className="rail">
        <div className="brand">
          <span className="logo" aria-hidden="true">
            {branding?.logo_text ?? ""}
          </span>
          <span className="product" data-testid="product-name">
            {branding?.name ?? ""}
          </span>
        </div>
        <nav aria-label="Operate">
          <span className="group">Operate</span>
          {OPERATE.map(link)}
        </nav>
        <nav aria-label="Build">
          <span className="group">Build</span>
          {BUILD.map(link)}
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
          <span className="hint">Recorded on every decision you make.</span>
        </div>
      </aside>

      <main id="main" tabIndex={-1}>
        {page}
      </main>
    </div>
  );
}
