"""Structured JSON logging with a per-request correlation id.

No secrets, tokens, or PII are ever logged by this server. The correlation id
is a contextvar (set by :class:`app.middleware.CorrelationIdMiddleware`) so log
lines emitted while handling one request can be tied together.

Railway (and most log platforms) parse these one-line JSON objects into
filterable fields, so this format is both machine- and human-friendly there.
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar

correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)


class JsonFormatter(logging.Formatter):
    """Render log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        cid = correlation_id.get()
        if cid:
            payload["correlation_id"] = cid
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


class _HealthCheckFilter(logging.Filter):
    """Drop access-log lines for the health endpoint (polled constantly)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "/healthz" not in record.getMessage()


def configure_logging(level: str = "INFO") -> None:
    """Install the JSON formatter on the root logger (idempotent).

    Routes uvicorn's own loggers through the same handler (so access/error
    logs render as JSON too) and silences health-check access spam. Pair this
    with ``uvicorn.run(..., log_config=None)`` so uvicorn does not re-install
    its default text handlers.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())

    # Let uvicorn's loggers propagate to root (our JSON handler) instead of
    # using uvicorn's own text formatters.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True
    logging.getLogger("uvicorn.access").addFilter(_HealthCheckFilter())
