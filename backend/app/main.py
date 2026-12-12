"""FastAPI application entrypoint."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import health
from app.api.v1 import admin, auth, chat, documents, evaluation, retrieval, verification
from app.config import get_settings
from app.database import dispose_engine
from app.services.warmup import start_warmup
from app.utils.errors import AppError
from app.utils.logging import configure_logging, get_logger, request_id_ctx
from app.utils.metrics import HTTP_LATENCY, HTTP_REQUESTS
from app.utils.redis_client import close_redis
from app.utils.tracing import configure_tracing

settings = get_settings()
configure_logging(settings.log_level, settings.log_json)
configure_tracing(settings)
log = get_logger("app")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    log.info("startup", environment=settings.environment, llm=f"{settings.llm_provider}:{settings.llm_model}")
    warmup_task = start_warmup()
    yield
    if warmup_task is not None and not warmup_task.done():
        warmup_task.cancel()
    await close_redis()
    await dispose_engine()


app = FastAPI(
    title=f"{settings.app_name} API",
    version="1.0.0",
    description=(
        "Production-grade Retrieval-Augmented Generation with hybrid retrieval, cross-encoder "
        "reranking, independent claim verification, and hallucination prevention."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Workspace-ID", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex
    if len(rid) > 64 or not rid.replace("-", "").isalnum():
        rid = uuid.uuid4().hex
    token = request_id_ctx.set(rid)
    start = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        request_id_ctx.reset(token)
    route = request.scope.get("route")
    path = getattr(route, "path", "unmatched")
    elapsed = time.perf_counter() - start
    HTTP_REQUESTS.labels(request.method, path, response.status_code).inc()
    HTTP_LATENCY.labels(request.method, path).observe(elapsed)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if path not in ("/docs", "/redoc"):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    if path != "/metrics":
        log.info(
            "http_request",
            method=request.method,
            path=path,
            status=response.status_code,
            duration_ms=int(elapsed * 1000),
            request_id=rid,
        )
    return response


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    headers = {"Retry-After": "60"} if exc.status_code == 429 else None
    if exc.status_code >= 500:
        log.error("app_error", code=exc.code, detail=exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code, "request_id": request_id_ctx.get()},
        headers=headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [{k: v for k, v in e.items() if k in ("loc", "msg", "type")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors, "code": "validation_error"})


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled_error")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "code": "internal_error", "request_id": request_id_ctx.get()},
    )


app.include_router(health.router)
for module in (auth, documents, chat, retrieval, verification, evaluation, admin):
    app.include_router(module.router, prefix=settings.api_prefix)
