"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.models.audit import AuditLog
from app.models.chat import Conversation, Message, RetrievalLog, UserFeedback
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentVersion,
    Embedding,
)
from app.models.evaluation import EvaluationDataset, EvaluationRun
from app.models.user import (
    WORKSPACE_ROLE_RANK,
    User,
    UserRole,
    Workspace,
    WorkspaceMember,
    WorkspaceRole,
)
from app.models.verification import ClaimEvidence, GeneratedClaim, VerificationResult

__all__ = [
    "WORKSPACE_ROLE_RANK",
    "AuditLog",
    "ClaimEvidence",
    "Conversation",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "DocumentVersion",
    "Embedding",
    "EvaluationDataset",
    "EvaluationRun",
    "GeneratedClaim",
    "Message",
    "RetrievalLog",
    "User",
    "UserFeedback",
    "UserRole",
    "VerificationResult",
    "Workspace",
    "WorkspaceMember",
    "WorkspaceRole",
]
