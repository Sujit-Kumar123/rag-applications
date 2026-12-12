# Grounded RAG

A retrieval-augmented question-answering service that tries hard **not** to make things up.
Every answer is generated only from your uploaded documents. The answer is then split into
claims, and each claim is checked against verbatim evidence before it is returned. If the
evidence isn't there, the service says so instead of guessing.

- **Backend:** FastAPI, SQLAlchemy 2 (async), PostgreSQL with pgvector, Redis, Celery, LangGraph
- **Frontend:** Next.js 16, React 19, Tailwind v4, shadcn-style components, React Query
- **LLMs:** Anthropic (default `claude-opus-5-5`), OpenAI, Azure OpenAI, Gemini, OpenRouter, Ollama
- **Embeddings / reranking:** BGE via sentence-transformers (local), OpenAI, Ollama; BGE cross-encoder reranker

## What it does

| Stage | How |
|---|---|
| Ingestion | PDF (PyMuPDF, per-page OCR fallback via Tesseract), DOCX, TXT, Markdown, CSV. Cleaning (headers, page numbers, duplicates). Fixed, recursive, structure-aware or semantic chunking. Page and section metadata kept per chunk. |
| Retrieval | Hybrid search: pgvector (HNSW, cosine) plus Okapi BM25 over a Postgres GIN tsvector index, fused with reciprocal-rank fusion. Query rewriting and multi-query expansion. Cross-encoder reranking. Metadata filters. Contextual compression. |
| Gating | A context validator scores the reranked evidence. Too weak: it rewrites the query once, then abstains. No answer is generated from irrelevant context. |
| Generation | A structured "grounded draft" (answerable yes/partial/no, claims with source ids, missing information, conflicts). Sources are wrapped as escaped, untrusted data blocks. |
| Verification | Claims are extracted and verified in batches by an independent verifier LLM. The verifier must quote evidence, and every quote is checked token-by-token against the source text (numbers must match). Contradictions between sources are detected. Fabricated citations are stripped. A faithfulness score is computed. |
| Routing | Passes: answer. Fails: regenerate with feedback (bounded). Still failing: the answer is rebuilt from verified claims only, and the exchange is queued for human review. |
| Evaluation | Native metrics (hit rate, MRR, context precision/recall, faithfulness, answer relevancy, LLM-judged correctness), optional Ragas and DeepEval, plus a labelled hallucination-detector benchmark. |

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for diagrams and the request lifecycle.

## Quick start (local development)

Prerequisites: Python 3.12, Node 22+, Docker.

```bash
# 1. Infrastructure: Postgres+pgvector on :5434, Redis on :6380
docker compose up -d postgres redis

# 2. Backend
python -m venv .venv
.venv/Scripts/activate            # Windows (Git Bash); on macOS/Linux: source .venv/bin/activate
cd backend
pip install -r requirements.txt -r requirements-ml.txt -r requirements-dev.txt
cp ../.env.example ../.env        # then set ANTHROPIC_API_KEY (or another provider) in ../.env
alembic upgrade head
uvicorn app.main:app --reload --port 8000
# In another shell, from backend/ (skip if CELERY_TASK_ALWAYS_EAGER=true):
celery -A app.tasks.celery_app worker --loglevel=info --pool=solo

# 3. Frontend
cd ../frontend
cp .env.example .env.local
npm install
npm run dev                        # http://localhost:3000
```

The first user to register becomes the admin. Each user gets a personal workspace.

- **API docs:** http://localhost:8000/docs (Swagger) and http://localhost:8000/redoc. These are generated from the code, so they always match the running version.
- **Health:** `/health/live`, `/health/ready` (checks DB and Redis).
- **Metrics:** `/metrics` (Prometheus).

### Everything in Docker

```bash
cp .env.example .env               # set at least JWT_SECRET (32+ chars) and an LLM API key
docker compose --profile app up -d --build
```

This runs migrations, the API (:8000), a Celery worker and the frontend (:3000).

## Configuration

All tunables live in [.env.example](.env.example) and are loaded by
[backend/app/config.py](backend/app/config.py). Nothing is hard-coded: providers, models,
chunking, retrieval sizes, every confidence and faithfulness threshold, rate limits, cache TTLs.

The confidence thresholds (`MIN_RELEVANCE_SCORE`, `HIGH_CONFIDENCE_FAITHFULNESS`,
`LOW_CONFIDENCE_FAITHFULNESS`, `EVIDENCE_QUOTE_MIN_RATIO`, and the rest) are starting values.
Calibrate them on your own data; see [docs/EVALUATION.md](docs/EVALUATION.md).

To use a different model to verify than to generate (recommended), set `VERIFIER_PROVIDER` and `VERIFIER_MODEL`.

**Provider fallback.** Set `LLM_FALLBACKS` (e.g. `azure_openai:gpt-4.1,gemini:gemini-2.5-flash`) and the app
switches to the next provider when the primary fails: an outage, an invalid key, or exhausted credit or quota.
After `LLM_FALLBACK_FAILURE_THRESHOLD` consecutive failures, a provider is skipped for
`LLM_FALLBACK_COOLDOWN_SECONDS`, then probed again. Refusals are never routed to another provider.

## Tests

```bash
cd backend
pytest                               # unit + integration (needs the compose Postgres/Redis)
RUN_LIVE_LLM_TESTS=1 pytest -m live_llm   # opt-in tests that call a real provider (costs money)
```

The integration tests use a separate `rag_test` database and Redis DB 15. They run the real
pipeline (real parsing, embeddings, pgvector, BM25, reranker, LangGraph) with deterministic
LLM test doubles injected at the service container. In non-live tests, an autouse fixture makes
any attempt to construct a real LLM client fail.

The required scenarios are covered in `tests/integration/test_rag_pipeline.py` and
`test_security.py`:

- valid citations
- abstention with no or irrelevant evidence
- unsupported-claim detection with regeneration
- the human-review fallback
- conflicting sources
- prompt injection in documents and in questions
- LLM provider failure
- cross-workspace isolation
- rate limiting
- streaming

## Evaluation

```bash
cd backend
python -m scripts.run_evaluation                     # in-process, native metrics
python -m scripts.run_evaluation --frameworks native ragas deepeval   # needs requirements-eval.txt
python -m scripts.run_evaluation --base-url http://localhost:8000     # against a running server
```

This uploads `evaluation_data/sample_docs`, runs `evaluation_data/sample_dataset.json` and the
detector benchmark. It writes `docs/EVALUATION_REPORT.md` and raw JSON to
`evaluation_data/results/`. It makes real LLM calls.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, data model, LangGraph workflow
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): Docker Compose and Kubernetes
- [docs/SECURITY.md](docs/SECURITY.md): controls in place and a production checklist
- [docs/EVALUATION.md](docs/EVALUATION.md): metrics, datasets, threshold calibration
- [frontend/README.md](frontend/README.md): frontend structure and behaviour

## Repository layout

```
backend/
  app/
    api/            REST routers (v1) + health/metrics
    auth/           JWT, password hashing, RBAC + workspace dependencies
    ingestion/      parsers, OCR, validation, storage, cleaning, chunking, embeddings, tasks
    retrieval/      vector, BM25, hybrid/RRF, reranker, query rewriting, compression
    generation/     LLM provider abstraction + providers, prompts, answer generator
    verification/   claim extraction, evidence checks, citations, contradictions
    workflows/      LangGraph state, nodes, graph
    services/       application services (RAG, documents, ingestion, evaluation, cache, audit)
    evaluation/     metrics + Ragas/DeepEval adapters
    models/ schemas/ tasks/ utils/
  alembic/          migrations
  evaluation_data/  sample corpus, dataset, detector benchmark
  scripts/          run_evaluation.py
  tests/            unit/ integration/
frontend/           Next.js app
docker/             backend + frontend Dockerfiles
deployment/k8s/     Kubernetes manifests
docs/
```
