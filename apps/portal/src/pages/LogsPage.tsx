import { Fragment, useEffect, useRef, useState } from "react";
import { type LedgerEvent, type LogEvent, type Run, api } from "../api";
import { SearchIcon } from "../components/icons";
import { describe, formatTime } from "../format";
import { errorText, navigate, useLoaded } from "../hooks";

/** Kinds grouped by their first word, so "gate" finds every gate event. */
function groups(kinds: string[]): string[] {
  return [...new Set(kinds.filter((kind) => kind.includes(".")).map((kind) => kind.split(".")[0]!))].sort();
}

export function LogsPage({ runId }: { runId: string }) {
  const [text, setText] = useState("");
  const [kind, setKind] = useState("");
  const [stage, setStage] = useState("");
  const [events, setEvents] = useState<LogEvent[] | null>(null);
  const [older, setOlder] = useState<number | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [live, setLive] = useState(true);
  const kinds = useLoaded(api.logKinds);
  const runs = useLoaded(api.runs);
  const request = useRef(0);
  const paged = useRef(false); // true once the person has loaded older pages

  const filters = { run_id: runId, kind, stage: stage.trim(), q: text.trim() };
  const key = JSON.stringify(filters);

  // Load the newest page when a filter changes, and keep it fresh while live.
  useEffect(() => {
    let stopped = false;
    const load = async () => {
      const mine = ++request.current;
      try {
        const page = await api.logs(JSON.parse(key) as typeof filters);
        if (stopped || mine !== request.current) return;
        setEvents((current) => {
          // Keep older pages the person already loaded below the fresh first page.
          const oldest = page.events[page.events.length - 1]?.seq ?? Infinity;
          const tail = current?.filter((event) => event.seq < oldest) ?? [];
          return [...page.events, ...tail];
        });
        if (!paged.current) setOlder(page.next_before);
        setProblem(null);
      } catch (cause) {
        if (!stopped) setProblem(errorText(cause));
      }
    };
    setEvents(null);
    setOlder(null);
    paged.current = false;
    const wait = window.setTimeout(() => void load(), 250);
    const timer = live ? window.setInterval(() => void load(), 4000) : undefined;
    return () => {
      stopped = true;
      window.clearTimeout(wait);
      window.clearInterval(timer);
    };
    // `key` stands for the filters.
  }, [key, live]);

  async function loadOlder() {
    if (older === null) return;
    paged.current = true;
    try {
      const page = await api.logs({ ...filters, before: older });
      setEvents((current) => [...(current ?? []), ...page.events]);
      setOlder(page.next_before);
    } catch (cause) {
      setProblem(errorText(cause));
    }
  }

  const run: Run | undefined = runs.data?.find((entry) => entry.id === runId);

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Logs</h1>
          <p className="muted">
            Every stage change, gate result, model call, sandbox job, decision and outside write,
            straight from the ledger. Select a row to see the full record.
          </p>
        </div>
        <label className="check">
          <input type="checkbox" checked={live} onChange={(event) => setLive(event.target.checked)} />
          <span>Follow new events</span>
        </label>
      </header>

      <div className="card">
        <div className="filters">
          <div className="field">
            <label htmlFor="log-text">Search</label>
            <div className="search">
              <SearchIcon size={16} />
              <input
                id="log-text"
                type="search"
                value={text}
                placeholder="A ticket key, a name, any text in the record"
                onChange={(event) => setText(event.target.value)}
              />
            </div>
          </div>
          <div className="field">
            <label htmlFor="log-run">Run</label>
            <select
              id="log-run"
              value={runId}
              onChange={(event) =>
                navigate(event.target.value ? `/logs?run=${event.target.value}` : "/logs")
              }
            >
              <option value="">All runs</option>
              {runId && !run && <option value={runId}>{runId.slice(0, 8)}</option>}
              {runs.data?.slice(0, 200).map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entry.tracker_key} {entry.title ?? ""}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="log-kind">Kind</label>
            <select id="log-kind" value={kind} onChange={(event) => setKind(event.target.value)}>
              <option value="">All kinds</option>
              {groups(kinds.data ?? []).map((entry) => (
                <option key={entry} value={`${entry}.`}>
                  {entry} (all)
                </option>
              ))}
              {kinds.data?.map((entry) => (
                <option key={entry} value={entry}>
                  {entry}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="log-stage">Stage</label>
            <input
              id="log-stage"
              value={stage}
              placeholder="For example: build"
              onChange={(event) => setStage(event.target.value)}
            />
          </div>
          <button
            type="button"
            className="btn quiet"
            onClick={() => {
              setText("");
              setKind("");
              setStage("");
              if (runId) navigate("/logs");
            }}
          >
            Clear
          </button>
        </div>
      </div>

      {problem && (
        <p className="banner tone-bad" role="alert">
          The logs could not be loaded: {problem}
        </p>
      )}

      <div className="card flush">
        <div className="table-wrap">
          <table data-testid="log-table">
            <thead>
              <tr>
                <th scope="col" className="fit">
                  When
                </th>
                <th scope="col">Run</th>
                <th scope="col">What happened</th>
                <th scope="col">Kind</th>
              </tr>
            </thead>
            <tbody>
              {events === null && !problem && (
                <tr>
                  <td colSpan={4} className="muted">
                    Loading…
                  </td>
                </tr>
              )}
              {events?.length === 0 && (
                <tr>
                  <td colSpan={4} className="muted">
                    Nothing matches. Widen the search or clear a filter.
                  </td>
                </tr>
              )}
              {events?.map((event) => {
                const { text: summary, tone } = describe(event as unknown as LedgerEvent);
                const expanded = open === event.seq;
                return (
                  <Fragment key={event.seq}>
                    <tr
                      className={`log-row tone-${tone}`}
                      tabIndex={0}
                      aria-expanded={expanded}
                      onClick={() => setOpen(expanded ? null : event.seq)}
                      onKeyDown={(press) => {
                        if (press.key === "Enter" || press.key === " ") {
                          press.preventDefault();
                          setOpen(expanded ? null : event.seq);
                        }
                      }}
                    >
                      <td className="when fit">{formatTime(event.created_at)}</td>
                      <td>
                        {event.run_id ? (
                          <a href={`#/runs/${event.run_id}`} onClick={(click) => click.stopPropagation()}>
                            {event.tracker_key ?? event.run_id.slice(0, 8)}
                          </a>
                        ) : (
                          <span className="muted">{event.chain_id}</span>
                        )}
                      </td>
                      <td>{summary}</td>
                      <td className="kind">{event.kind}</td>
                    </tr>
                    {expanded && (
                      <tr className="log-detail">
                        <td colSpan={4}>
                          <dl className="facts">
                            <div>
                              <dt>Sequence</dt>
                              <dd>{event.seq}</dd>
                            </div>
                            <div>
                              <dt>Chain</dt>
                              <dd className="code">{event.chain_id}</dd>
                            </div>
                            <div>
                              <dt>Hash</dt>
                              <dd className="code">{event.hash}</dd>
                            </div>
                          </dl>
                          <pre className="json" data-testid="log-payload">
                            {JSON.stringify(event.payload, null, 2)}
                          </pre>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {older !== null && events !== null && events.length > 0 && (
        <button type="button" className="btn" style={{ alignSelf: "center" }} onClick={() => void loadOlder()}>
          Load older events
        </button>
      )}
    </>
  );
}
