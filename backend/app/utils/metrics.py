"""Prometheus metrics."""

from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("http_request_duration_seconds", "HTTP latency", ["method", "route"])
RAG_QUERIES = Counter("rag_queries_total", "RAG queries", ["confidence", "status"])
RAG_STAGE_LATENCY = Histogram(
    "rag_stage_duration_seconds",
    "RAG pipeline stage latency",
    ["stage"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120),
)
LLM_TOKENS = Counter("llm_tokens_total", "LLM tokens", ["provider", "model", "direction"])
LLM_ERRORS = Counter("llm_errors_total", "LLM provider errors", ["provider", "model"])
INGESTION_DOCS = Counter("ingestion_documents_total", "Documents ingested", ["status"])
