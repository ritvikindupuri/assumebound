"""Custom exceptions."""


class AssumeBoundError(Exception):
    """Base exception for AssumeBound."""
    pass


class AuthenticationError(AssumeBoundError):
    """Authentication failed."""
    pass


class AuthorizationError(AssumeBoundError):
    """Authorization failed."""
    pass


class PolicyValidationError(AssumeBoundError):
    """Policy validation failed."""
    pass


class TenantNotFoundError(AssumeBoundError):
    """Tenant not found."""
    pass


class SessionNotFoundError(AssumeBoundError):
    """Session not found."""
    pass


class QuotaExceededError(AssumeBoundError):
    """Quota exceeded."""
    pass


class ApprovalRequiredError(AssumeBoundError):
    """Approval required."""
    pass


class ApprovalInvalidError(AssumeBoundError):
    """Approval invalid or expired."""
    pass


class RateLimitError(AssumeBoundError):
    """Rate limit exceeded."""
    pass


class InvalidRequestError(AssumeBoundError):
    """Invalid request."""
    pass


class OIDCError(AssumeBoundError):
    """OIDC verification failed."""
    pass
