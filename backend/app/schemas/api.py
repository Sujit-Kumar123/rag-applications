"""Request/response schemas for the REST API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import ORMModel
from app.schemas.rag import (
    ConfidenceLevel,
    RetrievedChunk,
    SearchFilters,
    VerifiedClaim,
)

# ---------------- Auth ----------------


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str | None = Field(None, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int


class WorkspaceOut(ORMModel):
    id: uuid.UUID
    name: str
    role: str | None = None
    created_at: datetime


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    role: str
    is_active: bool
    created_at: datetime


class MeResponse(BaseModel):
    user: UserOut
    workspaces: list[WorkspaceOut]


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class MemberAdd(BaseModel):
    email: EmailStr
    role: str = Field("viewer", pattern="^(owner|editor|viewer)$")


class UserRoleUpdate(BaseModel):
    role: str = Field(pattern="^(admin|user)$")
    is_active: bool | None = None


# ---------------- Documents ----------------


class DocumentOut(ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    filename: str
    mime_type: str
    file_size: int
    content_hash: str
    status: str
    error_message: str | None
    page_count: int | None
    chunk_count: int
    priority: int
    version_label: str | None
    current_version: int
    created_at: datetime
    updated_at: datetime
    indexed_at: datetime | None


class DocumentUploadResponse(BaseModel):
    document: DocumentOut
    duplicate: bool = False
    task_id: str | None = None


class ChunkOut(ORMModel):
    id: uuid.UUID
    chunk_index: int
    content: str
    page_start: int | None
    page_end: int | None
    section_title: str | None
    token_count: int


class DocumentDetail(DocumentOut):
    chunks_preview: list[ChunkOut] = Field(default_factory=list)


class ReindexResponse(BaseModel):
    document_id: uuid.UUID
    status: str
    task_id: str | None = None


# ---------------- Chat ----------------


class ChatQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None
    filters: SearchFilters | None = None
    use_cache: bool = True


class MessageOut(ORMModel):
    id: uuid.UUID
    role: str
    content: str
    confidence: str | None
    verification_status: str | None
    faithfulness_score: float | None
    payload: dict[str, Any]
    created_at: datetime


class ConversationOut(ORMModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class FeedbackRequest(BaseModel):
    rating: int = Field(ge=-1, le=1)
    comment: str | None = Field(None, max_length=2000)


# ---------------- Retrieval ----------------


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(10, ge=1, le=50)
    mode: str = Field("hybrid", pattern="^(hybrid|vector|keyword)$")
    rerank: bool = True
    filters: SearchFilters | None = None


class SearchResponse(BaseModel):
    query: str
    results: list[RetrievedChunk]
    latency_ms: int


class RerankRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    chunk_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    top_n: int = Field(10, ge=1, le=100)


# ---------------- Verification ----------------


class VerifyRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=20000)
    chunk_ids: list[uuid.UUID] | None = Field(
        None, description="Evidence chunks. If omitted, evidence is retrieved for the question."
    )


class VerificationOut(BaseModel):
    id: uuid.UUID
    question: str
    answer: str
    faithfulness_score: float
    is_grounded: bool
    status: str
    confidence: ConfidenceLevel
    needs_human_review: bool
    verifier_model: str
    claims: list[VerifiedClaim]
    details: dict[str, Any]
    created_at: datetime


# ---------------- Evaluation ----------------


class EvalItem(BaseModel):
    question: str = Field(min_length=1)
    ground_truth: str | None = None
    expected_sources: list[str] = Field(default_factory=list, description="Expected filenames")
    expect_abstain: bool = False


class EvalDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    items: list[EvalItem] = Field(min_length=1, max_length=500)


class EvalDatasetOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    items: list[dict[str, Any]]
    created_at: datetime


class EvalRunRequest(BaseModel):
    dataset_id: uuid.UUID
    frameworks: list[str] = Field(
        default_factory=lambda: ["native"],
        description="Any of: native, ragas, deepeval",
    )
    run_async: bool = True


class EvalRunOut(ORMModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    status: str
    frameworks: list[str]
    config: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any]
    results: list[dict[str, Any]]
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class EvalRunSummary(ORMModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    status: str
    frameworks: list[str]
    metrics: dict[str, Any]
    created_at: datetime
    completed_at: datetime | None


# ---------------- Admin ----------------


class AdminStats(BaseModel):
    users: int
    workspaces: int
    documents: int
    documents_by_status: dict[str, int]
    chunks: int
    conversations: int
    messages: int
    verification_by_status: dict[str, int]
    needs_review: int
    feedback_positive: int
    feedback_negative: int
    abstention_rate: float
    avg_faithfulness: float | None


class AuditLogOut(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    workspace_id: uuid.UUID | None
    action: str
    resource_type: str | None
    resource_id: str | None
    ip_address: str | None
    details: dict[str, Any]
    created_at: datetime
