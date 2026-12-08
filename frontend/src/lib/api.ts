import { clearToken, getToken, getWorkspaceId } from "@/lib/storage";
import { parseSSEStream } from "@/lib/sse";
import type {
  AdminStats,
  ApiErrorBody,
  AuditLogOut,
  ChatQueryRequest,
  ChatStreamEvent,
  ChunkOut,
  ConversationDetail,
  ConversationOut,
  DocumentDetail,
  DocumentListParams,
  DocumentOut,
  DocumentUploadResponse,
  EvalDatasetCreate,
  EvalDatasetOut,
  EvalRunOut,
  EvalRunRequest,
  EvalRunSummary,
  FeedbackRequest,
  LoginRequest,
  MeResponse,
  MemberAdd,
  MetricsDashboard,
  Page,
  RAGResponse,
  RegisterRequest,
  ReindexResponse,
  ReviewItem,
  SearchRequest,
  SearchResponse,
  TokenResponse,
  UserOut,
  UserRoleUpdate,
  WorkspaceCreate,
  WorkspaceOut,
} from "@/lib/types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");
const API_PREFIX = `${API_URL}/api/v1`;

export class ApiError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly requestId: string | null;

  constructor(message: string, status: number, code: string | null = null, requestId: string | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

/** Turn a FastAPI error body (string detail or validation-error array) into a readable message. */
export function formatErrorDetail(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object") return fallback;
  const detail = (body as Partial<ApiErrorBody>).detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((d) => {
        if (d && typeof d === "object" && "msg" in d) {
          const loc = Array.isArray(d.loc) ? d.loc.filter((p) => p !== "body").join(".") : "";
          return loc ? `${loc}: ${d.msg}` : String(d.msg);
        }
        return String(d);
      })
      .join("; ");
  }
  return fallback;
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Unexpected error";
}

function handleUnauthorized(): void {
  clearToken();
  if (typeof window !== "undefined") {
    const path = window.location.pathname;
    if (path !== "/login" && path !== "/register") {
      window.location.replace("/login");
    }
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  /** Send X-Workspace-ID (default true). */
  workspace?: boolean;
  query?: Record<string, string | number | boolean | undefined | null>;
  signal?: AbortSignal;
  /** Do not redirect to /login on 401 (used by the login form itself). */
  skipAuthRedirect?: boolean;
}

function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const url = new URL(`${API_PREFIX}${path}`);
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
    }
  }
  return url.toString();
}

function buildHeaders(workspace: boolean, json: boolean): Headers {
  const headers = new Headers();
  headers.set("Accept", "application/json");
  if (json) headers.set("Content-Type", "application/json");
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (workspace) {
    const ws = getWorkspaceId();
    if (ws) headers.set("X-Workspace-ID", ws);
  }
  return headers;
}

async function raiseForStatus(res: Response, skipAuthRedirect = false): Promise<void> {
  if (res.ok) return;
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    // non-JSON error body
  }
  if (res.status === 401 && !skipAuthRedirect) handleUnauthorized();
  const parsed = (body ?? {}) as Partial<ApiErrorBody>;
  throw new ApiError(
    formatErrorDetail(body, `${res.status} ${res.statusText || "Request failed"}`),
    res.status,
    parsed.code ?? null,
    parsed.request_id ?? res.headers.get("x-request-id"),
  );
}

async function rawRequest(path: string, opts: RequestOptions = {}, init: RequestInit = {}): Promise<Response> {
  const { method = "GET", body, workspace = true, query, signal, skipAuthRedirect } = opts;
  const isForm = typeof FormData !== "undefined" && body instanceof FormData;
  const headers = buildHeaders(workspace, body !== undefined && !isForm);
  let res: Response;
  try {
    res = await fetch(buildUrl(path, query), {
      method,
      headers,
      body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
      signal,
      ...init,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(`Cannot reach API at ${API_URL}`, 0);
  }
  await raiseForStatus(res, skipAuthRedirect);
  return res;
}

async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await rawRequest(path, opts);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

// ------------------------------------------------------------------ endpoints

export const api = {
  auth: {
    register: (body: RegisterRequest) =>
      request<TokenResponse>("/auth/register", { method: "POST", body, workspace: false, skipAuthRedirect: true }),
    login: (body: LoginRequest) =>
      request<TokenResponse>("/auth/login", { method: "POST", body, workspace: false, skipAuthRedirect: true }),
    me: () => request<MeResponse>("/auth/me", { workspace: false }),
    createWorkspace: (body: WorkspaceCreate) =>
      request<WorkspaceOut>("/auth/workspaces", { method: "POST", body, workspace: false }),
    addMember: (workspaceId: string, body: MemberAdd) =>
      request<void>(`/auth/workspaces/${workspaceId}/members`, { method: "POST", body, workspace: false }),
  },

  documents: {
    list: (params: DocumentListParams = {}) =>
      request<Page<DocumentOut>>("/documents/", { query: { ...params } }),
    get: (id: string) => request<DocumentDetail>(`/documents/${id}`),
    chunk: (id: string, chunkId: string) => request<ChunkOut>(`/documents/${id}/chunks/${chunkId}`),
    upload: (file: File, opts: { priority?: number; version_label?: string } = {}) => {
      const form = new FormData();
      form.append("file", file);
      if (opts.priority !== undefined && !Number.isNaN(opts.priority)) form.append("priority", String(opts.priority));
      if (opts.version_label) form.append("version_label", opts.version_label);
      return request<DocumentUploadResponse>("/documents/upload", { method: "POST", body: form });
    },
    remove: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),
    reindex: (id: string) => request<ReindexResponse>(`/documents/${id}/reindex`, { method: "POST" }),
    fileBlob: async (id: string): Promise<Blob> => {
      const res = await rawRequest(`/documents/${id}/file`, {}, {});
      return res.blob();
    },
  },

  chat: {
    query: (body: ChatQueryRequest) => request<RAGResponse>("/chat/query", { method: "POST", body }),
    conversations: (page = 1, pageSize = 50) =>
      request<Page<ConversationOut>>("/chat/conversations", { query: { page, page_size: pageSize } }),
    conversation: (id: string) => request<ConversationDetail>(`/chat/conversations/${id}`),
    deleteConversation: (id: string) => request<void>(`/chat/conversations/${id}`, { method: "DELETE" }),
    feedback: (messageId: string, body: FeedbackRequest) =>
      request<void>(`/chat/messages/${messageId}/feedback`, { method: "POST", body }),
    /** Streams pipeline events from POST /chat/stream (fetch + ReadableStream, so auth headers work). */
    stream: async function* (body: ChatQueryRequest, signal?: AbortSignal): AsyncGenerator<ChatStreamEvent> {
      const headers = buildHeaders(true, true);
      headers.set("Accept", "text/event-stream");
      let res: Response;
      try {
        res = await fetch(buildUrl("/chat/stream"), {
          method: "POST",
          headers,
          body: JSON.stringify(body),
          signal,
          cache: "no-store",
        });
      } catch (e) {
        if (e instanceof DOMException && e.name === "AbortError") throw e;
        throw new ApiError(`Cannot reach API at ${API_URL}`, 0);
      }
      await raiseForStatus(res);
      if (!res.body) throw new ApiError("Streaming is not supported by this browser", 0);
      for await (const msg of parseSSEStream(res.body, signal)) {
        let data: unknown;
        try {
          data = msg.data ? JSON.parse(msg.data) : {};
        } catch {
          continue;
        }
        switch (msg.event) {
          case "stage":
          case "token":
          case "final":
          case "error":
            yield { event: msg.event, data } as ChatStreamEvent;
            break;
          default:
            break; // ignore unknown events / keep-alives
        }
      }
    },
  },

  retrieval: {
    search: (body: SearchRequest) => request<SearchResponse>("/retrieval/search", { method: "POST", body }),
  },

  evaluation: {
    createDataset: (body: EvalDatasetCreate) =>
      request<EvalDatasetOut>("/evaluation/datasets", { method: "POST", body }),
    datasets: () => request<EvalDatasetOut[]>("/evaluation/datasets"),
    run: (body: EvalRunRequest) => request<EvalRunOut>("/evaluation/run", { method: "POST", body }),
    results: (page = 1, pageSize = 20) =>
      request<Page<EvalRunSummary>>("/evaluation/results", { query: { page, page_size: pageSize } }),
    result: (runId: string) => request<EvalRunOut>(`/evaluation/results/${runId}`),
    metrics: () => request<MetricsDashboard>("/evaluation/metrics"),
  },

  admin: {
    stats: () => request<AdminStats>("/admin/stats", { workspace: false }),
    users: () => request<UserOut[]>("/admin/users", { workspace: false }),
    updateUser: (id: string, body: UserRoleUpdate) =>
      request<UserOut>(`/admin/users/${id}`, { method: "PATCH", body, workspace: false }),
    auditLogs: (page = 1, pageSize = 25) =>
      request<Page<AuditLogOut>>("/admin/audit-logs", { query: { page, page_size: pageSize }, workspace: false }),
    reviews: () => request<ReviewItem[]>("/admin/reviews", { workspace: false }),
  },
};

/** Fetch an authenticated document file and open it in a new tab (optionally at a PDF page). */
export async function openDocumentFile(documentId: string, page?: number | null): Promise<void> {
  // Open the tab synchronously (inside the click handler) to avoid popup blockers.
  const win = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null;
  try {
    const blob = await api.documents.fileBlob(documentId);
    const url = URL.createObjectURL(blob);
    const isPdf = blob.type.includes("pdf");
    const target = isPdf && page ? `${url}#page=${page}` : url;
    if (win) win.location.href = target;
    else window.open(target, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 5 * 60_000);
  } catch (e) {
    win?.close();
    throw e;
  }
}
