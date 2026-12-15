"""Domain errors rendered as RFC 9457 problem+json by the API layer."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    status = 400
    code = "BAD_REQUEST"
    title = "Bad request"

    def __init__(self, detail: str | None = None, **extra: Any) -> None:
        super().__init__(detail or self.title)
        self.detail = detail
        self.extra = extra


class Unauthenticated(DomainError):
    status = 401
    code = "UNAUTHENTICATED"
    title = "Authentication required"


class InvalidCredentials(Unauthenticated):
    code = "INVALID_CREDENTIALS"
    title = "Invalid credentials"


class SessionInvalid(Unauthenticated):
    code = "SESSION_INVALID"
    title = "Session is not valid"


class Forbidden(DomainError):
    status = 403
    code = "FORBIDDEN"
    title = "Access denied"


class NotFound(DomainError):
    status = 404
    code = "NOT_FOUND"
    title = "Not found"


class Conflict(DomainError):
    status = 409
    code = "CONFLICT"
    title = "Conflict"


class ValidationFailed(DomainError):
    status = 422
    code = "VALIDATION_FAILED"
    title = "Validation failed"


class RateLimited(DomainError):
    status = 429
    code = "RATE_LIMITED"
    title = "Rate limit exceeded"

    def __init__(
        self, detail: str = "Rate limit exceeded", retry_after: float | None = None
    ) -> None:
        self.retry_after = retry_after
        extra: dict[str, Any] = {}
        if retry_after is not None:
            extra["retry_after"] = round(retry_after, 1)
        super().__init__(detail, **extra)
