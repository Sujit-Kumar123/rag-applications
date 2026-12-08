# Deployment

There are three supported ways to run Grounded RAG:

1. **Local development:** infrastructure in Docker, the app on the host. See the [README](../README.md).
2. **Docker Compose:** everything in containers on one host.
3. **Kubernetes:** [deployment/k8s/grounded-rag.yaml](../deployment/k8s/grounded-rag.yaml).

## Components

| Component | Image | Scales | Notes |
|---|---|---|---|
| API | `docker/backend.Dockerfile` | Horizontally, stateless | `uvicorn app.main:app`. Loads the embedding and reranker models at startup (≈1–2 GB RAM with BGE small and base on CPU). |
| Worker | same image | Horizontally | `celery -A app.tasks.celery_app worker`. Runs ingestion (parse, OCR, embed) and evaluation runs. |
| Migrate | same image | One-off | `alembic upgrade head`. Run before rolling out a new API version. |
| Frontend | `docker/frontend.Dockerfile` | Horizontally | Next.js standalone server on :3000. `NEXT_PUBLIC_API_URL` is baked in at build time. |
| PostgreSQL 17 + pgvector | `pgvector/pgvector:pg17` or managed | Vertically, plus read replicas | Needs the `vector` extension. The migration creates it if the role is allowed to. |
| Redis 7 | `redis:7` or managed | n/a | Celery broker and results, answer cache, rate limits, ingestion locks. |
| File storage | volume | n/a | Uploaded originals. Shared between API and workers (ReadWriteMany), or replace `LocalFileStorage` with an object-storage implementation of the `FileStorage` interface. |

## Docker Compose

```bash
cp .env.example .env
# Required edits in .env:
#   ENVIRONMENT=production
#   JWT_SECRET=<python -c "import secrets; print(secrets.token_urlsafe(48))">
#   ANTHROPIC_API_KEY=...   (or another provider + its key, see LLM_PROVIDER)
#   CORS_ORIGINS=https://your-frontend-origin
docker compose --profile app up -d --build
docker compose logs -f api worker
```

- **Without `--profile app`:** only Postgres (host port 5434) and Redis (host port 6380) start,
  for local development.
- **Models:** the backend image doesn't bundle models. They download from Hugging Face on first
  start into `HF_HOME=/data/models`, which lives on the shared `appdata` volume. For air-gapped
  hosts, pre-populate that directory or bake the models into a derived image.
- **OCR:** the image includes Tesseract (`OCR_ENABLED=true` by default).

## Kubernetes

The manifest has these objects:

- a namespace and a ConfigMap (non-secret settings)
- a PVC for uploads (ReadWriteMany)
- a migrate Job
- API (2 replicas, with an HPA from 2 to 10 on CPU), worker (2) and frontend (2) Deployments, with liveness and readiness probes on `/health/live` and `/health/ready`
- Services
- an nginx Ingress with TLS, a 55 MB body limit, a 300 s read timeout and **buffering off for SSE**

It expects **managed PostgreSQL with pgvector** and **managed Redis**.

```bash
# 1. Build and push images (replace the registry/org)
docker build -f docker/backend.Dockerfile -t ghcr.io/your-org/grounded-rag-backend:1.0.0 backend
docker build -f docker/frontend.Dockerfile --build-arg NEXT_PUBLIC_API_URL=https://rag.example.com \
  -t ghcr.io/your-org/grounded-rag-frontend:1.0.0 frontend
docker push ghcr.io/your-org/grounded-rag-backend:1.0.0
docker push ghcr.io/your-org/grounded-rag-frontend:1.0.0

# 2. Secrets: from your secret manager (External Secrets, Sealed Secrets, ...).
#    Never commit real values.
kubectl create namespace grounded-rag
kubectl -n grounded-rag create secret generic grounded-rag-secrets \
  --from-literal=JWT_SECRET=... --from-literal=ANTHROPIC_API_KEY=... \
  --from-literal=DATABASE_URL=postgresql+asyncpg://USER:PASS@HOST:5432/rag \
  --from-literal=SYNC_DATABASE_URL=postgresql+psycopg://USER:PASS@HOST:5432/rag \
  --from-literal=REDIS_URL=rediss://HOST:6379/0 \
  --from-literal=CELERY_BROKER_URL=rediss://HOST:6379/1 \
  --from-literal=CELERY_RESULT_BACKEND=rediss://HOST:6379/2

# 3. Edit the image tags, the Ingress host and the ConfigMap, then apply
kubectl apply -f deployment/k8s/grounded-rag.yaml
kubectl -n grounded-rag wait --for=condition=complete job/grounded-rag-migrate --timeout=300s
kubectl -n grounded-rag get pods
```

**Upgrades.** Build new image tags and delete the old migrate Job (Jobs are immutable). Then
re-apply. Migrations are additive within a release, so API pods can roll while the old version
is still serving.

### Sizing notes

- **Embedding dimension is fixed at migration time** (`EMBEDDING_DIM`, default 384 for
  `bge-small-en-v1.5`). Changing the embedding model to one with a different dimension
  requires a new migration and a full re-index.
- **HNSW** gives good recall up to millions of chunks. For more than about 10M, consider
  partitioning by workspace or a dedicated vector store behind the `Retriever` interface.
- **Workers:** OCR and embedding are CPU-bound. Scale workers on queue depth (for example with
  KEDA on the Redis list length) rather than CPU alone.
- **API pods:** the reranker runs in-process. For high QPS, use a GPU node pool for API pods,
  or move the reranker behind a separate service implementing `Reranker`.

## Operations

- **Health:** `/health/live` (process up); `/health/ready` (DB and Redis reachable). Use the
  readiness probe for traffic.
- **Metrics:** scrape `/metrics`. Suggested alerts:
  - the p95 of `http_request_duration_seconds{route="/api/v1/chat/query"}`
  - the rate of `llm_errors_total`
  - the share of `rag_queries_total{status="rejected"}`
  - the `ingestion_documents_total{status="failed"}` rate
- **Human review:** admins see flagged answers at `GET /api/v1/admin/reviews` (Admin page in the UI).
- **Audit:** `GET /api/v1/admin/audit-logs`.
- **Backups:** back up PostgreSQL (it holds the documents' chunks, embeddings, conversations
  and the audit log) and the uploads volume together. Restoring one without the other leaves
  documents whose file or chunks are missing. Re-indexing (`POST /documents/{id}/reindex`)
  rebuilds chunks from the original file.
- **Data deletion:** deleting a document removes its versions, chunks and embeddings. The
  stored file is overwritten before it is unlinked, and the deletion is audited. Note that
  overwriting cannot guarantee erasure on copy-on-write or journaling filesystems and on
  SSDs. For strict requirements, use encrypted volumes and crypto-shredding.
