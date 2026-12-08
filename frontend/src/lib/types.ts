/**
 * Strict TypeScript mirrors of the backend Pydantic schemas
 * (backend/app/schemas/{api,rag,common}.py). UUIDs and datetimes are strings.
 */

export type UUID = string;
export type ISODateTime = string;

// ---------------------------------------------------------------- common

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface ValidationErrorItem {
  loc: (string | number)[];
  msg: string;
  type: string;
}

export interface ApiErrorBody {
  detail: string | ValidationErrorItem[];
  code?: string | null;
  request_id?: string | null;
}

// ---------------------------------------------------------------- auth

export type UserRole = "admin" | "user";
export type WorkspaceRole = "owner" | "editor" | "viewer";

export interface RegisterRequest {
  email: string;
  password: string;
  full_name?: string | null;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface UserOut {
  id: UUID;
  email: string;
  full_name: string | null;
  role: UserRole;
  is_active: boolean;
  created_at: ISODateTime;
}

export interface WorkspaceOut {
  id: UUID;
  name: string;
  role: WorkspaceRole | null;
  created_at: ISODateTime;
}

export interface MeResponse {
  user: UserOut;
  workspaces: WorkspaceOut[];
}

export interface WorkspaceCreate {
  name: string;
}

export interface MemberAdd {
  email: string;
  role: WorkspaceRole;
}

export interface UserRoleUpdate {
  role: UserRole;
  is_active?: boolean | null;
}

// ---------------------------------------------------------------- documents

export type DocumentStatus = "pending" | "processing" | "indexed" | "failed" | "deleting";

export interface DocumentOut {
  id: UUID;
  workspace_id: UUID;
  filename: string;
  mime_type: string;
  file_size: number;
  content_hash: string;
  status: DocumentStatus;
  error_message: string | null;
  page_count: number | null;
  chunk_count: number;
  priority: number;
  version_label: string | null;
  current_version: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
  indexed_at: ISODateTime | null;
}

export interface DocumentUploadResponse {
  document: DocumentOut;
  duplicate: boolean;
  task_id: string | null;
}

export interface ChunkOut {
  id: UUID;
  chunk_index: number;
  content: string;
  page_start: number | null;
  page_end: number | null;
  section_title: string | null;
  token_count: number;
}

export interface DocumentDetail extends DocumentOut {
  chunks_preview: ChunkOut[];
}

export interface ReindexResponse {
  document_id: UUID;
  status: DocumentStatus;
  task_id: string | null;
}

export interface DocumentListParams {
  page?: number;
  page_size?: number;
  status?: DocumentStatus;
}

// ---------------------------------------------------------------- RAG core

export type ConfidenceLevel = "high" | "low" | "none";

export type VerificationStatus =
  | "verified"
  | "partially_supported"
  | "insufficient_evidence"
  | "conflicting_sources"
  | "rejected";

export type ClaimStatus = "supported" | "partially_supported" | "unsupported" | "contradicted";

export interface SearchFilters {
  document_ids?: UUID[] | null;
  metadata?: Record<string, unknown> | null;
  filenames?: string[] | null;
}

export interface RetrievedChunk {
  chunk_id: UUID;
  document_id: UUID;
  filename: string;
  content: string;
  page_start: number | null;
  page_end: number | null;
  section_title: string | null;
  chunk_index: number;
  metadata: Record<string, unknown>;
  document_priority: number;
  document_version: string | null;
  vector_score: number | null;
  keyword_score: number | null;
  fused_score: number | null;
  rerank_score: number | null;
  compressed_content: string | null;
}

export interface Citation {
  source_id: string;
  document_id: UUID;
  chunk_id: UUID;
  filename: string;
  page_number: number | null;
  section_title: string | null;
  snippet: string;
}

export interface ClaimEvidence {
  source_id: string;
  document_id: UUID;
  chunk_id: UUID;
  filename: string;
  page_number: number | null;
  evidence: string;
  relation: string;
  quote_verified: boolean;
}

export interface VerifiedClaim {
  claim: string;
  status: ClaimStatus;
  supported: boolean;
  reasoning: string | null;
  evidence: ClaimEvidence[];
  cited_sources: string[];
  citation_valid: boolean;
}

export interface ConflictSide {
  source_id: string;
  document_id: UUID;
  filename: string;
  page_number: number | null;
  statement: string;
}

export interface Conflict {
  topic: string;
  explanation: string;
  sides: ConflictSide[];
  resolved: boolean;
  resolution: string | null;
}

export interface RAGResponse {
  answer: string;
  confidence: ConfidenceLevel;
  verification_status: VerificationStatus;
  faithfulness_score: number;
  is_grounded: boolean;
  claims: VerifiedClaim[];
  citations: Citation[];
  conflicts: Conflict[];
  missing_information: string[];
  clarification_question: string | null;
  needs_human_review: boolean;
  regenerations: number;
  transformed_queries: string[];
  verification_id: UUID | null;
  conversation_id: UUID | null;
  message_id: UUID | null;
  cached: boolean;
  timings_ms: Record<string, number>;
  usage: Record<string, unknown>;
}

// ---------------------------------------------------------------- chat

export interface ChatQueryRequest {
  question: string;
  conversation_id?: UUID | null;
  filters?: SearchFilters | null;
  use_cache?: boolean;
}

export type MessageRole = "user" | "assistant";

export interface MessageOut {
  id: UUID;
  role: MessageRole;
  content: string;
  confidence: ConfidenceLevel | null;
  verification_status: VerificationStatus | null;
  faithfulness_score: number | null;
  /** For assistant messages this is the full RAGResponse; may be `{}` for user messages. */
  payload: Partial<RAGResponse> & Record<string, unknown>;
  created_at: ISODateTime;
}

export interface ConversationOut {
  id: UUID;
  title: string;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface ConversationDetail extends ConversationOut {
  messages: MessageOut[];
}

export interface FeedbackRequest {
  rating: -1 | 1;
  comment?: string | null;
}

// SSE events from POST /chat/stream
export type PipelineStage =
  | "analyzing"
  | "retrieving"
  | "reranking"
  | "validating"
  | "generating"
  | "verifying"
  | "regenerating"
  | "finalizing";

export interface StageEvent {
  stage: PipelineStage | string;
  message: string;
}

export interface TokenEvent {
  text: string;
}

export interface StreamErrorEvent {
  detail: string;
}

export type ChatStreamEvent =
  | { event: "stage"; data: StageEvent }
  | { event: "token"; data: TokenEvent }
  | { event: "final"; data: RAGResponse }
  | { event: "error"; data: StreamErrorEvent };

// ---------------------------------------------------------------- retrieval

export type SearchMode = "hybrid" | "vector" | "keyword";

export interface SearchRequest {
  query: string;
  top_k: number;
  mode: SearchMode;
  rerank: boolean;
  filters?: SearchFilters | null;
}

export interface SearchResponse {
  query: string;
  results: RetrievedChunk[];
  latency_ms: number;
}

// ---------------------------------------------------------------- evaluation

export type EvalFramework = "native" | "ragas" | "deepeval";
export type EvalRunStatus = "pending" | "running" | "completed" | "failed";

export interface EvalItem {
  question: string;
  ground_truth?: string | null;
  expected_sources: string[];
  expect_abstain: boolean;
}

export interface EvalDatasetCreate {
  name: string;
  description?: string | null;
  items: EvalItem[];
}

export interface EvalDatasetOut {
  id: UUID;
  name: string;
  description: string | null;
  items: EvalItem[];
  created_at: ISODateTime;
}

export interface EvalRunRequest {
  dataset_id: UUID;
  frameworks: EvalFramework[];
  run_async: boolean;
}

export interface EvalResultItem {
  question: string;
  ground_truth: string | null;
  expected_sources: string[];
  retrieved_sources: string[];
  retrieved_context: string[];
  answer: string;
  confidence: ConfidenceLevel | null;
  verification_status: VerificationStatus | null;
  faithfulness_score: number | null;
  metrics: Record<string, number | null>;
  latency_ms: number | null;
}

export interface EvalRunOut {
  id: UUID;
  dataset_id: UUID;
  status: EvalRunStatus;
  frameworks: EvalFramework[];
  metrics: Record<string, unknown>;
  results: EvalResultItem[];
  error_message: string | null;
  created_at: ISODateTime;
  started_at: ISODateTime | null;
  completed_at: ISODateTime | null;
}

export interface EvalRunSummary {
  id: UUID;
  dataset_id: UUID;
  status: EvalRunStatus;
  frameworks: EvalFramework[];
  metrics: Record<string, unknown>;
  created_at: ISODateTime;
  completed_at: ISODateTime | null;
}

type Nullable<T> = { [K in keyof T]: T[K] | null };

export type RetrievalMetrics = Nullable<{
  context_precision: number;
  context_recall: number;
  hit_rate: number;
  mrr: number;
  retrieval_relevance: number;
}>;

export type GenerationMetrics = Nullable<{
  faithfulness: number;
  answer_relevancy: number;
  answer_correctness: number;
  contextual_relevancy: number;
  hallucination_rate: number;
}>;

export type OperationalMetrics = Nullable<{
  avg_retrieval_latency_ms: number;
  avg_llm_latency_ms: number;
  avg_total_latency_ms: number;
  avg_tokens_per_query: number;
  avg_cost_per_query_usd: number;
  verification_failure_rate: number;
  abstention_rate: number;
  queries: number;
}>;

export interface MetricsDashboard {
  latest_run_id: UUID | null;
  retrieval: RetrievalMetrics;
  generation: GenerationMetrics;
  operational: OperationalMetrics;
  frameworks: {
    ragas?: Record<string, number | null>;
    deepeval?: Record<string, number | null>;
    [name: string]: Record<string, number | null> | undefined;
  };
}

// ---------------------------------------------------------------- admin

export interface AdminStats {
  users: number;
  workspaces: number;
  documents: number;
  documents_by_status: Record<string, number>;
  chunks: number;
  conversations: number;
  messages: number;
  verification_by_status: Record<string, number>;
  needs_review: number;
  feedback_positive: number;
  feedback_negative: number;
  abstention_rate: number;
  avg_faithfulness: number | null;
}

export interface AuditLogOut {
  id: UUID;
  user_id: UUID | null;
  workspace_id: UUID | null;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  ip_address: string | null;
  details: Record<string, unknown>;
  created_at: ISODateTime;
}

export interface ReviewItem {
  id: UUID;
  question: string;
  answer: string;
  faithfulness_score: number | null;
  status: string;
  confidence: ConfidenceLevel | string | null;
  created_at: ISODateTime;
}
