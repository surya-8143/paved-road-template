"""Structured request events without headers, bodies, query strings or raw paths."""

import json
import logging
import sys
import time
import uuid
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps(record.event, separators=(",", ":"), allow_nan=False)


def request_logger():
    logger = logging.getLogger("paved.request")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


class RequestEvents:
    def __init__(self, app):
        self.app = app
        self.log = request_logger()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500
        request_id = uuid.uuid4().hex

        async def capture(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {
                    **message,
                    "headers": [
                        *message.get("headers", []),
                        (b"x-request-id", request_id.encode()),
                    ],
                }
            await send(message)

        try:
            await self.app(scope, receive, capture)
        except Exception:
            status = 500
            raise
        finally:
            route = scope.get("route")
            event = {
                "timestamp": datetime.now(UTC).isoformat(),
                "event": "http_request",
                "level": "ERROR" if status >= 500 else "INFO",
                "request_id": request_id,
                "method": scope.get("method", "UNKNOWN"),
                "route": getattr(route, "path", "__unmatched__"),
                "status_code": status,
                "duration_ms": round((time.perf_counter() - started) * 1000, 3),
            }
            self.log.log(
                logging.ERROR if status >= 500 else logging.INFO,
                "http_request",
                extra={"event": event},
            )
