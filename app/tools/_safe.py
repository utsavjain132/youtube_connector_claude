"""Decorator that keeps raw exceptions from ever reaching the model.

Domain errors become clear, actionable :class:`ToolError` messages (which the
MCP framework delivers to the model as the tool's error text). Anything
unexpected is logged server-side with its traceback and replaced with a generic,
safe message — no stack traces or internals leak to the client.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable

from mcp.server.fastmcp.exceptions import ToolError

from app.errors import YouTubeMCPError

_log = logging.getLogger("app.tools")


def safe_tool[T](fn: Callable[..., Awaitable[T]]) -> Callable[..., Awaitable[T]]:
    @functools.wraps(fn)
    async def wrapper(*args: object, **kwargs: object) -> T:
        try:
            return await fn(*args, **kwargs)
        except YouTubeMCPError as exc:
            raise ToolError(f"[{exc.code}] {exc}") from None
        except ToolError:
            raise
        except Exception:
            _log.exception("unhandled error in tool %s", fn.__name__)
            raise ToolError(
                "Something went wrong handling that request. Please try again."
            ) from None

    return wrapper
