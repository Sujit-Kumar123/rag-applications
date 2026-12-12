"""Domain exceptions mapped to HTTP responses by ``app.main``."""

from __future__ import annotations


class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(detail or self.__class__.__name__)
        self.detail = detail or self.__class__.__name__


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class AuthenticationError(AppError):
    status_code = 401
    code = "unauthenticated"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"


class UnsupportedFileError(AppError):
    status_code = 415
    code = "unsupported_file"


class PayloadTooLargeError(AppError):
    status_code = 413
    code = "payload_too_large"


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"


class ProviderError(AppError):
    """An upstream LLM / embedding provider failed (after retries)."""

    status_code = 502
    code = "provider_error"


class ProviderRefusalError(ProviderError):
    """The model declined the request. Not an outage: fallback providers are not tried."""

    code = "provider_refusal"


class ProviderRequestRejectedError(ProviderError):
    """The provider rejected this particular request (HTTP 400-class), not the account.
    Fallback providers are tried, but the provider is not marked as down."""

    code = "provider_request_rejected"


class ProviderConfigurationError(AppError):
    status_code = 500
    code = "provider_misconfigured"


class DocumentProcessingError(AppError):
    status_code = 422
    code = "document_processing_failed"
