/** Client for managing desktop agent access (the Call setup page). */

export interface AgentTokenInfo {
  id: string;
  name: string;
  prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface AgentTokenCreated extends AgentTokenInfo {
  /** Shown once, never returned again. */
  token: string;
}

const BASE = process.env.NEXT_PUBLIC_API_URL
  ? `${process.env.NEXT_PUBLIC_API_URL}/api`
  : "/api";

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json" },
    credentials: "include",
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      // keep the status text
    }
    throw new Error(detail);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export const agentTokensApi = {
  list: () => call<AgentTokenInfo[]>("/agent-tokens"),
  create: (name: string) =>
    call<AgentTokenCreated>("/agent-tokens", { method: "POST", body: JSON.stringify({ name }) }),
  revoke: (id: string) => call<void>(`/agent-tokens/${id}`, { method: "DELETE" }),
};
