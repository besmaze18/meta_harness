export interface Branding {
  name: string;
  logo_text: string;
  colours: { primary: string; accent: string; background: string; text: string };
}

export interface Run {
  id: string;
  tracker_key: string;
  project: string;
  title: string | null;
  risk_class: string | null;
  status: string;
  current_stage: string | null;
  created_at: string;
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`, { headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new Error(`${path} answered ${response.status}`);
  }
  return (await response.json()) as T;
}

export const fetchBranding = () => get<Branding>("/branding");
export const fetchRuns = () => get<Run[]>("/runs");
