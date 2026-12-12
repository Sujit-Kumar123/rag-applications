# Architecture

## System overview

```mermaid
flowchart LR
    subgraph Client
        UI[Next.js frontend<br/>React Query, SSE]
    end

    subgraph API["FastAPI (stateless, horizontally scalable)"]
        MW[Middleware<br/>request id, security headers, CORS]
        AUTH[Auth + RBAC<br/>JWT, workspace roles, rate limits]
        R[Routers v1<br/>auth, documents, chat, retrieval,<br/>verification, evaluation, admin]
        SVC[Services<br/>RAG, documents, ingestion,<br/>evaluation, cache, audit]
        G[LangGraph RAG workflow]
    end

    subgraph Workers
        CW[Celery worker<br/>ingestion, evaluation runs]
    end

    subgraph Data
        PG[(PostgreSQL 17<br/>+ pgvector HNSW<br/>+ tsvector GIN)]
        RD[(Redis<br/>broker, cache,<br/>rate limits, locks)]
        FS[(File storage<br/>uploads volume)]
    end

    subgraph Models
        LLM[LLM providers<br/>Anthropic, OpenAI, Azure,<br/>Gemini, OpenRouter, Ollama]
        EMB[Embeddings<br/>BGE local, OpenAI, Ollama]
        RR[Cross-encoder reranker<br/>BGE reranker]
    end

    UI -->|REST + SSE, Bearer JWT,<br/>X-Workspace-ID| MW --> AUTH --> R --> SVC
    SVC --> G
    SVC -->|enqueue| RD --> CW
    CW --> PG
    CW --> FS
    CW --> EMB
    G --> PG
    G --> RR
    G --> EMB
    G --> LLM
    SVC --> RD
    SVC --> PG
    SVC --> FS
```

### Layers

| Layer | Package | Responsibility |
|---|---|---|
| HTTP | `app/api` | Validation (Pydantic v2), auth dependencies, mapping `AppError` to status codes |
| Application | `app/services` | Use cases. `container.py` is the only place that wires concrete providers, so swapping a provider (or a test double) happens in one place. |
| Domain pipelines | `app/ingestion`, `app/retrieval`, `app/generation`, `app/verification`, `app/workflows` | Interfaces (`LLMProvider`, `EmbeddingProvider`, `Retriever`, `Reranker`, `DocumentParser`, `Chunker`, `OCREngine`, `FileStorage`) with concrete implementations behind factories |
| Persistence | `app/models`, `alembic` | SQLAlchemy 2 typed models, migrations |
| Cross-cutting | `app/utils`, `app/auth`, `app/config.py` | Logging, metrics, tracing, rate limiting, errors, settings |

## Ingestion

```mermaid
flowchart LR
    U[POST /documents/upload] --> V[Validate<br/>size, extension,<br/>magic bytes, zip-bomb guard]
    V --> H{content hash<br/>already in workspace?}
    H -- yes --> D[Return existing document<br/>duplicate=true]
    H -- no --> S[Store file + Document row<br/>status=pending]
    S --> Q[Dispatch job<br/>Celery or eager]
    Q --> P[Parse<br/>PDF / DOCX / TXT / MD / CSV<br/>OCR for image-only pages]
    P --> C[Clean<br/>headers, page numbers, dupes]
    C --> K[Chunk<br/>fixed / recursive / structure / semantic]
    K --> E[Embed batches]
    E --> W[Atomic version swap<br/>new DocumentVersion + chunks + embeddings]
    W --> X[status=indexed<br/>workspace.corpus_version++]
```

- Each chunk stores `page_start` and `page_end`, `section_title`, character offsets and a
  generated `tsvector` column. Each embedding row is a `Vector(EMBEDDING_DIM)` with an HNSW
  index on the configured distance.
- Re-indexing builds the new version completely before switching over, so readers never see a
  half-indexed document.
- A Redis lock prevents two workers from ingesting the same document at once.
- Every change to a workspace's corpus (index, re-index, delete) bumps `corpus_version`. That
  value is part of the answer-cache key, so cached answers can never outlive the documents
  they cite.

## Query lifecycle: the LangGraph workflow

The diagram below is generated from the compiled graph (`app.workflows.rag_graph.mermaid_diagram()`).
Dotted edges are conditional.

```mermaid
graph TD;
	__start__([start]):::first
	query_analyzer(query_analyzer)
	query_rewriter(query_rewriter)
	retriever(retriever)
	reranker(reranker)
	context_validator(context_validator)
	answer_generator(answer_generator)
	claim_extractor(claim_extractor)
	hallucination_detector(hallucination_detector)
	citation_validator(citation_validator)
	human_review(human_review)
	response_generator(response_generator)
	abstain(abstain)
	__end__([end]):::last
	__start__ --> query_analyzer;
	answer_generator -.-> claim_extractor;
	answer_generator -.-> response_generator;
	citation_validator -.-> answer_generator;
	citation_validator -.-> human_review;
	citation_validator -.-> response_generator;
	claim_extractor --> hallucination_detector;
	context_validator -.-> abstain;
	context_validator -.-> answer_generator;
	context_validator -.-> query_rewriter;
	hallucination_detector --> citation_validator;
	human_review --> response_generator;
	query_analyzer --> query_rewriter;
	query_rewriter --> retriever;
	reranker --> context_validator;
	retriever --> reranker;
	abstain --> __end__;
	response_generator --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| Node | What it does |
|---|---|
| `query_analyzer` | Normalises the question and flags prompt-injection patterns, very short or ambiguous queries. Flags are logged and used to shape the response; the question is still answered only from sources. |
| `query_rewriter` | Uses the LLM to produce a standalone query (resolving conversation history) plus `MULTI_QUERY_COUNT` variants. On a second pass, triggered by weak context, it broadens the query. If the LLM fails, it falls back to the original question. |
| `retriever` | Hybrid search for every query variant: vector (pgvector) and BM25 (GIN candidates, then Okapi BM25 with workspace statistics and an exact-match bonus for technical tokens), fused with RRF. Scoped to the workspace, indexed documents, and any filters. |
| `reranker` | Cross-encoder scores (sigmoid of the raw logits) for the first `RERANK_CANDIDATES` fused results, keeping the top `RERANK_TOP_N`. Then contextual compression keeps only the sentences relevant to the question. |
| `context_validator` | Classifies the evidence as `sufficient`, `weak` or `none` using `MIN_RELEVANCE_SCORE`, `STRONG_RELEVANCE_SCORE` and `MIN_SUPPORTING_CHUNKS`. |
| `answer_generator` | Produces a structured draft from the sources only, with sources as escaped, untrusted data. On regeneration it receives the verifier's feedback. On the first pass it also runs contradiction detection across sources in parallel. |
| `claim_extractor` | Splits the answer into atomic, checkable claims and keeps the source markers each claim cites. |
| `hallucination_detector` | An independent verifier LLM labels each claim and must quote evidence verbatim. A claim whose quotes don't match the source (token-level, `EVIDENCE_QUOTE_MIN_RATIO`; numbers must appear in the source) is downgraded to unsupported. A supported claim whose numbers are missing from its quotes is downgraded to partial. |
| `citation_validator` | Removes citations to sources that weren't provided, and checks every cited claim against its cited source. Computes faithfulness = (supported + 0.5 × partial) / claims. Decides **pass**, **regenerate** (up to `MAX_REGENERATIONS`) or **review**. |
| `human_review` | Rebuilds the answer from verified claims only, then flags the verification result for the admin review queue. |
| `abstain` | Returns the standard "insufficient evidence" response with a clarification suggestion. No LLM answer is produced. |
| `response_generator` | Builds the final `RAGResponse`: answer, citations (document, page, section, snippet), verified claims, conflicts, confidence, verification status, faithfulness, timings and token cost. |

### Routing rules

- **After `context_validator`:**
  - `sufficient` goes to `answer_generator`.
  - `weak` goes to `query_rewriter` once (`MAX_QUERY_REWRITES`), then to `answer_generator`.
  - `none` goes to `query_rewriter` once if anything at all was retrieved; otherwise to `abstain`.
- **After `answer_generator`:** if the draft says the question is unanswerable and makes no
  claims, it goes straight to `response_generator`. Otherwise it goes to `claim_extractor`.
- **After `citation_validator`:** `pass` requires faithfulness ≥ `HIGH_CONFIDENCE_FAITHFULNESS`,
  no unsupported or contradicted claim, and no fabricated citation. Otherwise it regenerates
  while budget remains, then goes to `human_review`.

### Confidence states

`assess_confidence` maps evidence and verification results to the response fields:

| Condition (checked in order) | confidence | verification_status |
|---|---|---|
| No evidence, or unanswerable with no claims | `none` | `insufficient_evidence` |
| faithfulness < `LOW_CONFIDENCE_FAITHFULNESS` | `none` | `rejected` |
| Unresolved conflict between sources | `low` | `conflicting_sources` |
| Grounded (faithfulness ≥ high threshold, no bad claims, no fabricated citations), fully answerable, citations valid, top relevance ≥ `STRONG_RELEVANCE_SCORE` | `high` | `verified` |
| Anything else | `low` | `partially_supported` |

Neither reranker scores nor LLM judgements are calibrated probabilities. The thresholds are
configuration and must be tuned on an evaluation set; see [EVALUATION.md](EVALUATION.md).

### Streaming

`POST /api/v1/chat/stream` returns Server-Sent Events:

1. `stage` events while the graph runs (analyzing, rewriting, retrieving, reranking, validating, generating, verifying, regenerating, finalizing).
2. Once verification is complete, the answer is streamed as `token` events.
3. A `final` event carrying the full `RAGResponse`.

Unverified draft text is never streamed. That is a deliberate trade of time-to-first-token for
correctness.

## Data model

```mermaid
erDiagram
    users ||--o{ workspace_members : has
    workspaces ||--o{ workspace_members : has
    workspaces ||--o{ documents : contains
    documents ||--o{ document_versions : versions
    document_versions ||--o{ document_chunks : chunks
    document_chunks ||--|| embeddings : embedding
    workspaces ||--o{ conversations : has
    users ||--o{ conversations : owns
    conversations ||--o{ messages : contains
    messages ||--o{ retrieval_logs : logs
    messages ||--o{ user_feedback : rated_by
    messages ||--o| verification_results : verified_by
    verification_results ||--o{ generated_claims : claims
    generated_claims ||--o{ claim_evidence : evidence
    document_chunks ||--o{ claim_evidence : cited_in
    workspaces ||--o{ evaluation_datasets : has
    evaluation_datasets ||--o{ evaluation_runs : runs
    users ||--o{ audit_logs : acts
```

17 tables in all (including `alembic_version`), created by migration `0001_initial`.
Every table that holds tenant data has a `workspace_id` column. Every query goes through
`apply_scope` or an explicit workspace filter, so a request can never read across workspaces.
This is enforced in the service layer and covered by tests.

## LLM provider fallback

`get_generator_llm()` and `get_verifier_llm()` return either the primary provider or, when `LLM_FALLBACKS` /
`VERIFIER_FALLBACKS` is set, a `FallbackLLM` chain (`app/generation/fallback.py`):

- **What triggers a fallback:** a `ProviderError` or `ProviderConfigurationError` (outage, timeout after retries,
  invalid key, billing or quota errors) moves the call to the next provider. Usage and cost are recorded for the
  provider that actually answered.
- **Circuit breaker:** after `LLM_FALLBACK_FAILURE_THRESHOLD` consecutive failures, a provider is skipped for
  `LLM_FALLBACK_COOLDOWN_SECONDS`, then one call probes it again. The state is shared per process, so the
  generator and verifier chains agree on which provider is down. If every circuit is open, all providers are
  still tried in order.
- **Refusals** (`ProviderRefusalError`), including Azure content-filter blocks, are re-raised and never
  routed around.
- **Request-specific rejections** (`ProviderRequestRejectedError`, an HTTP 400 for one prompt) go to the next
  provider but don't count toward the circuit breaker. Anthropic's "credit balance too low" error also
  arrives as a 400; it is account-wide, so it is counted.
- **Streaming** falls back only before the first token, so two providers' answers are never spliced together.
- **Unbuildable providers:** a provider that can't be constructed (missing key) is left out of the chain with
  an error log.

Fallback models have different strengths. The verification layer checks every answer whichever model wrote it,
but you should still evaluate each fallback model (see [EVALUATION.md](EVALUATION.md)) before relying on it.

## Caching

- **Answer cache:** Redis key `rag:{workspace}:v{corpus_version}:{sha256(normalised question, last 6 history turns, filters, provider/model/embedding/reranker)}`, TTL `CACHE_TTL_SECONDS`.
  - Answers flagged for human review are not cached.
  - Any corpus change invalidates the cache implicitly, by bumping the version.
- **Models:** embedding and reranker models load once per process, in the background at startup
  (`PRELOAD_MODELS`). `/health/ready` reports `models: loading` (503) until they're in memory. LLM clients are cached per (provider, model).

## Observability

- **Logging:** structured JSON logs (structlog), carrying the request id. Responses return `X-Request-ID`.
- **Prometheus metrics** (`/metrics`):
  - `http_requests_total`, `http_request_duration_seconds`
  - `rag_queries_total` by confidence and status (abstentions show as `confidence="none"`)
  - per-stage pipeline latency
  - `llm_tokens_total`, `llm_errors_total`
  - `ingestion_documents_total`
- **Tracing:** OpenTelemetry spans per pipeline stage (`OTEL_ENABLED`), plus optional LangSmith tracing of the graph (`LANGSMITH_TRACING`).
- **Per-response data:** each response includes `timings_ms` per stage and `usage` (tokens and estimated cost from `MODEL_PRICING`). Retrieval logs keep the scores for each query.
