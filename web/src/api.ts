export type Status =
  | "running"
  | "awaiting_approval"
  | "posting"
  | "posted"
  | "post_failed"
  | "rejected"
  | "failed";

export interface Duplicate {
  number: number;
  reason: string;
  confidence: number;
}

export interface TriageResult {
  summary: string;
  duplicates: Duplicate[];
  labels: string[];
  files: { path: string; reason: string }[];
  reply: string;
  needs_more_search?: boolean;
}

export interface Candidate {
  number: number;
  title: string;
  state: string;
  url: string;
  labels: string[];
}

export interface TraceEvent {
  ts: string;
  node: string;
  ms: number;
  usage?: { total_tokens?: number };
  [key: string]: unknown;
}

export interface Triage {
  _id: string;
  repo: string;
  issueNumber: number;
  status: Status;
  issue?: { number: number; title: string; body: string; url: string; author: string; created_at: string };
  candidates: Candidate[];
  files: { path: string; url: string }[];
  result?: TriageResult;
  decision?: { action: string; reply: string; labels: string[]; edited: boolean };
  post?: { posted_to?: string; url?: string; mode?: string; error?: string };
  trace: TraceEvent[];
  error?: string;
  createdAt: string;
  updatedAt: string;
}

export interface Health {
  ok: boolean;
  db: boolean;
  agent: boolean;
  targetRepo: string;
  postRepo: string | null;
}

export interface EvalSummary {
  n: number;
  errors: number;
  "hit@1": number | null;
  "hit@3": number | null;
  retrieval_recall: number | null;
  label_precision: number | null;
  label_recall: number | null;
  valid_output_rate: number | null;
  avg_tokens: number | null;
  median_seconds: number | null;
}

export interface EvalRun {
  file: string;
  agent: string;
  label: string;
  model: string;
  created_at: string;
  summary: EvalSummary;
}

export interface EvalItem {
  number: number;
  duplicate_of: number;
  predicted_duplicates: number[];
  "hit@3": boolean;
  retrieved: boolean | null;
  gold_labels: string[];
  predicted_labels: string[];
  error?: string | null;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { "content-type": "application/json" },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error ?? `Request failed (${res.status})`);
  return body as T;
}

export const api = {
  health: () => call<Health>("/health"),
  list: () => call<Triage[]>("/triages"),
  get: (id: string) => call<Triage>(`/triages/${id}`),
  create: (issueNumber: number, repo?: string) =>
    call<Triage>("/triages", { method: "POST", body: JSON.stringify({ issueNumber, repo: repo || undefined }) }),
  decide: (id: string, body: { action: "approve" | "reject"; reply?: string; labels?: string[] }) =>
    call<Triage>(`/triages/${id}/decision`, { method: "POST", body: JSON.stringify(body) }),
  evals: () => call<EvalRun[]>("/evals"),
  evalRun: (file: string) => call<EvalRun & { items: EvalItem[] }>(`/evals/${encodeURIComponent(file)}`),
};

export const STATUS_LABEL: Record<Status, string> = {
  running: "Running",
  awaiting_approval: "Awaiting approval",
  posting: "Posting",
  posted: "Posted",
  post_failed: "Post failed",
  rejected: "Rejected",
  failed: "Failed",
};
