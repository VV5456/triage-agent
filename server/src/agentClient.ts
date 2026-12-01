// Talks to the Python LangGraph agent service (agent/service.py).
// An interface so the API tests can swap in a fake agent.

export type AgentStatus =
  | "awaiting_approval"
  | "posted"
  | "post_failed"
  | "rejected"
  | "failed"
  | "running"
  | "not_found";

export interface AgentSnapshot {
  thread_id: string;
  status: AgentStatus;
  error?: string;
  repo?: string;
  issue_number?: number;
  issue?: Record<string, unknown>;
  candidates?: Record<string, unknown>[];
  files?: Record<string, unknown>[];
  result?: Record<string, unknown> | null;
  decision?: Record<string, unknown> | null;
  post?: Record<string, unknown> | null;
  output_path?: string | null;
  trace?: Record<string, unknown>[];
}

export interface Decision {
  action: "approve" | "reject";
  reply?: string;
  labels?: string[];
  reviewer?: string;
}

export interface AgentClient {
  health(): Promise<{ ok: boolean; target_repo?: string; post_repo?: string | null }>;
  triage(input: { issue_number: number; repo?: string; thread_id: string }): Promise<AgentSnapshot>;
  decide(threadId: string, decision: Decision): Promise<AgentSnapshot>;
}

export class AgentError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

export function httpAgentClient(baseUrl: string, timeoutMs = 10 * 60 * 1000): AgentClient {
  async function call<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${baseUrl.replace(/\/$/, "")}${path}`, {
      ...init,
      headers: { "content-type": "application/json" },
      signal: init?.signal ?? AbortSignal.timeout(timeoutMs),
    });
    const text = await res.text();
    if (!res.ok) {
      let detail = text;
      try {
        detail = JSON.stringify(JSON.parse(text).detail ?? text);
      } catch {
        /* keep raw text */
      }
      throw new AgentError(`Agent service ${res.status}: ${detail.slice(0, 300)}`, res.status);
    }
    return JSON.parse(text) as T;
  }

  return {
    health: () => call("/health", { signal: AbortSignal.timeout(3000) } as RequestInit),
    triage: (input) => call("/triage", { method: "POST", body: JSON.stringify(input) }),
    decide: (threadId, decision) =>
      call(`/triage/${encodeURIComponent(threadId)}/decision`, {
        method: "POST",
        body: JSON.stringify(decision),
      }),
  };
}
