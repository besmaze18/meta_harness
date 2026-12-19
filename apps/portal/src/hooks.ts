import { useCallback, useEffect, useRef, useState } from "react";

export interface Polled<T> {
  data: T | null;
  error: string | null;
  refresh: () => Promise<void>;
}

/** Load now, then again every `intervalMs` while `active`. Keeps the last good data on error. */
export function usePolling<T>(load: () => Promise<T>, intervalMs: number, active = true): Polled<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const loader = useRef(load);
  loader.current = load;

  const refresh = useCallback(async () => {
    try {
      setData(await loader.current());
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }, []);

  useEffect(() => {
    void refresh();
    if (!active) return;
    const timer = window.setInterval(() => void refresh(), intervalMs);
    return () => window.clearInterval(timer);
  }, [refresh, intervalMs, active]);

  return { data, error, refresh };
}

/** The part of the address after "#", e.g. "/runs/123". */
export function useRoute(): string {
  const read = () => window.location.hash.replace(/^#/, "") || "/runs";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const onChange = () => setRoute(read());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

export function navigate(route: string): void {
  window.location.hash = route;
}

const ACTOR_KEY = "portal.actor";

/** Who is acting. Typed in by the person until sign-in arrives. */
export function useActor(): [string, (name: string) => void] {
  const [actor, setActor] = useState(() => window.localStorage.getItem(ACTOR_KEY) ?? "");
  const update = useCallback((name: string) => {
    window.localStorage.setItem(ACTOR_KEY, name);
    setActor(name);
  }, []);
  return [actor, update];
}
