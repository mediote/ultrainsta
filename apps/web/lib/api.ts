// Cliente da API do painel (FastAPI em 127.0.0.1:3791, via rewrite /api/*).
// Os tipos espelham os modelos Pydantic de insta_agent/admin.py.

export type Check = { ok: boolean; detail: string };

export type Status = {
  receiver: Check;
  tunnel: Check;
  token: Check;
  webhook: Check;
  ai: Check;
  account: string;
  followers: number | null;
  public_base: string;
  pending: number;
  quota_used: number | null;
  quota_total: number | null;
  credentials: Record<string, boolean>;
};

export type EventKind = "comment" | "message";

export type InboxEvent = {
  id: number;
  kind: EventKind | string;
  status: "pending" | "done" | string;
  username: string;
  sender_id: string;
  text: string;
  media_id: string;
  parent_id: string;
  received_at: number;
  reply_text: string | null;
  replied_at: number | null;
  /** O que o agente fez com o evento: replied, draft, escalated, skipped, error, none, stale. */
  agent_state: string | null;
  draft_text: string | null;
  needs_human: boolean;
  agent_reason: string | null;
};

export type Channel = "message" | "comment";

export type AgentInput = {
  name: string;
  enabled: boolean;
  mode: "auto" | "draft";
  channels: Channel[];
  model: string;
  instructions: string;
  skills: string[];
  disclosure: string;
  max_per_user_hour: number;
  max_per_day: number;
};

export type Agent = AgentInput & { id: number; created_at: number; updated_at: number };

export type Run = {
  id: number;
  agent_id: number | null;
  agent_name: string;
  event_id: number | null;
  username: string;
  sender_id: string;
  kind: string;
  message: string;
  dry_run: boolean;
  outcome: "replied" | "draft" | "skipped" | "escalated" | "error" | string;
  reason: string;
  intent: string;
  reply_text: string;
  steps: { node: string; detail: string; ms: number }[];
  trace_url: string;
  model: string;
  cost_usd: number;
  duration_ms: number;
  created_at: number;
};

export type AgentsState = { paused: boolean; worker: Check; langfuse: Check; ai: Check; langfuse_url: string };

export type PostContent = {
  tag: string;
  cover: { title: string; subtitle: string; teaser: string };
  points: { title: string; text: string }[];
  closing: { title: string; items: string[]; cta: string };
};

export type Post = {
  name: string;
  slides: string[];
  caption: string;
  published: { media_id: string; permalink: string; published_at: string } | null;
  /** Texto dos slides, quando o post foi gerado pelo painel. Posts antigos (build.py) não têm. */
  content: PostContent | null;
  fact_check: string[];
};

export type Media = {
  id: string;
  caption: string;
  media_type: string;
  permalink: string;
  timestamp: string;
  image_url: string;
  likes: number;
  comments: number;
  insights: Record<string, number>;
};

export type AIOptions = {
  models: { id: string; label: string; hint: string }[];
  skills: { id: string; name: string; description: string }[];
  default_model: string;
  default_skills: string[];
  auth: Check;
};

export type DraftKind = "reply_comment" | "reply_dm" | "caption";

export type DraftRequest = {
  kind: DraftKind;
  event_id?: number;
  post?: string;
  model: string;
  skills: string[];
  instruction: string;
};

export type Role = "viewer" | "editor" | "admin" | "owner";

export type SessionAccount = { id: number; ig_user_id: string; username: string };

export type Session = {
  user: { id: number; email: string; name: string; is_platform_admin: boolean };
  organization: { id: number; name: string };
  role: Role;
  /** Contas do Instagram da organização e a que está em uso nesta sessão (null se não há nenhuma). */
  accounts: SessionAccount[];
  account: SessionAccount | null;
};

export type SecretStatus = { key: string; label: string; set: boolean; hint: string; updated_at: number | null };

export type OrgSettings = { organization: { id: number; name: string }; secrets: SecretStatus[]; ai: Check; encryption: Check };

export type Member = { id: number; email: string; name: string; role: Role };

export type Account = {
  id: number;
  ig_user_id: string;
  username: string;
  created_at: number | null;
  token_expires_at: number | null;
  webhooks: boolean | null;
};

export type AuditEntry = { id: number; user_email: string; action: string; detail: string; created_at: number };

/** `value` é o número do período; a variação compara `compared` com `previous` (mesmos dias nos dois períodos). */
export type Compared = { value: number | null; compared: number | null; previous: number | null };

export type DashboardDay = {
  day: string;
  followers: number | null;
  reach: number | null;
  views: number | null;
  interactions: number | null;
  received: number;
  replied: number;
  by_kind: Record<string, number>;
  outcomes: Record<string, number>;
};

export type AgentStats = { agent: string; runs: number; replied: number; escalated: number; errors: number; cost: number; avg_seconds: number };

export type Dashboard = {
  days: string[];
  followers: { now: number | null; change: number | null; since: string | null };
  totals: Record<"reach" | "views" | "interactions" | "received" | "replied" | "agent_replied" | "ai_cost", Compared>;
  median_reply_seconds: number | null;
  series: DashboardDay[];
  agents: AgentStats[];
  collecting_since: string | null;
};

export const ROLE_LABELS: Record<Role, string> = { viewer: "Leitor", editor: "Editor", admin: "Administrador", owner: "Dono" };

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

async function errorFrom(response: Response): Promise<ApiError> {
  let detail = `Erro ${response.status}`;
  try {
    const body = await response.json();
    if (typeof body.detail === "string") detail = body.detail;
    else if (Array.isArray(body.detail)) detail = body.detail.map((d: { msg?: string }) => d.msg).join("; ");
  } catch {
    if (response.status >= 500) detail = "A API do painel não respondeu. O scripts/admin.sh está rodando?";
  }
  return new ApiError(detail, response.status);
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: init?.body ? { "Content-Type": "application/json" } : undefined,
    });
  } catch {
    throw new ApiError("Sem conexão com o painel. Confira se os servidores locais estão no ar.", 0);
  }
  if (response.status === 401 && !path.startsWith("/api/auth/") && typeof window !== "undefined") {
    // Sessão expirada ou ausente: volta para o login guardando onde a pessoa estava.
    const here = window.location.pathname;
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- recarga completa: descarta o estado da sessão que expirou
    if (here !== "/login" && here !== "/signup") window.location.assign(`/login?next=${encodeURIComponent(here)}`);
  }
  if (!response.ok) throw await errorFrom(response);
  return response.json() as Promise<T>;
}

export const fetcher = <T,>(path: string) => api<T>(path);

export const post = <T,>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body ?? {}) });

export const put = <T,>(path: string, body: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) });

/** Rascunho por IA em streaming (Server-Sent Events sobre um POST). */
export async function streamDraft(
  request: DraftRequest,
  onDelta: (text: string) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch("/api/ai/draft", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });
  if (!response.ok || !response.body) throw await errorFrom(response);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (!data) continue;
      const payload = JSON.parse(data) as { text?: string; message?: string };
      if (event === "delta" && payload.text) onDelta(payload.text);
      else if (event === "error") throw new ApiError(payload.message ?? "Falha ao gerar o rascunho.", 502);
    }
  }
}

const dateTime = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });

export function formatWhen(value: number | string | null | undefined): string {
  if (!value) return "";
  const date = typeof value === "number" ? new Date(value * 1000) : new Date(value);
  return Number.isNaN(date.getTime()) ? "" : dateTime.format(date);
}
