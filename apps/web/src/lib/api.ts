/**
 * The HTTP client for the backend, and the seam between the two runtimes that call it.
 *
 * A server component and a client component import this same module, and they cannot reach
 * the API by the same route. `API_URL` names a host on the compose network (`api:8000`) and
 * is readable only in the Node process: Next inlines `NEXT_PUBLIC_`-prefixed variables into
 * the browser bundle and nothing else, so `process.env.API_URL` in the browser is
 * `undefined` — and a default of `http://localhost:8000` then aims the operator's own
 * machine at itself, silently, with no error anywhere. Adding the prefix does not fix it: it
 * would publish an internal hostname that does not resolve in a browser at all.
 *
 * So the base is chosen per call rather than read once at import:
 *
 * - On the server, an absolute `${API_URL}/api/v1`.
 * - In the browser, the relative `/api` — the BFF proxy route handler, which is the same
 *   origin as the page and forwards to `${API_URL}/api/v1` from inside the container.
 *
 * Both then append the same path, which is what lets one `api` object serve both sides.
 * `serverApiBase` is exported for the route handlers that need the absolute form (the proxy
 * itself, and the SSE stream), and it throws in the browser instead of returning a wrong
 * answer — the failure that this module exists to prevent is a silent one, so the one
 * function that can still produce it says so out loud.
 */

/** Where the API lives when the process can read the environment. */
const SERVER_FALLBACK = "http://localhost:8000";

/** The path prefix the API mounts its routers under (`api.main.API_PREFIX`). */
const API_PREFIX = "/api/v1";

/**
 * The same-origin path the browser uses: the `app/api/[...proxy]` route handler.
 *
 * Same-origin on purpose, and not only for the environment variable. Phase 1 has no
 * authentication, so a browser talking straight to `:8000` would need the API's CORS list to
 * name the UI's origin; going through the proxy means no cross-origin request is ever made.
 */
const BROWSER_BASE = "/api";

const RUNS_ARE_TERMINAL_IN = ["succeeded", "failed", "exhausted", "cancelled"];

/**
 * A response the API refused, carrying the status so a caller can tell 409 from 500.
 *
 * `code` is the API's stable name for the *condition* (`api/errors.py`), and it is what the
 * interface translates — the message beside it is English and always will be, because the
 * project keeps its source in one language. It is optional because not every refusal has
 * one: FastAPI raises its own for an unknown path, a proxy can answer with an HTML page, and
 * a crashed worker can answer with nothing at all. Those fall back to the message.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(status: number, message: string, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

/**
 * The absolute base. Server-only, and it refuses rather than guesses anywhere else.
 *
 * The throw is the guard: a client component that imports this to build a URL by hand gets
 * an exception on the first call, where the mistake is, instead of a request to
 * `localhost:8000` on whatever machine has the page open.
 */
export function serverApiBase(): string {
  if (typeof window !== "undefined") {
    throw new Error(
      "serverApiBase is server-only: API_URL is not readable in the browser. " +
        "Use the api client, which routes browser calls through the /api proxy.",
    );
  }
  return `${process.env.API_URL ?? SERVER_FALLBACK}${API_PREFIX}`;
}

/** Where this call goes from, decided now rather than at module load. */
export function apiBase(): string {
  // `typeof window` rather than a build-time constant: one module is bundled twice, and the
  // check has to answer for the bundle it is running in. Turbopack folds it to a literal in
  // the client bundle anyway, so the server branch does not travel to the browser.
  return typeof window === "undefined" ? serverApiBase() : BROWSER_BASE;
}

/**
 * Whether a run has stopped, from the client's side of the question.
 *
 * Deliberately the reverse of `routes.runs.LIVE_STATUSES`, which names the live pair and
 * subtracts. The asymmetry is in the consequences: there, a terminal status missing from a
 * list strands a stream for ever, so listing the live ones is safer. Here the answer decides
 * whether to open an `EventSource`, and a live status wrongly read as terminal leaves a page
 * that never updates — while a terminal one missing from this list opens a stream that
 * receives the history and an immediate `done`, which costs one connection and nothing else.
 */
export function isRunFinished(status: string): boolean {
  return RUNS_ARE_TERMINAL_IN.includes(status);
}

/** FastAPI's `{"detail": ...}`, in both shapes it takes, or the body when it is neither. */
function describe(body: string): string {
  let parsed: unknown;
  try {
    parsed = JSON.parse(body);
  } catch {
    // Not JSON at all: a proxy's HTML error page, or an empty body. Whatever it is, it is
    // closer to an answer than the word "error".
    return body.trim();
  }

  const detail = (parsed as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  // A 422 from FastAPI's own validation: `detail` is one entry per offending field, and the
  // useful part is which field and why. Stringifying the array gives `[object Object]`.
  if (Array.isArray(detail)) return detail.map(fieldError).join("; ");
  return body.trim();
}

function fieldError(error: unknown): string {
  const { loc, msg } = (error ?? {}) as { loc?: unknown[]; msg?: unknown };
  // `body` leads every location for a request body and says nothing an operator reading a
  // form does not know; what is left is the field path.
  const where = Array.isArray(loc) ? loc.filter((part) => part !== "body").join(".") : "";
  const why = typeof msg === "string" ? msg : JSON.stringify(error);
  return where ? `${where}: ${why}` : why;
}

/** The API's error code, when the body is ours and carries one. */
function codeOf(body: string): string | undefined {
  let parsed: unknown;
  try {
    parsed = JSON.parse(body);
  } catch {
    return undefined;
  }
  const code = (parsed as { code?: unknown } | null)?.code;
  // The type check is not paranoia about our own API: this body can also come from a proxy,
  // a gateway, or anything else that answers on the way. A non-string reaching a dictionary
  // lookup reads as a missing translation rather than as a malformed response, which is the
  // harder of the two to notice.
  return typeof code === "string" ? code : undefined;
}

async function failure(response: Response): Promise<ApiError> {
  // Read once: `Response.text()` consumes the stream, so the two extractions below work off
  // the same string rather than off a body the second call would find already used.
  const body = await response.text();
  const message = describe(body);
  // A last resort rather than a normal path: an empty 500 from a crashed worker still has to
  // read as something. The status is on the error either way.
  return new ApiError(response.status, message || `HTTP ${response.status}`, codeOf(body));
}

/**
 * The active workspace, read from this request's own cookies, when running on the server.
 *
 * A Server Component calls `request` directly rather than through the `/api` proxy — see
 * the module comment — which means the proxy's `extractWorkspaceId` never runs for it. Its
 * cookie read (`app/api/[...proxy]/route.ts`) is duplicated here rather than shared: that
 * file reads a `Request` object the proxy was handed, and a Server Component has no such
 * object, only `next/headers`. Dynamically imported so the browser bundle — which resolves
 * `typeof window` at build time and never runs this branch — does not carry a module that
 * throws when imported outside a request.
 *
 * `cookies()` itself throws outside an active request scope — a unit test, a script, a
 * build step — which is not this function's failure to report: there is simply no workspace
 * to read in that context, the same answer a request that carries no cookie at all gets.
 */
async function serverWorkspaceId(): Promise<string | undefined> {
  try {
    const { cookies } = await import("next/headers");
    return (await cookies()).get("enxame_workspace_id")?.value;
  } catch {
    return undefined;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const workspaceId = typeof window === "undefined" ? await serverWorkspaceId() : undefined;
  const response = await fetch(`${apiBase()}${path}`, {
    ...init,
    headers: {
      "content-type": "application/json",
      ...(workspaceId ? { "X-Workspace-ID": workspaceId } : {}),
      ...(init?.headers ?? {}),
    },
    // After the spread, so a caller cannot cache a view of a run that is still moving.
    cache: "no-store",
  });
  if (!response.ok) throw await failure(response);
  // `DELETE /tools/{id}` answers 204 with no body, and `response.json()` on an empty body
  // rejects with a parse error that would be reported as a failed delete.
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/**
 * A request whose body is not JSON, and whose content type is therefore not ours to write.
 *
 * `request` sets `content-type: application/json` on everything, which is right for every
 * other call here and wrong for exactly one: a multipart body carries a boundary that only
 * the serialiser knows, and the browser writes the header itself when it is left unset.
 * Overriding it produces an upload the API accepts as JSON and cannot find any parts in.
 */
async function upload<T>(path: string, body: FormData): Promise<T> {
  const response = await fetch(`${apiBase()}${path}`, { method: "POST", body, cache: "no-store" });
  if (!response.ok) throw await failure(response);
  return (await response.json()) as T;
}

export type Tool = {
  id: string;
  kind: string;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  config: Record<string, unknown>;
  enabled: boolean;
  created_at: string;
};

export type ToolCreate = {
  kind: string;
  name: string;
  description: string;
  /**
   * Optional, and only because one kind does not have one to give: a `transform` tool's
   * calling convention is generated by the API (§4.2.3). Every other kind must send it,
   * which the API enforces — the optionality here is about the wire, not about the rule.
   */
  input_schema?: Record<string, unknown>;
  config: Record<string, unknown>;
  enabled?: boolean;
};

/**
 * An edit. Every field optional, and `kind` deliberately absent — the API refuses it by
 * name, because a config belongs to a kind and changing one under the other leaves a row
 * whose executor and whose configuration disagree.
 */
export type ToolPatch = {
  name?: string;
  description?: string;
  input_schema?: Record<string, unknown>;
  config?: Record<string, unknown>;
  enabled?: boolean;
};

export type ToolTestResult = {
  content: string;
  is_error: boolean;
  status_code: number | null;
};

/**
 * One provider, as much of it as the API is willing to describe.
 *
 * There is no field here that could hold a key, and that is deliberate on both sides: the
 * interface needs to know *whether* this deployment can call a provider, never with what.
 * `key_env_var` is not key material — it is a constant in the API's source, the same string
 * `.env.example` documents — and it is here so that "anthropic is unavailable" can be said
 * together with what would make it available.
 */
export type Provider = {
  name: string;
  configured: boolean;
  key_env_var: string;
  default_model: string;
  /**
   * Every model this provider may be asked for, sorted by the API.
   *
   * It is what turns the model field into a select. A free text box let
   * `provider: anthropic, model: gemini-…` through, which the API accepted with a 201 and
   * the worker discovered as a 404 minutes later — twice, in two live verifications. The
   * API refuses that combination now too; this list is what stops the interface from
   * offering it in the first place.
   */
  models: string[];
};

/** The catalogue, plus what a fresh agent form should start on. */
export type ProviderCatalogue = {
  default_provider: string;
  default_model: string;
  items: Provider[];
};

/**
 * One delegation, as the API publishes and accepts it.
 *
 * Ids rather than the agent behind them: the screen that renders these already holds the
 * catalogue, and a client rebuilding a body from names would be guessing.
 */
export type SubagentEntry = {
  subagent_id: string;
  /** Becomes `delegate_to_<alias>`, which is why it is constrained like a tool name. */
  alias: string;
  /** The only text the coordinator reads when deciding whether to hand this work over. */
  task_hint: string;
};

export type Agent = {
  id: string;
  name: string;
  objective: string;
  guidance: string | null;
  provider: string;
  model: string;
  max_iterations: number;
  status: string;
  /** Why it is not active. `monthly_cost_cap` is the one the interface treats specially. */
  paused_reason: string | null;
  /**
   * The monthly ceiling in cents, or `null` for no ceiling.
   *
   * A string, like `Run.cost_cents`, because the column is `NUMERIC` and JSON has one
   * numeric type: sending it as a number would round a figure that is exact on both sides.
   */
  monthly_cap_cents: string | null;
  /**
   * What this agent has spent this month — filled in only by `GET /agents/{id}`.
   *
   * `null` on a list, and not because nothing was spent: computing it is a `SUM` per agent,
   * and a catalogue of twenty would be twenty aggregate queries on a screen that is read far
   * more often than it is acted on.
   */
  month_to_date_cents: string | null;
  tool_ids: string[];
  /**
   * §5.3's memory: whether the agent learns, and what it has learned.
   *
   * `memory_summary` is prompt content the operator never wrote — it is prepended to the
   * system prompt of every run — so an agent that learned something wrong is inexplicable
   * until somebody can read it. `memory_summary_runs` is how many runs the stored summary
   * was built from, and doubles as the summariser's optimistic lock.
   */
  memory_enabled: boolean;
  memory_summary: string | null;
  memory_summary_runs: number;
  memory_updated_at: string | null;
  /** The agents this one may delegate to (§4.3). Empty is the ordinary case. */
  subagents: SubagentEntry[];
  created_at: string;
};

export type AgentCreate = {
  name: string;
  objective: string;
  /** The monthly ceiling in cents. Omitted means no ceiling, which is the default. */
  monthly_cap_cents?: string | null;
  guidance?: string | null;
  provider?: string;
  model?: string;
  provider_params?: Record<string, unknown>;
  max_iterations?: number;
  tool_ids?: string[];
  subagents?: SubagentEntry[];
};

export type TriggerType = "cron" | "webhook" | "manual" | "agent_completion";

/**
 * A trigger as the API is willing to describe it.
 *
 * There is no `webhook_token` here, and that is deliberate on both sides: the token is the
 * whole authentication on a public endpoint, so the interface needs to know *whether* one
 * exists, never what it is. It is handed over exactly twice — by the create response and by
 * a regeneration — and this type is what the list and the detail read.
 */
export type Trigger = {
  id: string;
  name: string;
  type: TriggerType;
  agent_id: string;
  input_template: string;
  cron_expression: string | null;
  timezone: string | null;
  source_agent_id: string | null;
  on_status: string[] | null;
  enabled: boolean;
  has_webhook_token: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  created_at: string;
};

/**
 * The create response: the trigger, plus the two things said only once.
 *
 * `cycle_warning` is a warning and not a refusal. An agent that reprocesses until a check
 * passes is a deliberate loop; what the design requires is that no loop is unbounded, and
 * `MAX_CHAIN_DEPTH` is the only thing providing that in this phase — so the sentence is the
 * moment the operator finds out, while they are still looking at the form that built it.
 */
export type TriggerCreated = Trigger & {
  webhook_token: string | null;
  cycle_warning: string | null;
};

export type TriggerCreate = {
  name: string;
  type: TriggerType;
  agent_id: string;
  input_template: string;
  cron_expression?: string | null;
  timezone?: string | null;
  source_agent_id?: string | null;
  on_status?: string[] | null;
  enabled?: boolean;
};

export type TriggerPatch = {
  name?: string;
  input_template?: string;
  cron_expression?: string | null;
  timezone?: string | null;
  on_status?: string[] | null;
  enabled?: boolean;
};

export type RunStep = {
  /**
   * The step's own key, and the step it hangs from — `null` for a step the run's own agent
   * took. A delegation's steps are stored under the delegation that caused them, and this
   * pair is the only thing that says so: the ordinals interleave, so a reader working from
   * position alone gets the block wrong as soon as two delegations run at once.
   */
  id: string;
  parent_step_id: string | null;
  ordinal: number;
  iteration: number;
  type: string;
  payload: Record<string, unknown>;
  duration_ms: number | null;
};

export type Run = {
  id: string;
  agent_id: string;
  /** What started it, and what it came from — null for a run somebody clicked. */
  trigger_id: string | null;
  parent_run_id: string | null;
  chain_depth: number;
  status: string;
  input: string;
  output: string | null;
  error: string | null;
  iterations: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  promoted_to_knowledge_at?: string | null;
  /**
   * What the run cost, in cents, as a decimal string.
   *
   * A string and not a number: the column is `NUMERIC(12,4)` and the API prices each event
   * in `Decimal`, so a JSON number would round a figure that is exact on both sides. Format
   * it with `formatCostCents`; do not do arithmetic on it here.
   */
  cost_cents: string;
  created_at: string;
  steps: RunStep[];
};

/**
 * A page of runs and where to continue from.
 *
 * `next_cursor` is `null` on the last page, and its absence is what lets a caller stop. It
 * is opaque: pass it back untouched, never build one.
 */
export type RunPage = {
  items: Run[];
  next_cursor: string | null;
};

export type RunFeedbackRating = "positive" | "negative";

export type RunFeedback = {
  id: string;
  workspace_id: string;
  run_id: string;
  rating: RunFeedbackRating;
  corrected_output: string | null;
  operator_notes: string | null;
  created_at: string;
  updated_at: string;
};

export type RunFeedbackCreate = {
  rating: RunFeedbackRating;
  corrected_output?: string | null;
  operator_notes?: string | null;
};

export type ContactMemoryCategory = "preference" | "context" | "constraint";

export type ContactMemory = {
  id: string;
  workspace_id: string;
  external_contact_id: string;
  channel_id: string | null;
  fact: string;
  category: ContactMemoryCategory;
  source_run_id: string | null;
  created_at: string;
  updated_at: string;
};

export type ContactMemoryCreate = {
  fact: string;
  category: ContactMemoryCategory;
  channel_id?: string | null;
  source_run_id?: string | null;
};

export type ContactMemoryUpdate = {
  fact?: string;
  category?: ContactMemoryCategory;
};

export type ContactPurgeOut = {
  purged_count: number;
  external_contact_id: string;
};

export type WorkspaceStatus = "active" | "suspended";

export interface Workspace {
  id: string;
  slug: string;
  name: string;
  status: WorkspaceStatus;
  created_at: string;
  updated_at: string;
}

export interface WorkspaceCreate {
  name: string;
  slug: string;
}

export type WorkspaceRole = "admin" | "builder" | "operator" | "viewer";

export interface WorkspaceMember {
  id: string;
  user_id: string;
  workspace_id: string;
  role: WorkspaceRole;
  name?: string | null;
  email: string;
  avatar_url?: string | null;
  created_at: string;
  updated_at?: string | null;
}

export interface WorkspaceMemberInvite {
  email: string;
  role?: WorkspaceRole;
}

export interface WorkspaceMemberUpdate {
  role: WorkspaceRole;
}


export type ChannelType = "whatsapp" | "telegram" | "zendesk" | "intercom";
export type ChannelMode = "autonomous" | "draft_internal_note";
export type ChannelStatus = "active" | "paused";

export interface Channel {
  id: string;
  name: string;
  type: ChannelType;
  mode: ChannelMode;
  agent_id: string | null;
  credentials: Record<string, unknown>;
  status: ChannelStatus;
  is_sandbox?: boolean;
  created_at: string;
  updated_at: string;
}

export interface ChannelCreate {
  name: string;
  type: ChannelType;
  mode?: ChannelMode;
  agent_id?: string | null;
  credentials: Record<string, unknown>;
  is_sandbox?: boolean;
}

export interface ChannelUpdate {
  name?: string;
  mode?: ChannelMode;
  agent_id?: string | null;
  status?: ChannelStatus;
  is_sandbox?: boolean;
  credentials?: Record<string, unknown>;
}

export interface ChannelSimulateRequest {
  external_contact_id: string;
  content?: string;
  media_urls?: string[];
  contact_metadata?: Record<string, unknown>;
}

export interface ChannelSimulateResponse {
  status: string;
  thread_id: string;
  message_id: string;
  queued: boolean;
}

export type ThreadStatus = "open" | "closed";
export type ThreadAssignedTo = "agent" | "human";
export type MessageDirection = "inbound" | "outbound";
export type MessageRole = "user" | "assistant" | "system" | "operator";

export interface Thread {
  id: string;
  workspace_id: string;
  channel_id: string;
  external_contact_id: string;
  contact_metadata: Record<string, unknown>;
  status: ThreadStatus;
  assigned_to: ThreadAssignedTo;
  last_message_at: string;
  created_at: string;
  updated_at: string;
}

export interface ThreadMessage {
  id: string;
  thread_id: string;
  workspace_id: string;
  channel_id: string;
  direction: MessageDirection;
  external_message_id: string;
  role: MessageRole;
  content: string;
  media_urls: string[];
  run_id: string | null;
  created_at: string;
}

/**
 * A knowledge base, including the embedding model its vectors were written by.
 *
 * The model is published because it cannot be changed: every stored vector was computed by
 * it, and scores from two models are not comparable — so correcting a base registered on the
 * wrong one means deleting it and starting again. A screen that hid the field would hide the
 * one decision that is irreversible.
 */
/**
 * An edit to an agent: what it *is*, and what is happening to it, in one body.
 *
 * The API validates it by merging over the stored row, so a form may send only what changed.
 * `status: "archived"` is how an agent with a history is retired — `DELETE` is refused for
 * one that has runs, because the runs would go with it.
 */
export type AgentPatch = {
  name?: string;
  objective?: string;
  guidance?: string | null;
  provider?: string;
  model?: string;
  max_iterations?: number;
  tool_ids?: string[];
  knowledge_base_ids?: string[];
  /** `null` removes the ceiling; omitting the field leaves it as it was. */
  monthly_cap_cents?: string | null;
  status?: "active" | "paused" | "archived";
  paused_reason?: string | null;
  memory_summary?: string | null;
  memory_enabled?: boolean;
};

export type EmbeddingModel = { name: string; dimensions: number };

export type EmbeddingProvider = {
  name: string;
  configured: boolean;
  /** `null` for the local provider, which has nothing to configure. */
  key_env_var: string | null;
  default_model: string;
  models: EmbeddingModel[];
};

export type EmbeddingCatalogue = {
  default_provider: string;
  default_model: string;
  items: EmbeddingProvider[];
};

export type KnowledgeBasePatch = {
  name?: string;
  description?: string;
};

/** One agent's month, as the dashboard reads it. */
export type AgentUsage = {
  id: string;
  name: string;
  status: string;
  /** An entry for every status the domain defines, most of them zero on most months. */
  runs: Record<string, number>;
  input_tokens: number;
  output_tokens: number;
  cost_cents: string;
  monthly_cap_cents: string | null;
};

export type Overview = {
  month: string;
  agents: AgentUsage[];
  totals: { runs: number; input_tokens: number; output_tokens: number; cost_cents: string };
};

export type KnowledgeBase = {
  id: string;
  name: string;
  description: string;
  embedding_provider: string;
  embedding_model: string;
  embedding_dim: number;
  document_count: number;
  created_at: string;
};

export type KnowledgeBaseCreate = {
  name: string;
  description: string;
  /**
   * The pair to embed with. Omitted takes the deployment's default, which is what every base
   * created before Phase 4 was on: the API offered the choice and no screen could see it.
   *
   * Fixed for the life of the base — `PATCH` refuses both by name — because every vector in
   * it is computed by this model and scores from two models are not comparable.
   */
  embedding_provider?: string;
  embedding_model?: string;
};

/**
 * One uploaded file and how far its ingestion got.
 *
 * `status` and `error` are the whole observability of a feature that finishes after the
 * request that started it: without them a PDF that failed extraction is indistinguishable
 * from one still being processed.
 */
export type KnowledgeDocument = {
  id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  status: string;
  error: string | null;
  chunk_count: number;
  source_run_id?: string | null;
  created_at: string;
};

export type RunPromoteToKnowledgeCreate = {
  knowledge_base_id: string;
  title?: string | null;
  content: string;
};

export type SearchHit = {
  document: string;
  score: number;
  excerpt: string;
  source_run_id?: string | null;
};

export type BlueprintImportResult = {
  workspace_id: string;
  tools_created: number;
  knowledge_bases_created: number;
  agents_created: number;
  delegations_created: number;
  triggers_created: number;
  channels_created: number;
  agent_ids: Record<string, string>;
};

export type TemplateSummary = {
  slug: string;
  title: string;
  summary: string;
  category: string;
  difficulty: string;
  estimated_setup_time: string;
  required_integrations: string[];
  roi_highlight?: string | null;
  tags: string[];
  author?: string | null;
  architecture_preview?: {
    nodes: Array<{ id: string; label: string; type: string }>;
    edges: Array<{ from: string; to: string; label?: string }>;
  } | null;
};

export type TemplateDetail = TemplateSummary & {
  variables: Array<{
    name: string;
    description?: string | null;
    default?: string | null;
    required: boolean;
    secret: boolean;
  }>;
  blueprint: Record<string, unknown>;
  raw_yaml: string;
};

export type BlueprintImportRequest = {
  yaml?: string;
  template_slug?: string;
  variable_values?: Record<string, string>;
};

export type ArchitectMessage = {
  role: "user" | "assistant";
  content: string;
};

export type ArchitectSessionSummary = {
  id: string;
  workspace_id: string;
  title: string;
  draft_yaml: string | null;
  created_at: string;
  updated_at: string;
};

export type ArchitectSessionDetail = ArchitectSessionSummary & {
  messages: ArchitectMessage[];
};

export type ArchitectSessionList = {
  items: ArchitectSessionSummary[];
};

export type ArchitectChatResponse = {
  reply: string;
  draft_yaml: string | null;
  blueprint: Record<string, unknown> | null;
};

/** The debug search's answer, in the same shape a run's `retrieval` step records. */
export type SearchResult = {
  query: string;
  hits: SearchHit[];
};

/**
 * One agent, as the topology graph draws it.
 *
 * Counts rather than lists — `tool_count`, not `tool_ids` — because tools and knowledge
 * bases never become nodes of their own on this graph; what the node needs is how many of
 * each the agent holds, not which ones.
 */
export type TopologyAgentNode = {
  kind: "agent";
  id: string;
  name: string;
  status: string;
  provider: string;
  model: string;
  tool_count: number;
  knowledge_base_count: number;
  subagent_count: number;
};

/**
 * One external entry point: a cron schedule, a webhook, or a manual trigger.
 *
 * `agent_completion` never reaches this shape — the API folds that type into a `chaining`
 * edge between the two agents instead of a node of its own.
 */
export type TopologyTriggerNode = {
  kind: "trigger";
  id: string;
  type: string;
  enabled: boolean;
  /** Only meaningful for `type === "cron"`; `null` for a webhook or a manual trigger. */
  cron_expression: string | null;
};

export type TopologyNode = TopologyAgentNode | TopologyTriggerNode;

/**
 * One connection in the graph.
 *
 * `trigger` runs from a `TopologyTriggerNode` to the agent it fires. `delegation` and
 * `chaining` are always agent to agent, and are kept apart because they answer different
 * questions — a coordinator delegating within one execution is not the relation an
 * `agent_completion` trigger describes, and drawing them the same way would make one look
 * like the other.
 */
export type TopologyEdge = {
  from_id: string;
  to_id: string;
  kind: "trigger" | "delegation" | "chaining";
  /**
   * Meaningful only for `kind === "chaining"`: whether the `agent_completion` trigger behind
   * it is enabled. Always `true` for `delegation` (no such flag exists) and for `trigger`
   * (whose own enabled state is already shown on the node it starts from) — a chaining edge
   * is the one relation with no node of its own to carry it.
   */
  enabled: boolean;
};

/** The whole graph, assembled fresh on every request — no live updates in this phase. */
export type Topology = {
  nodes: TopologyNode[];
  edges: TopologyEdge[];
};

export const api = {
  listTools: () => request<{ items: Tool[] }>("/tools").then((r) => r.items),
  createTool: (body: ToolCreate) =>
    request<Tool>("/tools", { method: "POST", body: JSON.stringify(body) }),
  patchTool: (id: string, body: ToolPatch) =>
    request<Tool>(`/tools/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteTool: (id: string) => request<void>(`/tools/${id}`, { method: "DELETE" }),
  testTool: (id: string, input: Record<string, unknown>) =>
    request<ToolTestResult>(`/tools/${id}/test`, {
      method: "POST",
      body: JSON.stringify({ input }),
    }),

  /**
   * What this deployment can be asked to call.
   *
   * The one list here that is not unwrapped to its `items`, because the envelope is half the
   * answer. `AgentCreate` defaults `provider` and `model` to literals in the API's own
   * source, which a deployment that set `DEFAULT_PROVIDER` to the other supported one does
   * not use — so a form that dropped `default_provider` would have to either hard-code a
   * guess or omit the field and let the guess be made for it, and a deployment holding only
   * the key the literal does not name earns a 422 on every submission either way.
   */
  listProviders: () => request<ProviderCatalogue>("/providers"),

  /**
   * The agents that can still be used, and optionally the ones that cannot.
   *
   * Archived agents are out by default because this list is what the interface offers to run
   * and to attach a trigger to, and an archived agent refuses both. Their runs still link to
   * them, which is what `includeArchived` is for.
   */
  /**
   * Ask the vendor whether this deployment's key reaches this model.
   *
   * A refusal comes back as `{reachable: false}` with a 200, not as a thrown error: the
   * question was what happens when this model is called, and "the vendor answers 404" is the
   * answer. The 422s are this deployment refusing before spending anything — an unknown
   * provider, a model outside the catalogue, a key that is not set.
   */
  probeModel: (provider: string, model: string) =>
    request<{ reachable: boolean; detail: string | null }>(`/providers/${provider}/probe`, {
      method: "POST",
      body: JSON.stringify({ model }),
    }),

  /**
   * What ran in a month and what it cost.
   *
   * A month rather than a free range, because the ceiling is monthly: a spend measured over
   * any other window and shown beside a cap is two different numbers in one row. `month` is
   * `YYYY-MM` and defaults to the current one.
   */
  overview: (month?: string) =>
    request<Overview>(month ? `/stats/overview?month=${encodeURIComponent(month)}` : "/stats/overview"),

  listAgents: (options: { includeArchived?: boolean } = {}) =>
    request<{ items: Agent[] }>(
      options.includeArchived ? "/agents?include_archived=true" : "/agents",
    ).then((r) => r.items),
  createAgent: (body: AgentCreate) =>
    request<Agent>("/agents", { method: "POST", body: JSON.stringify(body) }),
  getAgent: (id: string) => request<Agent>(`/agents/${id}`),
  patchAgent: (id: string, body: AgentPatch) =>
    request<Agent>(`/agents/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  /** Refused with 409 `agent_has_runs` when there is a history; archive it instead. */
  deleteAgent: (id: string) => request<void>(`/agents/${id}`, { method: "DELETE" }),
  /**
   * Let a paused agent run again.
   *
   * Not the same as `patchAgent({status: "active"})`, and the difference is the whole reason
   * this route exists: resuming a *cost* pause records an override for the month, without
   * which the next run sums the same month, finds the same excess, and pauses the agent
   * again. Idempotent on an agent that is already active.
   */
  resumeAgent: (id: string) => request<Agent>(`/agents/${id}/resume`, { method: "POST" }),
  runAgent: (id: string, input: string) =>
    request<Run>(`/agents/${id}/run`, { method: "POST", body: JSON.stringify({ input }) }),

  /**
   * The recent runs, optionally only one agent's.
   *
   * The filter is not a convenience. `GET /runs` returns the newest 50 across every agent,
   * so filtering the unfiltered list in the page shows an agent nothing at all as soon as
   * fifty newer runs exist elsewhere — and shows it as an empty history rather than as a
   * truncation. `agent_id` moves the cap to where it is meant to apply.
   */
  listTriggers: (agentId?: string) =>
    request<{ items: Trigger[] }>(
      agentId ? `/triggers?agent_id=${encodeURIComponent(agentId)}` : "/triggers",
    ).then((r) => r.items),
  createTrigger: (body: TriggerCreate) =>
    request<TriggerCreated>("/triggers", { method: "POST", body: JSON.stringify(body) }),
  patchTrigger: (id: string, body: TriggerPatch) =>
    request<Trigger>(`/triggers/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteTrigger: (id: string) => request<void>(`/triggers/${id}`, { method: "DELETE" }),
  fireTrigger: (id: string, payload: Record<string, unknown>) =>
    request<{ run_id: string; status: string }>(`/triggers/${id}/fire`, {
      method: "POST",
      body: JSON.stringify({ payload }),
    }),
  /** Issue a new token and invalidate the old one. Every sender on the old URL breaks. */
  regenerateTriggerToken: (id: string) =>
    request<{ webhook_token: string }>(`/triggers/${id}/token`, { method: "POST" }),
  /**
   * The next occurrences of an expression, computed by the backend.
   *
   * By the backend and not here, and that is the point of the route existing: a preview
   * computed in the browser would be a second implementation of the schedule, and the one
   * failure it could not catch is the one that matters — a preview agreeing with the
   * operator's expectation and disagreeing with the scheduler.
   */
  previewCron: (cronExpression: string, timezone: string) =>
    request<{ occurrences: string[] }>("/triggers/preview", {
      method: "POST",
      body: JSON.stringify({ cron_expression: cronExpression, timezone }),
    }),

  /**
   * One page of runs, newest first, and the cursor for the next.
   *
   * The envelope is returned rather than unwrapped to `items` — unlike every other list
   * here — because `next_cursor` is half the answer: without it a caller cannot tell a
   * complete history from a truncated one, which is precisely the defect this replaced.
   *
   * `agentId` is the API's filter, not one applied to what came back. Narrowing the
   * unfiltered list in the page showed an agent *nothing at all* as soon as a page of newer
   * runs existed elsewhere, and showed it as an empty history rather than as a truncation.
   */
  /**
   * Stop a run that has not finished.
   *
   * Exact for a pending run — it can never be claimed afterwards — and best effort for one
   * already running, which is signalled. A run that finished in between answers 409.
   */
  cancelRun: (id: string) => request<Run>(`/runs/${id}/cancel`, { method: "POST" }),

  listRuns: (options: { agentId?: string; cursor?: string; limit?: number } = {}) => {
    const query = new URLSearchParams();
    if (options.agentId) query.set("agent_id", options.agentId);
    if (options.cursor) query.set("cursor", options.cursor);
    if (options.limit) query.set("limit", String(options.limit));
    const suffix = query.size > 0 ? `?${query}` : "";
    return request<RunPage>(`/runs${suffix}`);
  },
  getRun: (id: string) => request<Run>(`/runs/${id}`),
  getRunFeedback: (runId: string) => request<RunFeedback>(`/runs/${runId}/feedback`),
  submitRunFeedback: (runId: string, body: RunFeedbackCreate) =>
    request<RunFeedback>(`/runs/${runId}/feedback`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  promoteRunToKnowledge: (runId: string, body: RunPromoteToKnowledgeCreate) =>
    request<KnowledgeDocument>(`/runs/${runId}/promote-to-knowledge`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listKnowledgeBases: () =>
    request<{ items: KnowledgeBase[] }>("/knowledge-bases").then((r) => r.items),
  createKnowledgeBase: (body: KnowledgeBaseCreate) =>
    request<KnowledgeBase>("/knowledge-bases", { method: "POST", body: JSON.stringify(body) }),
  /**
   * What this deployment can build a base on, and what a fresh form should start on.
   *
   * The envelope is kept rather than unwrapped to `items`, like `listProviders`: the
   * defaults are half the answer, and a form that dropped them would have to hard-code a
   * guess at what `DEFAULT_EMBEDDING_MODEL` is set to.
   */
  listEmbeddingProviders: () => request<EmbeddingCatalogue>("/embedding-providers"),

  /** Refused with a 409 while an agent still holds the base. */
  /**
   * Read a document again, from the file already on the volume.
   *
   * The repair for a `worker_lost` ingestion, and the way to re-read a base whose chunking
   * changed. Refused with 409 `document_in_flight` while a worker already holds it.
   */
  reingestDocument: (baseId: string, documentId: string) =>
    request<KnowledgeDocument>(`/knowledge-bases/${baseId}/documents/${documentId}/reingest`, {
      method: "POST",
    }),

  patchKnowledgeBase: (id: string, body: KnowledgeBasePatch) =>
    request<KnowledgeBase>(`/knowledge-bases/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteKnowledgeBase: (id: string) =>
    request<void>(`/knowledge-bases/${id}`, { method: "DELETE" }),

  listDocuments: (baseId: string) =>
    request<{ items: KnowledgeDocument[] }>(`/knowledge-bases/${baseId}/documents`).then(
      (r) => r.items,
    ),
  /**
   * Send a file. 202 — what exists when this resolves is a row in `pending`.
   *
   * Through `upload` rather than `request` because of one header: a multipart body needs a
   * boundary, and only whoever serialised the body can name it. Left unset, the browser
   * writes the header itself; set to `application/json` by a shared helper, the API receives
   * a multipart body announced as JSON and finds no parts in it.
   */
  uploadDocument: (baseId: string, file: File) => {
    const form = new FormData();
    form.set("file", file);
    return upload<KnowledgeDocument>(`/knowledge-bases/${baseId}/documents`, form);
  },
  deleteDocument: (baseId: string, documentId: string) =>
    request<void>(`/knowledge-bases/${baseId}/documents/${documentId}`, { method: "DELETE" }),

  /**
   * Search one base by hand — the same searcher, floor and limit the agent's tool uses.
   *
   * The envelope is kept rather than unwrapped to `hits`: the answer is about *that*
   * question, and a screen showing hits beside a box the operator has since edited would be
   * reporting the wrong pairing.
   */
  searchKnowledgeBase: (baseId: string, query: string) =>
    request<SearchResult>(
      `/knowledge-bases/${baseId}/search?query=${encodeURIComponent(query)}`,
    ),

  listContactMemories: (contactId: string, category?: ContactMemoryCategory) => {
    const query = new URLSearchParams();
    if (category) query.set("category", category);
    const suffix = query.size > 0 ? `?${query}` : "";
    return request<{ items: ContactMemory[] }>(
      `/contacts/${encodeURIComponent(contactId)}/memories${suffix}`,
    ).then((r) => r.items);
  },
  createContactMemory: (contactId: string, body: ContactMemoryCreate) =>
    request<ContactMemory>(`/contacts/${encodeURIComponent(contactId)}/memories`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateContactMemory: (contactId: string, memoryId: string, body: ContactMemoryUpdate) =>
    request<ContactMemory>(
      `/contacts/${encodeURIComponent(contactId)}/memories/${encodeURIComponent(memoryId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    ),
  deleteContactMemory: (contactId: string, memoryId: string) =>
    request<void>(
      `/contacts/${encodeURIComponent(contactId)}/memories/${encodeURIComponent(memoryId)}`,
      {
        method: "DELETE",
      },
    ),
  purgeContactMemories: (contactId: string) =>
    request<ContactPurgeOut>(
      `/contacts/${encodeURIComponent(contactId)}/memories`,
      {
        method: "DELETE",
      },
    ),

  /**
   * The graph of how agents, triggers, delegations and chains are wired right now.
   *
   * No parameters: the API has no filter or pagination for this route in this phase, and
   * the response reflects the moment it was fetched — reloading the page is how an operator
   * sees a change made since.
   */
  topology: () => request<Topology>("/topology"),

  /**
   * Export the active workspace topology as a sanitized declarative Blueprint YAML.
   */
  exportBlueprint: async (): Promise<{ yaml: string; filename: string }> => {
    const response = await fetch(`${apiBase()}/workspaces/export-blueprint`, {
      headers: { Accept: "application/x-yaml, text/yaml" },
      cache: "no-store",
    });
    if (!response.ok) throw await failure(response);
    const yaml = await response.text();
    const disposition = response.headers.get("content-disposition");
    let filename = "blueprint.yaml";
    if (disposition) {
      const match = disposition.match(/filename="?([^"]+)"?/);
      if (match?.[1]) filename = match[1];
    }
    return { yaml, filename };
  },

  /**
   * Import a declarative Blueprint YAML or template into the active or target workspace.
   */
  importBlueprint: (body: BlueprintImportRequest, workspaceId?: string) =>
    request<BlueprintImportResult>("/workspaces/import-blueprint", {
      method: "POST",
      body: JSON.stringify(body),
      headers: workspaceId ? { "X-Workspace-ID": workspaceId } : undefined,
    }),

  /**
   * List official pre-fabricated blueprint solutions.
   */
  listTemplates: (filters?: { category?: string; search?: string; tag?: string }) => {
    const params = new URLSearchParams();
    if (filters?.category) params.set("category", filters.category);
    if (filters?.search) params.set("search", filters.search);
    if (filters?.tag) params.set("tag", filters.tag);
    const query = params.toString();
    return request<{ items: TemplateSummary[] }>(
      query ? `/blueprints/templates?${query}` : "/blueprints/templates",
    ).then((r) => r.items);
  },

  /**
   * Get full blueprint template details by slug.
   */
  getTemplate: (slug: string) =>
    request<TemplateDetail>(`/blueprints/templates/${encodeURIComponent(slug)}`),

  // Workspaces
  listWorkspaces: () => request<Workspace[]>("/workspaces"),
  getCurrentWorkspace: () => request<Workspace>("/workspaces/current"),
  createWorkspace: (body: WorkspaceCreate) =>
    request<Workspace>("/workspaces", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listWorkspaceMembers: (workspaceId: string) =>
    request<WorkspaceMember[]>(`/workspaces/${encodeURIComponent(workspaceId)}/members`),
  inviteWorkspaceMember: (workspaceId: string, body: WorkspaceMemberInvite) =>
    request<WorkspaceMember>(`/workspaces/${encodeURIComponent(workspaceId)}/members/invite`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateWorkspaceMemberRole: (workspaceId: string, memberId: string, role: WorkspaceRole) =>
    request<WorkspaceMember>(
      `/workspaces/${encodeURIComponent(workspaceId)}/members/${encodeURIComponent(memberId)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ role }),
      },
    ),
  deleteWorkspaceMember: (workspaceId: string, memberId: string) =>
    request<void>(
      `/workspaces/${encodeURIComponent(workspaceId)}/members/${encodeURIComponent(memberId)}`,
      {
        method: "DELETE",
      },
    ),


  // Channels
  listChannels: () =>
    request<{ items: Channel[] }>("/channels").then((r) => r.items),
  getChannel: (id: string) =>
    request<Channel>(`/channels/${encodeURIComponent(id)}`),
  createChannel: (body: ChannelCreate) =>
    request<Channel>("/channels", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateChannel: (id: string, body: ChannelUpdate) =>
    request<Channel>(`/channels/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteChannel: (id: string) =>
    request<void>(`/channels/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  simulateChannelMessage: (id: string, body: ChannelSimulateRequest) =>
    request<ChannelSimulateResponse>(`/channels/${encodeURIComponent(id)}/simulate`, {
      method: "POST",
      body: JSON.stringify({
        external_contact_id: body.external_contact_id,
        content: body.content ?? "",
        media_urls: body.media_urls ?? [],
        contact_metadata: body.contact_metadata ?? {},
      }),
    }),

  // Threads & Conversations
  listThreads: (filters?: { channel_id?: string; status?: string }) => {
    const params = new URLSearchParams();
    if (filters?.channel_id) params.set("channel_id", filters.channel_id);
    if (filters?.status) params.set("status", filters.status);
    const query = params.toString();
    return request<{ items: Thread[] }>(
      query ? `/threads?${query}` : "/threads",
    ).then((r) => r.items);
  },
  getThread: (id: string) => request<Thread>(`/threads/${encodeURIComponent(id)}`),
  listThreadMessages: (threadId: string, limit = 50) =>
    request<{ items: ThreadMessage[] }>(
      `/threads/${encodeURIComponent(threadId)}/messages?limit=${limit}`,
    ).then((r) => r.items),
  updateThreadStatus: (threadId: string, status: ThreadStatus) =>
    request<Thread>(`/threads/${encodeURIComponent(threadId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  assignThread: (threadId: string, assignedTo: ThreadAssignedTo) =>
    request<Thread>(`/threads/${encodeURIComponent(threadId)}/assign`, {
      method: "POST",
      body: JSON.stringify({ assigned_to: assignedTo }),
    }),
  replyThread: (threadId: string, content: string, mediaUrls: string[] = []) =>
    request<ThreadMessage>(`/threads/${encodeURIComponent(threadId)}/reply`, {
      method: "POST",
      body: JSON.stringify({ content, media_urls: mediaUrls }),
    }),
  listArchitectSessions: () => request<ArchitectSessionList>("/architect/sessions"),
  createArchitectSession: (body?: { title?: string }) =>
    request<ArchitectSessionSummary>("/architect/sessions", {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    }),
  getArchitectSession: (id: string) =>
    request<ArchitectSessionDetail>(`/architect/sessions/${encodeURIComponent(id)}`),
  patchArchitectSession: (id: string, body: { title?: string; draft_yaml?: string }) =>
    request<ArchitectSessionSummary>(`/architect/sessions/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteArchitectSession: (id: string) =>
    request<void>(`/architect/sessions/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  chatArchitectSession: (id: string, message: string) =>
    request<ArchitectChatResponse>(`/architect/sessions/${encodeURIComponent(id)}/chat`, {
      method: "POST",
      body: JSON.stringify({ message }),
    }),
};
