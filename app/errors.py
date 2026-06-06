"""Domain error classes.

These are internal control-flow signals. Tool handlers catch them and convert
them into clear, actionable strings for the model — raw exceptions must never
reach the MCP client (see CLAUDE.md → Tool contract).
"""

from __future__ import annotations


class YouTubeMCPError(Exception):
    """Base class for all expected, handled errors in this server."""

    #: Short, stable machine-readable code included in user-facing messages.
    code: str = "error"


class QuotaExceeded(YouTubeMCPError):
    """The operation would exceed the YouTube Data API daily quota."""

    code = "quota_exceeded"


class AuthExpired(YouTubeMCPError):
    """The user's Google credentials are missing or expired; re-auth needed."""

    code = "auth_expired"


class NotFound(YouTubeMCPError):
    """A referenced resource (playlist, video) does not exist."""

    code = "not_found"


class RateLimited(YouTubeMCPError):
    """Upstream returned 429; caller should back off and retry."""

    code = "rate_limited"


class UpstreamError(YouTubeMCPError):
    """An unexpected upstream (YouTube/Google) failure, e.g. a 5xx."""

    code = "upstream_error"


class ValidationFailed(YouTubeMCPError):
    """Caller-supplied input failed a business-rule check."""

    code = "invalid_input"
