"""Structured API diagnostics. Never log request bodies or provider messages."""
from contextvars import ContextVar
import json
import logging
from time import monotonic
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


logger = logging.getLogger("uvicorn.error.assistant")
request_id = ContextVar("request_id", default=None)


def _omit_access_record(record: logging.LogRecord) -> bool:
    # RequestLog already emits a safe summary. Uvicorn includes the raw URL.
    return False


def _sanitize_server_error(record: logging.LogRecord) -> bool:
    # Starlette re-raises even handled 500s to the ASGI server.
    if record.exc_info:
        error = record.exc_info[1]
        record.msg = "Server error (%s)"
        record.args = (type(error).__name__,)
        record.exc_info = record.exc_text = record.stack_info = None
    return True


def configure_server_logging() -> None:
    logging.getLogger("uvicorn.access").addFilter(_omit_access_record)
    logging.getLogger("uvicorn.error").addFilter(_sanitize_server_error)


def failure(event: str, error: Exception, document_id: int | None = None):
    logger.warning(json.dumps({
        "event": event,
        "request_id": request_id.get(),
        "error_type": type(error).__name__,
        "document_id": document_id,
    }))


class RequestLog:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        identifier = uuid4().hex
        # Starlette handles uncaught exceptions outside user middleware.
        scope.setdefault("state", {})["request_id"] = identifier
        token = request_id.set(identifier)
        start = monotonic()
        status = 500

        async def capture(message: Message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = identifier
            await send(message)

        try:
            await self.app(scope, receive, capture)
        except Exception as exc:
            failure("unhandled_exception", exc)
            raise
        finally:
            request_id.reset(token)
            # The route template avoids raw URLs, path parameters and query strings.
            logger.info(json.dumps({
                "event": "http_request",
                "request_id": identifier,
                "method": scope["method"],
                "route": getattr(scope.get("route"), "path", None),
                "status": status,
                "duration_ms": round((monotonic() - start) * 1000, 2),
            }))
