"""Typed error taxonomy for the pipeline.

Every failure that reaches a job record is mapped to a stable, machine-readable
code plus a retry verdict. Raw provider bodies, filesystem paths and stack
traces are never surfaced to the API or UI.
"""


class StudioError(Exception):
    """Base class for expected, classified failures."""

    code = "internal_error"
    retryable = False
    http_status = 500

    def __init__(self, message, *, retryable=None, detail=None):
        super().__init__(message)
        self.message = str(message)
        if retryable is not None:
            self.retryable = retryable
        self.detail = detail

    def as_dict(self):
        return {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }


class ValidationError(StudioError):
    code = "validation_error"
    http_status = 422


class NotFoundError(StudioError):
    code = "not_found"
    http_status = 404


class ConflictError(StudioError):
    code = "conflict"
    http_status = 409


class AuthError(StudioError):
    code = "unauthorized"
    http_status = 401


class ForbiddenError(StudioError):
    code = "forbidden"
    http_status = 403


class RateLimitedError(StudioError):
    code = "rate_limited"
    retryable = True
    http_status = 429


class QuotaError(StudioError):
    code = "quota_exceeded"
    http_status = 429


class ProviderError(StudioError):
    """Provider returned a non-success response."""

    code = "provider_error"
    retryable = True
    http_status = 502


class ProviderAuthError(ProviderError):
    code = "provider_auth"
    retryable = False
    http_status = 502


class ProviderRateLimitError(ProviderError):
    code = "provider_rate_limited"


class ProviderTimeoutError(ProviderError):
    code = "provider_timeout"


class ProviderUnavailableError(ProviderError):
    code = "provider_unavailable"


class ProviderSchemaError(ProviderError):
    """Provider answered, but the structured payload was unusable."""

    code = "provider_schema_invalid"
    retryable = True


class CapabilityError(StudioError):
    """A requested capability has no verified provider."""

    code = "capability_unavailable"
    http_status = 409


class MediaError(StudioError):
    code = "media_invalid"
    http_status = 422


class RenderError(StudioError):
    code = "render_failed"
    retryable = True


class TimeoutError_(StudioError):
    code = "stage_timeout"
    retryable = True
    http_status = 504


class LeaseLostError(StudioError):
    code = "lease_lost"


class CancelledError(StudioError):
    code = "cancelled"
    http_status = 409


def classify(exc):
    """Map any exception to a (code, message, retryable) triple."""
    if isinstance(exc, StudioError):
        return exc.code, exc.message, exc.retryable
    return "internal_error", "Unexpected pipeline error", False
